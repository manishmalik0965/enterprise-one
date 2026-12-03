#!/usr/bin/env python3
"""Registry.pol read/write for Enterprise One GPO settings (MS-GPREG).

Pure stdlib. No SMB, no LDAP here — the transport lives in
gpo_sysvol.py, the API in adman_api.py.

Format (MS-GPREG section 2.2.1, verified byte-for-byte against the
live Default Domain Policy Machine\\Registry.pol read from SYSVOL on
2026-11-17):
  * Header: 4 ASCII bytes "PReg" + DWORD (little-endian) version == 1.
  * Then one entry per registry value:
      "["  (U+005B, UTF-16LE)
      KeyName    — UTF-16LE text + NUL terminator, then ";" (U+003B)
      ValueName  — UTF-16LE text + NUL terminator, then ";"
      ValueType  — DWORD (4 bytes, little-endian), then ";"
      ValueSize  — DWORD (4 bytes, little-endian), then ";"
      Value      — ValueSize raw bytes (not UTF-16 text: binary data)
      "]"  (U+005D, UTF-16LE)
  The type/size are BINARY DWORDs, not decimal text — the live DDP
  file proves it (a REG_BINARY entry stores 03 00 00 00, not "3").
  * KeyName has no HKLM/HKCU prefix in the file: a Machine-scope entry
    starts e.g. "Software\\Policies\\...". The caller supplies the key
    exactly as it must appear in the file.
  * Value encodings: REG_SZ / REG_EXPAND_SZ are UTF-16LE including the
    trailing NUL in the byte count; REG_MULTI_SZ is NUL-separated
    UTF-16LE strings ending with a double NUL; REG_DWORD is 4 bytes LE,
    REG_QWORD 8 bytes LE; REG_BINARY is raw bytes.

Removals (MS-GPREG sections 2.2.2/2.2.3): a value is deleted by an
entry whose KeyName is "<key>\\**DeleteValues" and whose ValueName is
the value to delete (type REG_SZ, size 0); a whole subkey is deleted
by "<key>\\**DeleteKeys" with ValueName the subkey name. parse/build
handle these as ordinary entries; merge_entries() emits **DeleteValues
markers for the API's per-value removals so the deletion propagates to
clients that already applied the old value.

Entries are plain dicts: {"key": str, "value_name": str, "type": int,
"data": native} where data is str (REG_SZ/REG_EXPAND_SZ), int
(REG_DWORD/REG_QWORD), list[str] (REG_MULTI_SZ) or bytes (REG_BINARY
and any unrecognised type, passed through untouched). One format
limit: a REG_MULTI_SZ whose last element is "" round-trips without
that element — the trailing empty string is indistinguishable from the
double-NUL terminator, so decode drops trailing empty strings.
"""

REG_SZ = 1
REG_EXPAND_SZ = 2
REG_BINARY = 3
REG_DWORD = 4
REG_MULTI_SZ = 7
REG_QWORD = 11

_HEADER = b"PReg"
_VERSION = 1

_DELETE_VALUES_SUFFIX = "\\**DeleteValues"
_DELETE_KEYS_SUFFIX = "\\**DeleteKeys"


class RegistryPolError(ValueError):
    """Malformed Registry.pol data or an unencodable entry."""


def _u16(text):
    return text.encode("utf-16-le")


def _encode_data(entry_type, data):
    if entry_type in (REG_SZ, REG_EXPAND_SZ):
        if not isinstance(data, str):
            raise RegistryPolError("REG_SZ/REG_EXPAND_SZ data must be a string")
        return _u16(data) + b"\x00\x00"
    if entry_type == REG_DWORD:
        if not isinstance(data, int) or data < 0 or data > 0xFFFFFFFF:
            raise RegistryPolError("REG_DWORD data must be an int 0..4294967295")
        return data.to_bytes(4, "little")
    if entry_type == REG_QWORD:
        if not isinstance(data, int) or data < 0 or data > 0xFFFFFFFFFFFFFFFF:
            raise RegistryPolError("REG_QWORD data must be an int 0..18446744073709551615")
        return data.to_bytes(8, "little")
    if entry_type == REG_MULTI_SZ:
        if not isinstance(data, (list, tuple)) or not all(isinstance(s, str) for s in data):
            raise RegistryPolError("REG_MULTI_SZ data must be a list of strings")
        return b"".join(_u16(s) + b"\x00\x00" for s in data) + b"\x00\x00"
    if entry_type == REG_BINARY:
        if not isinstance(data, (bytes, bytearray)):
            raise RegistryPolError("REG_BINARY data must be bytes")
        return bytes(data)
    # Unknown type: pass the raw bytes through unchanged.
    if not isinstance(data, (bytes, bytearray)):
        raise RegistryPolError("unknown registry type %d needs bytes data" % entry_type)
    return bytes(data)


def _decode_data(entry_type, raw):
    if entry_type in (REG_SZ, REG_EXPAND_SZ):
        text = raw.decode("utf-16-le", "replace")
        return text[:-1] if text.endswith("\x00") else text
    if entry_type == REG_DWORD:
        if len(raw) != 4:
            raise RegistryPolError("REG_DWORD with %d bytes (want 4)" % len(raw))
        return int.from_bytes(raw, "little")
    if entry_type == REG_QWORD:
        if len(raw) != 8:
            raise RegistryPolError("REG_QWORD with %d bytes (want 8)" % len(raw))
        return int.from_bytes(raw, "little")
    if entry_type == REG_MULTI_SZ:
        text = raw.decode("utf-16-le", "replace")
        parts = text.split("\x00")
        while parts and parts[-1] == "":
            parts.pop()
        return parts
    return bytes(raw)


def parse_registry_pol(data):
    """Parse Registry.pol bytes into a list of entry dicts.

    Raises RegistryPolError on a bad signature/version or a truncated
    entry. Entries the parser does not understand (unknown type) are
    kept with raw bytes data so a merge never drops them.
    """
    if not isinstance(data, (bytes, bytearray)):
        raise RegistryPolError("Registry.pol data must be bytes")
    data = bytes(data)
    if len(data) < 8 or data[:4] != _HEADER:
        raise RegistryPolError("not a Registry.pol file (missing 'PReg' signature)")
    version = int.from_bytes(data[4:8], "little")
    if version != _VERSION:
        raise RegistryPolError("unsupported Registry.pol version %d (want 1)" % version)
    entries = []
    pos = 8
    n = len(data)

    def read_u16_nul_field():
        """One NUL-terminated UTF-16LE string followed by ';'."""
        nonlocal pos
        start = pos
        while pos + 1 < n:
            if data[pos:pos + 2] == b"\x00\x00":
                text = data[start:pos].decode("utf-16-le", "replace")
                pos += 2
                if data[pos:pos + 2] != b";\x00":
                    raise RegistryPolError("expected ';' after string at offset %d" % pos)
                pos += 2
                return text
            pos += 2
        raise RegistryPolError("truncated Registry.pol entry at offset %d" % start)

    def read_dword_field():
        nonlocal pos
        if pos + 4 > n:
            raise RegistryPolError("truncated DWORD field at offset %d" % pos)
        val = int.from_bytes(data[pos:pos + 4], "little")
        pos += 4
        if data[pos:pos + 2] != b";\x00":
            raise RegistryPolError("expected ';' after DWORD at offset %d" % pos)
        pos += 2
        return val

    while pos < n:
        if data[pos:pos + 2] != b"[\x00":
            raise RegistryPolError("expected '[' at offset %d, got %r" % (pos, data[pos:pos + 2]))
        pos += 2
        key = read_u16_nul_field()
        value_name = read_u16_nul_field()
        entry_type = read_dword_field()
        size = read_dword_field()
        if size < 0 or pos + size > n:
            raise RegistryPolError("entry data overruns the file (size %d at offset %d)" % (size, pos))
        raw = data[pos:pos + size]
        pos += size
        if data[pos:pos + 2] != b"]\x00":
            raise RegistryPolError("expected ']' at offset %d" % pos)
        pos += 2
        entries.append({"key": key, "value_name": value_name,
                        "type": entry_type, "data": _decode_data(entry_type, raw)})
    return entries


def build_registry_pol(entries):
    """Serialise entry dicts to Registry.pol bytes.

    parse_registry_pol(build_registry_pol(entries)) == entries for any
    entries the parser can represent (verified against the live Default
    Domain Policy file: parse -> build is byte-identical).
    """
    out = bytearray(_HEADER + _VERSION.to_bytes(4, "little"))
    for e in entries:
        try:
            key = e["key"]
            value_name = e["value_name"]
            entry_type = int(e["type"])
            raw = _encode_data(entry_type, e["data"])
        except (KeyError, TypeError, ValueError) as exc:
            raise RegistryPolError("bad registry entry %r: %s" % (e, exc))
        if ";" in key or ";" in value_name:
            raise RegistryPolError("key/value_name must not contain ';'")
        out += b"[\x00"
        out += _u16(key) + b"\x00\x00;\x00"
        out += _u16(value_name) + b"\x00\x00;\x00"
        out += entry_type.to_bytes(4, "little") + b";\x00"
        out += len(raw).to_bytes(4, "little") + b";\x00"
        out += raw
        out += b"]\x00"
    return bytes(out)


def _same_value(a, b):
    return a["key"] == b["key"] and a["value_name"] == b["value_name"]


def _delete_marker(key, value_name):
    return {"key": key + _DELETE_VALUES_SUFFIX, "value_name": value_name,
            "type": REG_SZ, "data": ""}


def merge_entries(existing, set_entries, remove_entries):
    """Merge a save into parsed Registry.pol entries.

    * set_entries: entries to add/replace (same key+value_name replaces,
      otherwise appends). Setting a value removes any **DeleteValues
      marker for it — the new value wins over the old deletion.
    * remove_entries: {"key", "value_name"} dicts. The live entry is
      dropped and a **DeleteValues marker is appended (once), so
      clients that already applied the old value delete it. Removing a
      value that is not in the file still appends the marker.
    Entries the caller is not touching are preserved byte-for-byte on
    rebuild (parse -> merge -> build round-trips them unchanged).
    """
    result = list(existing or [])
    for rem in remove_entries or []:
        key, name = rem["key"], rem["value_name"]
        result = [e for e in result if not _same_value(e, {"key": key, "value_name": name})]
        result = [e for e in result
                  if not (e["key"] == key + _DELETE_VALUES_SUFFIX and e["value_name"] == name)]
        result.append(_delete_marker(key, name))
    for new in set_entries or []:
        key, name = new["key"], new["value_name"]
        result = [e for e in result if not _same_value(e, {"key": key, "value_name": name})]
        result = [e for e in result
                  if not (e["key"] == key + _DELETE_VALUES_SUFFIX and e["value_name"] == name)]
        result.append({"key": key, "value_name": name,
                       "type": int(new["type"]), "data": new["data"]})
    return result
