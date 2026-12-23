"""Masterwork-inspired pigment palettes for CPU art-history looks.

Colors are original numeric studies of well-known material families
(Caravaggio chiaroscuro, fresco plaster, Byzantine gold, ukiyo-e mineral
pigments, sanguine chalk). They are not sampled from copyrighted scans.
"""

from __future__ import annotations

import numpy as np

# Each palette is an (N, 3) uint8 array in RGB.

BAROQUE = np.array(
    [
        [18, 12, 10],
        [42, 26, 18],
        [86, 42, 28],
        [138, 74, 40],
        [184, 122, 68],
        [214, 168, 112],
        [232, 206, 168],
        [244, 230, 204],
        [112, 28, 26],
        [72, 54, 36],
    ],
    dtype=np.uint8,
)

FRESCO = np.array(
    [
        [244, 234, 214],
        [232, 216, 188],
        [206, 176, 132],
        [176, 122, 82],
        [148, 78, 58],
        [122, 132, 138],
        [86, 104, 92],
        [64, 56, 48],
        [214, 196, 150],
    ],
    dtype=np.uint8,
)

BYZANTINE = np.array(
    [
        [212, 168, 58],
        [236, 206, 112],
        [248, 232, 176],
        [28, 48, 86],
        [122, 28, 48],
        [42, 86, 62],
        [244, 236, 220],
        [22, 16, 14],
        [156, 112, 42],
    ],
    dtype=np.uint8,
)

STAINED_GLASS = np.array(
    [
        [22, 48, 138],
        [168, 22, 38],
        [16, 104, 62],
        [206, 158, 28],
        [86, 38, 112],
        [232, 220, 188],
        [18, 18, 20],
        [48, 92, 156],
        [196, 86, 42],
    ],
    dtype=np.uint8,
)

SANGUINE = np.array(
    [
        [243, 232, 214],
        [214, 168, 142],
        [176, 86, 68],
        [138, 52, 42],
        [92, 34, 28],
        [58, 24, 20],
    ],
    dtype=np.uint8,
)

CHARCOAL = np.array(
    [
        [244, 240, 230],
        [196, 192, 184],
        [132, 130, 126],
        [72, 70, 68],
        [28, 28, 28],
        [12, 12, 12],
    ],
    dtype=np.uint8,
)

UKIYOE = np.array(
    [
        [243, 230, 196],
        [232, 214, 168],
        [36, 62, 112],
        [186, 52, 42],
        [206, 154, 64],
        [46, 104, 78],
        [22, 20, 18],
        [214, 196, 150],
        [92, 48, 42],
    ],
    dtype=np.uint8,
)

WATERCOLOR_PAPER = np.array([247, 241, 228], dtype=np.uint8)
LAID_PAPER = np.array([242, 232, 214], dtype=np.uint8)
DRAWING_PAPER = np.array([244, 240, 230], dtype=np.uint8)
WASHI = np.array([240, 228, 196], dtype=np.uint8)
LINEN = np.array([214, 198, 168], dtype=np.uint8)
PLASTER = np.array([232, 220, 196], dtype=np.uint8)
