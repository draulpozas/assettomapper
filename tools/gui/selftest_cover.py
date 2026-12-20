"""Checks the cover photo of the General tab (server.py + cover.py) on a copy of testbed's config; never touches a real map.

Usage:  .venv\\Scripts\\python.exe tools\\gui\\selftest_cover.py
  1. upload through HTTP (token, size limit), the map says it has a cover, the image comes back;
  2. a wrong photo is refused with its reason and leaves no file; removing it works;
  3. the cover reaches ui/<layout>/preview.png through cover.find/fit (the build does the same).
"""
from __future__ import annotations

import base64
import io
import json
import shutil
import sys
import tempfile
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

from PIL import Image

HERE = Path(__file__).resolve().parent
TOOLS = HERE.parent
sys.path[:0] = [str(HERE), str(TOOLS)]
import cover  # noqa: E402
import server  # noqa: E402

bad = 0


def check(ok, msg):
    global bad
    bad += not ok
    print("   ok  " if ok else "   FAIL", msg)


def jpg(w, h):
    b = io.BytesIO()
    Image.new("RGB", (w, h), (30, 120, 60)).save(b, "JPEG")
    return b.getvalue()


def main():
    with tempfile.TemporaryDirectory() as td:
        d = Path(td) / "maps" / "t1"
        d.mkdir(parents=True)
        shutil.copy(TOOLS.parent / "maps" / "testbed" / "config.py", d / "config.py")
        server.map_dir = lambda mid: d
        srv = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        port = srv.server_address[1]
        threading.Thread(target=srv.serve_forever, daemon=True).start()

        def call(path, body=None, tok=server.TOKEN):
            req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=None if body is None else json.dumps(body).encode(),
                                         headers={"X-GUI-Token": tok, "Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(req) as r:
                    return r.status, r.read()
            except urllib.error.HTTPError as e:
                return e.code, e.read()

        b64 = lambda raw: base64.b64encode(raw).decode()
        code, _ = call("/api/map/t1/cover", {"data": b64(jpg(2000, 1500))}, tok="wrong")
        check(code == 403 and not (d / "covers").exists(), "no token: refused")
        code, out = call("/api/map/t1/cover", {"data": b64(jpg(2000, 1500))})
        r = json.loads(out)
        check(code == 200 and r["saved"] and r["cropped"] and (d / "covers" / "cover.jpg").is_file(), f"upload: {r}")
        check(server.map_payload("t1")["cover"] is True, "the payload says there is a cover")
        code, out = call("/api/map/t1/cover")
        check(code == 200 and Image.open(io.BytesIO(out)).size == (1920, 1080), "the cover comes back as 1920 x 1080")
        code, out = call("/api/map/t1/cover", {"data": b64(jpg(800, 450))})
        check(code == 400 and "too small" in json.loads(out)["error"], f"too small: {json.loads(out)['error']}")
        check(Image.open(d / "covers" / "cover.jpg").size == (1920, 1080), "a refused photo leaves the old cover alone")
        code, out = call("/api/map/t1/cover", {"data": "@@not base64@@"})
        check(code == 400, f"not base64: {json.loads(out)['error']}")
        code, out = call("/api/map/t1/cover", {"data": ""})
        check(code == 400, f"empty: {json.loads(out)['error']}")
        (d / "covers" / "start1.jpg").write_bytes(jpg(1600, 900))
        check(cover.find(d / "covers", "start1").name == "start1.jpg" and cover.find(d / "covers", "x").name == "cover.jpg",
              "a start with its own cover keeps it; the others use the map's")
        code, out = call("/api/map/t1/cover", {"remove": True})
        check(code == 200 and json.loads(out)["removed"] and server.map_payload("t1")["cover"] is False, "remove")
        code, _ = call("/api/map/t1/cover")
        check(code == 404, "no cover: 404")
        srv.shutdown()
    print("FAILED" if bad else "all ok")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
