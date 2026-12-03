#!/usr/bin/env python3
"""Tests for the AD access-group -> E1 role mapping (2026-11-23, ad-groups.md).

Covers E1-Finance-User / E1-Finance-Manager / E1-Finance-Admin /
E1-ADManager-Admin as they arrive in the Keycloak `groups` claim (full
paths) and in the Kerberos path (AD memberOf DNs), plus bare names.

NO live database, NO live service, NO real login: `app.q` and
`app.audit` are replaced with an in-memory fake, so
`ad_ensure_portal_user` runs exactly as the OIDC callback and the AD
password login call it, but every read/write lands in dicts.

Run from /srv/clients/enterprise-one:
    python3 -m unittest tests.test_ad_group_roles -v
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import app  # noqa: E402
import finance_api  # noqa: E402


class FakeDB:
    """In-memory stand-in for app.q / app.audit.

    Understands exactly the SQL ad_ensure_portal_user,
    _apply_ad_group_roles and _ad_is_it issue. Anything else raises,
    so a new query in the code under test fails loudly instead of
    silently passing.
    """

    def __init__(self):
        self.users = {}       # id -> row dict
        self.fin = {}         # user_id -> {"fin_role", "granted_by", "created_at"}
        self.audit_log = []   # audit() arg tuples
        self.calls = []

    def seed_user(self, uid, email, role, sam_dn="CN=Seed,CN=Users,DC=Knkptravels,DC=com",
                  display_name="Seed User", fin=None):
        row = {"id": uid, "email": email, "display_name": display_name,
               "role": role, "department": "", "directory_id": sam_dn,
               "password_hash": "!seed", "mfa_enabled": 0, "status": "active",
               "created_at": "2026-11-23T00:00:00Z", "auth_source": "ad"}
        self.users[uid] = row
        if fin is not None:
            self.fin[uid] = dict(fin)
        return row

    def user_by_email(self, email):
        for r in self.users.values():
            if r["email"].lower() == email.lower():
                return r
        return None

    # -- the fake q() ------------------------------------------------------
    def q(self, sql, params=(), one=False):
        self.calls.append(sql)
        if sql.startswith("SELECT * FROM users WHERE LOWER(email)=LOWER(?)"):
            r = self.user_by_email(params[0])
            return r if one else ([r] if r else [])
        if sql.startswith("SELECT * FROM users WHERE id=?"):
            r = self.users.get(params[0])
            return r if one else ([r] if r else [])
        if sql.startswith("INSERT INTO users "):
            keys = ("id", "email", "display_name", "role", "department",
                    "directory_id", "password_hash", "mfa_enabled", "status",
                    "created_at", "auth_source")
            self.users[params[0]] = dict(zip(keys, params))
            return []
        if sql.startswith("INSERT INTO mock_directory"):
            return []
        if sql.startswith("SELECT dn FROM ad_directory"):
            return None if one else []
        if sql.startswith("UPDATE users SET directory_id=?"):
            self.users[params[1]]["directory_id"] = params[0]
            return []
        if sql.startswith("UPDATE users SET display_name=?"):
            self.users[params[1]]["display_name"] = params[0]
            return []
        if sql.startswith("UPDATE users SET role='platform_admin'"):
            self.users[params[0]]["role"] = "platform_admin"
            return []
        if sql.startswith("UPDATE users SET role='it_support'"):
            self.users[params[0]]["role"] = "it_support"
            return []
        if sql.startswith("UPDATE users SET role='approver'"):
            self.users[params[0]]["role"] = "approver"
            return []
        if sql.startswith("SELECT fin_role, granted_by FROM fin_access"):
            r = self.fin.get(params[0])
            return dict(r) if (one and r) else ([dict(r)] if r else [])
        if sql.startswith("SELECT fin_role FROM fin_access"):
            # finance_api.fin_role_for: same row, fewer columns.
            r = self.fin.get(params[0])
            row = {"fin_role": r["fin_role"]} if r else None
            return row if one else ([row] if row else [])
        if sql.startswith("INSERT INTO fin_access"):
            self.fin[params[0]] = {"fin_role": params[1],
                                   "granted_by": params[2],
                                   "created_at": params[3]}
            return []
        if sql.startswith("DELETE FROM fin_access"):
            self.fin.pop(params[0], None)
            return []
        raise AssertionError("FakeDB: unexpected SQL: %r" % sql)

    def audit(self, *args, **kwargs):
        self.audit_log.append(args)

    def actions(self):
        return [a[2] for a in self.audit_log]


def _info(sam, groups, display_name=None):
    return {"display_name": display_name or sam, "principal": sam + "@knkptravels.com",
            "sam": sam, "groups": groups,
            "dn": "CN=%s,CN=Users,DC=Knkptravels,DC=com" % sam}


class MappingTests(unittest.TestCase):
    """Pure _ad_group_roles: no DB involved."""

    def test_finance_user_path_form(self):
        m = app._ad_group_roles(["/E1-Finance-User"], "alice")
        self.assertEqual(m, {"platform_admin": False, "fin_roles": frozenset({"finance_viewer"})})

    def test_finance_manager_bare_name(self):
        m = app._ad_group_roles(["E1-Finance-Manager"], "alice")
        self.assertEqual(m, {"platform_admin": False, "fin_roles": frozenset({"finance_manager"})})

    def test_finance_admin_dn_form(self):
        m = app._ad_group_roles(
            ["CN=E1-Finance-Admin,CN=Users,DC=Knkptravels,DC=com"], "alice")
        self.assertEqual(m, {"platform_admin": True, "fin_roles": frozenset()})

    def test_admanager_admin(self):
        m = app._ad_group_roles(["/E1-ADManager-Admin"], "alice")
        self.assertEqual(m, {"platform_admin": True, "fin_roles": frozenset()})

    def test_user_plus_manager_both_independent(self):
        # Both grants, independently: Manager does NOT imply Viewer and
        # Viewer does NOT imply Manager — the mapping reports both.
        m = app._ad_group_roles(["/E1-Finance-User", "/E1-Finance-Manager"], "alice")
        self.assertEqual(m["fin_roles"], frozenset({"finance_viewer", "finance_manager"}))
        self.assertFalse(m["platform_admin"])

    def test_no_groups(self):
        self.assertEqual(app._ad_group_roles([], "alice"),
                         {"platform_admin": False, "fin_roles": frozenset()})
        self.assertEqual(app._ad_group_roles(None, "alice"),
                         {"platform_admin": False, "fin_roles": frozenset()})

    def test_service_account_gets_nothing(self):
        for sam in ("svc-e1", "SVC-E1", "dskadmin", "cloudbase-init", "user"):
            m = app._ad_group_roles(["/E1-Finance-Manager", "/E1-ADManager-Admin"], sam)
            self.assertEqual(m, {"platform_admin": False, "fin_roles": frozenset()},
                             "service account %s must get nothing" % sam)

    def test_unrelated_groups_ignored(self):
        m = app._ad_group_roles(["/Domain Admins", "/E1-HRMS-User", "WEB_Streaming_Allow"], "alice")
        self.assertEqual(m, {"platform_admin": False, "fin_roles": frozenset()})

    def test_no_auditor_grant_exists(self):
        # There is no auditor group: no input can yield finance_auditor.
        for groups in (["/E1-Finance-User"], ["/E1-Finance-Manager"],
                       ["/E1-Finance-Admin"], ["/E1-ADManager-Admin"]):
            self.assertNotIn("finance_auditor", app._ad_group_roles(groups, "alice")["fin_roles"])

    def test_group_name_normalizer(self):
        self.assertEqual(app._ad_group_name("/E1-Finance-User"), "E1-Finance-User")
        self.assertEqual(app._ad_group_name("/parent/E1-Finance-User"), "E1-Finance-User")
        self.assertEqual(app._ad_group_name("CN=E1-Finance-User,CN=Users,DC=Knkptravels,DC=com"),
                         "E1-Finance-User")
        self.assertEqual(app._ad_group_name("E1-Finance-User"), "E1-Finance-User")
        self.assertEqual(app._ad_group_name(""), "")
        self.assertEqual(app._ad_group_name(None), "")
        self.assertEqual(app._ad_group_name(123), "")


class EnsureUserTests(unittest.TestCase):
    """ad_ensure_portal_user with the fake DB (the real sign-in hook)."""

    def setUp(self):
        self.db = FakeDB()
        self._orig_q = app.q
        self._orig_audit = app.audit
        app.q = self.db.q
        app.audit = self.db.audit

    def tearDown(self):
        app.q = self._orig_q
        app.audit = self._orig_audit

    def _signin(self, email, sam, groups):
        return app.ad_ensure_portal_user(email, _info(sam, groups), "test-corr")

    # -- new users ---------------------------------------------------------
    def test_new_user_finance_user(self):
        u = self._signin("alice@knkptravels.com", "alice", ["/E1-Finance-User"])
        self.assertEqual(u["role"], "employee")
        self.assertEqual(self.db.fin[u["id"]]["fin_role"], "finance_viewer")
        self.assertEqual(self.db.fin[u["id"]]["granted_by"], "ad-group:E1-Finance-User")
        self.assertIn("ad_group_finance_granted", self.db.actions())
        self.assertEqual(finance_api.fin_role_for(u), "finance_viewer")

    def test_new_user_finance_manager(self):
        u = self._signin("bob@knkptravels.com", "bob", ["E1-Finance-Manager"])
        self.assertEqual(u["role"], "employee")
        self.assertEqual(self.db.fin[u["id"]]["fin_role"], "finance_manager")
        self.assertEqual(self.db.fin[u["id"]]["granted_by"], "ad-group:E1-Finance-Manager")
        self.assertEqual(finance_api.fin_role_for(u), "finance_manager")

    def test_new_user_finance_admin(self):
        u = self._signin("carol@knkptravels.com", "carol",
                         ["CN=E1-Finance-Admin,CN=Users,DC=Knkptravels,DC=com"])
        self.assertEqual(u["role"], "platform_admin")
        self.assertNotIn(u["id"], self.db.fin)  # finance_admin comes from the role
        self.assertIn("ad_group_elevated", self.db.actions())
        self.assertEqual(finance_api.fin_role_for(u), "finance_admin")

    def test_new_user_admanager_admin(self):
        u = self._signin("dave@knkptravels.com", "dave", ["/E1-ADManager-Admin"])
        self.assertEqual(u["role"], "platform_admin")
        self.assertNotIn(u["id"], self.db.fin)
        self.assertEqual(finance_api.fin_role_for(u), "finance_admin")

    def test_new_user_both_finance_groups_stores_highest(self):
        # Mapping reports both roles; fin_access holds ONE row per user
        # (user_id PK), so the stored grant is the higher level.
        u = self._signin("erin@knkptravels.com", "erin",
                         ["/E1-Finance-User", "/E1-Finance-Manager"])
        self.assertEqual(u["role"], "employee")
        self.assertEqual(self.db.fin[u["id"]]["fin_role"], "finance_manager")
        self.assertEqual(self.db.fin[u["id"]]["granted_by"], "ad-group:E1-Finance-Manager")
        self.assertEqual(finance_api.fin_role_for(u), "finance_manager")

    def test_new_user_no_groups_no_access(self):
        u = self._signin("fran@knkptravels.com", "fran", [])
        self.assertEqual(u["role"], "employee")
        self.assertNotIn(u["id"], self.db.fin)
        self.assertIsNone(finance_api.fin_role_for(u))  # -> 403 for finance

    def test_new_user_finance_plus_admanager(self):
        u = self._signin("gail@knkptravels.com", "gail",
                         ["/E1-Finance-User", "/E1-ADManager-Admin"])
        self.assertEqual(u["role"], "platform_admin")
        self.assertNotIn(u["id"], self.db.fin)
        self.assertEqual(finance_api.fin_role_for(u), "finance_admin")

    # -- existing users: groups change re-applies at next sign-in ---------
    def test_group_removed_revokes_group_grant(self):
        row = self.db.seed_user("u1", "heidi@knkptravels.com", "employee",
                                fin={"fin_role": "finance_viewer",
                                     "granted_by": "ad-group:E1-Finance-User",
                                     "created_at": "2026-11-23T00:00:00Z"})
        u = self._signin("heidi@knkptravels.com", "heidi", [])
        self.assertEqual(u["role"], "employee")
        self.assertNotIn("u1", self.db.fin)
        self.assertIn("ad_group_finance_revoked", self.db.actions())
        self.assertIsNone(finance_api.fin_role_for(u))

    def test_manager_to_viewer_downgrade(self):
        self.db.seed_user("u2", "ivan@knkptravels.com", "employee",
                          fin={"fin_role": "finance_manager",
                               "granted_by": "ad-group:E1-Finance-Manager",
                               "created_at": "2026-11-23T00:00:00Z"})
        u = self._signin("ivan@knkptravels.com", "ivan", ["/E1-Finance-User"])
        self.assertEqual(self.db.fin["u2"]["fin_role"], "finance_viewer")
        self.assertEqual(self.db.fin["u2"]["granted_by"], "ad-group:E1-Finance-User")
        self.assertIn("ad_group_finance_updated", self.db.actions())

    def test_viewer_to_manager_upgrade(self):
        self.db.seed_user("u3", "judy@knkptravels.com", "employee",
                          fin={"fin_role": "finance_viewer",
                               "granted_by": "ad-group:E1-Finance-User",
                               "created_at": "2026-11-23T00:00:00Z"})
        u = self._signin("judy@knkptravels.com", "judy", ["/E1-Finance-Manager"])
        self.assertEqual(self.db.fin["u3"]["fin_role"], "finance_manager")
        self.assertEqual(finance_api.fin_role_for(u), "finance_manager")

    def test_manual_grant_never_touched(self):
        # A finance admin's manual grant (granted_by = admin user id)
        # survives group changes: manual grants win over groups.
        self.db.seed_user("u4", "kyle@knkptravels.com", "employee",
                          fin={"fin_role": "finance_viewer",
                               "granted_by": "admin-user-id-123",
                               "created_at": "2026-11-23T00:00:00Z"})
        u = self._signin("kyle@knkptravels.com", "kyle", [])
        self.assertEqual(self.db.fin["u4"],
                         {"fin_role": "finance_viewer", "granted_by": "admin-user-id-123",
                          "created_at": "2026-11-23T00:00:00Z"})
        self.assertNotIn("ad_group_finance_revoked", self.db.actions())
        u = self._signin("kyle@knkptravels.com", "kyle", ["/E1-Finance-Manager"])
        self.assertEqual(self.db.fin["u4"]["fin_role"], "finance_viewer")

    def test_existing_employee_elevated_by_group(self):
        self.db.seed_user("u5", "liam@knkptravels.com", "employee")
        u = self._signin("liam@knkptravels.com", "liam", ["/E1-ADManager-Admin"])
        self.assertEqual(u["role"], "platform_admin")
        self.assertEqual(self.db.users["u5"]["role"], "platform_admin")
        self.assertIn("ad_group_elevated", self.db.actions())

    def test_existing_platform_admin_never_demoted(self):
        # Sagar / IT / hidden Superadmin hold platform_admin with NO
        # group: group removal must never strip it at sign-in.
        self.db.seed_user("u6", "sagar@knkptravels.com", "platform_admin")
        u = self._signin("sagar@knkptravels.com", "sagar", [])
        self.assertEqual(u["role"], "platform_admin")
        self.assertNotIn(u["id"], self.db.fin)

    # -- service accounts ---------------------------------------------------
    def test_service_account_gets_nothing(self):
        self.db.seed_user("u7", "svc-e1@knkptravels.com", "employee")
        u = self._signin("svc-e1@knkptravels.com", "svc-e1",
                         ["/E1-Finance-Manager", "/E1-ADManager-Admin"])
        self.assertEqual(u["role"], "employee")
        self.assertNotIn("u7", self.db.fin)
        self.assertIsNone(finance_api.fin_role_for(u))
        self.assertIn("ad_group_ignored", self.db.actions())

    def test_new_service_account_gets_nothing(self):
        u = self._signin("svc-e1@knkptravels.com", "svc-e1", ["/E1-Finance-User"])
        self.assertEqual(u["role"], "employee")
        self.assertNotIn(u["id"], self.db.fin)
        self.assertIn("ad_group_ignored", self.db.actions())


if __name__ == "__main__":
    unittest.main()
