"""Escritor DDS sin comprimir (B8G8R8A8) con cadena de mipmaps. Suficiente para F0; más adelante BC1/BC3."""
from __future__ import annotations

import struct

import numpy as np


def _mips(img):
    out = [img]
    while img.shape[0] > 1 or img.shape[1] > 1:
        h, w = max(1, img.shape[0] // 2), max(1, img.shape[1] // 2)
        a = img[: h * 2, : w * 2].astype(np.float32) if img.shape[0] > 1 and img.shape[1] > 1 else img.astype(np.float32)
        if img.shape[0] > 1 and img.shape[1] > 1:
            a = a.reshape(h, 2, w, 2, 4).mean((1, 3))
        elif img.shape[0] > 1:
            a = a.reshape(h, 2, 1, 4).mean(1)
        else:
            a = a.reshape(1, w, 2, 4).mean(2)
        img = np.clip(a + 0.5, 0, 255).astype(np.uint8)
        out.append(img)
    return out


def _sharp_alpha(levels, ref=0.5, r=16):
    """Alfa de todo o nada (0 / 255) en cada nivel, conservando en cada zona de r x r px la fracción cubierta del
    nivel 0: con el promedio de los mipmaps la copa se aclara y se vuelve translúcida al alejarse, y los valores
    intermedios salen semitransparentes con el antialiasing (alpha to coverage)."""
    cov = (levels[0][..., 3] > ref * 255).astype(np.float32)
    out = []
    for m in levels:
        m = m.copy(); h, w = m.shape[:2]
        f = cov.shape[0] // h
        tgt = cov[: h * f, : w * f].reshape(h, f, w, f).mean((1, 3)) if f > 1 else cov
        rr = min(r, h, w)
        a = m[..., 3].astype(np.float32).reshape(h // rr, rr, w // rr, rr).transpose(0, 2, 1, 3).reshape(h // rr, w // rr, -1)
        n = a.shape[-1]
        k = np.round(tgt.reshape(h // rr, rr, w // rr, rr).transpose(0, 2, 1, 3).reshape(h // rr, w // rr, -1).sum(-1))
        k = np.clip(k, 0, n).astype(int)                    # píxeles que deben quedar opacos en cada zona
        o = np.argsort(-(a + np.random.default_rng(0).uniform(0, 1e-3, a.shape)), -1)
        keep = np.zeros_like(a, bool)
        np.put_along_axis(keep, o, np.arange(n)[None, None, :] < k[..., None], -1)
        m[..., 3] = (keep.reshape(h // rr, w // rr, rr, rr).transpose(0, 2, 1, 3).reshape(h, w) * 255).astype(np.uint8)
        out.append(m)
    return out


def encode_bc(img: np.ndarray, fmt: str = "DXT1", sharp_alpha: float | None = None) -> bytes:
    """DDS comprimido (DXT1 = BC1 sin alfa, DXT5 = BC3 con alfa) con cadena de mipmaps hasta 4x4.
    img: (alto, ancho, 3|4) uint8, fila 0 = arriba. Usa Pillow para comprimir cada nivel.
    sharp_alpha = umbral (0-1): alfa de todo o nada que conserva la parte cubierta en los mipmaps (árboles)."""
    import io
    from PIL import Image
    img = np.ascontiguousarray(img, np.uint8)
    if img.shape[2] == 3:
        img = np.dstack([img, np.full(img.shape[:2], 255, np.uint8)])
    levels = [m for m in _mips(img) if m.shape[0] >= 4 and m.shape[1] >= 4]
    if sharp_alpha is not None:
        levels = _sharp_alpha(levels, sharp_alpha)
    mode = "RGB" if fmt == "DXT1" else "RGBA"
    blobs = []
    for m in levels:
        b = io.BytesIO()
        Image.fromarray(m[..., :3] if mode == "RGB" else m, mode).save(b, "DDS", pixel_format=fmt)
        blobs.append(b.getvalue())
    head = bytearray(blobs[0][:128])
    flags = struct.unpack_from("<I", head, 8)[0] | 0x20000          # MIPMAPCOUNT
    struct.pack_into("<I", head, 8, flags)
    struct.pack_into("<I", head, 28, len(levels))                    # dwMipMapCount
    struct.pack_into("<I", head, 108, 0x1000 | 0x400000 | 0x8)       # caps: TEXTURE | MIPMAP | COMPLEX
    return bytes(head) + b"".join(bl[128:] for bl in blobs)


def encode(rgba: np.ndarray) -> bytes:
    """rgba: (alto, ancho, 4) uint8, fila 0 = arriba (v = 0)."""
    rgba = np.ascontiguousarray(rgba, np.uint8)
    h, w = rgba.shape[:2]
    mips = _mips(rgba)
    flags = 0x1 | 0x2 | 0x4 | 0x1000 | 0x20000 | 0x8  # CAPS|HEIGHT|WIDTH|PIXELFORMAT|MIPMAPCOUNT|PITCH
    pf = struct.pack("<II4sIIIII", 32, 0x41, b"\0\0\0\0", 32, 0x00FF0000, 0x0000FF00, 0x000000FF, 0xFF000000)
    caps = 0x1000 | 0x400000 | 0x8  # TEXTURE | MIPMAP | COMPLEX
    hdr = struct.pack("<4sIIIIIII", b"DDS ", 124, flags, h, w, w * 4, 0, len(mips))
    hdr += b"\0" * 44 + pf + struct.pack("<IIIII", caps, 0, 0, 0, 0)
    body = b"".join(m[..., [2, 1, 0, 3]].tobytes() for m in mips)  # RGBA -> BGRA
    return hdr + body
