"""Shared destination validation and staged publishing for render operations."""

from __future__ import annotations

import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from framekit.errors import RenderError


def check_output_target(output: Path, inputs: list[Path]) -> None:
    """A final render may replace an old delivery, never a declared source."""
    try:
        if output.is_symlink() or (output.exists() and not output.is_file()):
            raise RenderError("Render output must be a regular file, not a symlink or directory")
        resolved = output.resolve()
        for source in inputs:
            if resolved == source.resolve() or (
                output.exists() and source.exists() and output.samefile(source)
            ):
                raise RenderError(f"Render output would overwrite an input: {output}")
    except (OSError, RuntimeError, ValueError) as exc:
        raise RenderError("Could not verify that the render output is separate from its inputs") from exc


def require_output(path: Path) -> None:
    if path.is_symlink() or not path.is_file() or path.stat().st_size == 0:
        raise RenderError(f"Render produced no output: {path}")


@contextmanager
def staged_delivery(output: Path, inputs: list[Path]) -> Iterator[tuple[Path, Path]]:
    """Yield a private work directory and publish its result only on success."""
    check_output_target(output, inputs)
    output.parent.mkdir(parents=True, exist_ok=True)
    # Keep the stage on the destination filesystem for replacement by rename.
    with tempfile.TemporaryDirectory(prefix=".framekit-", dir=output.parent.resolve()) as temporary:
        work_dir = Path(temporary)
        final_stage = work_dir / f"result{output.suffix}"
        yield work_dir, final_stage
        require_output(final_stage)
        check_output_target(output, inputs)
        try:
            final_stage.replace(output)
        except OSError as exc:
            raise RenderError(f"Could not publish render to {output}") from exc
