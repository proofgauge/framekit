"""Run the dependency-free offline previewer harness when Node is available."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest


def test_offline_previewer_javascript(capfd: pytest.CaptureFixture[str]) -> None:
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js is not on PATH; offline previewer JavaScript checks require Node.js 18+")
    suite = Path(__file__).resolve().with_name("preview_timeline.test.cjs")
    # Keep the Node TAP report visible in pytest/CI logs, including test counts.
    with capfd.disabled():
        result = subprocess.run([node, "--test", str(suite)], check=False, timeout=60)
    assert result.returncode == 0, "Offline previewer JavaScript regression failed"
