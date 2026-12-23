from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"
sys.path.insert(0, str(EXAMPLES))

from generate_assets import generate  # noqa: E402


@pytest.fixture(scope="session")
def assets_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    dest = tmp_path_factory.mktemp("assets")
    generate(dest)
    return dest


@pytest.fixture
def project_dir(tmp_path: Path, assets_dir: Path) -> Path:
    target = tmp_path / "assets"
    target.mkdir()
    for item in assets_dir.iterdir():
        (target / item.name).write_bytes(item.read_bytes())
    return tmp_path
