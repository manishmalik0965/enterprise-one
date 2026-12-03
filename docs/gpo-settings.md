# GPO Settings — Enterprise One AD Manager backend

Built 2026-11-17 (branch `feature/gpo-settings-backend`). Server side
only; the UI lives in `static/adman/*` (frontend builder). All routes
are `platform_admin` only, under `/api/v1/adman/`.

## How it works

E1 talks to the DC over the SSTP tunnel two ways:

* **LDAP** (existing path, Kerberos/GSSAPI via the OpenLDAP clients)
  for the GPO object itself — `displayName`, `versionNumber`, `gPLink`.
* **SMB** (new, `gpo_sysvol.py`, `smbprotocol` package) to
  `\\<dc>\SYSVOL\<domain>\Policies\{GUID}\` for the settings files,
  as `svc-e1` with NTLM. The bind password is read at runtime from
  `ad-bind-password` (the same file the LDAP path uses) and is never
  logged, printed or stored anywhere else. `svc-e1` holds Full Control
  on `...\Policies` (NTFS) + Change on the SYSVOL share (granted
  2026-11-17).

## New dependency

`smbprotocol` 1.17.0 (+ `pyspnego` 0.12.4), installed for the ubuntu
service user only — E1 runs as `ubuntu` with system python3, no venv:

```sh
sudo -u ubuntu python3 -m pip install --user --break-system-packages smbprotocol
```

The code imports it lazily (`gpo_sysvol._import_smbclient()`): if the
package is ever missing, the GPO settings routes return a clean 400
explaining how to install it instead of crashing the service. Note
`pip install smbprotocol` without `--user --break-system-packages`
fails on this host (PEP 668, externally managed environment).

## Files

* `registry_pol.py` — pure-stdlib Registry.pol parse/build/merge per
  MS-GPREG §2.2.1. Header `PReg` + version 1; entries are
  `[` key NUL `;` valueName NUL `;` type DWORD `;` size DWORD `;` data
  `]` (type/size are **binary** DWORDs, not decimal text — the live
  Default Domain Policy file proves it; parse → build of that file
  is byte-identical). Types: REG_SZ=1, REG_EXPAND_SZ=2, REG_BINARY=3,
  REG_DWORD=4, REG_MULTI_SZ=7, REG_QWORD=11. Removals use
  `**DeleteValues` marker entries (and `**DeleteKeys` parses/builds
  as an ordinary entry). Entries the caller is not changing are
  preserved. One format limit: a REG_MULTI_SZ trailing `""` cannot
  round-trip (it is indistinguishable from the terminator).
* `gpo_sysvol.py` — SMB session + file operations (list/read/write/
  mkdir/remove/recursive delete). One session per request, own
  connection cache, so E1's threaded server never shares SMB state.
* `adman_api.py` — the endpoints below, GPT.INI + AD versionNumber
  sync, GPO create/delete SYSVOL halves, GPO list enrichment.

## Version rule (GPT.INI + AD versionNumber)

The combined version is `(computerVersion << 16) | userVersion`.
A save to one scope bumps **only that scope's half**, writes
`GPT.INI` (`[General]\r\nVersion=<combined>\r\n`), and sets the AD
`versionNumber` to the same combined value. The save then re-reads
Registry.pol + GPT.INI + the AD versionNumber and returns them as
`verified`; a mismatch is reported as a failure, not a success.

## Endpoints

| Method | Route | Body / result |
|---|---|---|
| GET | `/gpos/{guid}/settings` | `{guid, displayName, versionNumber, userVersion, computerVersion, machine: [entries], user: [entries], machine_pol_exists, user_pol_exists, gpt_ini_version}`. Reads are allowed on the default GPOs. |
| POST | `/gpos/{guid}/settings` | `{scope: "machine"\|"user", set: [entries], remove: [{key, valueName}]}` → `{ok, userVersion, computerVersion, versionNumber, verified: {settings, gpt_ini_version, version_number}}` |
| POST | `/gpos/{guid}/files` | multipart: `file` + `scope` (+ optional `name`) → `{ok, name, unc_path}`. Max 10 MB. The name must be a plain file name — path separators/traversal are refused, never sanitised. |
| GET | `/gpos/{guid}/files` | `{guid, displayName, files: [{name, scope, size, unc_path}]}` (both scopes; Registry.pol included). |
| GET | `/admx` | `{exists, chrome_admx, edge_admx, chrome_adml, edge_adml, path}` for `Policies\PolicyDefinitions`. |
| GET | `/directory?type=gpos` | Rows now also carry `userVersion`, `computerVersion` and `linked_ous` (`[{dn, name}]`, resolved from live `gPLink` reads). |

Entry shape: `{key, valueName, type, data}` — `data` is a string
(REG_SZ/REG_EXPAND_SZ), a number (REG_DWORD/REG_QWORD), a string
array (REG_MULTI_SZ), or base64 (REG_BINARY). `key` is the path as
stored in the file, e.g. `Software\Policies\...` (no HKLM/HKCU
prefix; Machine scope = HKLM, User scope = HKCU).

GPO create (`POST /gpos`) now also writes the SYSVOL half (folder +
`GPT.INI` Version=0 + `Machine/` + `User/`); if SYSVOL init fails
the AD object is rolled back. GPO delete (`POST /gpos/delete`)
removes the SYSVOL folder too (best-effort; reported in the
response as `sysvol_deleted` / `sysvol_removed_entries`).
`POST /gpos/link` works on the domain root DN
(`DC=Knkptravels,DC=com`) as well as OUs — verified live 2026-11-17.

## ADMX Central Store

`Policies\PolicyDefinitions` on SYSVOL. If `chrome.admx` /
`msedge.admx` (+ `en-US\chrome.adml` / `en-US\msedge.adml`) are
missing, download the official templates and place them there
(via SMB from Contabo, using `gpo_sysvol.py`):

* Chrome: `https://dl.google.com/dl/edgedl/chrome/policy/policy_templates.zip`
  → `windows\admx\chrome.admx`, `windows\admx\en-US\chrome.adml`
* Edge: `https://msedgeenterprise.azureedge.net/policy-templates/MicrosoftEdgePolicyTemplates.zip`
  → `windows\admx\msedge.admx`, `windows\admx\en-US\msedge.adml`

Missing ADMX does **not** block registry settings — Chrome/Edge
managed bookmarks still work via Registry.pol; only GPMC's friendly
policy UI for them is missing. Install result (2026-11-17):
**Chrome INSTALLED** — `chrome.admx` (929,996 bytes) +
`en-US\chrome.adml` (1,225,518 bytes) from the official Google zip
(`dl.google.com/dl/edgedl/chrome/policy/policy_templates.zip`,
123 MB), placed via SMB and verified live through `GET /admx`
(`exists: true, chrome_admx: true, chrome_adml: true`).
**Edge NOT installed (blocked, not a hard blocker)** — Microsoft
serves the Edge policy templates only through the JavaScript
"GET POLICY FILES" form on the Edge for Business download page
(https://www.microsoft.com/en-us/edge/business/download); there is
no static download URL, and the old
`msedgeenterprise.azureedge.net` host is NXDOMAIN (verified via
8.8.8.8). The `.cab` must be fetched in a real browser (or by
Manish) and its `windows\admx\msedge.admx` +
`en-US\msedge.adml` placed in the store the same way. Edge
managed bookmarks still work via Registry.pol without it.

## Setting types for the first real use (Company Policies GPO)

These are ordinary settings entries through the settings endpoint;
the wallpaper file itself goes through the files endpoint.

* Wallpaper + change-lock (User scope):
  `Software\Microsoft\Windows\CurrentVersion\Policies\System\Wallpaper`
  REG_SZ = UNC path of the uploaded image;
  `...\System\WallpaperStyle` REG_SZ (`0` centred, `2` stretched,
  `10` fill); `...\Policies\ActiveDesktop\NoChangingWallpaper`
  REG_DWORD = 1.
* Managed bookmarks (Machine scope, needs the ADMX above for GPMC
  display, works without it via registry):
  `Software\Policies\Google\Chrome\ManagedBookmarks` REG_SZ = JSON
  array of `{"name","url"}`; same key under
  `Software\Policies\Microsoft\Edge\ManagedBookmarks`.
* Browser lockdown (Machine scope — homepage, SafeSearch, proxy;
  **not** site-blocking: true site-blocking is a separate web-filter
  decision and GPO must not pretend to do it):
  `Software\Policies\Google\Chrome\HomepageLocation` REG_SZ,
  `...Chrome\HomepageIsNewTabPage` REG_DWORD 0,
  `...Chrome\ForceSafeSearch` REG_DWORD 1 (Edge:
  `Software\Policies\Microsoft\Edge\ForceSafeSearch` REG_DWORD 1),
  `...Chrome\ProxyMode` REG_SZ / `...Chrome\ProxyServer` REG_SZ
  (Edge equivalents under `...\Microsoft\Edge\`).

The final Company Policies GPO (wallpaper image, bookmark list) is
assembled in the verification phase — Manish supplies both.

## Safety

* Never write settings/files/ADMX to the two default GPOs
  (`{31B2F340-016D-11D2-945F-00C04FB984F9}`,
  `{6AC1786C-016F-11D2-945F-00C04fB984F9}`) — the API refuses writes
  to them with 400. Reads are allowed.
* Test only with a disposable GPO, deleted afterwards with its
  SYSVOL folder confirmed gone (see below).
* The svc-e1 password is never printed, logged or committed.

## Verification (disposable-GPO procedure)

Run against a scratch E1 booted from this branch (scratch DB,
same DC) or the deployed API — never against the live DB directly:

1. `POST /gpos` `{display_name: "E1 GPO TEST <stamp>"}` → GUID.
   Confirm SYSVOL folder + `GPT.INI` Version=0 exist.
2. `POST /gpos/{guid}/settings` machine scope: set a DWORD + a SZ;
   confirm response `computerVersion` 0→1, `userVersion` stays 0,
   `verified.gpt_ini_version` == `verified.version_number`.
3. Same for user scope: `userVersion` 0→1, `computerVersion` stays 1.
4. `GET /gpos/{guid}/settings` — read back identical entries.
5. `POST /gpos/{guid}/files` (multipart, small test file, user
   scope) → `GET .../files` lists it.
6. `POST /gpos/link` `{ou_dn: "DC=Knkptravels,DC=com", gpo_dn: ...}`
   → link at the domain root; confirm via the GPO list
   `linked_ous`; then `POST /gpos/unlink` to restore.
7. `POST /gpos/delete` → `ok` + `sysvol_deleted: true`; confirm
   the SYSVOL folder is gone and the GPO count is back to baseline.
8. `GET /admx` — record Central Store status honestly.

Unit tests: `tests/test_gpo_settings.py` (17 tests, offline).
