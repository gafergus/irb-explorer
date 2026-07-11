"""Dominant-color palette extraction from a PNG screenshot.

Uses a small numpy k-means (Lloyd's algorithm) rather than scikit-learn — the
clustering here is tiny (≤6 clusters over a 256×256 downsample) and dropping
sklearn/scipy keeps the packaged app small and freeze-friendly.
"""
from __future__ import annotations

from io import BytesIO

import numpy as np
from PIL import Image


def _kmeans(pixels: np.ndarray, k: int, *, iters: int = 12, seed: int = 0):
    """Deterministic Lloyd's k-means. Returns (centers, labels)."""
    rng = np.random.default_rng(seed)
    n = len(pixels)
    if n >= k:
        centers = pixels[rng.choice(n, size=k, replace=False)].astype(float)
    else:
        centers = pixels[rng.integers(0, n, size=k)].astype(float)
    labels = np.zeros(n, dtype=int)
    for _ in range(iters):
        dists = ((pixels[:, None, :] - centers[None, :, :]) ** 2).sum(axis=2)
        labels = dists.argmin(axis=1)
        new_centers = centers.copy()
        for c in range(k):
            mask = labels == c
            if mask.any():
                new_centers[c] = pixels[mask].mean(axis=0)
        if np.allclose(new_centers, centers):
            break
        centers = new_centers
    return centers, labels


def sample_palette(png_bytes: bytes, *, k: int = 5) -> list[str]:
    """Return up to k dominant hex colors, ordered by cluster size desc."""
    img = Image.open(BytesIO(png_bytes)).convert("RGB")
    img.thumbnail((256, 256))  # cheap downsample — keep dominant signal, drop pixel cost
    pixels = np.asarray(img).reshape(-1, 3).astype(float)
    if len(pixels) == 0:
        return []
    actual_k = min(k, len(pixels))
    centers, labels = _kmeans(pixels, actual_k)
    counts = np.bincount(labels, minlength=actual_k)
    order = np.argsort(-counts)
    centers = centers[order]
    hexes = [
        f"#{int(r):02x}{int(g):02x}{int(b):02x}"
        for r, g, b in centers
    ]
    # Pad to exactly k entries when clustering yields fewer unique clusters
    # (e.g., solid-color images where all pixels are identical).
    while len(hexes) < k:
        hexes.append(hexes[-1])
    return hexes
