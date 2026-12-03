#!/usr/bin/env python3
"""SYSVOL access for Enterprise One GPO settings (smbprotocol).

Reads/writes the files of one Group Policy object under
\\\\<dc>\\SYSVOL\\<domain>\\Policies\\{GUID}\\ as the svc-e1 service
account, over the SSTP tunnel to the DC (TCP 445). Transport is the
`smbprotocol` package (pip, --user install for the ubuntu service
user; see docs/gpo-settings.md) using NTLM with the bind password
read at runtime from the same service-only file the LDAP path uses
(app.ad_bind_password()) — the password is never logged, printed or
stored anywhere else.

Why NTLM and not Kerberos here: the E1 LDAP path already holds a
Kerberos ticket cache, but smbprotocol's Kerberos support needs the
SPNEGO/Kerberos stack to find that cache, while NTLM with the service
password works with the credential E1 already holds. If the DC ever
refuses NTLM, register_session(auth_protocol="kerberos") with
KRB5CCNAME pointed at app.py's .krb5cc is the fallback — the switch
is one argument in _session_kwargs().

Layout (relative to the SYSVOL share root):
  <domain>/Policies/{GUID}/GPT.INI
  <domain>/Policies/{GUID}/Machine/Registry.pol
  <domain>/Policies/{GUID}/User/Registry.pol
  <domain>/Policies/{GUID}/Machine/<uploaded files>
  <domain>/Policies/{GUID}/User/<uploaded files>
  <domain>/Policies/PolicyDefinitions/  (ADMX Central Store)

Every call opens its own session (a fresh connection cache per
SysvolClient), so concurrent E1 request threads never share SMB
state. Connections are closed when the client is closed (used as a
context manager, or .close()).
"""

import re

_GUID_RE = re.compile(r"^\{[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
                      r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\}$")


class SysvolError(Exception):
    """SYSVOL unreachable / permission denied / path not found."""


def _import_smbclient():
    try:
        import smbclient
        return smbclient
    except ImportError:
        raise SysvolError(
            "smbprotocol is not installed for the E1 service user "
            "(sudo -u ubuntu python3 -m pip install --user "
            "--break-system-packages smbprotocol)")


class SysvolClient:
    """One authenticated SYSVOL session for one request."""

    def __init__(self, server, domain, username, password):
        self.server = server
        self.domain = domain
        self.username = username
        self.password = password
        self._cache = {}
        self._smb = _import_smbclient()
        self._open = False

    # ---- session ------------------------------------------------------
    def _kwargs(self):
        return {"username": "%s@%s" % (self.username, self.domain),
                "password": self.password,
                "connection_cache": self._cache,
                "connection_timeout": 30}

    def _unc(self, *parts):
        rel = "\\".join(p.strip("\\") for p in parts if p)
        return "\\\\%s\\SYSVOL\\%s" % (self.server, rel)

    def __enter__(self):
        # Touch the session early so auth failures surface before any
        # file work: list the Policies folder.
        self.listdir(self.policies_rel())
        self._open = True
        return self

    def __exit__(self, *exc):
        self.close()
        return False

    def close(self):
        try:
            self._smb.delete_session(self.server, connection_cache=self._cache)
        except Exception:
            pass
        self._cache = {}
        self._open = False

    # ---- paths --------------------------------------------------------
    def gpo_rel(self, guid):
        """Relative SYSVOL path of one GPO folder (GUID validated)."""
        if not _GUID_RE.match(guid or ""):
            raise SysvolError("not a GPO GUID: %r" % (guid,))
        return "%s\\Policies\\%s" % (self.domain, guid)

    def policies_rel(self):
        return "%s\\Policies" % self.domain

    # ---- operations ---------------------------------------------------
    def listdir(self, relpath):
        """[(name, size, is_dir)] for a SYSVOL-relative dir.

        Missing directory -> [] (a fresh GPO has no Machine/User
        folder yet). Anything else (auth, network) raises SysvolError.
        """
        try:
            names = self._smb.listdir(self._unc(relpath), **self._kwargs())
        except Exception as e:
            if _is_not_found(e):
                return []
            raise SysvolError("SYSVOL list %s failed: %s" % (relpath, _short(e)))
        out = []
        for name in names:
            try:
                st = self._smb.stat(self._unc(relpath, name), **self._kwargs())
                out.append((name, st.st_size, bool(st.st_file_attributes & 0x10)))
            except Exception:
                out.append((name, 0, False))
        return out

    def read_file(self, relpath):
        """File bytes, or None when the file does not exist."""
        try:
            with self._smb.open_file(self._unc(relpath), mode="rb", **self._kwargs()) as f:
                return f.read()
        except Exception as e:
            if _is_not_found(e):
                return None
            raise SysvolError("SYSVOL read %s failed: %s" % (relpath, _short(e)))

    def write_file(self, relpath, data):
        """Create/overwrite a file, creating parent dirs as needed."""
        parent, _, _name = relpath.rpartition("\\")
        if parent:
            self.makedirs(parent)
        try:
            with self._smb.open_file(self._unc(relpath), mode="wb", **self._kwargs()) as f:
                f.write(data)
        except Exception as e:
            raise SysvolError("SYSVOL write %s failed: %s" % (relpath, _short(e)))

    def makedirs(self, relpath):
        try:
            self._smb.makedirs(self._unc(relpath), exist_ok=True, **self._kwargs())
        except Exception as e:
            raise SysvolError("SYSVOL mkdir %s failed: %s" % (relpath, _short(e)))

    def remove_file(self, relpath):
        try:
            self._smb.remove(self._unc(relpath), **self._kwargs())
            return True
        except Exception as e:
            if _is_not_found(e):
                return False
            raise SysvolError("SYSVOL remove %s failed: %s" % (relpath, _short(e)))

    def remove_tree(self, relpath):
        """Recursively delete a SYSVOL-relative dir (files first).

        Returns the number of entries removed. Used only for deleting
        a disposable/test GPO's SYSVOL folder after its AD object is
        gone — never called on the two default GPOs (callers guard).
        """
        removed = 0
        for name, _size, is_dir in self.listdir(relpath):
            child = relpath + "\\" + name
            if is_dir:
                removed += self.remove_tree(child)
            else:
                if self.remove_file(child):
                    removed += 1
        try:
            self._smb.rmdir(self._unc(relpath), **self._kwargs())
            removed += 1
        except Exception as e:
            if not _is_not_found(e):
                raise SysvolError("SYSVOL rmdir %s failed: %s" % (relpath, _short(e)))
        return removed


def _short(exc):
    """One-line error text, with the NTSTATUS code kept for diagnosis."""
    text = str(exc).strip().replace("\n", " ")
    return text[:300]


def _is_not_found(exc):
    """True when an SMB error means 'path does not exist'.

    smbclient surfaces a missing file/dir as a plain FileNotFoundError
    (errno 2, message carries the NTSTATUS code 0xc0000034
    OBJECT_NAME_NOT_FOUND / 0xc000003a OBJECT_PATH_NOT_FOUND) — not
    the symbolic STATUS_* string the raw smbprotocol exceptions use.
    Both spellings (and smbclient's own NoSuchFile) count as
    not-found here, so callers can treat a missing file/dir as
    'absent' instead of an error.
    """
    if isinstance(exc, FileNotFoundError):
        return True
    text = str(exc)
    return ("0xc0000034" in text or "0xc000003a" in text
            or "STATUS_OBJECT_NAME_NOT_FOUND" in text
            or "STATUS_OBJECT_PATH_NOT_FOUND" in text
            or "NoSuchFile" in type(exc).__name__)


def open_sysvol(cfg, password):
    """Build a SysvolClient from the E1 AD config + bind password.

    cfg is app.ad_config() (host, domain, bind_dn); the password comes
    from app.ad_bind_password() (read at runtime, never stored). The
    username is the CN of bind_dn (svc-e1). Raises SysvolError when the
    config or the password is missing.
    """
    if not cfg or not cfg.get("host") or not cfg.get("domain"):
        raise SysvolError("no AD config saved yet (host/domain)")
    if not password:
        raise SysvolError("no bind password saved")
    m = re.search(r"CN=([^,]+)", cfg.get("bind_dn") or "")
    username = m.group(1) if m else "svc-e1"
    return SysvolClient(cfg["host"], cfg["domain"], username, password)
