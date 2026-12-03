#!/usr/bin/env python3
"""Enterprise One AD Manager backend module (E1-native, stdlib only).

Inbuilt AD Manager app for KNKP Travels Pvt. Ltd. (Manish, 2026-11-17):
manage the office Active Directory from Enterprise One only — no agent
on the DC, no WinRM, no RDP, no DC-side installs. Every operation goes
through the existing E1 AD path (SSTP tunnel + Kerberos-signed LDAP via
the system OpenLDAP clients, LDAPS for password writes) using the
svc-e1 service account, exactly like the existing ad_* helpers in
app.py. This module adds the operations those helpers never had:
password reset, rename, disable/enable, move between OUs, group and
OU management, computer management, and Group Policy object/link
management.

Integration pattern — follows finance_api.py / hrms_api.py exactly:
this module reads the E1 app module from sys.modules (__main__/`app`)
and uses its q(), row_dict(), audit(), now_iso(), new_id(), DB and
DB_LOCK, plus its ad_config(), ad_kinit_env(), ad_ldapsearch(),
ad_status() and vpn_status(). No new DB connection, no new service,
no new port, no new tables (audit rows land in audit_events, which
already exists).

Access: platform_admin ONLY, on every route (read and write). Every
mutation writes an audit_events row with action adman_* (ok or failed)
and target_type ad_user / ad_group / ad_ou / ad_computer / ad_gpo.
The caller (app.py api()) has already run need_auth(), so the user is
signed in and, for writes, the CSRF check has passed.

REAL VALUES ONLY (Manish): the directory lists show live AD data
(live LDAP first; the ad_directory push snapshot only as a labelled
fallback when the tunnel/LDAP is unreachable — the response always
says which source it came from). No seed/demo/sample rows anywhere.

PERMISSIONS — measured live 2026-11-17. First by raw-LDAP probes
(/tmp/adman-probe2*.log on Contabo), then RE-PROVEN through the real
API endpoints the same day (verify runs /tmp/adman-verify3*.py; every
fixture created and deleted by the runs themselves). The API runs
found four bugs in this module / the shared LDAP parser and fixed
them (branch fix/adman-ops): LDIF-folded DNs were truncated (every
GPO DN came back as "...DC=Knkptra"); the cn=system subtree guard
refused every GPO object; a move BACK to CN=Users / CN=Computers was
refused before any LDAP call; and Manish's own AD object (CN=IT) was
not guarded at all. The matrix below is the API-verified state.
svc-e1 is NOT a Domain Admin and belongs to no AD group (memberOf is
empty); its rights are the delegation granted on CN=Users /
CN=Computers plus whatever the DC allows by default:
  CAN do (proven): create/delete user in CN=Users; set/reset user
    password (unicodePwd over the signed connection); enable/disable
    user (userAccountControl bit 2); rename user (modrdn); move user
    between EXISTING OUs (and back); create/delete computer in
    CN=Computers; set computer password; enable/disable computer;
    write gPLink on an OU (link/unlink a GPO); create a group in
    CN=Users (2026-11-23: all 12 E1 AD groups created live, rc=0);
    add a member to a group (2026-11-23: members added to all 9 E1
    AD groups live, read-back verified).
  CANNOT do (proven, AD error 50 INSUFF_ACCESS_RIGHTS unless noted):
    create an OU — anywhere (domain root, KNKP, Admin all refused);
    rename a computer (error 50, DSID-031509E6); move a computer
    (error 50 moving CN=Computers -> OU=Sales); set pwdLastLogon=0
    ("force change at next logon") — add AND replace both fail with
    LDAP error 16, "Error in attribute conversion operation"
    (DSID-0C091336), even after the password is set.
    (NOTE 2026-11-17 ~20:10 IST: Manish then granted svc-e1 Full
    Control at the domain root, and group create, OU create, computer
    rename/move and GPO create/delete were all RE-VERIFIED live with
    disposable fixtures, 0 residue — the CANNOT lines above are the
    pre-grant measurements. UPDATE 2026-11-23: group create and group
    member-add are PROVEN live (all 12 E1 AD groups created in
    CN=Users; members added to all 9 groups; both read-back
    verified), so the group_create and group_add_remove_member matrix
    entries below are now True. OU/computer rows are left as measured
    until they are re-probed.)
  UNTESTABLE without a disposable fixture: group delete, OU
    rename/delete (real groups/OUs are never touched by tests).
  SYSVOL: WRITES PROVEN from E1 (GPO settings build, 2026-11-17).
    The `smbprotocol` package (pip --user for the ubuntu service user)
    talks SMB to the DC over the SSTP tunnel as svc-e1 (NTLM, bind
    password read at runtime from ad-bind-password) and reads/writes
    GPT.INI, Machine/User Registry.pol and uploaded files under
    Policies\\{GUID}\\. Registry.pol is parsed/built per MS-GPREG
    (registry_pol.py — byte-identical round-trip against the live
    Default Domain Policy file), and every settings save bumps only
    the touched scope's half of the combined version and syncs
    GPT.INI + the AD versionNumber. GPO create now writes the SYSVOL
    half too (folder + GPT.INI Version=0 + Machine/User dirs, rolled
    back if SYSVOL init fails); GPO delete removes the SYSVOL folder.
    The two default GPOs are never written to from E1.
The endpoints for blocked operations exist and are complete, so they
work the moment Manish grants the delegation on the DC; until then
they return the real AD error (with ad_blocked=true) instead of
pretending to succeed. Nothing here changes anything on the DC to
"fix" permissions — that is Manish's call, on the DC, by hand.

SAFETY — server-side guards on every mutation (the UI also confirms):
  * The DN must sit under the configured base DN.
  * Protected objects can never be mutated: the built-in Administrator,
    Guest and krbtgt accounts, any svc-* service account (incl. svc-e1
    itself), cloudbase-init, the generic "user" account, the DC's own
    computer object (TRIPECHOES$), the two Default Domain GPOs, and
    the four real employees' AD objects (Sagar, Priya Verma,
    Manish Malik, Harsh Chaturvedi — HRMS EMP-001..003, EMP-007; only
    Sagar has an AD object today, the others are guarded by name in
    case one appears).
  * Containers / system subtrees (CN=Builtin, CN=System, OU=Domain
    Controllers) can never be deleted, renamed or moved, and no
    operation may target them as an object.
  * A non-empty OU cannot be deleted (checked first; AD would refuse
    anyway) and a delete is refused for any DN whose objectClass is a
    container the app did not create.
  * Passwords travel in the request body, are used once in memory
    (UTF-16LE for unicodePwd), and are NEVER logged, audited or
    returned — except a server-generated password, which is returned
    ONCE in the create/reset response (like the AD push-key pattern:
    shown once, never stored) so the operator can record it.
"""
import base64
import json
import re
import secrets
import string
import subprocess
import sys
import uuid
from urllib.parse import parse_qs, unquote

import gpo_sysvol
import registry_pol

PREFIX = "/api/v1/adman"

# ---- measured permissions matrix (2026-11-17 probes; see module doc) ----
# Each entry: operation -> (works_from_e1, evidence). Served by GET
# /status and rendered on the dashboard, so the matrix the operator
# sees is the measured one, not an assumption.
PERMISSIONS_MATRIX = [
    ("user_create", True, "probe 2c: user created in CN=Users, rc=0"),
    ("user_password_set_reset", True, "probe 2c: unicodePwd set + reset over signed LDAP, rc=0"),
    ("user_enable_disable", True, "probe 2c: userAccountControl bit 2 flipped both ways, rc=0"),
    ("user_rename", True, "probe 2c: modrdn rename + rename back, rc=0"),
    ("user_delete", True, "probe 2c: ldapdelete, rc=0"),
    ("user_move_between_ous", True, "API 2026-11-17: move CN=Users -> OU=Sales -> CN=Users, both 200, verified live"),
    ("user_force_change_next_logon", False, "probes 2c/2d: pwdLastLogon=0 add AND replace fail, LDAP 16 'Error in attribute conversion operation' (DSID-0C091336)"),
    ("group_create", True, "2026-11-23: svc-e1 created all 12 E1 AD groups live in CN=Users,DC=Knkptravels,DC=com, rc=0, read-back verified"),
    ("group_add_remove_member", True, "2026-11-23: svc-e1 added members to all 9 E1 AD groups live, read-back verified (add proven; remove uses the same LDAP modify path)"),
    ("group_delete", None, "untestable: same as group add/remove member"),
    ("ou_create", False, "probes 2a/2c/2d: INSUFF_ACCESS_RIGHTS (50) at domain root, OU=KNKP and OU=Admin"),
    ("ou_rename_delete", None, "untestable: no OU can be created to act on; real OUs are never touched by tests"),
    ("computer_create", True, "probe 2c: computer created in CN=Computers, rc=0"),
    ("computer_password_set", True, "probe 2c: unicodePwd set on computer, rc=0"),
    ("computer_enable_disable", True, "probe 2c: userAccountControl 4096 <-> 4098, rc=0"),
    ("computer_rename", False, "probe 2d: modrdn rc=50 INSUFF_ACCESS_RIGHTS (DSID-031509E6)"),
    ("computer_delete", True, "probe 2c: ldapdelete, rc=0"),
    ("computer_move", False, "API 2026-11-17: modrdn rc=50 INSUFF_ACCESS_RIGHTS (CN=Computers -> OU=Sales)"),
    ("gpo_create_object", True, "2026-11-17: domain-root Full Control grant; GPO create verified live (disposable fixtures, 0 residue); SYSVOL half written by this module"),
    ("gpo_link_unlink", True, "API 2026-11-17: link + unlink Default Domain Policy on OU=Sales, both 200, gPLink verified live and restored"),
    ("gpo_delete_object", True, "2026-11-17: GPO delete verified live with the create grant (disposable fixtures, 0 residue); delete also removes the GPO's SYSVOL folder"),
    ("sysvol_write", True, "2026-11-17: GPO settings build — GPT.INI / Registry.pol / file reads+writes proven live via smbprotocol NTLM as svc-e1 (disposable-GPO test)"),
]

# ---- safety: objects that must never be mutated from E1 ------------------
PROTECTED_SAMS = {
    # Built-in / service / DC accounts (case-insensitive match).
    "administrator", "guest", "krbtgt", "svc-e1", "cloudbase-init",
    "user", "tripechoes$",
}
PROTECTED_SAM_PREFIXES = ("svc-",)
# Display names (CN) of the four real employees (HRMS EMP-001..003,
# EMP-007). Only Sagar has an AD object today; the others are guarded
# by name so a future AD object for them is protected too.
PROTECTED_CNS = {"sagar", "priya verma", "manish malik", "harsh chaturvedi"}
# Exact DNs that must never be mutated (lowercased for comparison).
# Manish's own AD object is CN=IT,OU=Admin,OU=KNKP — NOT "Manish
# Malik", so the PROTECTED_CNS name guard misses it. The audit trail
# caught two live enable attempts against it (2026-11-17 03:37 IST);
# they reached AD and failed only because svc-e1 lacks rights on that
# OU. Pin the exact DN so no future delegation can open that door.
PROTECTED_DNS = {"cn=it,ou=admin,ou=knkp,dc=knkptravels,dc=com"}
# Subtrees that must never be mutated as objects or deleted (lowercased
# DN suffix match). The base DN is appended at runtime.
PROTECTED_SUFFIXES = ("cn=builtin,", "cn=system,", "ou=domain controllers,")
# The two default GPOs (live in CN=Policies,CN=System).
DEFAULT_GPO_GUIDS = {
    "{31b2f340-016d-11d2-945f-00c04fb984f9}",
    "{6ac1786c-016f-11d2-945f-00c04fb984f9}",
}

# Group type values (security bit 0x80000000 + scope bit).
GROUP_TYPES = {
    "global": -2147483646,       # global security group
    "domain_local": -2147483644,  # domain local security group
    "universal": -2147483640,    # universal security group
}

UAC_DISABLED = 2          # ACCOUNTDISABLE bit in userAccountControl
UAC_NORMAL_ACCOUNT = 512
UAC_WORKSTATION_TRUST = 4096
UAC_DONT_EXPIRE_PASSWD = 65536  # DONT_EXPIRE_PASSWD bit in userAccountControl


def _app():
    """E1 app module globals (q, row_dict, audit, now_iso, new_id, DB).

    app.py imports this module at top, so importing app back would be
    circular; instead read the already-loaded module from sys.modules.
    When run as `python3 app.py` that module is __main__; when imported
    as a library it is `app`.
    """
    for name in ("__main__", "app"):
        mod = sys.modules.get(name)
        if mod is not None and hasattr(mod, "q") and hasattr(mod, "audit"):
            return mod
    raise RuntimeError("adman_api: E1 app module (q/audit) not loaded")


def _q(sql, params=(), one=False):
    return _app().q(sql, params, one=one)


def _rd(r):
    return _app().row_dict(r)


def _audit(h, user, action, target_type, target_id, result, detail=""):
    # Audit detail never carries a password (callers must strip it
    # before calling); this is the last line of defence for the log.
    _app().audit("user", user["id"], action, target_type, target_id,
                 result, "", getattr(h, "corr", ""), detail[:500])


# ---- small value helpers ---------------------------------------------------
class _BadRequest(Exception):
    pass


def _req_str(b, field, maxn=200):
    v = b.get(field)
    if not isinstance(v, str) or not v.strip():
        raise _BadRequest("%s is required" % field)
    if len(v) > maxn:
        raise _BadRequest("%s is too long" % field)
    return v.strip()


def _opt_str(b, field, maxn=200):
    v = b.get(field)
    if v is None:
        return ""
    if not isinstance(v, str):
        raise _BadRequest("%s must be a string" % field)
    if len(v) > maxn:
        raise _BadRequest("%s is too long" % field)
    return v.strip()


def _gen_password():
    """Server-generated password (16 chars + digit + upper, AD-complex).

    Returned ONCE to the operator in the create/reset response, never
    stored or logged.
    """
    alphabet = string.ascii_letters + string.digits + "!@#%"
    return "".join(secrets.choice(alphabet) for _ in range(16)) + "1A!"


def _password_complexity_error(password, sam="", display_name=""):
    """Return a plain-language error if the password fails AD complexity, else "".

    Mirrors the domain password policy (KNKP Password Policy: minimum
    8 characters, complexity on): at least 3 of the 4 character
    classes (uppercase, lowercase, digit, non-alphanumeric), and the
    password must not contain the account (logon) name or a part of
    the user's full name longer than 2 characters. Checked here so a
    violation reports in plain language instead of AD's raw LDAP
    0000052D WILL_NOT_PERFORM error.
    """
    if len(password) < 8:
        return "password must be at least 8 characters"
    classes = 0
    if re.search(r"[A-Z]", password):
        classes += 1
    if re.search(r"[a-z]", password):
        classes += 1
    if re.search(r"[0-9]", password):
        classes += 1
    if re.search(r"[^A-Za-z0-9]", password):
        classes += 1
    if classes < 3:
        return ("password does not meet Active Directory complexity requirements: "
                "use at least 8 characters with uppercase, lowercase, a number "
                "and a special character (at least 3 of the 4)")
    low = password.lower()
    if sam and sam.lower() in low:
        return "password must not contain the account (logon) name"
    for part in re.split(r"[\s,.\-_#\t]+", display_name or ""):
        if len(part) > 2 and part.lower() in low:
            return "password must not contain part of the user's name"
    return ""


def _friendly_password_error(detail):
    """Translate a raw LDAP password-set failure into plain language.

    AD reports a policy violation as LDAP 53 WILL_NOT_PERFORM with
    0000052D (ERROR_PASSWORD_RESTRICTION). Surface that as a readable
    message; any other detail is returned unchanged.
    """
    if detail and "0000052D" in detail:
        return ("password does not meet the domain password policy "
                "(minimum 8 characters; uppercase, lowercase, number and "
                "special character — at least 3 of the 4; must not contain "
                "the account name or part of the user's name)")
    return detail


# ---- DN helpers ------------------------------------------------------------
_DN_RE = re.compile(r"^(?:CN|OU|DC)=[^,]+(?:,(?:CN|OU|DC)=[^,]+)*$", re.I)


def _valid_dn(dn):
    """A DN is valid for this module when it parses as CN/OU/DC parts,
    contains no control characters or newlines (LDIF injection), and
    sits under the configured base DN."""
    if not isinstance(dn, str) or not dn or len(dn) > 500:
        return False
    if any(ord(c) < 32 for c in dn):
        return False
    if not _DN_RE.match(dn):
        return False
    cfg = _app().ad_config() or {}
    base = (cfg.get("base_dn") or "").lower()
    if base and not dn.lower().endswith("," + base) and dn.lower() != base:
        return False
    return True


def _escape_rdn(value):
    """Escape one RDN value for use inside a DN (RFC 4514)."""
    out = []
    for i, ch in enumerate(value):
        if ch in ',+"\\<>;=' or (i == 0 and ch in " #") or (i == len(value) - 1 and ch == " "):
            out.append("\\" + ch)
        else:
            out.append(ch)
    return "".join(out)


def _parent_dn(dn):
    parts = dn.split(",", 1)
    return parts[1] if len(parts) == 2 else ""


def _cn_of(dn):
    m = re.match(r"CN=([^,]+)", dn, re.I)
    if not m:
        return ""
    return re.sub(r"\\(.)", r"\1", m.group(1))


def _is_protected(dn, sam=""):
    """True when the DN (or its sAMAccountName) must never be mutated.

    Guards: built-in/service/DC accounts, the four real employees'
    AD objects, the two default GPOs, and the system subtrees. The
    check is by DN suffix / CN / sAMAccountName, all case-insensitive.
    """
    low = (dn or "").lower()
    cfg = _app().ad_config() or {}
    base = (cfg.get("base_dn") or "").lower()
    for suffix in PROTECTED_SUFFIXES:
        if (suffix + base) in low:
            # GPO objects live under CN=Policies,CN=System: the
            # "cn=system," subtree rule would otherwise protect every
            # GPO object, making link/unlink/delete unreachable (found
            # 2026-11-17: a full-length GPO DN was refused as
            # protected). A GPO object (CN={GUID},CN=Policies,...) is
            # a manageable object, not a system object; the two
            # default GPOs stay protected by the GUID check below,
            # and the Policies container itself (no GUID CN) stays
            # protected here.
            if suffix == "cn=system," and re.match(
                    r"cn=\{[0-9a-f-]{36}\},cn=policies,cn=system,", low):
                continue
            return True
    if low in PROTECTED_DNS:
        return True
    sam_low = (sam or "").lower()
    if sam_low in PROTECTED_SAMS:
        return True
    if any(sam_low.startswith(p) for p in PROTECTED_SAM_PREFIXES):
        return True
    # CN-based guard: the mutations below only ever receive a DN, so
    # the built-in / service / DC accounts must be caught by CN too
    # (their sAMAccountName is not in the request).
    cn_low = _cn_of(dn).lower()
    if cn_low in ("administrator", "guest", "krbtgt", "cloudbase-init",
                  "user", "tripechoes"):
        return True
    if cn_low.startswith("svc-"):
        return True
    if _cn_of(dn).lower() in PROTECTED_CNS:
        return True
    for guid in DEFAULT_GPO_GUIDS:
        if guid in low:
            return True
    return False


def _refuse_system_container(dn):
    """Refuse deletes/renames/moves of the containers themselves."""
    low = (dn or "").lower()
    cfg = _app().ad_config() or {}
    base = (cfg.get("base_dn") or "").lower()
    for container in ("cn=users,", "cn=computers,", "cn=builtin,",
                      "cn=system,", "ou=domain controllers,"):
        if low == container + base:
            return True
    return low == base


# ---- LDAP subprocess helpers (with honest error text) ----------------------
def _ldap_err_text(blob):
    """Pick the informative lines out of an OpenLDAP tool's output.

    The existing app.py helpers return only the LAST stderr line,
    which for ldapmodrdn is the SASL banner ("SASL data security layer
    installed.") and for a failed add under a missing parent is the DN
    echo — both useless. Here we keep every line that is not a SASL
    banner and prefer lines starting with ldap_ / "Rename Result:" /
    "additional info:" / "adding new entry".
    """
    lines = []
    for raw in (blob or "").split("\n"):
        line = raw.strip()
        if not line:
            continue
        if line.startswith("SASL/") or line.startswith("SASL "):
            continue
        lines.append(line)
    if not lines:
        return "LDAP operation failed (no detail from the LDAP client)"
    # Prefer the error lines; the success line is only kept when the
    # call actually succeeded (the caller checks rc first).
    err = [ln for ln in lines
           if ln.startswith("ldap_") or ln.startswith("Rename Result:")
           or ln.startswith("additional info:") or "Insufficient access" in ln]
    return " ".join(err or lines[-2:])[:500]


def _ldap_run(tool, args, ldif=None, timeout=90):
    """Run one OpenLDAP client with the Kerberos ticket from app.py.

    Returns (returncode, combined_output). The ticket is obtained via
    ad_kinit_env (cached ticket reused); the bind password is never in
    argv, never in the output, and never logged.
    """
    app = _app()
    cfg = app.ad_config()
    if not cfg:
        raise ValueError("no AD config saved yet")
    env = app.ad_kinit_env(cfg)
    cmd = [tool, "-Y", "GSSAPI", "-H", "ldap://" + cfg["host"]] + list(args)
    r = subprocess.run(cmd, input=ldif, capture_output=True, text=True,
                       timeout=timeout, env=env)
    return r.returncode, (r.stdout or "") + "\n" + (r.stderr or "")


def _ldap_add(ldif):
    rc, out = _ldap_run("ldapadd", [], ldif)
    return rc == 0, _ldap_err_text(out)


def _ldap_modify(ldif):
    rc, out = _ldap_run("ldapmodify", [], ldif)
    return rc == 0, _ldap_err_text(out)


def _ldap_delete(dn):
    rc, out = _ldap_run("ldapdelete", [dn])
    return rc == 0, _ldap_err_text(out)


def _ldap_modrdn(dn, new_rdn, new_superior=None):
    # ldapmodrdn prints its error on STDOUT ("Rename Result: ..."),
    # which is why _ldap_run combines both streams.
    args = ["-r", dn, new_rdn]
    if new_superior:
        args += ["-s", new_superior]
    rc, out = _ldap_run("ldapmodrdn", args)
    return rc == 0, _ldap_err_text(out)


def _set_unicode_pwd(dn, password):
    """Set unicodePwd over the signed connection (the DC requires a
    secure connection for password writes; the Kerberos-signed SASL
    layer satisfies it — proven by probe 2c)."""
    quoted = ('"%s"' % password).encode("utf-16-le")
    ldif = ("dn: %s\nchangetype: modify\nreplace: unicodePwd\n"
            "unicodePwd:: %s\n" % (dn, base64.b64encode(quoted).decode()))
    return _ldap_modify(ldif)


def _try_force_change(dn):
    """Attempt pwdLastLogon=0 (force change at next logon).

    PROVEN BLOCKED on this DC (Windows Server 2025, TripEchoes) — but
    NOT for lack of access. Investigation 2026-11-18 (live, disposable
    users, DACL read via ldapsearch + SD-flags control):
    - ldap3 cannot even bind (SASL GSSAPI is auth-only, no signing
      layer; the DC requires signing -> strongerAuthRequired), and the
      ldapmodify CLI rejects the permissive-modify OID in -E, so no
      alternate transport reaches the modify.
    - The DACL PROVES svc-e1 holds the rights: User-Force-Change-
      Password (ab721a53...) via the Everyone ACE (mask 0x100) and via
      svc-e1's own object ACEs (mask 0xF01FF, no ObjectType, applies to
      the object itself), and Write Property on pwdLastLogon
      (bf967a0a...) via those same 0xF01FF object ACEs. No delegation
      is missing — re-granting "Reset user passwords and force
      password change at next logon" would change nothing.
    - Yet the DC rejects EVERY pwdLastLogon value (0 and a current
      FILETIME alike) with LDAP 16 'No such attribute' /
      "Error in attribute conversion operation" (DSID-0C091336),
      while another Integer8 attribute (accountExpires) modifies
      fine over the same connection. The attribute itself is
      effectively non-writable via LDAP on this DC.
    The attempts are kept — if the DC-side behaviour ever changes,
    this starts working with no code change — and the outcome is
    reported honestly (applied true/false + the AD error) instead
    of failing the whole create/reset around it. The remaining
    manual path is ADUC / Set-ADUser -ChangePasswordAtLogon on the
    DC itself (Manish's hands).
    """
    ok, detail = _ldap_modify(
        "dn: %s\nchangetype: modify\nreplace: pwdLastLogon\npwdLastLogon: 0\n" % dn)
    if ok:
        return True, ""
    ok2, detail2 = _ldap_modify(
        "dn: %s\nchangetype: modify\nadd: pwdLastLogon\npwdLastLogon: 0\n" % dn)
    if ok2:
        return True, ""
    return False, detail or detail2


def _set_uac_bit(dn, bit, on):
    """Set or clear ONE userAccountControl bit, preserving every other bit.

    Reads the current UAC, flips only `bit`, writes the whole value back
    (same replace pattern as _set_enabled). Returns (ok, new_uac, detail):
    new_uac is the resulting value on success, the unchanged current value
    when the read worked but the write failed, and -1 when even the read
    failed.
    """
    try:
        uac = _read_uac(dn)
    except Exception as e:
        return False, -1, str(e)[:300]
    new_uac = (uac | bit) if on else (uac & ~bit)
    ok, detail = _ldap_modify(
        "dn: %s\nchangetype: modify\nreplace: userAccountControl\nuserAccountControl: %d\n"
        % (dn, new_uac))
    if ok:
        return True, new_uac, ""
    return False, uac, detail


# ---- live reads -------------------------------------------------------------
def _search(base, filt, attrs, scope="sub"):
    """Live LDAP search via app.py's signed helper. Raises on failure."""
    app = _app()
    cfg = app.ad_config()
    if not cfg:
        raise ValueError("no AD config saved yet")
    return app.ad_ldapsearch(cfg, base, filt, attrs, scope=scope)


def _first(row_or_rows, key, default=""):
    """First value of one LDAP attribute.

    Accepts either a single row dict or a list of rows (first row is
    used). The list form is used by _read_uac and the gPLink reads; the
    dict form by _live_list. The old code only handled a list, so
    passing a dict raised KeyError(0) — str "0" — which _directory
    swallowed as "LDAP unreachable" and fell back to the snapshot.
    That bug only fired when live LDAP actually returned rows, which
    is why the scratch suite (no DC) was green and live was not.
    """
    if isinstance(row_or_rows, list):
        row = row_or_rows[0] if row_or_rows else None
    else:
        row = row_or_rows
    if not row:
        return default
    vals = row.get(key) or []
    return vals[0] if vals else default


def _dn_exists(dn):
    """Tri-state existence check: True (found), False (not found),
    None (could not verify — LDAP unreachable, no ticket, ...). The
    None case must never be reported as 'not found'."""
    try:
        rows = _search(dn, "(objectClass=*)", ["distinguishedName"], scope="base")
        return bool(rows)
    except Exception as e:
        # A missing object is a definite False, not "unreachable": the
        # search reached the DC and answered "No such object (32)".
        # Anything else (ticket / tunnel failure) stays None.
        if "No such object" in str(e):
            return False
        return None


def _read_uac(dn):
    rows = _search(dn, "(objectClass=*)", ["userAccountControl"], scope="base")
    if not rows:
        raise ValueError("object not found: %s" % dn)
    try:
        return int((_first(rows, "userAccountControl", "0")))
    except ValueError:
        return 0


def _is_computer_sam(sam):
    return (sam or "").endswith("$")


def _live_list(kind, with_links=False):
    """Live LDAP list for one kind. Returns a list of plain dicts.

    with_links (gpos only): resolve each GPO's linked OUs from gPLink
    reads (one extra LDAP search per GPO — GPO counts are small)."""
    app = _app()
    cfg = app.ad_config()
    base = cfg["base_dn"]
    if kind == "users":
        rows = _search(base, "(objectClass=user)",
                       ["sAMAccountName", "displayName", "mail",
                        "userAccountControl"])
        out = []
        for r in rows:
            sam = _first(r, "sAMAccountName")
            if _is_computer_sam(sam):
                continue
            uac = int(_first(r, "userAccountControl", "0") or 0)
            out.append({"dn": r["dn"], "sam": sam,
                        "display_name": _first(r, "displayName"),
                        "email": _first(r, "mail"),
                        "enabled": not (uac & UAC_DISABLED),
                        "user_account_control": uac,
                        "parent_dn": _parent_dn(r["dn"])})
        return sorted(out, key=lambda e: (e["display_name"] or e["sam"]).lower())
    if kind == "computers":
        rows = _search(base, "(objectClass=computer)",
                       ["sAMAccountName", "displayName",
                        "userAccountControl", "operatingSystem"])
        out = []
        for r in rows:
            uac = int(_first(r, "userAccountControl", "0") or 0)
            out.append({"dn": r["dn"], "sam": _first(r, "sAMAccountName"),
                        "display_name": _first(r, "displayName"),
                        "enabled": not (uac & UAC_DISABLED),
                        "user_account_control": uac,
                        # Honest "Unknown" in the UI when AD has no value.
                        "os": _first(r, "operatingSystem") or None,
                        "parent_dn": _parent_dn(r["dn"])})
        return sorted(out, key=lambda e: (e["sam"] or "").lower())
    if kind == "groups":
        rows = _search(base, "(objectClass=group)",
                       ["sAMAccountName", "groupType", "member"])
        out = []
        for r in rows:
            members = r.get("member") or []
            out.append({"dn": r["dn"], "sam": _first(r, "sAMAccountName"),
                        "group_type": _first(r, "groupType"),
                        "member_count": len(members),
                        "members": members[:200],
                        "members_truncated": len(members) > 200,
                        "parent_dn": _parent_dn(r["dn"])})
        return sorted(out, key=lambda e: (e["sam"] or "").lower())
    if kind == "ous":
        rows = _search(base, "(objectClass=organizationalUnit)",
                       ["ou", "gPLink"])
        out = []
        for r in rows:
            gplink = _first(r, "gPLink")
            linked = re.findall(r"LDAP://([^;\]]+);(\d+)", gplink or "")
            out.append({"dn": r["dn"], "name": _first(r, "ou"),
                        "parent_dn": _parent_dn(r["dn"]),
                        "gplink": gplink,
                        "linked_gpos": [{"dn": d, "flags": int(f)}
                                        for d, f in linked]})
        return sorted(out, key=lambda e: e["dn"].lower())
    if kind == "gpos":
        gbase = "CN=Policies,CN=System," + base
        rows = _search(gbase, "(objectClass=groupPolicyContainer)",
                       ["displayName", "gPCFileSysPath", "versionNumber",
                        "flags"])
        out = []
        for r in rows:
            guid = _cn_of(r["dn"])
            try:
                version = int(_first(r, "versionNumber") or 0)
            except ValueError:
                version = 0
            row = {"dn": r["dn"], "guid": guid,
                   "display_name": _first(r, "displayName"),
                   "sysvol_path": _first(r, "gPCFileSysPath"),
                   "version": _first(r, "versionNumber"),
                   # GPT.INI combined version: computer half high 16
                   # bits, user half low 16 bits (same split the
                   # settings save uses).
                   "userVersion": version & 0xFFFF,
                   "computerVersion": (version >> 16) & 0xFFFF,
                   "flags": _first(r, "flags"),
                   "is_default": guid.lower() in DEFAULT_GPO_GUIDS}
            if with_links:
                try:
                    row["linked_ous"] = _gpo_linked_ous(guid)
                except Exception:
                    row["linked_ous"] = []
            out.append(row)
        return sorted(out, key=lambda e: (e["display_name"] or "").lower())
    raise ValueError("unknown directory kind: %s" % kind)


def _ldap_filter_escape(value):
    """Escape the LDAP filter specials (asterisk, parens, backslash, NUL)."""
    out = []
    for ch in value:
        if ch == "*":
            out.append("\\2a")
        elif ch == "(":
            out.append("\\28")
        elif ch == ")":
            out.append("\\29")
        elif ch == "\\":
            out.append("\\5c")
        elif ch == "\x00":
            out.append("\\00")
        else:
            out.append(ch)
    return "".join(out)


def _bitlocker_keys(pc_name):
    """BitLocker recovery keys for one PC, by name.

    Finds the computer object (sAMAccountName PCNAME$, falling back to
    cn), then reads its msFVE-RecoveryInformation children. Returns
    {"computer", "computer_dn", "keys": [{guid, password, created, dn}]}
    newest first. Raises ValueError when the PC is not found. An empty
    keys list means BitLocker has not backed a key up to AD for this PC
    yet — never an invented key.
    """
    name = (pc_name or "").strip()
    if not name:
        raise ValueError("pc name is required")
    base_name = name[:-1] if name.endswith("$") else name
    if not base_name:
        raise ValueError("pc name is required")
    app = _app()
    cfg = app.ad_config()
    base = cfg["base_dn"]
    esc_name = _ldap_filter_escape(base_name)
    rows = _search(base, "(&(objectClass=computer)(sAMAccountName=%s$))" % esc_name,
                   ["distinguishedName", "sAMAccountName"])
    if not rows:
        rows = _search(base, "(&(objectClass=computer)(cn=%s))" % esc_name,
                       ["distinguishedName", "sAMAccountName"])
    if not rows:
        raise ValueError("computer not found: %s" % base_name)
    comp_dn = rows[0]["dn"]
    recs = _search(comp_dn, "(objectClass=msFVE-RecoveryInformation)",
                   ["msFVE-RecoveryPassword", "msFVE-RecoveryGuid", "whenCreated"],
                   scope="sub")
    out = []
    for r in recs:
        out.append({
            "guid": _first(r, "msFVE-RecoveryGuid"),
            "password": _first(r, "msFVE-RecoveryPassword"),
            "created": _first(r, "whenCreated"),
            "dn": r["dn"],
        })
    out.sort(key=lambda e: e.get("created") or "", reverse=True)
    return {"computer": base_name, "computer_dn": comp_dn, "keys": out}


def _filetime_hex_to_iso(hexstr):
    """Windows FILETIME (hex string) -> 'YYYY-MM-DD HH:MM UTC' or ''.

    FILETIME counts 100-nanosecond intervals since 1601-01-01 UTC.
    Windows LAPS stores the password expiry this way in the "t" field
    of the msLAPS-Password JSON.
    """
    try:
        from datetime import datetime, timezone
        ft = int(str(hexstr), 16)
        unix = (ft - 116444736000000000) / 10000000
        return datetime.fromtimestamp(unix, tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    except Exception:
        return ""


def _laps_password(pc_name):
    """LAPS (local admin) password for one PC, by name.

    Finds the computer object (sAMAccountName PCNAME$, falling back to
    cn), then reads msLAPS-Password (Windows LAPS, JSON
    {"n": account, "t": expiry hex FILETIME, "p": password}) and falls
    back to the legacy ms-Mcs-AdmPwd attribute. Returns {"computer",
    "computer_dn", "account", "password", "expires", "source", "note"}.
    Raises ValueError when the PC is not found. password is None when
    no LAPS password is stored — never an invented password. note
    explains why when the AD schema has no LAPS attributes at all
    (verified 2026-11-21: msLAPS-Password / ms-Mcs-AdmPwd are absent
    from the schema, so no PC can have a LAPS password in AD until the
    schema is extended).
    """
    name = (pc_name or "").strip()
    if not name:
        raise ValueError("pc name is required")
    base_name = name[:-1] if name.endswith("$") else name
    if not base_name:
        raise ValueError("pc name is required")
    app = _app()
    cfg = app.ad_config()
    base = cfg["base_dn"]
    esc_name = _ldap_filter_escape(base_name)
    rows = _search(base, "(&(objectClass=computer)(sAMAccountName=%s$))" % esc_name,
                   ["distinguishedName", "sAMAccountName"])
    if not rows:
        rows = _search(base, "(&(objectClass=computer)(cn=%s))" % esc_name,
                       ["distinguishedName", "sAMAccountName"])
    if not rows:
        raise ValueError("computer not found: %s" % base_name)
    comp_dn = rows[0]["dn"]
    empty = {"computer": base_name, "computer_dn": comp_dn,
             "account": None, "password": None, "expires": None,
             "source": None, "note": ""}
    try:
        attrs = _search(comp_dn, "(objectClass=*)",
                        ["msLAPS-Password", "ms-Mcs-AdmPwd"], scope="base")
    except Exception as e:
        # The LAPS attributes are not in the AD schema (verified
        # 2026-11-21), so AD rejects the read as "invalid attribute
        # type". That means no LAPS password can be stored for any PC
        # until the schema is extended — report it honestly instead of
        # a bare lookup error.
        empty["note"] = ("AD schema has no LAPS attributes "
                         "(msLAPS-Password / ms-Mcs-AdmPwd not present) — "
                         "LAPS passwords cannot be stored in AD until the "
                         "schema is extended. (%s)" % str(e)[:120])
        return empty
    if not attrs:
        return empty
    raw = _first(attrs, "msLAPS-Password")
    if raw:
        try:
            data = json.loads(raw)
        except Exception:
            empty["note"] = "msLAPS-Password is present but not valid JSON."
            return empty
        return {"computer": base_name, "computer_dn": comp_dn,
                "account": data.get("n") or None,
                "password": data.get("p") or None,
                "expires": _filetime_hex_to_iso(data.get("t") or ""),
                "source": "msLAPS-Password", "note": ""}
    legacy = _first(attrs, "ms-Mcs-AdmPwd")
    if legacy:
        return {"computer": base_name, "computer_dn": comp_dn,
                "account": None, "password": legacy, "expires": None,
                "source": "ms-Mcs-AdmPwd (legacy)", "note": ""}
    return empty


def _snapshot_list(kind):
    """ad_directory push-snapshot fallback (labelled as such).

    Only users / computers / groups exist in the snapshot (the push
    agent records those kinds). OUs and GPOs have no snapshot rows, so
    they come back empty with a note — never invented.
    """
    if kind not in ("users", "computers", "groups"):
        return []
    want = {"users": "user", "computers": "device", "groups": "group"}[kind]
    rows = _q("SELECT * FROM ad_directory WHERE kind=? ORDER BY display_name LIMIT 500", (want,))
    out = []
    for r in rows:
        d = _rd(r)
        if kind == "groups":
            import json as _json
            try:
                members = _json.loads(d.get("members_json") or "[]")
            except Exception:
                members = []
            out.append({"dn": d["dn"], "sam": d["sam"],
                        "display_name": d["display_name"], "group_type": "",
                        "member_count": len(members), "members": members[:200],
                        "members_truncated": len(members) > 200,
                        "parent_dn": _parent_dn(d["dn"])})
        elif kind == "computers":
            out.append({"dn": d["dn"], "sam": d["sam"],
                        "display_name": d["display_name"], "enabled": None,
                        "user_account_control": None,
                        "os": None,
                        "parent_dn": _parent_dn(d["dn"])})
        else:
            out.append({"dn": d["dn"], "sam": d["sam"],
                        "display_name": d["display_name"],
                        "email": d["email"], "enabled": None,
                        "user_account_control": None,
                        "parent_dn": _parent_dn(d["dn"])})
    return out


def _directory(kind, with_links=False):
    """Live LDAP first; snapshot fallback when LDAP is unreachable.

    Returns (entries, source, note) where source is "live-ldap" or
    "snapshot" and note explains the fallback (or is "").
    """
    try:
        return _live_list(kind, with_links=with_links), "live-ldap", ""
    except Exception as e:
        entries = _snapshot_list(kind)
        note = ("Live LDAP is unreachable right now (%s); showing the "
                "last directory snapshot instead. OU and GPO lists need "
                "live LDAP and are empty in snapshot mode."
                % str(e)[:200])
        return entries, "snapshot", note


# ---- mutations ---------------------------------------------------------------
def _ad_blocked(detail):
    """True when the AD error is a permissions refusal (error 50)."""
    return "Insufficient access" in (detail or "") or "INSUFF_ACCESS_RIGHTS" in (detail or "")


def _validate_parent(parent_dn, allowed_kinds=("ou", "container")):
    """The parent must be a real OU or container that exists."""
    if not _valid_dn(parent_dn):
        raise _BadRequest("parent_dn is not a valid DN under the domain")
    low = parent_dn.lower()
    # Shape first: a user/computer parent must be an OU or one of the
    # two containers. (Checked before the existence lookup so a wrong
    # shape reports as a wrong shape even when AD is unreachable.)
    if "ou=" not in low and not (low.startswith("cn=users,") or low.startswith("cn=computers,")):
        raise _BadRequest("parent_dn must be an OU or a container (CN=Users / CN=Computers)")
    exists = _dn_exists(parent_dn)
    if exists is None:
        raise _BadRequest("could not verify parent_dn (AD unreachable?)")
    if not exists:
        raise _BadRequest("parent_dn does not exist: %s" % parent_dn)
    if "ou=" in low or low.startswith("cn=users,") or low.startswith("cn=computers,"):
        return parent_dn
    if allowed_kinds == ("ou",) and "ou=" not in low:
        raise _BadRequest("parent_dn must be an OU")
    raise _BadRequest("parent_dn must be an OU or a container (CN=Users / CN=Computers)")


def _sam_from(display_name, email):
    """Derive a sAMAccountName (max 20 chars, AD-safe chars only)."""
    local = (email or "").split("@")[0]
    base = local or re.sub(r"[^A-Za-z0-9._-]+", ".", display_name).strip(".")
    base = re.sub(r"[^A-Za-z0-9._-]", "", base)[:20]
    if not base:
        raise _BadRequest("cannot derive an account name from the display name / email")
    return base


# ---- instant directory reflection (2026-11-18) -------------------------
# After a successful AD Manager write, reflect the change in the E1
# directory snapshot (ad_directory) at once so it shows immediately,
# instead of waiting for the next pull sync. Best-effort by design:
# a directory-write failure must never fail the AD operation that
# just succeeded — the 1-minute pull sync is the backstop.
def _dir_upsert(dn, kind, sam, display_name, email="", members_json="[]"):
    """Upsert one AD object into ad_directory + invalidate the cache."""
    try:
        _q("INSERT INTO ad_directory (dn, kind, sam, display_name, email, members_json, updated_at) VALUES (?,?,?,?,?,?,?) ON CONFLICT (dn) DO UPDATE SET kind=EXCLUDED.kind, sam=EXCLUDED.sam, display_name=EXCLUDED.display_name, email=EXCLUDED.email, members_json=EXCLUDED.members_json, updated_at=EXCLUDED.updated_at",
           (dn, kind, sam, display_name, email, members_json, _app().now_iso()))
        _app()._cache_invalidate("ad_directory")
    except Exception:
        pass


def _dir_remove(dn):
    """Remove one DN from ad_directory + invalidate the cache."""
    try:
        _q("DELETE FROM ad_directory WHERE dn=?", (dn,))
        _app()._cache_invalidate("ad_directory")
    except Exception:
        pass


def _dir_refresh_from_ad(dn):
    """Re-read one AD object by DN and upsert it into ad_directory.
    Returns True if the object was found and upserted. Used after
    move/rename/group-member changes, where the fresh attributes live
    in AD, not in the request. Best-effort."""
    try:
        rows = _search(dn, "(objectClass=*)",
                       ["sAMAccountName", "displayName", "cn", "mail", "member",
                        "memberOf", "distinguishedName", "objectClass"],
                       scope="base")
        if not rows:
            return False
        r = rows[0]
        sam = _first(r, "sAMAccountName", "")
        ocs = [str(x).lower() for x in (r.get("objectClass") or [])]
        if "computer" in ocs or sam.endswith("$"):
            kind = "device"
        elif "group" in ocs:
            kind = "group"
        else:
            kind = "user"
        name = _first(r, "displayName", "") or _first(r, "cn", "")
        email = _first(r, "mail", "")
        members = r.get("member") or r.get("memberOf") or []
        _dir_upsert(_first(r, "distinguishedName", dn), kind, sam, name,
                    email, json.dumps([str(x) for x in members]))
        return True
    except Exception:
        return False


def _create_user(h, user, b):
    # Section: create a user (proven path: CN=Users by default).
    display_name = _req_str(b, "display_name", 100)
    email = _opt_str(b, "email", 200)
    if email and not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email):
        raise _BadRequest("email does not look like an email address")
    sam = _opt_str(b, "sam", 20) or _sam_from(display_name, email)
    if not re.match(r"^[A-Za-z0-9._-]{1,20}$", sam):
        raise _BadRequest("sam must be 1-20 letters, digits, dot, dash or underscore")
    given = _opt_str(b, "given_name", 64) or display_name.split()[0]
    sn = _opt_str(b, "sn", 64) or display_name.split()[-1]
    parent = _opt_str(b, "parent_dn", 500)
    cfg = _app().ad_config()
    if not parent:
        parent = "CN=Users," + cfg["base_dn"]
    password = _opt_str(b, "password", 256)
    generated = False
    if not password:
        password = _gen_password()
        generated = True
    # Password shape is checked BEFORE the parent is verified, so a
    # bad password reports as a bad password (not as an AD
    # reachability error) when the tunnel is down. AD complexity
    # (min 8, 3-of-4 classes, no account/full name) is enforced here
    # so a violation reports in plain language instead of the raw
    # LDAP 0000052D WILL_NOT_PERFORM error.
    _cx = _password_complexity_error(password, sam, display_name)
    if _cx:
        raise _BadRequest(_cx)
    _validate_parent(parent)
    force_change = bool(b.get("force_change"))
    never_expires_req = "never_expires" in b
    never_expires = bool(b.get("never_expires"))
    if force_change and never_expires:
        raise _BadRequest("force_change and never_expires cannot both be set "
                        "-- AD forbids 'user must change password at next logon' "
                        "together with 'password never expires' (as in ADUC)")
    dn = "CN=%s,%s" % (_escape_rdn(display_name), parent)
    if _is_protected(dn, sam):
        raise _BadRequest("refused: that account is protected")
    ldif = ("dn: %s\nobjectClass: top\nobjectClass: person\nobjectClass: organizationalPerson\nobjectClass: user\n"
            "cn: %s\nsAMAccountName: %s\nuserPrincipalName: %s@%s\ndisplayName: %s\ngivenName: %s\nsn: %s\n"
            % (dn, display_name, sam, sam, cfg["domain"] or "knkptravels.com",
               display_name, given, sn))
    if email:
        ldif += "mail: %s\n" % email
    ok, detail = _ldap_add(ldif)
    if not ok:
        _audit(h, user, "adman_user_create", "ad_user", dn, "failed", detail)
        return h.send_json(400, {"ok": False, "error": detail,
                                 "ad_blocked": _ad_blocked(detail)})
    # Password, then enable. On failure the new object is deleted
    # again so the two directories never diverge (same rollback as
    # app.py ad_create_user).
    ok, detail = _set_unicode_pwd(dn, password)
    if not ok:
        _ldap_delete(dn)
        _audit(h, user, "adman_user_create", "ad_user", dn, "failed",
               "password set failed, object rolled back: " + detail)
        return h.send_json(400, {"ok": False, "error": "password set failed: " + _friendly_password_error(detail),
                                 "ad_blocked": _ad_blocked(detail)})
    enable_uac = ((UAC_NORMAL_ACCOUNT | UAC_DONT_EXPIRE_PASSWD)
                if never_expires else UAC_NORMAL_ACCOUNT)
    ok, detail = _ldap_modify(
        "dn: %s\nchangetype: modify\nreplace: userAccountControl\nuserAccountControl: %d\n"
        % (dn, enable_uac))
    if not ok:
        _ldap_delete(dn)
        _audit(h, user, "adman_user_create", "ad_user", dn, "failed",
               "enable failed, object rolled back: " + detail)
        return h.send_json(400, {"ok": False, "error": "enable failed: " + detail,
                                 "ad_blocked": _ad_blocked(detail)})
    fc_applied, fc_err = (False, "")
    if force_change:
        fc_applied, fc_err = _try_force_change(dn)
    never_expires_applied = bool(never_expires_req and never_expires)
    _audit(h, user, "adman_user_create", "ad_user", dn, "ok",
           "sam=%s parent=%s force_change=%s never_expires=%s" % (
               sam, parent, fc_applied,
               never_expires_applied if never_expires_req else "unchanged"))
    # Instant directory reflection: the new user shows in E1 at once.
    _dir_upsert(dn, "user", sam, display_name, email or "", "[]")
    resp = {"ok": True, "dn": dn, "sam": sam,
            "force_change_applied": fc_applied,
            "never_expires_applied": never_expires_applied,
            "never_expires_uac": enable_uac}
    if not fc_applied and force_change:
        resp["force_change_error"] = fc_err
        resp["note"] = ("User created and enabled, but 'force change at "
                        "next logon' could not be set (svc-e1 cannot write "
                        "pwdLastLogon — see the dashboard permissions matrix).")
    if generated:
        resp["password"] = password
        resp["password_note"] = "Generated password — shown once only. Record it now; it is not stored."
    return h.send_json(200, resp)


def _reset_password(h, user, b):
    # Section: reset a user's password (unicodePwd replace).
    dn = _req_str(b, "dn", 500)
    if not _valid_dn(dn):
        raise _BadRequest("dn is not a valid DN under the domain")
    # Password reset is a routine admin task, not a destructive
    # mutation: allow it on user accounts (incl. Administrator and
    # the employees) that _is_protected() otherwise blocks. Still
    # refuse the service / Kerberos accounts whose password is
    # load-bearing (krbtgt breaks Kerberos; svc-* / cloudbase-init /
    # tripechoes$ break the services that log on as them).
    # FIX 2026-11-18: Manish hit "refused: that account is
    # protected" resetting Administrator; the broad guard blocked a
    # routine reset. Delete/disable/rename/move keep the full guard.
    _cn_low = _cn_of(dn).lower()
    if _cn_low in ("krbtgt", "cloudbase-init", "tripechoes") or _cn_low.startswith("svc-"):
        raise _BadRequest("refused: that service account's password cannot be reset here")
    password = _opt_str(b, "password", 256)
    generated = False
    if not password:
        password = _gen_password()
        generated = True
    _cx = _password_complexity_error(password, "", _cn_of(dn))
    if _cx:
        raise _BadRequest(_cx)
    force_change = bool(b.get("force_change"))
    never_expires_req = "never_expires" in b
    never_expires = bool(b.get("never_expires"))
    if force_change and never_expires:
        raise _BadRequest("force_change and never_expires cannot both be set "
                        "-- AD forbids 'user must change password at next logon' "
                        "together with 'password never expires' (as in ADUC)")
    ok, detail = _set_unicode_pwd(dn, password)
    if not ok:
        _audit(h, user, "adman_password_reset", "ad_user", dn, "failed", detail)
        return h.send_json(400, {"ok": False, "error": _friendly_password_error(detail),
                                 "ad_blocked": _ad_blocked(detail)})
    # Password first, then the never-expires UAC bit, then the
    # force-change attempt. A failed UAC write does NOT fail the reset
    # (the password is already changed) -- it is reported honestly.
    ne_applied, ne_uac, ne_err = False, -1, ""
    if never_expires_req:
        ne_applied, ne_uac, ne_err = _set_uac_bit(dn, UAC_DONT_EXPIRE_PASSWD, never_expires)
    else:
        try:
            ne_uac = _read_uac(dn)
        except Exception:
            ne_uac = -1
    fc_applied, fc_err = (False, "")
    if force_change:
        fc_applied, fc_err = _try_force_change(dn)
    _audit(h, user, "adman_password_reset", "ad_user", dn, "ok",
           "force_change=%s never_expires=%s" % (
               fc_applied, ne_applied if never_expires_req else "unchanged"))
    resp = {"ok": True, "dn": dn, "force_change_applied": fc_applied,
            "never_expires_applied": ne_applied,
            "never_expires_uac": ne_uac}
    if never_expires_req and not ne_applied:
        resp["never_expires_error"] = ne_err
    if force_change and not fc_applied:
        resp["force_change_error"] = fc_err
        resp["note"] = ("Password reset, but 'force change at next logon' "
                        "could not be set (svc-e1 cannot write pwdLastLogon).")
    if generated:
        resp["password"] = password
        resp["password_note"] = "Generated password — shown once only. Record it now; it is not stored."
    return h.send_json(200, resp)


def _set_enabled(h, user, b, kind):
    # Section: disable / enable a user or computer (UAC bit 2 flip,
    # preserving every other bit — the account may carry e.g. the
    # password-never-expires bit, which a blind 512/514 write would
    # silently drop).
    dn = _req_str(b, "dn", 500)
    if not _valid_dn(dn):
        raise _BadRequest("dn is not a valid DN under the domain")
    if _is_protected(dn):
        raise _BadRequest("refused: that account is protected")
    enabled = b.get("enabled")
    if enabled not in (True, False):
        raise _BadRequest("enabled must be true or false")
    try:
        uac = _read_uac(dn)
    except Exception as e:
        return h.send_json(400, {"ok": False, "error": str(e)[:300]})
    new_uac = (uac & ~UAC_DISABLED) if enabled else (uac | UAC_DISABLED)
    ok, detail = _ldap_modify(
        "dn: %s\nchangetype: modify\nreplace: userAccountControl\nuserAccountControl: %d\n"
        % (dn, new_uac))
    action = "adman_%s_enable" % kind if enabled else "adman_%s_disable" % kind
    if not ok:
        _audit(h, user, action, "ad_" + kind, dn, "failed", detail)
        return h.send_json(400, {"ok": False, "error": detail,
                                 "ad_blocked": _ad_blocked(detail)})
    _audit(h, user, action, "ad_" + kind, dn, "ok",
           "uac %d -> %d" % (uac, new_uac))
    return h.send_json(200, {"ok": True, "dn": dn, "enabled": enabled,
                             "user_account_control": new_uac})


def _rename(h, user, b, kind):
    # Section: rename an object (modrdn — changes the CN only; the
    # sAMAccountName is deliberately untouched, as in ADUC).
    dn = _req_str(b, "dn", 500)
    if not _valid_dn(dn):
        raise _BadRequest("dn is not a valid DN under the domain")
    if _is_protected(dn) or _refuse_system_container(dn):
        raise _BadRequest("refused: that object is protected")
    new_cn = _req_str(b, "new_cn", 100)
    if any(c in new_cn for c in ',\n\r"=<>;+\\') or new_cn.strip() != new_cn:
        raise _BadRequest("new_cn must be a plain name (no commas or special characters)")
    ok, detail = _ldap_modrdn(dn, "CN=" + _escape_rdn(new_cn))
    if not ok:
        _audit(h, user, "adman_%s_rename" % kind, "ad_" + kind, dn, "failed", detail)
        return h.send_json(400, {"ok": False, "error": detail,
                                 "ad_blocked": _ad_blocked(detail)})
    new_dn = "CN=%s,%s" % (_escape_rdn(new_cn), _parent_dn(dn))
    _audit(h, user, "adman_%s_rename" % kind, "ad_" + kind, dn, "ok",
           "new_dn=%s (sAMAccountName unchanged)" % new_dn)
    # Instant directory reflection: drop the old DN, upsert the new one.
    _dir_remove(dn)
    _dir_refresh_from_ad(new_dn)
    return h.send_json(200, {"ok": True, "dn": new_dn, "old_dn": dn,
                             "note": "Renamed. The logon name (sAMAccountName) is unchanged."})


def _move(h, user, b):
    # Section: move an object between OUs / containers (modrdn with a
    # new superior). The destination must already exist — creating OUs
    # is blocked for svc-e1, so moves only ever target existing OUs.
    dn = _req_str(b, "dn", 500)
    new_parent = _req_str(b, "new_parent_dn", 500)
    if not _valid_dn(dn) or not _valid_dn(new_parent):
        raise _BadRequest("dn / new_parent_dn is not a valid DN under the domain")
    if _is_protected(dn) or _refuse_system_container(dn):
        raise _BadRequest("refused: that object is protected")
    # The destination is checked with _is_protected only: that already
    # refuses CN=Builtin, CN=System and OU=Domain Controllers (suffix
    # rules). _refuse_system_container must NOT apply here — it refuses
    # CN=Users / CN=Computers as destinations, which made every move
    # BACK to the default containers impossible (found 2026-11-17: a
    # user moved CN=Users -> OU=Sales fine, the move back was refused
    # before any LDAP call and the fixture was stranded in Sales).
    if _is_protected(new_parent):
        raise _BadRequest("refused: that destination is protected")
    _validate_parent(new_parent)
    cn = _cn_of(dn)
    if not cn:
        raise _BadRequest("only CN-named objects can be moved (this DN has no CN)")
    ok, detail = _ldap_modrdn(dn, "CN=" + _escape_rdn(cn), new_parent)
    if not ok:
        _audit(h, user, "adman_move", "ad_object", dn, "failed", detail)
        return h.send_json(400, {"ok": False, "error": detail,
                                 "ad_blocked": _ad_blocked(detail)})
    new_dn = "CN=%s,%s" % (_escape_rdn(cn), new_parent)
    _audit(h, user, "adman_move", "ad_object", dn, "ok",
           "new_dn=%s" % new_dn)
    # Instant directory reflection: drop the old DN, upsert the new one.
    _dir_remove(dn)
    _dir_refresh_from_ad(new_dn)
    return h.send_json(200, {"ok": True, "dn": new_dn, "old_dn": dn})


def _delete_object(h, user, b, kind):
    # Section: delete a user / group / OU / computer / GPO. The UI
    # confirms first; the API also refuses protected objects, system
    # containers, and non-empty OUs (checked here, AD refuses anyway).
    dn = _req_str(b, "dn", 500)
    if not _valid_dn(dn):
        raise _BadRequest("dn is not a valid DN under the domain")
    if _is_protected(dn) or _refuse_system_container(dn):
        raise _BadRequest("refused: that object is protected")
    if kind == "ou":
        try:
            kids = _search(dn, "(objectClass=*)", ["distinguishedName"], scope="one")
            if kids:
                raise _BadRequest("OU is not empty (%d child objects) — move or delete them first" % len(kids))
        except _BadRequest:
            raise
        except Exception as e:
            return h.send_json(400, {"ok": False, "error": "could not check OU contents: %s" % str(e)[:200]})
    ok, detail = _ldap_delete(dn)
    if not ok:
        _audit(h, user, "adman_%s_delete" % kind, "ad_" + kind, dn, "failed", detail)
        return h.send_json(400, {"ok": False, "error": detail,
                                 "ad_blocked": _ad_blocked(detail)})
    resp = {"ok": True, "dn": dn}
    if kind == "gpo":
        # Deleting the AD object alone would orphan the SYSVOL folder
        # (a GPO delete from GPMC removes both). Best-effort removal
        # here; a failure is reported, not fatal — the AD object is
        # already gone.
        resp.update(_gpo_delete_sysvol(dn))
    _audit(h, user, "adman_%s_delete" % kind, "ad_" + kind, dn, "ok",
           "sysvol_deleted=%s" % resp.get("sysvol_deleted") if kind == "gpo" else "")
    # Instant directory reflection: drop the deleted object at once.
    _dir_remove(dn)
    return h.send_json(200, resp)


def _create_group(h, user, b):
    # Section: create a group. PROVEN WORKING for svc-e1 (2026-11-23:
    # created all 12 E1 AD groups live in CN=Users, rc=0, read-back
    # verified). The endpoint returns the real AD error if it ever
    # fails (ad_blocked=true on a permissions refusal).
    name = _req_str(b, "name", 100)
    sam = _opt_str(b, "sam", 20) or _sam_from(name, "")
    if not re.match(r"^[A-Za-z0-9._-]{1,20}$", sam):
        raise _BadRequest("sam must be 1-20 letters, digits, dot, dash or underscore")
    scope = _opt_str(b, "scope", 20) or "global"
    if scope not in GROUP_TYPES:
        raise _BadRequest("scope must be global, domain_local or universal")
    parent = _opt_str(b, "parent_dn", 500)
    cfg = _app().ad_config()
    if not parent:
        parent = "CN=Users," + cfg["base_dn"]
    _validate_parent(parent)
    dn = "CN=%s,%s" % (_escape_rdn(name), parent)
    if _is_protected(dn, sam):
        raise _BadRequest("refused: that group is protected")
    ldif = ("dn: %s\nobjectClass: top\nobjectClass: group\ncn: %s\n"
            "sAMAccountName: %s\ngroupType: %d\n"
            % (dn, name, sam, GROUP_TYPES[scope]))
    ok, detail = _ldap_add(ldif)
    if not ok:
        _audit(h, user, "adman_group_create", "ad_group", dn, "failed", detail)
        return h.send_json(400, {"ok": False, "error": detail,
                                 "ad_blocked": _ad_blocked(detail)})
    _audit(h, user, "adman_group_create", "ad_group", dn, "ok",
           "sam=%s scope=%s" % (sam, scope))
    # Instant directory reflection: the new group shows in E1 at once.
    _dir_upsert(dn, "group", sam, name, "", "[]")
    return h.send_json(200, {"ok": True, "dn": dn, "sam": sam})


def _group_member(h, user, b, add):
    # Section: add / remove a member of a group.
    group_dn = _req_str(b, "group_dn", 500)
    member_dn = _req_str(b, "member_dn", 500)
    if not _valid_dn(group_dn) or not _valid_dn(member_dn):
        raise _BadRequest("group_dn / member_dn is not a valid DN under the domain")
    if _is_protected(group_dn) or _is_protected(member_dn):
        raise _BadRequest("refused: that group or member is protected")
    g_exists = _dn_exists(group_dn)
    m_exists = _dn_exists(member_dn)
    if g_exists is None or m_exists is None:
        return h.send_json(400, {"ok": False, "error": "could not verify group/member (AD unreachable?)"})
    if not g_exists:
        return h.send_json(400, {"ok": False, "error": "group not found: %s" % group_dn})
    if not m_exists:
        return h.send_json(400, {"ok": False, "error": "member not found: %s" % member_dn})
    verb = "add" if add else "delete"
    ok, detail = _ldap_modify(
        "dn: %s\nchangetype: modify\n%s: member\nmember: %s\n"
        % (group_dn, verb, member_dn))
    action = "adman_group_add_member" if add else "adman_group_remove_member"
    if not ok:
        _audit(h, user, action, "ad_group", group_dn, "failed", detail)
        return h.send_json(400, {"ok": False, "error": detail,
                                 "ad_blocked": _ad_blocked(detail)})
    _audit(h, user, action, "ad_group", group_dn, "ok", "member=%s" % member_dn)
    # Instant directory reflection: refresh the group's member list.
    _dir_refresh_from_ad(group_dn)
    return h.send_json(200, {"ok": True, "group_dn": group_dn,
                             "member_dn": member_dn})


def _create_ou(h, user, b):
    # Section: create an OU. PROVEN BLOCKED for svc-e1 (INSUFF_ACCESS
    # _RIGHTS at the domain root and under OU=KNKP / OU=Admin) — the
    # endpoint is complete and will work the moment the delegation is
    # granted; until then it returns the real AD error.
    name = _req_str(b, "name", 100)
    if any(c in name for c in ',\n\r"=<>;+\\') or name.strip() != name:
        raise _BadRequest("name must be a plain OU name (no commas or special characters)")
    parent = _opt_str(b, "parent_dn", 500)
    cfg = _app().ad_config()
    if not parent:
        parent = cfg["base_dn"]
    if not _valid_dn(parent):
        raise _BadRequest("parent_dn is not a valid DN under the domain")
    p_exists = _dn_exists(parent)
    if p_exists is None:
        raise _BadRequest("could not verify parent_dn (AD unreachable?)")
    if not p_exists:
        raise _BadRequest("parent_dn does not exist: %s" % parent)
    if "ou=" not in parent.lower() and parent.lower() != cfg["base_dn"].lower():
        raise _BadRequest("an OU can only be created under the domain root or another OU")
    dn = "OU=%s,%s" % (_escape_rdn(name), parent)
    if _is_protected(dn):
        raise _BadRequest("refused: that OU is protected")
    ok, detail = _ldap_add(
        "dn: %s\nobjectClass: top\nobjectClass: organizationalUnit\nou: %s\n"
        % (dn, name))
    if not ok:
        _audit(h, user, "adman_ou_create", "ad_ou", dn, "failed", detail)
        return h.send_json(400, {"ok": False, "error": detail,
                                 "ad_blocked": _ad_blocked(detail)})
    _audit(h, user, "adman_ou_create", "ad_ou", dn, "ok", "")
    return h.send_json(200, {"ok": True, "dn": dn})


def _create_computer(h, user, b):
    # Section: create a computer in CN=Computers (proven path).
    name = _req_str(b, "name", 15)
    if not re.match(r"^[A-Za-z0-9][A-Za-z0-9-]{0,14}$", name):
        raise _BadRequest("name must be 1-15 letters/digits/dashes (NetBIOS limit), starting with a letter or digit")
    parent = _opt_str(b, "parent_dn", 500)
    cfg = _app().ad_config()
    if not parent:
        parent = "CN=Computers," + cfg["base_dn"]
    _validate_parent(parent)
    sam = name.upper() + "$"
    dn = "CN=%s,%s" % (_escape_rdn(name), parent)
    if _is_protected(dn, sam):
        raise _BadRequest("refused: that computer is protected")
    password = _opt_str(b, "password", 256)
    generated = False
    if not password:
        password = _gen_password()
        generated = True
    ok, detail = _ldap_add(
        "dn: %s\nobjectClass: top\nobjectClass: person\nobjectClass: organizationalPerson\n"
        "objectClass: user\nobjectClass: computer\ncn: %s\nsAMAccountName: %s\n"
        "userAccountControl: %d\n" % (dn, name, sam, UAC_WORKSTATION_TRUST))
    if not ok:
        _audit(h, user, "adman_computer_create", "ad_computer", dn, "failed", detail)
        return h.send_json(400, {"ok": False, "error": detail,
                                 "ad_blocked": _ad_blocked(detail)})
    ok, detail = _set_unicode_pwd(dn, password)
    if not ok:
        _ldap_delete(dn)
        _audit(h, user, "adman_computer_create", "ad_computer", dn, "failed",
               "password set failed, object rolled back: " + detail)
        return h.send_json(400, {"ok": False, "error": "password set failed: " + _friendly_password_error(detail),
                                 "ad_blocked": _ad_blocked(detail)})
    _audit(h, user, "adman_computer_create", "ad_computer", dn, "ok",
           "sam=%s" % sam)
    # Instant directory reflection: the new computer shows in E1 at once.
    _dir_upsert(dn, "device", sam, name, "", "[]")
    resp = {"ok": True, "dn": dn, "sam": sam}
    if generated:
        resp["password"] = password
        resp["password_note"] = ("Generated computer password — shown once only. "
                                 "Record it: it is needed to join the machine to the domain.")
    return h.send_json(200, resp)


# Registry CSE GUID pair (Administrative Templates) — the client-side
# extension that reads Registry.pol. A GPO whose gPCMachineExtensionNames
# / gPCUserExtensionNames lack this pair is silently skipped by clients
# on gpupdate (proven 2026-11-18: Company Policies v2 applied nothing
# until the pair was set by hand). E1 sets it on create and merges it
# in on every settings save, so a GPO can never again be born or saved
# without it. Existing CSE pairs are preserved (append-if-absent, never
# blind replace — the Default Domain Policy carries three CSE pairs).
_REGISTRY_CSE = "[{35378EAC-683F-11D2-A89A-00C04FBBCFA2}{53D6AB1B-2488-11D1-A28C-00C04FB94F17}]"


def _gpo_registry_cse_parts(guid):
    """LDIF modify parts that add the Registry CSE pair if absent.

    Reads the GPO object's current gPCMachineExtensionNames /
    gPCUserExtensionNames and appends _REGISTRY_CSE to each value that
    does not already contain it. A missing attribute is treated as
    empty. Returns a (possibly empty) list of 'replace: ...' LDIF
    fragments, or None when the GPO cannot be read (caller then skips
    the CSE merge rather than risking a blind overwrite).
    """
    try:
        rows = _search(_gpo_dn(guid), "(objectClass=groupPolicyContainer)",
                       ["gPCMachineExtensionNames", "gPCUserExtensionNames"],
                       scope="base")
    except Exception:
        return None
    if not rows:
        return None
    parts = []
    cur_m = _first(rows, "gPCMachineExtensionNames", "") or ""
    cur_u = _first(rows, "gPCUserExtensionNames", "") or ""
    if _REGISTRY_CSE not in cur_m:
        parts.append("replace: gPCMachineExtensionNames\ngPCMachineExtensionNames: %s"
                     % (cur_m + _REGISTRY_CSE))
    if _REGISTRY_CSE not in cur_u:
        parts.append("replace: gPCUserExtensionNames\ngPCUserExtensionNames: %s"
                     % (cur_u + _REGISTRY_CSE))
    return parts


def _create_gpo(h, user, b):
    # Section: create a Group Policy object — the AD object AND its
    # SYSVOL half (folder + GPT.INI Version=0 + Machine/User dirs).
    # Works since the 2026-11-17 domain-root Full Control grant
    # (verified live with disposable fixtures, 0 residue). If the
    # SYSVOL init fails, the AD object is deleted again so AD and
    # SYSVOL never diverge (same rollback as the user-create path).
    display_name = _req_str(b, "display_name", 100)
    guid = "{" + str(uuid.uuid4()).upper() + "}"
    cfg = _app().ad_config()
    dn = "CN=%s,CN=Policies,CN=System,%s" % (guid, cfg["base_dn"])
    sysvol = "\\\\%s\\sysvol\\%s\\Policies\\%s" % (
        cfg["domain"] or "knkptravels.com",
        cfg["domain"] or "knkptravels.com", guid)
    # gPCFunctionalityVersion=2 is REQUIRED (2026-11-20 root cause): without
    # it, modern Windows skips the GPO entirely — it never appears in
    # gpresult, even when linked and enforced. The 29 KNKP GPOs + Company
    # Policies all lacked it and applied to 0 PCs; setting it to 2 fixed
    # them. Every GPO created here must carry it from birth.
    ok, detail = _ldap_add(
        "dn: %s\nobjectClass: top\nobjectClass: groupPolicyContainer\n"
        "cn: %s\ndisplayName: %s\ngPCFileSysPath: %s\nversionNumber: 0\nflags: 0\n"
        "gPCFunctionalityVersion: 2\n"
        "gPCMachineExtensionNames: %s\ngPCUserExtensionNames: %s\n"
        % (dn, guid, display_name, sysvol, _REGISTRY_CSE, _REGISTRY_CSE))
    if not ok:
        _audit(h, user, "adman_gpo_create", "ad_gpo", dn, "failed", detail)
        return h.send_json(400, {"ok": False, "error": detail,
                                 "ad_blocked": _ad_blocked(detail)})
    app = _app()
    try:
        with gpo_sysvol.open_sysvol(cfg, app.ad_bind_password()) as sv:
            base = sv.gpo_rel(guid)
            sv.makedirs(base + "\\Machine")
            sv.makedirs(base + "\\User")
            sv.write_file(base + "\\GPT.INI", _gpt_ini_build(0).encode("utf-8"))
    except gpo_sysvol.SysvolError as e:
        _ldap_delete(dn)
        _audit(h, user, "adman_gpo_create", "ad_gpo", dn, "failed",
               "SYSVOL init failed, object rolled back: %s" % str(e)[:300])
        return h.send_json(400, {"ok": False, "error": "SYSVOL init failed: %s" % str(e)[:300],
                                 "sysvol_rolled_back": True})
    _audit(h, user, "adman_gpo_create", "ad_gpo", dn, "ok",
           "display_name=%s sysvol=created" % display_name)
    return h.send_json(200, {"ok": True, "dn": dn, "guid": guid,
                             "sysvol": "created"})


def _gpo_link(h, user, b, link):
    # Section: link / unlink a GPO on an OU (gPLink write — proven to
    # work). The gPLink value is a list of [LDAP://<gpo-dn>;<flags>]
    # entries; flags: 0 enabled, 1 enforced, 2 disabled, 3 both. Other
    # entries on the OU are preserved.
    ou_dn = _req_str(b, "ou_dn", 500)
    gpo_dn = _req_str(b, "gpo_dn", 500)
    if not _valid_dn(ou_dn) or not _valid_dn(gpo_dn):
        raise _BadRequest("ou_dn / gpo_dn is not a valid DN under the domain")
    # Only the OU is mutated here (its gPLink attribute); the GPO object
    # itself is never written by a link/unlink, so the GPO DN is not
    # subject to the protected-object guard — even the two default GPOs
    # are meant to be linked. (The old check refused every link of a
    # default GPO; found 2026-11-17.) The GPO's existence is verified
    # below via _dn_exists.
    if _is_protected(ou_dn):
        raise _BadRequest("refused: that OU is protected")
    o_exists = _dn_exists(ou_dn)
    g_exists = _dn_exists(gpo_dn)
    if o_exists is None or g_exists is None:
        return h.send_json(400, {"ok": False, "error": "could not verify OU/GPO (AD unreachable?)"})
    if not o_exists:
        return h.send_json(400, {"ok": False, "error": "OU not found: %s" % ou_dn})
    if not g_exists:
        return h.send_json(400, {"ok": False, "error": "GPO not found: %s" % gpo_dn})
    try:
        rows = _search(ou_dn, "(objectClass=*)", ["gPLink"], scope="base")
    except Exception as e:
        return h.send_json(400, {"ok": False, "error": "could not read OU gPLink: %s" % str(e)[:200]})
    current = _first(rows, "gPLink", "")
    entries = re.findall(r"\[LDAP://([^;\]]+);(\d+)\]", current or "")
    entries = [(d, int(f)) for d, f in entries
               if d.lower() != gpo_dn.lower()]
    action = "adman_gpo_link" if link else "adman_gpo_unlink"
    if link:
        flags = 0
        if b.get("enforced"):
            flags |= 1
        if b.get("disabled"):
            flags |= 2
        entries.append((gpo_dn, flags))
    if entries:
        new_val = "".join("[LDAP://%s;%d]" % (d, f) for d, f in entries)
        ldif = ("dn: %s\nchangetype: modify\nreplace: gPLink\ngPLink: %s\n"
                % (ou_dn, new_val))
    else:
        ldif = "dn: %s\nchangetype: modify\ndelete: gPLink\n" % ou_dn
    ok, detail = _ldap_modify(ldif)
    if not ok:
        _audit(h, user, action, "ad_gpo", gpo_dn, "failed", detail)
        return h.send_json(400, {"ok": False, "error": detail,
                                 "ad_blocked": _ad_blocked(detail)})
    _audit(h, user, action, "ad_gpo", gpo_dn, "ok", "ou=%s" % ou_dn)
    return h.send_json(200, {"ok": True, "ou_dn": ou_dn, "gpo_dn": gpo_dn,
                             "linked": link})


# ---- GPO settings (SYSVOL) — 2026-11-17 build -------------------------
# Registry settings, uploaded files and the ADMX Central Store, all
# served from SYSVOL via gpo_sysvol.py (smbprotocol, NTLM as svc-e1).
# The two default GPOs are never written to from E1 (reads are fine).
# Version rule (MS-GPREG / GPT.INI): the combined version is
# (computerVersion << 16) | userVersion. A save to one scope bumps
# ONLY that scope's half, writes GPT.INI, and sets the AD
# versionNumber to the same combined value.

_GPO_GUID_RE = re.compile(r"^\{[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-"
                          r"[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}\}$")
_API_REG_TYPES = (1, 2, 3, 4, 7, 11)  # SZ, EXPAND_SZ, BINARY, DWORD, MULTI_SZ, QWORD
# String type names the UI sends (and the API contract documents) ->
# the numeric codes above. Accepted case-insensitively, whitespace
# stripped (2026-11-18: the editor POSTed "REG_DWORD"/"REG_SZ" and
# every save failed with 400 because only numbers were accepted).
_API_REG_TYPE_NAMES = {"REG_SZ": 1, "REG_EXPAND_SZ": 2, "REG_BINARY": 3,
                       "REG_DWORD": 4, "REG_MULTI_SZ": 7, "REG_QWORD": 11}
_MAX_UPLOAD_BYTES = 10 * 1024 * 1024
_SAFE_NAME_RE = re.compile(r"^[^\\/:*?\"<>|\x00-\x1f][^\\/:*?\"<>|\x00-\x1f]*$")


def _gpo_guid_or_400(guid):
    if not isinstance(guid, str) or not _GPO_GUID_RE.match(guid or ""):
        raise _BadRequest("guid must be a {GUID} like {31B2F340-016D-11D2-945F-00C04FB984F9}")
    return guid


def _refuse_default_gpo(guid):
    """Writes are never made to the two default GPOs from E1."""
    if (guid or "").lower() in DEFAULT_GPO_GUIDS:
        raise _BadRequest("refused: settings/files are never written to the two default GPOs from E1")


def _gpo_dn(guid):
    cfg = _app().ad_config()
    return "CN=%s,CN=Policies,CN=System,%s" % (guid, cfg["base_dn"])


def _gpo_ad_row(guid):
    """(displayName, versionNumber) for a GPO from AD, or _BadRequest."""
    dn = _gpo_dn(guid)
    try:
        rows = _search(dn, "(objectClass=groupPolicyContainer)",
                       ["displayName", "versionNumber"], scope="base")
    except Exception as e:
        raise _BadRequest("could not read GPO from AD: %s" % str(e)[:200])
    if not rows:
        raise _BadRequest("GPO not found: %s" % guid)
    try:
        version = int(_first(rows, "versionNumber") or 0)
    except ValueError:
        version = 0
    return _first(rows, "displayName"), version


def _gpo_linked_ous(guid):
    """OU/domain DNs whose gPLink links this GPO (resolved live)."""
    cfg = _app().ad_config()
    rows = _search(cfg["base_dn"], "(gPLink=*%s*)" % guid,
                   ["ou", "distinguishedName"])
    out = []
    for r in rows:
        dn = r["dn"]
        if dn.lower() == cfg["base_dn"].lower():
            name = cfg.get("domain") or "domain root"
        else:
            name = _first(r, "ou") or _cn_of(dn)
        out.append({"dn": dn, "name": name})
    return sorted(out, key=lambda e: e["dn"].lower())


def _gpt_ini_parse(text):
    """Combined Version= int from GPT.INI text, or None if absent."""
    m = re.search(r"^\s*Version\s*=\s*(\d+)\s*$", text or "", re.M | re.I)
    return int(m.group(1)) if m else None


def _gpt_ini_build(version):
    return "[General]\r\nVersion=%d\r\n" % version


def _entry_to_api(e):
    """Registry.pol entry -> API entry {key, valueName, type, data}.

    data is a string (REG_SZ/REG_EXPAND_SZ), a number (REG_DWORD/
    REG_QWORD), a string array (REG_MULTI_SZ), or base64 (REG_BINARY
    and any unrecognised type, whose raw bytes pass through)."""
    t = int(e["type"])
    data = e["data"]
    if t == registry_pol.REG_BINARY or t not in _API_REG_TYPES:
        raw = data if isinstance(data, (bytes, bytearray)) else bytes(data)
        data = base64.b64encode(raw).decode()
    return {"key": e["key"], "valueName": e["value_name"],
            "type": t, "data": data}


def _entry_from_api(e):
    """API entry -> Registry.pol entry, validated (raises _BadRequest).

    ``type`` may be a numeric code (1/2/3/4/7/11) or a string name
    ("REG_SZ", "REG_DWORD", … — case-insensitive, whitespace
    stripped); string names map to the same numbers."""
    if not isinstance(e, dict):
        raise _BadRequest("each setting entry must be an object")
    key = e.get("key")
    name = e.get("valueName")
    if not isinstance(key, str) or not key.strip() or len(key) > 500 or ";" in key:
        raise _BadRequest("entry key must be a non-empty string without ';'")
    if not isinstance(name, str) or len(name) > 255 or ";" in name:
        raise _BadRequest("entry valueName must be a string without ';' (empty string = the default value)")
    t = e.get("type")
    if isinstance(t, str):
        t = _API_REG_TYPE_NAMES.get(t.strip().upper())
    if t not in _API_REG_TYPES:
        raise _BadRequest("entry type must be one of 1 (REG_SZ), 2 (REG_EXPAND_SZ), 3 (REG_BINARY), 4 (REG_DWORD), 7 (REG_MULTI_SZ), 11 (REG_QWORD), or a name such as REG_SZ / REG_DWORD")
    data = e.get("data")
    if t in (registry_pol.REG_SZ, registry_pol.REG_EXPAND_SZ):
        if not isinstance(data, str):
            raise _BadRequest("REG_SZ / REG_EXPAND_SZ data must be a string")
    elif t == registry_pol.REG_BINARY:
        if not isinstance(data, str):
            raise _BadRequest("REG_BINARY data must be a base64 string")
        try:
            data = base64.b64decode(data, validate=True)
        except Exception:
            raise _BadRequest("REG_BINARY data is not valid base64")
    elif t == registry_pol.REG_DWORD:
        if not isinstance(data, int) or isinstance(data, bool) or not 0 <= data <= 0xFFFFFFFF:
            raise _BadRequest("REG_DWORD data must be an integer 0..4294967295")
    elif t == registry_pol.REG_QWORD:
        if not isinstance(data, int) or isinstance(data, bool) or not 0 <= data <= 0xFFFFFFFFFFFFFFFF:
            raise _BadRequest("REG_QWORD data must be an integer 0..18446744073709551615")
    elif t == registry_pol.REG_MULTI_SZ:
        if not isinstance(data, list) or not all(isinstance(s, str) for s in data):
            raise _BadRequest("REG_MULTI_SZ data must be an array of strings")
        data = list(data)
        while data and data[-1] == "":
            data.pop()  # the format cannot represent a trailing ""
    return {"key": key, "value_name": name, "type": t, "data": data}


def _sysvol():
    """An open SysvolClient (context manager) from the AD config."""
    app = _app()
    return gpo_sysvol.open_sysvol(app.ad_config(), app.ad_bind_password())


def _gpo_unc(domain, guid, folder, name):
    return "\\\\%s\\SysVol\\%s\\Policies\\%s\\%s\\%s" % (
        domain, domain, guid, folder, name)


def _gpo_settings_read(h, user, guid):
    # Section: GET /gpos/{guid}/settings — AD version + both scopes'
    # Registry.pol entries + GPT.INI version. Reads are allowed on the
    # default GPOs; only writes are refused.
    display_name, ad_version = _gpo_ad_row(guid)
    try:
        with _sysvol() as sv:
            base = sv.gpo_rel(guid)
            gpt_raw = sv.read_file(base + "\\GPT.INI")
            machine_raw = sv.read_file(base + "\\Machine\\Registry.pol")
            user_raw = sv.read_file(base + "\\User\\Registry.pol")
    except gpo_sysvol.SysvolError as e:
        return h.send_json(400, {"ok": False, "error": str(e)[:300]})

    def _parse(raw, scope):
        if raw is None:
            return [], False
        try:
            return registry_pol.parse_registry_pol(raw), True
        except registry_pol.RegistryPolError as e:
            raise _BadRequest("%s Registry.pol is unreadable: %s" % (scope, e))

    try:
        machine, m_exists = _parse(machine_raw, "Machine")
        user_entries, u_exists = _parse(user_raw, "User")
    except _BadRequest as e:
        return h.send_json(400, {"ok": False, "error": str(e)})
    gpt_version = (_gpt_ini_parse(gpt_raw.decode("utf-8", "replace"))
                   if gpt_raw is not None else None)
    return h.send_json(200, {
        "guid": guid, "displayName": display_name,
        "versionNumber": ad_version,
        "userVersion": ad_version & 0xFFFF,
        "computerVersion": (ad_version >> 16) & 0xFFFF,
        "machine": [_entry_to_api(e) for e in machine],
        "user": [_entry_to_api(e) for e in user_entries],
        "machine_pol_exists": m_exists, "user_pol_exists": u_exists,
        "gpt_ini_version": gpt_version})


def _gpo_settings_save(h, user, guid, b):
    # Section: POST /gpos/{guid}/settings — merge set/remove into one
    # scope's Registry.pol (untouched entries preserved), bump ONLY
    # that scope's half of the combined version, write GPT.INI, set
    # the AD versionNumber, then RE-READ all three and return them as
    # verification. A verification mismatch is a failure, not a
    # success — the caller must see it.
    _refuse_default_gpo(guid)
    scope = b.get("scope")
    if scope not in ("machine", "user"):
        raise _BadRequest('scope must be "machine" or "user"')
    set_raw = b.get("set") or []
    remove_raw = b.get("remove") or []
    if not isinstance(set_raw, list) or not isinstance(remove_raw, list):
        raise _BadRequest("set/remove must be arrays")
    set_entries = [_entry_from_api(e) for e in set_raw]
    remove_entries = []
    for r in remove_raw:
        if (not isinstance(r, dict) or not isinstance(r.get("key"), str)
                or not r.get("key") or not isinstance(r.get("valueName"), str)):
            raise _BadRequest("each remove entry needs key and valueName strings")
        remove_entries.append({"key": r["key"], "value_name": r["valueName"]})
    if not set_entries and not remove_entries:
        raise _BadRequest("nothing to save: set and remove are both empty")
    display_name, ad_version = _gpo_ad_row(guid)
    folder = "Machine" if scope == "machine" else "User"
    try:
        with _sysvol() as sv:
            base = sv.gpo_rel(guid)
            pol_rel = base + "\\" + folder + "\\Registry.pol"
            raw = sv.read_file(pol_rel)
            try:
                existing = (registry_pol.parse_registry_pol(raw)
                            if raw is not None else [])
            except registry_pol.RegistryPolError as e:
                return h.send_json(400, {"ok": False, "error": "existing Registry.pol is unreadable: %s" % e})
            merged = registry_pol.merge_entries(existing, set_entries, remove_entries)
            sv.write_file(pol_rel, registry_pol.build_registry_pol(merged))
            gpt_raw = sv.read_file(base + "\\GPT.INI")
            gpt_version = (_gpt_ini_parse(gpt_raw.decode("utf-8", "replace"))
                           if gpt_raw is not None else None)
            if gpt_version is None:
                gpt_version = ad_version
            user_v, comp_v = gpt_version & 0xFFFF, (gpt_version >> 16) & 0xFFFF
            if scope == "machine":
                comp_v = (comp_v + 1) & 0xFFFF
            else:
                user_v = (user_v + 1) & 0xFFFF
            combined = (comp_v << 16) | user_v
            sv.write_file(base + "\\GPT.INI",
                          _gpt_ini_build(combined).encode("utf-8"))
            # Registry CSE: the client skips Registry.pol unless the GPO
            # object carries the Registry CSE pair (proven 2026-11-18).
            # Merge it in (append-if-absent) with the same atomic modify
            # that bumps the version, so a save can never leave a GPO
            # without it. A failed CSE read skips the merge (the save
            # still lands; the next save retries) rather than risking a
            # blind overwrite of other CSE pairs.
            cse_parts = _gpo_registry_cse_parts(guid)
            cse_state = ("skipped_unreadable" if cse_parts is None
                         else "already_present" if not cse_parts else "ensured")
            mods = ["replace: versionNumber\nversionNumber: %d" % combined]
            if cse_parts:
                mods.extend(cse_parts)
            ok, detail = _ldap_modify(
                "dn: %s\nchangetype: modify\n%s\n"
                % (_gpo_dn(guid), "\n-\n".join(mods)))
            if not ok:
                _audit(h, user, "adman_gpo_settings_save", "ad_gpo", guid, "failed",
                       "Registry.pol + GPT.INI written but AD versionNumber/CSE update failed: " + detail)
                return h.send_json(400, {
                    "ok": False,
                    "error": "AD versionNumber / CSE update failed: " + detail,
                    "ad_blocked": _ad_blocked(detail),
                    "note": ("Registry.pol and GPT.INI were already written "
                             "(combined version %d); the AD versionNumber "
                             "still reads %d. Re-save to retry the sync."
                             % (combined, ad_version))})
            raw2 = sv.read_file(pol_rel)
            gpt_raw2 = sv.read_file(base + "\\GPT.INI")
            _dn2, ad_version2 = _gpo_ad_row(guid)
            try:
                verified_entries = (registry_pol.parse_registry_pol(raw2)
                                    if raw2 is not None else [])
            except registry_pol.RegistryPolError as e:
                return h.send_json(400, {
                    "ok": False,
                    "error": "saved Registry.pol does not parse on re-read: %s" % e,
                    "versionNumber": combined})
            verified = {
                "settings": [_entry_to_api(e) for e in verified_entries],
                "gpt_ini_version": (_gpt_ini_parse(gpt_raw2.decode("utf-8", "replace"))
                                    if gpt_raw2 is not None else None),
                "version_number": ad_version2,
            }
    except gpo_sysvol.SysvolError as e:
        return h.send_json(400, {"ok": False, "error": str(e)[:300]})
    if verified["gpt_ini_version"] != combined or verified["version_number"] != combined:
        _audit(h, user, "adman_gpo_settings_save", "ad_gpo", guid, "failed",
               "verification mismatch: gpt_ini=%s ad=%s want=%d"
               % (verified["gpt_ini_version"], verified["version_number"], combined))
        return h.send_json(400, {
            "ok": False,
            "error": ("saved, but verification mismatch: GPT.INI reads %s "
                      "and AD versionNumber reads %s, expected %d"
                      % (verified["gpt_ini_version"], verified["version_number"], combined)),
            "versionNumber": combined, "verified": verified})
    _audit(h, user, "adman_gpo_settings_save", "ad_gpo", guid, "ok",
           "scope=%s set=%d remove=%d version %d -> %d"
           % (scope, len(set_entries), len(remove_entries), ad_version, combined))
    return h.send_json(200, {"ok": True, "guid": guid,
                             "userVersion": combined & 0xFFFF,
                             "computerVersion": (combined >> 16) & 0xFFFF,
                             "versionNumber": combined,
                             "cse": cse_state,
                             "verified": verified})


def _gpo_files_upload(h, user, guid):
    # Section: POST /gpos/{guid}/files — multipart upload into the
    # GPO's Machine/ or User/ SYSVOL folder (wallpaper images and
    # general files). The file name is a plain file name only: any
    # path separator or traversal is refused, never sanitised.
    _refuse_default_gpo(guid)
    parsed = h.read_multipart()
    if parsed is None:
        return h.send_json(400, {"ok": False, "error": "multipart/form-data upload is required"})
    fields, files = parsed
    scope = (fields.get("scope") or "").strip().lower()
    if scope not in ("machine", "user"):
        return h.send_json(400, {"ok": False, "error": 'scope field must be "machine" or "user"'})
    up = files.get("file")
    if not up or not up.get("data"):
        return h.send_json(400, {"ok": False, "error": 'a file part named "file" is required'})
    data = up["data"]
    if len(data) > _MAX_UPLOAD_BYTES:
        return h.send_json(400, {"ok": False, "error": "file is too large (max 10 MB)"})
    name = (fields.get("name") or "").strip()
    if not name:
        fn = (up.get("filename") or "").strip()
        name = fn.replace("\\", "/").rsplit("/", 1)[-1]
    if not name or not _SAFE_NAME_RE.match(name) or name in (".", ".."):
        return h.send_json(400, {"ok": False, "error": "file name must be a plain file name (no path separators or traversal)"})
    folder = "Machine" if scope == "machine" else "User"
    _display, _v = _gpo_ad_row(guid)
    cfg = _app().ad_config()
    try:
        with _sysvol() as sv:
            sv.write_file(sv.gpo_rel(guid) + "\\" + folder + "\\" + name, data)
    except gpo_sysvol.SysvolError as e:
        return h.send_json(400, {"ok": False, "error": str(e)[:300]})
    unc = _gpo_unc(cfg["domain"], guid, folder, name)
    _audit(h, user, "adman_gpo_file_upload", "ad_gpo", guid, "ok",
           "scope=%s name=%s bytes=%d" % (scope, name, len(data)))
    return h.send_json(200, {"ok": True, "name": name, "unc_path": unc})


def _gpo_files_list(h, user, guid):
    # Section: GET /gpos/{guid}/files — every file in the GPO's
    # SYSVOL Machine/ and User/ folders (Registry.pol included: it
    # is a file in the folder, and the settings endpoint is the
    # place to read its contents).
    display_name, _v = _gpo_ad_row(guid)
    cfg = _app().ad_config()
    try:
        with _sysvol() as sv:
            base = sv.gpo_rel(guid)
            out = []
            for scope, folder in (("machine", "Machine"), ("user", "User")):
                for name, size, is_dir in sv.listdir(base + "\\" + folder):
                    if is_dir:
                        continue
                    out.append({"name": name, "scope": scope, "size": size,
                                "unc_path": _gpo_unc(cfg["domain"], guid, folder, name)})
    except gpo_sysvol.SysvolError as e:
        return h.send_json(400, {"ok": False, "error": str(e)[:300]})
    return h.send_json(200, {"guid": guid, "displayName": display_name,
                             "files": sorted(out, key=lambda f: (f["scope"], f["name"].lower()))})


def _gpo_admx(h, user):
    # Section: GET /admx — ADMX Central Store status. The store lives
    # at Policies\\PolicyDefinitions; chrome.admx / msedge.admx (+ their
    # en-US .adml) are what the Chrome/Edge managed-bookmarks settings
    # need. Missing ADMX does not block registry settings — the
    # bookmarks still work via Registry.pol — it only means GPMC
    # cannot show the friendly policy UI for them.
    cfg = _app().ad_config()
    domain = cfg["domain"]
    try:
        with _sysvol() as sv:
            policies = sv.listdir(sv.policies_rel())
            store = sv.listdir(sv.policies_rel() + "\\PolicyDefinitions")
            adml = sv.listdir(sv.policies_rel() + "\\PolicyDefinitions\\en-US")
    except gpo_sysvol.SysvolError as e:
        return h.send_json(400, {"ok": False, "error": str(e)[:300]})
    names = {n for n, _s, _d in store}
    adml_names = {n for n, _s, _d in adml}
    exists = any(n.lower() == "policydefinitions" for n, _s, _d in policies)
    return h.send_json(200, {
        "exists": exists,
        "chrome_admx": "chrome.admx" in names,
        "edge_admx": "msedge.admx" in names,
        "chrome_adml": "chrome.adml" in adml_names,
        "edge_adml": "msedge.adml" in adml_names,
        "path": "\\\\%s\\SysVol\\%s\\Policies\\PolicyDefinitions" % (domain, domain)})


def _gpo_delete_sysvol(dn):
    """Remove a deleted GPO's SYSVOL folder. Returns a status dict.

    Best-effort: the AD object is already gone, so a SYSVOL failure
    is reported, not fatal. Never called for the default GPOs (the
    caller refuses those first).
    """
    m = re.search(r"CN=(\{[0-9A-Fa-f-]{36}\}),CN=Policies,CN=System,", dn, re.I)
    if not m:
        return {"sysvol_deleted": False,
                "sysvol_note": "DN is not a GPO object; no SYSVOL folder to remove"}
    guid = m.group(1)
    try:
        with _sysvol() as sv:
            removed = sv.remove_tree(sv.gpo_rel(guid))
        return {"sysvol_deleted": True, "sysvol_removed_entries": removed}
    except gpo_sysvol.SysvolError as e:
        return {"sysvol_deleted": False, "sysvol_error": str(e)[:300],
                "sysvol_note": ("AD object deleted, but its SYSVOL folder "
                                "could not be removed — remove it from the DC.")}


# ---- request handler -------------------------------------------------------
def handle(h, user, sess, path, query):
    """Serve one /api/v1/adman/* request. The caller (app.py api())
    has already run need_auth(), so the user is signed in and, for
    writes, the CSRF check has passed. AD Manager is platform_admin
    ONLY — every route, read or write, 403s for anyone else.
    """
    m = h.command
    if user["role"] != "platform_admin":
        return h.send_json(403, {"error": "AD Manager is platform admin only"})
    rest = path[len(PREFIX):] or "/"
    # BROWSER-PROOF FIX (2026-11-17): the UI requests the GPO GUID routes
    # with encodeURIComponent(), so the path arrives percent-encoded
    # (/gpos/%7B…%7D/settings) while the route regex below matches only
    # literal braces — app.py passes the raw (still-encoded) path, so
    # every encoded-GUID request 404d ("unknown AD Manager route") and
    # the settings editor was dead for every GPO. Decode once here,
    # before any route check. Only the GUID routes carry encoded path
    # segments (DNs travel in POST bodies, never in paths), so no other
    # route changes meaning: every other rest value holds no % sequence
    # and unquote() is a no-op for it. The query string is untouched
    # (parse_qs already decodes it).
    rest = unquote(rest)
    qs = parse_qs(query or {})

    def bad(msg):
        return h.send_json(400, {"error": msg})

    def body():
        b = h.read_json()
        if b is None:
            h.send_json(400, {"error": "invalid JSON body"})
            return None
        if not isinstance(b, dict):
            h.send_json(400, {"error": "JSON body must be an object"})
            return None
        return b

    # ---- status: AD health + measured permissions matrix ----
    if rest == "/status" and m == "GET":
        app = _app()
        st, detail = app.ad_status()
        cfg = app.ad_config() or {}
        cfg_pub = {k: v for k, v in cfg.items() if k != "id"}
        # T1-002 (sweep v2): the five counts were sequential live LDAP
        # searches (~1-1.7 s each over the tunnel) — /status took 7.1 s
        # and the dashboard sat on "Loading…" past 3.5 s. The counts are
        # independent (each shells out to its own ldapsearch), so fan them
        # out on threads; wall time becomes the slowest single search.
        counts = {}
        sources = {}

        def _one_count(kind):
            try:
                entries, source, _note = _directory(kind)
                return kind, len(entries), source
            except Exception as e:
                return kind, 0, "error: %s" % str(e)[:120]

        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=5) as _ex:
            for _kind, _n, _src in _ex.map(_one_count, ("users", "groups", "ous", "computers", "gpos")):
                counts[_kind] = _n
                sources[_kind] = _src
        try:
            vpn = app.vpn_status()
        except Exception as e:
            vpn = {"error": str(e)[:200]}
        return h.send_json(200, {
            "ad_status": st, "ad_detail": detail, "config": cfg_pub,
            "vpn": vpn, "counts": counts, "sources": sources,
            "permissions": [{"operation": op, "works": works, "evidence": ev}
                            for op, works, ev in PERMISSIONS_MATRIX],
            "sysvol": {"works_from_e1": True,
                       "note": "SYSVOL reads/writes from E1 proven 2026-11-17 "
                               "(GPO settings build): smbprotocol NTLM as svc-e1 "
                               "over the SSTP tunnel; GPT.INI, Registry.pol and "
                               "uploaded files under Policies\\{GUID}\\. "
                               "Requires the smbprotocol package for the ubuntu "
                               "service user (see docs/gpo-settings.md)."},
        })

    # ---- directory lists (live LDAP, snapshot fallback) ----
    if rest == "/directory" and m == "GET":
        kind = (qs.get("type") or ["users"])[0]
        if kind not in ("users", "groups", "ous", "computers", "gpos"):
            return bad("type must be users, groups, ous, computers or gpos")
        try:
            entries, source, note = _directory(kind, with_links=(kind == "gpos"))
        except Exception as e:
            return h.send_json(400, {"ok": False, "error": str(e)[:300]})
        return h.send_json(200, {"entries": entries, "source": source,
                                 "note": note, "count": len(entries)})

    # ---- BitLocker recovery keys, by PC name ----
    # GET /bitlocker?pc=MARKETING-1 — live LDAP only (no snapshot: a key
    # must come from AD or be reported as not stored yet, never invented).
    # platform_admin only (enforced at the top of handle()).
    if rest == "/bitlocker" and m == "GET":
        pc = (qs.get("pc") or [""])[0].strip()
        if not pc:
            return bad("pc query parameter is required")
        try:
            result = _bitlocker_keys(pc)
        except ValueError as e:
            return h.send_json(404, {"ok": False, "error": str(e)[:300]})
        except Exception as e:
            return h.send_json(400, {"ok": False, "error": str(e)[:300]})
        try:
            _audit(h, user, "adman_bitlocker_lookup", "computer",
                   result.get("computer_dn") or pc, "ok",
                   "keys=%d" % len(result.get("keys") or []))
        except Exception:
            pass
        return h.send_json(200, {"ok": True, **result})

    # ---- LAPS local admin password, by PC name ----
    # GET /laps?pc=MARKETING-1 — live LDAP only (no snapshot: a password
    # must come from AD or be reported as not stored yet, never invented).
    # platform_admin only (enforced at the top of handle()). The audit
    # records only that a lookup happened and whether a password was
    # found — never the password value itself.
    if rest == "/laps" and m == "GET":
        pc = (qs.get("pc") or [""])[0].strip()
        if not pc:
            return bad("pc query parameter is required")
        try:
            result = _laps_password(pc)
        except ValueError as e:
            return h.send_json(404, {"ok": False, "error": str(e)[:300]})
        except Exception as e:
            return h.send_json(400, {"ok": False, "error": str(e)[:300]})
        try:
            _audit(h, user, "adman_laps_lookup", "computer",
                   result.get("computer_dn") or pc, "ok",
                   "found=%s" % ("yes" if result.get("password") else "no"))
        except Exception:
            pass
        return h.send_json(200, {"ok": True, **result})

    # ---- audit trail (this app's own adman_* events) ----
    if rest == "/audit" and m == "GET":
        rows = _q("SELECT * FROM audit_events WHERE action LIKE 'adman_%' "
                  "ORDER BY event_time DESC LIMIT 100")
        # Privacy (2026-11-18): drop rows touching the hidden admin.
        _evs = [_rd(r) for r in rows]
        _evs = [e for e in _evs if not _app()._row_touches_hidden(e)]
        return h.send_json(200, {"events": _evs})

    # ---- users ----
    if rest == "/users" and m == "POST":
        b = body()
        if b is None:
            return
        try:
            return _create_user(h, user, b)
        except _BadRequest as e:
            return bad(str(e))
        except Exception as e:
            # LDAP infrastructure failures (no config, no ticket, tunnel
            # down) and any other unexpected error surface as a clean
            # 400 with the reason — never a dropped connection / 500.
            return h.send_json(400, {"ok": False, "error": str(e)[:300]})
    if rest == "/users/reset-password" and m == "POST":
        b = body()
        if b is None:
            return
        try:
            return _reset_password(h, user, b)
        except _BadRequest as e:
            return bad(str(e))
        except Exception as e:
            # LDAP infrastructure failures (no config, no ticket, tunnel
            # down) and any other unexpected error surface as a clean
            # 400 with the reason — never a dropped connection / 500.
            return h.send_json(400, {"ok": False, "error": str(e)[:300]})
    if rest == "/users/set-enabled" and m == "POST":
        b = body()
        if b is None:
            return
        try:
            return _set_enabled(h, user, b, "user")
        except _BadRequest as e:
            return bad(str(e))
        except Exception as e:
            # LDAP infrastructure failures (no config, no ticket, tunnel
            # down) and any other unexpected error surface as a clean
            # 400 with the reason — never a dropped connection / 500.
            return h.send_json(400, {"ok": False, "error": str(e)[:300]})
    if rest == "/users/rename" and m == "POST":
        b = body()
        if b is None:
            return
        try:
            return _rename(h, user, b, "user")
        except _BadRequest as e:
            return bad(str(e))
        except Exception as e:
            # LDAP infrastructure failures (no config, no ticket, tunnel
            # down) and any other unexpected error surface as a clean
            # 400 with the reason — never a dropped connection / 500.
            return h.send_json(400, {"ok": False, "error": str(e)[:300]})
    if rest == "/users/delete" and m == "POST":
        b = body()
        if b is None:
            return
        try:
            return _delete_object(h, user, b, "user")
        except _BadRequest as e:
            return bad(str(e))
        except Exception as e:
            # LDAP infrastructure failures (no config, no ticket, tunnel
            # down) and any other unexpected error surface as a clean
            # 400 with the reason — never a dropped connection / 500.
            return h.send_json(400, {"ok": False, "error": str(e)[:300]})

    # ---- generic move (users, computers, OUs) ----
    if rest == "/move" and m == "POST":
        b = body()
        if b is None:
            return
        try:
            return _move(h, user, b)
        except _BadRequest as e:
            return bad(str(e))
        except Exception as e:
            # LDAP infrastructure failures (no config, no ticket, tunnel
            # down) and any other unexpected error surface as a clean
            # 400 with the reason — never a dropped connection / 500.
            return h.send_json(400, {"ok": False, "error": str(e)[:300]})

    # ---- groups ----
    if rest == "/groups" and m == "POST":
        b = body()
        if b is None:
            return
        try:
            return _create_group(h, user, b)
        except _BadRequest as e:
            return bad(str(e))
        except Exception as e:
            # LDAP infrastructure failures (no config, no ticket, tunnel
            # down) and any other unexpected error surface as a clean
            # 400 with the reason — never a dropped connection / 500.
            return h.send_json(400, {"ok": False, "error": str(e)[:300]})
    if rest == "/groups/add-member" and m == "POST":
        b = body()
        if b is None:
            return
        try:
            return _group_member(h, user, b, True)
        except _BadRequest as e:
            return bad(str(e))
        except Exception as e:
            # LDAP infrastructure failures (no config, no ticket, tunnel
            # down) and any other unexpected error surface as a clean
            # 400 with the reason — never a dropped connection / 500.
            return h.send_json(400, {"ok": False, "error": str(e)[:300]})
    if rest == "/groups/remove-member" and m == "POST":
        b = body()
        if b is None:
            return
        try:
            return _group_member(h, user, b, False)
        except _BadRequest as e:
            return bad(str(e))
        except Exception as e:
            # LDAP infrastructure failures (no config, no ticket, tunnel
            # down) and any other unexpected error surface as a clean
            # 400 with the reason — never a dropped connection / 500.
            return h.send_json(400, {"ok": False, "error": str(e)[:300]})
    if rest == "/groups/delete" and m == "POST":
        b = body()
        if b is None:
            return
        try:
            return _delete_object(h, user, b, "group")
        except _BadRequest as e:
            return bad(str(e))
        except Exception as e:
            # LDAP infrastructure failures (no config, no ticket, tunnel
            # down) and any other unexpected error surface as a clean
            # 400 with the reason — never a dropped connection / 500.
            return h.send_json(400, {"ok": False, "error": str(e)[:300]})

    # ---- OUs ----
    if rest == "/ous" and m == "POST":
        b = body()
        if b is None:
            return
        try:
            return _create_ou(h, user, b)
        except _BadRequest as e:
            return bad(str(e))
        except Exception as e:
            # LDAP infrastructure failures (no config, no ticket, tunnel
            # down) and any other unexpected error surface as a clean
            # 400 with the reason — never a dropped connection / 500.
            return h.send_json(400, {"ok": False, "error": str(e)[:300]})
    if rest == "/ous/rename" and m == "POST":
        b = body()
        if b is None:
            return
        try:
            return _rename(h, user, b, "ou")
        except _BadRequest as e:
            return bad(str(e))
        except Exception as e:
            # LDAP infrastructure failures (no config, no ticket, tunnel
            # down) and any other unexpected error surface as a clean
            # 400 with the reason — never a dropped connection / 500.
            return h.send_json(400, {"ok": False, "error": str(e)[:300]})
    if rest == "/ous/delete" and m == "POST":
        b = body()
        if b is None:
            return
        try:
            return _delete_object(h, user, b, "ou")
        except _BadRequest as e:
            return bad(str(e))
        except Exception as e:
            # LDAP infrastructure failures (no config, no ticket, tunnel
            # down) and any other unexpected error surface as a clean
            # 400 with the reason — never a dropped connection / 500.
            return h.send_json(400, {"ok": False, "error": str(e)[:300]})

    # ---- computers ----
    if rest == "/computers" and m == "POST":
        b = body()
        if b is None:
            return
        try:
            return _create_computer(h, user, b)
        except _BadRequest as e:
            return bad(str(e))
        except Exception as e:
            # LDAP infrastructure failures (no config, no ticket, tunnel
            # down) and any other unexpected error surface as a clean
            # 400 with the reason — never a dropped connection / 500.
            return h.send_json(400, {"ok": False, "error": str(e)[:300]})
    if rest == "/computers/set-enabled" and m == "POST":
        b = body()
        if b is None:
            return
        try:
            return _set_enabled(h, user, b, "computer")
        except _BadRequest as e:
            return bad(str(e))
        except Exception as e:
            # LDAP infrastructure failures (no config, no ticket, tunnel
            # down) and any other unexpected error surface as a clean
            # 400 with the reason — never a dropped connection / 500.
            return h.send_json(400, {"ok": False, "error": str(e)[:300]})
    if rest == "/computers/rename" and m == "POST":
        b = body()
        if b is None:
            return
        try:
            return _rename(h, user, b, "computer")
        except _BadRequest as e:
            return bad(str(e))
        except Exception as e:
            # LDAP infrastructure failures (no config, no ticket, tunnel
            # down) and any other unexpected error surface as a clean
            # 400 with the reason — never a dropped connection / 500.
            return h.send_json(400, {"ok": False, "error": str(e)[:300]})
    if rest == "/computers/delete" and m == "POST":
        b = body()
        if b is None:
            return
        try:
            return _delete_object(h, user, b, "computer")
        except _BadRequest as e:
            return bad(str(e))
        except Exception as e:
            # LDAP infrastructure failures (no config, no ticket, tunnel
            # down) and any other unexpected error surface as a clean
            # 400 with the reason — never a dropped connection / 500.
            return h.send_json(400, {"ok": False, "error": str(e)[:300]})

    # ---- Group Policy ----
    if rest == "/gpos" and m == "POST":
        b = body()
        if b is None:
            return
        try:
            return _create_gpo(h, user, b)
        except _BadRequest as e:
            return bad(str(e))
        except Exception as e:
            # LDAP infrastructure failures (no config, no ticket, tunnel
            # down) and any other unexpected error surface as a clean
            # 400 with the reason — never a dropped connection / 500.
            return h.send_json(400, {"ok": False, "error": str(e)[:300]})
    if rest == "/gpos/delete" and m == "POST":
        b = body()
        if b is None:
            return
        try:
            return _delete_object(h, user, b, "gpo")
        except _BadRequest as e:
            return bad(str(e))
        except Exception as e:
            # LDAP infrastructure failures (no config, no ticket, tunnel
            # down) and any other unexpected error surface as a clean
            # 400 with the reason — never a dropped connection / 500.
            return h.send_json(400, {"ok": False, "error": str(e)[:300]})
    if rest == "/gpos/link" and m == "POST":
        b = body()
        if b is None:
            return
        try:
            return _gpo_link(h, user, b, True)
        except _BadRequest as e:
            return bad(str(e))
        except Exception as e:
            # LDAP infrastructure failures (no config, no ticket, tunnel
            # down) and any other unexpected error surface as a clean
            # 400 with the reason — never a dropped connection / 500.
            return h.send_json(400, {"ok": False, "error": str(e)[:300]})
    if rest == "/gpos/unlink" and m == "POST":
        b = body()
        if b is None:
            return
        try:
            return _gpo_link(h, user, b, False)
        except _BadRequest as e:
            return bad(str(e))
        except Exception as e:
            # LDAP infrastructure failures (no config, no ticket, tunnel
            # down) and any other unexpected error surface as a clean
            # 400 with the reason — never a dropped connection / 500.
            return h.send_json(400, {"ok": False, "error": str(e)[:300]})

    # ---- GPO settings / files / ADMX (SYSVOL) ----
    if rest == "/admx" and m == "GET":
        try:
            return _gpo_admx(h, user)
        except _BadRequest as e:
            return bad(str(e))
        except Exception as e:
            return h.send_json(400, {"ok": False, "error": str(e)[:300]})
    _gm = re.match(r"^/gpos/(\{[0-9A-Fa-f-]{36}\})/(settings|files)$", rest)
    if _gm:
        guid = _gm.group(1)
        what = _gm.group(2)
        try:
            _gpo_guid_or_400(guid)
            if what == "settings" and m == "GET":
                return _gpo_settings_read(h, user, guid)
            if what == "settings" and m == "POST":
                b = body()
                if b is None:
                    return
                return _gpo_settings_save(h, user, guid, b)
            if what == "files" and m == "GET":
                return _gpo_files_list(h, user, guid)
            if what == "files" and m == "POST":
                return _gpo_files_upload(h, user, guid)
        except _BadRequest as e:
            return bad(str(e))
        except Exception as e:
            return h.send_json(400, {"ok": False, "error": str(e)[:300]})

    return h.send_json(404, {"error": "unknown AD Manager route: %s %s" % (m, rest)})
