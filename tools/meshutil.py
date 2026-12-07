"""Utilidades de malla y textura procedural compartidas (venían de la pista de prueba F0)."""
from __future__ import annotations

import numpy as np
from scipy.ndimage import gaussian_filter


def orient_up(pos, tris):
    """Gira los triángulos cuya normal apunta hacia abajo (Y < 0)."""
    a, b, c = pos[tris[:, 0]], pos[tris[:, 1]], pos[tris[:, 2]]
    ny = np.cross(b - a, c - a)[:, 1]
    tris = tris.copy()
    flip = ny < 0
    tris[flip] = tris[flip][:, [0, 2, 1]]
    return tris


def strip_tris(n_rows, n_cols):
    """Triángulos de una rejilla n_rows x n_cols de vértices (fila a fila)."""
    i, j = np.meshgrid(np.arange(n_rows - 1), np.arange(n_cols - 1), indexing="ij")
    a = (i * n_cols + j).ravel(); b = a + 1; c = a + n_cols; d = c + 1
    return np.vstack([np.column_stack([a, c, b]), np.column_stack([b, c, d])])


def tile_noise(shape, sigmas, rng, weights=None):
    """Ruido repetible (envuelve en los bordes) suma de varias escalas."""
    acc = np.zeros(shape)
    weights = weights or [1.0] * len(sigmas)
    for sg, w in zip(sigmas, weights):
        n = gaussian_filter(rng.standard_normal(shape), sg, mode="wrap")
        acc += w * n / (n.std() + 1e-9)
    return acc / sum(weights)


def tex_grass(rng):
    n = tile_noise((512, 512), [40, 10, 2.5, 0.8], rng, [1, 0.7, 0.5, 0.4])
    m = tile_noise((512, 512), [60], rng)
    base = np.array([0.46, 0.45, 0.25]) + 0.05 * n[..., None] * np.array([1, 0.9, 0.6])
    dry = np.clip(0.5 + 0.6 * m, 0, 1)[..., None]
    col = base * (1 - 0.35 * dry) + np.array([0.62, 0.52, 0.30]) * 0.35 * dry
    col = np.clip(col, 0, 1)
    return np.dstack([col * 255, np.full((512, 512), 255)]).astype(np.uint8)
