"""K-means dominant color extraction from a PNG screenshot."""
from __future__ import annotations

from io import BytesIO

import numpy as np
from PIL import Image
from sklearn.cluster import KMeans


def sample_palette(png_bytes: bytes, *, k: int = 5) -> list[str]:
    """Return up to k dominant hex colors, ordered by cluster size desc."""
    img = Image.open(BytesIO(png_bytes)).convert("RGB")
    img.thumbnail((256, 256))  # cheap downsample — keep dominant signal, drop pixel cost
    pixels = np.asarray(img).reshape(-1, 3).astype(float)
    if len(pixels) == 0:
        return []
    actual_k = min(k, len(pixels))
    km = KMeans(n_clusters=actual_k, n_init=4, random_state=0).fit(pixels)
    counts = np.bincount(km.labels_)
    order = np.argsort(-counts)
    centers = km.cluster_centers_[order]
    hexes = [
        "#{:02x}{:02x}{:02x}".format(int(r), int(g), int(b))
        for r, g, b in centers
    ]
    # Pad to exactly k entries when KMeans converges to fewer unique clusters
    # (e.g., solid-color images where all pixels are identical).
    while len(hexes) < k:
        hexes.append(hexes[-1])
    return hexes
