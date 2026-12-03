#!/usr/bin/env python3
"""Enterprise One remote agent — runs on the company PC being supported.

The IT admin creates a remote session in Enterprise One (password step-up,
15-minute ticket). This agent, run on the target PC with that ticket, streams
the screen to the portal and executes viewer input (control tickets only).

Real screen capture needs:  pip install mss Pillow
Real mouse/keyboard needs: pip install pynput
Without them the agent still runs in --demo mode (synthetic test pattern),
which is how the relay is tested without a real desktop.

Frames are sent to the portal only, never written to disk. Input is only
executed for tickets the portal marked as control tickets held by a
Remote Controller — the portal enforces that, not this script.
"""
import argparse, io, json, struct, sys, time, urllib.request, urllib.error, zlib

def png_bytes(w, h, rgb):
    """Minimal pure-stdlib PNG encoder (one solid colour + a moving bar)."""
    def chunk(typ, data):
        c = struct.pack(">I", len(data)) + typ + data
        return c + struct.pack(">I", zlib.crc32(typ + data) & 0xffffffff)
    raw = b""
    for y in range(h):
        row = bytearray()
        for x in range(w):
            bar = 1 if abs(x - (int(time.time() * 60) % w)) < 8 else 0
            row += bytes((rgb[0] + bar * 40, rgb[1], rgb[2])) if y % 2 == 0 else bytes(rgb)
        raw += b"\x00" + bytes(row)
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))

def capture(demo):
    """Return (bytes, content_type) for one screen frame."""
    if not demo:
        try:
            import mss
            from PIL import Image
            with mss.mss() as sct:
                shot = sct.grab(sct.monitors[1])
                img = Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
                buf = io.BytesIO(); img.save(buf, "JPEG", quality=70)
                return buf.getvalue(), "image/jpeg"
        except Exception:
            pass
        try:
            from PIL import ImageGrab
            buf = io.BytesIO(); ImageGrab.grab().save(buf, "JPEG", quality=70)
            return buf.getvalue(), "image/jpeg"
        except Exception:
            pass
    return png_bytes(320, 180, (37, 99, 235)), "image/png"

def post(portal, path, ticket, data, ctype):
    req = urllib.request.Request(portal + path, data=data,
                                 headers={"X-Remote-Ticket": ticket, "Content-Type": ctype},
                                 method="POST")
    with urllib.request.urlopen(req, timeout=10) as r:
        return r.read()

def poll_input(portal, session, ticket):
    req = urllib.request.Request(portal + "/api/v1/remote-sessions/" + session + "/input",
                                 headers={"X-Remote-Ticket": ticket})
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.loads(r.read() or b"{}").get("events", [])

def execute(ev):
    """Execute one viewer input event on this PC (best effort)."""
    try:
        from pynput.mouse import Controller as Mouse, Button
        from pynput.keyboard import Controller as Keyboard, Key
        if ev["type"] == "mouse":
            import subprocess
            m = Mouse()
            try:
                import tkinter
                w, h = tkinter.Tk().winfo_screenwidth(), tkinter.Tk().winfo_screenheight()
            except Exception:
                w, h = 1920, 1080
            m.position = (int(ev["x"] * w), int(ev["y"] * h))
            if ev["action"] == "click":
                m.click(Button.left, 1)
            elif ev["action"] == "rightclick":
                m.click(Button.right, 1)
        elif ev["type"] == "key":
            k = Keyboard()
            special = {"Enter": Key.enter, "Backspace": Key.backspace, "Tab": Key.tab,
                       "Escape": Key.esc, "Delete": Key.delete, "ArrowUp": Key.up,
                       "ArrowDown": Key.down, "ArrowLeft": Key.left, "ArrowRight": Key.right}
            k.press(special.get(ev["key"], ev["key"]))
            k.release(special.get(ev["key"], ev["key"]))
    except Exception as e:
        print("input not executed (pynput missing?):", e, flush=True)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--portal", default="https://enterprise.blackgrass.xyz")
    ap.add_argument("--session", required=True)
    ap.add_argument("--ticket", required=True)
    ap.add_argument("--interval", type=float, default=0.8)
    ap.add_argument("--demo", action="store_true", help="synthetic test pattern instead of the real screen")
    a = ap.parse_args()
    print("Enterprise One remote agent: streaming to", a.portal, flush=True)
    while True:
        try:
            data, ctype = capture(a.demo)
            post(a.portal, "/api/v1/remote-sessions/" + a.session + "/frame", a.ticket, data, ctype)
        except urllib.error.HTTPError as e:
            print("frame rejected:", e.code, "(ticket expired or session ended — stopping)"); return
        except Exception as e:
            print("frame error:", e, flush=True)
        try:
            for ev in poll_input(a.portal, a.session, a.ticket):
                execute(ev)
        except urllib.error.HTTPError as e:
            print("input poll rejected:", e.code, "(ticket expired or session ended — stopping)"); return
        except Exception as e:
            print("input poll error:", e, flush=True)
        time.sleep(a.interval)

if __name__ == "__main__":
    main()
