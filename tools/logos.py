#!/usr/bin/env python3
"""The logo a channel keeps on its picture, and whether two streams show the same one.

What stays while the programme moves is the logo: the edges found at the same place, in the same direction, on every picture
of a stream, in one of the four corners. Two streams of one channel show the same edges. Measured on 2026-12-23 on 217 streams
whose channel was checked by eye: over 0.7, no pair of two different brands out of 23 000; only versions of one brand look alike
(beIN XTRA and its Spanish version, Racer Select and Racer Brasil). So a logo only confirms the name a stream already has, it
never gives one. More than half of the pairs of one channel pass; the others (a pale or animated logo) wait for another proof.

Needs numpy and Pillow; without them, nothing is recognised this way and nothing else changes.
"""
import itertools
from pathlib import Path

try:
    import numpy as np
    from PIL import Image
except ImportError:
    np = None

SIZE, CORNER = (480, 270), (150, 80)
SAME = 0.7
LEFT, TOP = SIZE[0] - CORNER[0], SIZE[1] - CORNER[1]
CORNERS = ((0, 0), (LEFT, 0), (0, TOP), (LEFT, TOP))


def logo(pictures):
    """The still edges of each corner of three pictures or more, as an array (4, 2, 80, 150); None when the picture does not
    move (everything is still) or no corner holds a logo."""
    if np is None or len(pictures) < 3:
        return None
    grey = [np.asarray(Image.open(p).convert("L").resize(SIZE, Image.BILINEAR), dtype=float) for p in pictures]
    if min(np.abs(a[::5, ::5] - b[::5, ::5]).mean() for a, b in itertools.combinations(grey, 2)) < 4:
        return None
    gx, gy = np.zeros((len(grey), *grey[0].shape)), np.zeros((len(grey), *grey[0].shape))
    for n, a in enumerate(grey):
        gx[n, :, 1:-1], gy[n, 1:-1] = a[:, 2:] - a[:, :-2], a[2:] - a[:-2]
    strength, mx, my = np.hypot(gx, gy), gx.mean(0), gy.mean(0)
    still = (strength.min(0) > 12) & (np.hypot(mx, my) > 0.8 * strength.mean(0))
    still[:, still.mean(0) > 0.3] = False  # black bars and frames: a line across the picture is no logo
    still[still.mean(1) > 0.3] = False
    out = np.zeros((4, 2, CORNER[1], CORNER[0]), dtype=np.float32)
    for n, (x, y) in enumerate(CORNERS):
        k = still[y:y + CORNER[1], x:x + CORNER[0]]
        if k.sum() >= 150 and k.any(1).sum() >= 8 and k.any(0).sum() >= 15:
            out[n] = np.where(k, mx[y:y + CORNER[1], x:x + CORNER[0]], 0), np.where(k, my[y:y + CORNER[1], x:x + CORNER[0]], 0)
    return out if out.any() else None


def alike(a, b, shift=4):
    """0 to 1: how much two logos are one, in the corner where both have something, a few points apart at most."""
    best = 0.0
    for p, q in zip(a, b):
        size = float(np.sqrt((p ** 2).sum() * (q ** 2).sum()))
        if size:
            for dy, dx in itertools.product(range(-shift, shift + 1), repeat=2):
                best = max(best, float((p * np.roll(q, (dy, dx), (1, 2))).sum()) / size)
    return best


def save(path, found):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(path, found.astype(np.int16))


def load(path):
    with np.load(path) as f:
        return f["arr_0"].astype(np.float32)
