"""Font discovery for titles and burned-in subtitles."""

from __future__ import annotations

import os
from pathlib import Path

# Prefer Japanese-capable faces, then widely available Latin fonts.
_CANDIDATE_FONTS = [
    "NotoSansJP-Regular.otf",
    "NotoSansJP-Regular.ttf",
    "NotoSansCJKjp-Regular.otf",
    "NotoSansCJK-Regular.ttc",
    "NotoSansCJKjp-Regular.ttc",
    "NotoSansCJK-Regular.otf",
    "wqy-microhei.ttc",
    "WenQuanYiMicroHei.ttf",
    "DejaVuSans.ttf",
    "LiberationSans-Regular.ttf",
    "FreeSans.ttf",
    "Arial.ttf",
    "segoeui.ttf",
    "Hiragino Sans GB.ttc",
    "Yu Gothic.ttf",
    "msgothic.ttc",
]

_SEARCH_DIRS = [
    Path("/usr/share/fonts"),
    Path("/usr/local/share/fonts"),
    Path.home() / ".fonts",
    Path.home() / ".local/share/fonts",
    Path("/Library/Fonts"),
    Path("/System/Library/Fonts"),
    Path("/System/Library/Fonts/Supplemental"),
    Path("C:/Windows/Fonts"),
]


def _iter_font_files() -> list[Path]:
    found: list[Path] = []
    extra = os.environ.get("FRAMEKIT_FONT_DIR")
    roots = list(_SEARCH_DIRS)
    if extra:
        roots.insert(0, Path(extra))
    for root in roots:
        if not root.exists():
            continue
        try:
            for path in root.rglob("*"):
                if path.suffix.lower() in {".ttf", ".otf", ".ttc", ".otc"}:
                    found.append(path)
        except OSError:
            continue
    return found


def find_font(preferred: str | None = None) -> Path | None:
    """Return a usable font file path, preferring Japanese coverage."""
    if preferred:
        candidate = Path(preferred)
        if candidate.exists():
            return candidate
    files = _iter_font_files()
    by_name = {path.name.lower(): path for path in files}
    if preferred:
        hit = by_name.get(Path(preferred).name.lower())
        if hit:
            return hit
    for name in _CANDIDATE_FONTS:
        hit = by_name.get(name.lower())
        if hit:
            return hit
    # Last resort: any font that looks like Noto Sans CJK / JP.
    for path in files:
        lowered = path.name.lower()
        if "notosansjp" in lowered or "notosanscjk" in lowered or "cjk" in lowered:
            return path
    return files[0] if files else None


def font_family_name(path: Path | None) -> str:
    if path is None:
        return "Sans"
    stem = path.stem
    mapping = {
        "NotoSansJP-Regular": "Noto Sans JP",
        "NotoSansCJKjp-Regular": "Noto Sans CJK JP",
        "NotoSansCJK-Regular": "Noto Sans CJK JP",
        "wqy-microhei": "WenQuanYi Micro Hei",
        "DejaVuSans": "DejaVu Sans",
        "LiberationSans-Regular": "Liberation Sans",
    }
    return mapping.get(stem, stem.replace("-", " "))
