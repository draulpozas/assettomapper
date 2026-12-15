"""Download the shared assets listed in assets.json into assets/ (resumable, checked by hash).

    python tools/fetch_assets.py                      textures + required packs (what a build needs)
    python tools/fetch_assets.py --pack sprites=F     install a pack from a local zip (or URL) instead of its release url
    python tools/fetch_assets.py --procedural         also the procedural tree models (only to re-render their sprites)
    python tools/fetch_assets.py --foliage            also the leaf and bark images (only to make procedural trees again)
    python tools/fetch_assets.py --models             also the Poly Haven models (only to re-render their sprites)
    python tools/fetch_assets.py --check              only verify what is already in assets/
    python tools/fetch_assets.py --quick              only say if something a build needs is missing (no hashing; fast)
    python tools/fetch_assets.py --make-packs DIR     (maintainers) zip assets/sprites and assets/procedural into DIR
                                                      and write their sha256 into assets.json

What goes where (all CC0 1.0):
    assets/cc0/<id>/<id>_<res>-JPG_Color.jpg   ambientCG textures (only the colour map is used by the build)
    assets/sprites/                            tree sprites (pack made by this project from the models below)
    assets/procedural/                         procedural trees of tools/proc_trees.py (optional pack)
    assets/polyhaven/<id>/                     Poly Haven tree models, glTF 1k (optional)
    assets/foliage/<id>/                       leaves (ambientCG) and barks (ambientCG, Poly Haven) (optional)
--dest DIR uses another assets folder. Interrupted downloads resume from the .part file.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

import netsetup  # noqa: F401  (HTTPS roots of certifi; see netsetup.py)

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "assets.json"
UA = {"User-Agent": "AssettoMapper-fetch_assets/1.0"}
PACK_MARK = ".pack.json"          # written inside each installed pack folder: zip hash and file hashes
ZIP_DATE = (2026, 1, 1, 0, 0, 0)  # fixed timestamp: the same files always give the same zip


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def download(url: str, dest: Path, md5: str | None = None) -> Path:
    """Download url to dest, resuming dest.part if a previous run was interrupted."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    have = part.stat().st_size if part.exists() else 0
    req = urllib.request.Request(url, headers=dict(UA, **({"Range": f"bytes={have}-"} if have else {})))
    try:
        r = urllib.request.urlopen(req, timeout=120)
    except urllib.error.HTTPError as e:
        if e.code != 416 or not have:
            raise
        r = None                                   # the .part is already the whole file: the last run stopped before renaming it
    if r is not None:
        with r:
            if have and r.status != 206:           # the server ignored the range: start again
                have = 0
            total = have + int(r.headers.get("Content-Length") or 0)
            with open(part, "ab" if have else "wb") as f:
                done = have
                while True:
                    b = r.read(1 << 20)
                    if not b:
                        break
                    f.write(b); done += len(b)
                    if total:
                        print(f"\r  {dest.name}: {done / 1e6:.1f} / {total / 1e6:.1f} MB", end="", flush=True)
    print()
    if md5 and hashlib.md5(part.read_bytes()).hexdigest() != md5:
        part.unlink()
        raise RuntimeError(f"{url}: md5 does not match (download again)")
    part.replace(dest)
    return dest


# ------------------------------------------------------------------------------------------------ textures
def textures(man: dict, assets: Path, check: bool) -> list[str]:
    errs = []
    src = man["textures_source"]
    for t in man["textures"]:
        out = assets / "cc0" / t["id"] / t["file"]
        if out.exists() and sha256(out) == t["sha256"]:
            print(f"ok      cc0/{t['id']}/{t['file']}")
            continue
        if check:
            errs.append(f"cc0/{t['id']}/{t['file']}: " + ("wrong hash" if out.exists() else "missing"))
            continue
        url = src["url"].format(id=t["id"], res=t["res"])
        print(f"get     {url}")
        z = download(url, assets / "cc0" / t["id"] / f"{t['id']}_{t['res']}-JPG.zip")
        with zipfile.ZipFile(z) as zf:
            out.write_bytes(zf.read(t["file"]))
        z.unlink()
        if sha256(out) != t["sha256"]:
            errs.append(f"cc0/{t['id']}/{t['file']}: downloaded, but its hash is not the one in assets.json "
                        f"(ambientCG changed the file?)")
    return errs


# ------------------------------------------------------------------------------------------------- foliage
def foliage(man: dict, assets: Path, check: bool) -> list[str]:
    """Leaf and bark images of tools/proc_trees.py: some files of an ambientCG zip, or one Poly Haven texture."""
    errs = []
    for t in man["foliage"]:
        d = assets / "foliage" / t["id"]
        bad = [n for n, h in t["files"].items() if not (d / n).exists() or sha256(d / n) != h]
        if not bad:
            print(f"ok      foliage/{t['id']}")
            continue
        if check:
            errs.append(f"foliage/{t['id']}: {', '.join(bad)} missing or changed")
            continue
        print(f"get     {t['url']}")
        f = download(t["url"], d / t["url"].split("=")[-1].split("/")[-1])
        if f.suffix == ".zip":
            with zipfile.ZipFile(f) as zf:
                for n in t["files"]:
                    (d / n).write_bytes(zf.read(n))
            f.unlink()
        errs += [f"foliage/{t['id']}/{n}: downloaded, but its hash is not the one in assets.json"
                 for n, h in t["files"].items() if sha256(d / n) != h]
    return errs


# --------------------------------------------------------------------------------------------------- packs
def install_pack(p: dict, src: str, assets: Path, check: bool) -> list[str]:
    dest = assets / p["dest"]
    mark = dest / PACK_MARK
    info = None
    if mark.exists():
        # A .pack.json that is not ours (e.g. the zip's own list, left by unzipping it by hand) counts as "not installed".
        try:
            info = json.loads(mark.read_text(encoding="utf-8"))
        except ValueError:
            info = None
        if not (isinstance(info, dict) and isinstance(info.get("files"), dict) and "sha256" in info):
            info = None
    if info:
        bad = [n for n, h in info["files"].items() if not (dest / n).exists() or sha256(dest / n) != h]
        if not bad and (not p["sha256"] or info["sha256"] == p["sha256"]):
            print(f"ok      {p['dest']}/ (pack {p['name']}, {len(info['files'])} files)")
            return []
        if check:
            return [f"{p['dest']}/: " + (f"{len(bad)} files missing or changed" if bad else "older pack")]
    elif check:
        n = sum(1 for f in dest.rglob("*") if f.is_file()) if dest.exists() else 0
        return [f"{p['dest']}/: no pack installed" + (f" ({n} files of unknown origin)" if n else "")]
    if not src:
        return [f"pack '{p['name']}' has no url yet in assets.json: pass --pack {p['name']}=<file.zip or url>"]
    if src.startswith(("http://", "https://")):
        print(f"get     {src}")
        zpath = download(src, assets / f"{p['name']}.zip")
    else:
        zpath = Path(src)
    h = sha256(zpath)
    if p["sha256"] and h != p["sha256"]:
        return [f"pack '{p['name']}': {zpath} has sha256 {h}, assets.json expects {p['sha256']}"]
    print(f"unzip   {zpath} -> {p['dest']}/")
    files = {}
    with zipfile.ZipFile(zpath) as zf:
        listing = json.loads(zf.read(PACK_MARK)) if PACK_MARK in zf.namelist() else None
        for n in zf.namelist():
            if n == PACK_MARK or n.endswith("/"):
                continue
            out = dest / n
            if not out.resolve().is_relative_to(dest.resolve()):
                raise RuntimeError(f"{zpath}: unsafe path {n}")
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(zf.read(n))
            files[n] = sha256(out)
    if listing and listing != files:
        return [f"pack '{p['name']}': extracted files do not match the pack's own list"]
    mark.write_text(json.dumps(dict(name=p["name"], sha256=h, files=files), indent=1), encoding="utf-8")
    if zpath.parent == assets:
        zpath.unlink()
    return []


def packed_bytes(f: Path) -> bytes:
    """A file as it goes into a pack. PNGs are recompressed without loss of anything that is seen: the colour of the fully
    transparent pixels becomes black (the atlas fills it again from the visible ones) and the deflate is the strongest."""
    data = f.read_bytes()
    if f.suffix.lower() != ".png":
        return data
    import io

    import numpy as np
    from PIL import Image
    im = Image.open(io.BytesIO(data))
    if im.mode not in ("RGB", "RGBA", "L"):
        return data
    a = np.array(im)
    if im.mode == "RGBA":
        a[a[..., 3] == 0, :3] = 0
    buf = io.BytesIO()
    Image.fromarray(a, im.mode).save(buf, "PNG", optimize=True)
    return min(data, buf.getvalue(), key=len)


def make_packs(man: dict, assets: Path, out: Path):
    """Deterministic zips of the pack folders (sorted names, fixed dates, PNGs recompressed) and their hash in
    assets.json."""
    from concurrent.futures import ThreadPoolExecutor
    out.mkdir(parents=True, exist_ok=True)
    for p in man["packs"]:
        src = assets / p["dest"]
        names = sorted(f.relative_to(src).as_posix() for f in src.rglob("*")
                       if f.is_file() and f.name != PACK_MARK and not f.name.endswith((".blend1", ".part")))
        with ThreadPoolExecutor() as ex:
            data = dict(zip(names, ex.map(lambda n: packed_bytes(src / n), names)))
        files = {n: hashlib.sha256(data[n]).hexdigest() for n in names}
        z = out / f"assettomapper-{p['name']}.zip"
        with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
            for n in names:
                zi = zipfile.ZipInfo(n, ZIP_DATE); zi.compress_type = zipfile.ZIP_DEFLATED
                zi.external_attr = 0o644 << 16
                zf.writestr(zi, data[n])
            zi = zipfile.ZipInfo(PACK_MARK, ZIP_DATE); zi.compress_type = zipfile.ZIP_DEFLATED
            zi.external_attr = 0o644 << 16
            zf.writestr(zi, json.dumps(files, indent=1))
        p["sha256"] = sha256(z)
        print(f"{z}: {len(names)} files, {z.stat().st_size / 1e6:.1f} MB, sha256 {p['sha256']}")
    MANIFEST.write_text(json.dumps(man, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"sha256 written to {MANIFEST} (set each pack's url when the zips are published)")


# -------------------------------------------------------------------------------------------------- models
def models(man: dict, assets: Path, check: bool) -> list[str]:
    errs = []
    src = man["models_source"]
    for mid in man["models"]:
        d = assets / "polyhaven" / mid
        if check:
            if not (d / f"{mid}.gltf").exists():
                errs.append(f"polyhaven/{mid}: missing")
            continue
        with urllib.request.urlopen(urllib.request.Request(src["api"].format(id=mid), headers=UA), timeout=60) as r:
            info = json.load(r)
        g = info["gltf"][src["res"]]["gltf"]
        todo = [(f"{mid}.gltf", g)] + list((g.get("include") or g.get("includes") or {}).items())
        for rel, f in todo:
            out = d / rel
            if out.exists() and hashlib.md5(out.read_bytes()).hexdigest() == f.get("md5"):
                continue
            print(f"get     {f['url']}")
            download(f["url"], out, f.get("md5"))
        print(f"ok      polyhaven/{mid}")
    return errs


def quick(man: dict, assets: Path) -> list[str]:
    """What a build needs and is not there: the textures and the required packs. No hashes, so it takes no time."""
    errs = [f"cc0/{t['id']}/{t['file']}: missing" for t in man["textures"]
            if not (assets / "cc0" / t["id"] / t["file"]).exists()]
    for p in man["packs"]:
        d = assets / p["dest"]
        if p["required"] and not (d.exists() and any(f.is_file() and f.name != PACK_MARK for f in d.rglob("*"))):
            errs.append(f"{p['dest']}/: no pack installed")
    return errs


def explain(e: Exception) -> str:
    """One line for a failed download, with the usual cause of a certificate error."""
    msg = f"{type(e).__name__}: {e}"
    if "CERTIFICATE_VERIFY_FAILED" in msg:
        msg += ("\n  Python does not trust the certificate of that site. Usually an antivirus or proxy that scans HTTPS, or "
                "a Windows without its root certificates: open the site in Edge/Chrome once, or run Windows Update, "
                "and try again (docs/troubleshooting.md).")
    return msg


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--dest", type=Path, default=ROOT / "assets", help="assets folder (default: assets/ of the repo)")
    ap.add_argument("--pack", action="append", default=[], metavar="NAME=ZIP_OR_URL")
    ap.add_argument("--procedural", action="store_true", help="also the procedural tree models pack")
    ap.add_argument("--foliage", action="store_true", help="also the leaf and bark images of the procedural trees")
    ap.add_argument("--models", action="store_true", help="also the Poly Haven models (to re-render sprites)")
    ap.add_argument("--check", action="store_true", help="only verify, download nothing")
    ap.add_argument("--quick", action="store_true", help="only list what a build needs and is missing (no hashing)")
    ap.add_argument("--make-packs", type=Path, metavar="DIR", help="build the pack zips from assets/ into DIR")
    a = ap.parse_args()
    man = json.loads(MANIFEST.read_text(encoding="utf-8"))
    assets = a.dest.resolve()
    if a.make_packs:
        make_packs(man, assets, a.make_packs)
        return
    if a.quick:
        errs = quick(man, assets)
        if errs:
            print("\n".join(errs))
            sys.exit(1)
        print("assets present")
        return
    srcs = dict(s.split("=", 1) for s in a.pack)
    errs = []
    steps = [lambda: textures(man, assets, a.check)]
    steps += [lambda p=p: install_pack(p, srcs.get(p["name"], p["url"]), assets, a.check)
              for p in man["packs"] if p["required"] or a.procedural or p["name"] in srcs]
    if a.foliage:
        steps.append(lambda: foliage(man, assets, a.check))
    if a.models:
        steps.append(lambda: models(man, assets, a.check))
    for step in steps:                      # a failed download is reported, and the next group still runs
        try:
            errs += step()
        except (OSError, zipfile.BadZipFile, RuntimeError) as e:      # URLError and HTTPError are OSError
            errs.append(explain(e))
    if errs:
        print("\nproblems:\n  " + "\n  ".join(errs))
        sys.exit(1)
    print("\nassets complete" if not a.check else "\nassets verified")


if __name__ == "__main__":
    main()
