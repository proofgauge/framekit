"""No-text overlay delivery copies bytes without loading the whole video."""

from __future__ import annotations

from pathlib import Path

import pytest

from framekit import post
from framekit.errors import RenderError


def _copy(src: Path, dest: Path) -> Path:
    return post.burn_text_overlays(src, dest, titles_ass=None, subtitles_ass=None, fontsdir=None)


def _stage_absent(root: Path) -> None:
    assert not list(root.glob(".framekit-*"))


@pytest.mark.parametrize("existing", [False, True])
def test_no_text_copy_is_bounded_and_preserves_source(tmp_path, monkeypatch, existing):
    src, dest = tmp_path / "source.mp4", tmp_path / "output.mp4"
    payload = bytes(range(256)) * 10240  # More than two copy chunks.
    src.write_bytes(payload)
    if existing:
        dest.write_bytes(b"previous delivery")
    original = post.shutil.copyfileobj
    lengths = []

    def bounded_copy(reader, writer, length=0):
        lengths.append(length)
        assert 0 < length <= 1024 * 1024
        return original(reader, writer, length=length)

    def forbidden(*_args, **_kwargs):
        pytest.fail("Unexpected whole-file read, whole-file write or FFmpeg process")

    monkeypatch.setattr(post.shutil, "copyfileobj", bounded_copy)
    monkeypatch.setattr(post, "run_command", forbidden)
    with monkeypatch.context() as patch:
        patch.setattr(Path, "read_bytes", forbidden)
        patch.setattr(Path, "write_bytes", forbidden)
        assert _copy(src, dest) == dest
    assert lengths == [1024 * 1024]
    assert src.read_bytes() == dest.read_bytes() == payload
    _stage_absent(tmp_path)


def test_interrupted_copy_preserves_previous_delivery(tmp_path, monkeypatch):
    src, dest = tmp_path / "source.mp4", tmp_path / "output.mp4"
    src.write_bytes(b"new render")
    dest.write_bytes(b"previous delivery")

    def interrupted(reader, writer, length):
        writer.write(reader.read(4))
        raise OSError("mock disk failure")

    monkeypatch.setattr(post.shutil, "copyfileobj", interrupted)
    with pytest.raises(RenderError, match="Could not copy render"):
        _copy(src, dest)
    assert src.read_bytes() == b"new render"
    assert dest.read_bytes() == b"previous delivery"
    _stage_absent(tmp_path)


def test_locked_destination_preserves_previous_delivery(tmp_path, monkeypatch):
    src, dest = tmp_path / "source.mp4", tmp_path / "output.mp4"
    src.write_bytes(b"new render")
    dest.write_bytes(b"previous delivery")
    attempts = []

    def locked(stage, destination):
        attempts.append((stage, destination))
        assert stage.read_bytes() == b"new render"
        assert dest.read_bytes() == b"previous delivery"
        raise PermissionError("mock destination locked")

    monkeypatch.setattr(Path, "replace", locked)
    with pytest.raises(RenderError, match="Could not publish render"):
        _copy(src, dest)
    assert len(attempts) == 1 and attempts[0][1] == dest
    assert src.read_bytes() == b"new render"
    assert dest.read_bytes() == b"previous delivery"
    _stage_absent(tmp_path)


@pytest.mark.parametrize("alias", ["same", "hardlink", "symlink"])
def test_same_file_alias_is_a_noop(tmp_path, monkeypatch, alias):
    src = tmp_path / "source.mp4"
    src.write_bytes(b"original render")
    dest = src if alias == "same" else tmp_path / "alias.mp4"
    try:
        if alias == "hardlink":
            dest.hardlink_to(src)
        elif alias == "symlink":
            dest.symlink_to(src)
    except OSError:
        pytest.skip("File links are not supported in this test filesystem")
    before = src.stat()

    def forbidden(*_args, **_kwargs):
        pytest.fail("Same-file alias must not be rewritten")

    monkeypatch.setattr(post.shutil, "copyfileobj", forbidden)
    monkeypatch.setattr(Path, "replace", forbidden)
    assert _copy(src, dest) == dest
    assert src.samefile(dest)
    assert src.read_bytes() == dest.read_bytes() == b"original render"
    assert src.stat().st_mtime_ns == before.st_mtime_ns
    assert dest.is_symlink() == (alias == "symlink")
    _stage_absent(tmp_path)


@pytest.mark.parametrize("dangling", [False, True])
def test_unrelated_output_symlink_is_not_followed(tmp_path, dangling):
    src, other, dest = (tmp_path / name for name in ("source.mp4", "other.mp4", "alias.mp4"))
    src.write_bytes(b"new render")
    if not dangling:
        other.write_bytes(b"unrelated delivery")
    try:
        dest.symlink_to(other)
    except OSError:
        pytest.skip("Symlinks are not supported in this test filesystem")
    with pytest.raises(RenderError, match="symlink"):
        _copy(src, dest)
    assert dest.is_symlink() and dest.readlink() == other
    assert src.read_bytes() == b"new render"
    if dangling:
        assert not other.exists()
    else:
        assert other.read_bytes() == b"unrelated delivery"
    _stage_absent(tmp_path)


def test_unrelated_hardlink_target_is_preserved(tmp_path):
    src, other, dest = (tmp_path / name for name in ("source.mp4", "other.mp4", "alias.mp4"))
    src.write_bytes(b"new render")
    other.write_bytes(b"unrelated delivery")
    try:
        dest.hardlink_to(other)
    except OSError:
        pytest.skip("Hard links are not supported in this test filesystem")
    _copy(src, dest)
    assert dest.read_bytes() == b"new render"
    assert src.read_bytes() == b"new render"
    assert other.read_bytes() == b"unrelated delivery"
    assert not dest.samefile(other)
    _stage_absent(tmp_path)


@pytest.mark.parametrize("missing", [False, True])
def test_missing_or_empty_source_does_not_replace_delivery(tmp_path, missing):
    src, dest = tmp_path / "source.mp4", tmp_path / "output.mp4"
    if not missing:
        src.write_bytes(b"")
    dest.write_bytes(b"previous delivery")
    with pytest.raises(RenderError):
        _copy(src, dest)
    assert dest.read_bytes() == b"previous delivery"
    assert src.exists() == (not missing)
    _stage_absent(tmp_path)
