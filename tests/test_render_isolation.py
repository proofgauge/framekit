"""Render planning and delivery isolation with no media processing."""

from pathlib import Path
from types import SimpleNamespace

import pytest

from framekit import compose, post, subtitles, titles
from framekit.errors import RenderError
from framekit.models import Project
from framekit.timeline import build_timeline

_REAL_MEASURE = compose._measure_loudnorm


def _project(tmp_path, monkeypatch, *, with_text=True, look=None, audio=True, outside=False):
    recipe = tmp_path / "project.json"
    recipe.write_text("synthetic test recipe", encoding="utf-8")
    sound = tmp_path / "input.wav"
    sound.write_bytes(b"synthetic source sentinel")
    subtitle = tmp_path / "input.srt"
    subtitle.write_text("1\n00:00:00,000 --> 00:00:01,000\nCurrent subtitle\n", encoding="utf-8")
    tracks = [{"type": "video", "id": "video", "clips": [{"type": "color", "duration": 2.0}]}]
    if with_text:
        tracks.append({
            "type": "text", "id": "text",
            "clips": [{"type": "title", "text": "Current title", "duration": 1.0}],
        })
    if audio:
        tracks.append({
            "type": "audio", "id": "audio",
            "clips": [{"type": "audio", "src": sound.name, "duration": 2.0,
                       "start": 2.0 if outside else 0.0}],
        })
    data = {"width": 320, "height": 180, "tracks": tracks}
    if outside:
        data["duration"] = 2.0
    if look is not None:
        data["look"] = look
    if with_text:
        data["subtitles"] = {"src": subtitle.name}
    project = Project.model_validate(data)
    timeline = build_timeline(project, tmp_path, probe_media=False, require_assets=True)
    monkeypatch.setattr(compose, "validate_project_file", lambda *_a, **_kw: (project, timeline))
    return recipe


@pytest.fixture(autouse=True)
def no_subprocesses(monkeypatch):
    def forbidden(*_a, **_kw):
        pytest.fail("Unexpected media processing in an isolated test")

    monkeypatch.setattr(compose, "which_ffmpeg", lambda: "ffmpeg")
    monkeypatch.setattr(compose, "run_command", forbidden)
    monkeypatch.setattr(compose, "_measure_loudnorm", forbidden)
    monkeypatch.setattr(post, "_process_video_into", forbidden)
    monkeypatch.setattr(post, "burn_text_overlays", forbidden)
    monkeypatch.setattr(compose, "find_font", lambda *_a: None)
    monkeypatch.setattr(titles, "find_font", lambda *_a: None)
    monkeypatch.setattr(subtitles, "find_font", lambda *_a: None)


@pytest.mark.parametrize("look", [None, "oil-baroque"])
def test_dry_run_never_creates_artifacts_or_runs_measurement(tmp_path, monkeypatch, look):
    recipe = _project(tmp_path, monkeypatch, look=look)

    def forbidden(*_a, **_kw):
        pytest.fail("A dry plan attempted to write a sidecar")

    monkeypatch.setattr(compose, "write_titles_ass", forbidden)
    monkeypatch.setattr(compose, "write_ass", forbidden)
    output = tmp_path / "future-delivery" / "out.mp4"
    plan = compose.render_project(recipe, output, dry_run=True)
    assert not output.parent.exists()
    assert not plan.work_dir.exists()
    assert plan.titles_ass is not None and not plan.titles_ass.exists()
    assert plan.subtitles_ass is not None and not plan.subtitles_ass.exists()
    assert "Plan only" in plan.command
    assert "Two-pass loudness measurement deferred" in plan.command
    assert ("text overlay pass deferred" in plan.command) == bool(look)
    assert ("ass=filename=" in plan.filter_complex) == (look is None)
    assert "loudnorm=" in plan.filter_complex
    assert "print_format=json" in _measurement_filter(plan)


def _measurement_filter(graph):
    args = graph.measurement_args
    assert args is not None
    assert args.count("-map") == 1 and args[args.index("-map") + 1] == "[aout]"
    assert args[-3:] == ["-f", "null", "-"]
    filters = args[args.index("-filter_complex") + 1]
    assert "[vout]" not in filters and "ass=filename=" not in filters
    return filters


@pytest.mark.parametrize("mode", ["silent", "excluded", "preview", "single-pass", "normalize-off"])
def test_no_measurement_when_not_needed(tmp_path, monkeypatch, mode):
    recipe = _project(
        tmp_path, monkeypatch, audio=mode != "silent", outside=mode == "excluded"
    )
    project, _timeline = compose.validate_project_file(recipe)
    if mode == "single-pass":
        project.audio.two_pass = False
    if mode == "normalize-off":
        project.audio.normalize = False
    output = tmp_path / "out.mp4"
    output.write_bytes(b"previous delivery")
    preview = mode == "preview"

    plan = compose.render_project(recipe, output, preview=preview, dry_run=True)
    assert plan.measurement_args is None
    assert "measurement deferred" not in plan.command
    assert output.read_bytes() == b"previous delivery"

    def encode(args, **_kwargs):
        assert "-f" not in args or args[args.index("-f") + 1] != "null"
        Path(args[-1]).write_bytes(b"fresh result")
        return SimpleNamespace(returncode=0, stderr="")

    # The fixture's forbidden measurement remains installed.
    monkeypatch.setattr(compose, "run_command", encode)
    graph = compose.render_project(recipe, output, preview=preview)
    assert graph.measurement_args is None
    assert ("anullsrc=r=48000:cl=stereo" in graph.filter_complex) == (
        mode in {"silent", "excluded"}
    )
    assert graph.args[graph.args.index("-ar") + 1] == "48000"
    assert graph.args[graph.args.index("-ac") + 1] == "2"
    assert "[aout]" in graph.args
    assert output.read_bytes() == b"fresh result"
    assert not graph.work_dir.exists()


def test_dry_run_does_not_modify_existing_output_or_workdir(tmp_path, monkeypatch):
    recipe = _project(tmp_path, monkeypatch, look="oil-baroque")
    output = tmp_path / "out.mp4"
    output.write_bytes(b"previous delivery")
    legacy = tmp_path / ".framekit-work" / output.stem
    legacy.mkdir(parents=True)
    legacy_title = legacy / "titles.ass"
    legacy_title.write_text("previous title", encoding="utf-8")
    before = {path: path.read_bytes() for path in tmp_path.rglob("*") if path.is_file()}
    compose.render_project(recipe, output, dry_run=True)
    after = {path: path.read_bytes() for path in tmp_path.rglob("*") if path.is_file()}
    assert before == after
    assert not list(tmp_path.glob(".framekit-plan-*"))


def test_consecutive_runs_are_isolated_and_publish_only_fresh_sidecars(tmp_path, monkeypatch):
    output = tmp_path / "out.mp4"
    output.write_bytes(b"previous delivery")
    legacy = tmp_path / ".framekit-work" / output.stem
    legacy.mkdir(parents=True)
    (legacy / "titles.ass").write_text("very old title", encoding="utf-8")
    (legacy / "subtitles.ass").write_text("very old subtitle", encoding="utf-8")
    calls = []
    sidecars = []

    def measure(graph):
        calls.append("measure")
        assert "print_format=json" in _measurement_filter(graph)
        return {"input_i": "-18", "input_tp": "-2", "input_lra": "5",
                "input_thresh": "-28", "target_offset": "0"}

    def encode(args, **_kwargs):
        calls.append("encode")
        assert "measured_I=-18" in args[args.index("-filter_complex") + 1]
        assert Path(args[-1]) != output
        Path(args[-1]).write_bytes(b"fresh compose")
        return SimpleNamespace(returncode=0, stderr="")

    def look_pass(src, dest, **_kwargs):
        calls.append("look")
        assert Path(src).read_bytes() == b"fresh compose"
        Path(dest).write_bytes(b"fresh look")

    def burn(src, dest, *, titles_ass, subtitles_ass, fontsdir):
        calls.append("burn")
        assert Path(src).read_bytes() == b"fresh look"
        sidecars.append((titles_ass, subtitles_ass))
        for p in (titles_ass, subtitles_ass):
            if p:
                assert p.parent == Path(dest).parent
                assert "Current" in p.read_text(encoding="utf-8")
        Path(dest).write_bytes(b"published result")

    monkeypatch.setattr(compose, "_measure_loudnorm", measure)
    monkeypatch.setattr(compose, "run_command", encode)
    monkeypatch.setattr(post, "_process_video_into", look_pass)
    monkeypatch.setattr(post, "burn_text_overlays", burn)
    first_recipe = _project(tmp_path, monkeypatch, look="oil-baroque", with_text=True)
    first = compose.render_project(first_recipe, output)
    second_recipe = _project(tmp_path, monkeypatch, look="oil-baroque", with_text=False)
    second = compose.render_project(second_recipe, output)
    assert first.work_dir != second.work_dir
    assert not first.work_dir.exists() and not second.work_dir.exists()
    assert all(sidecars[0]) and sidecars[1] == (None, None)
    assert calls == ["measure", "encode", "look", "burn"] * 2
    assert output.read_bytes() == b"published result"
    assert (legacy / "titles.ass").read_text(encoding="utf-8") == "very old title"
    assert (legacy / "subtitles.ass").read_text(encoding="utf-8") == "very old subtitle"


@pytest.mark.parametrize("look", [None, "oil-baroque"])
@pytest.mark.parametrize("have_stats", [False, True])
def test_two_pass_materializes_sidecars_once_and_reuses_paths(
    tmp_path, monkeypatch, look, have_stats
):
    recipe = _project(tmp_path, monkeypatch, look=look)
    output = tmp_path / "out.mp4"
    write_titles = compose.write_titles_ass
    write_subtitles = compose.write_ass
    writes = []
    measured_paths = []
    measured_bytes = {}

    def record_titles(timeline, dest, project):
        result = write_titles(timeline, dest, project)
        writes.append(result)
        return result

    def record_subtitles(cues, dest, **kwargs):
        result = write_subtitles(cues, dest, **kwargs)
        writes.append(dest)
        return result

    def check_filters(filter_complex, paths):
        for path in paths:
            quoted = "ass=filename=" + compose.quote_filter_path(path)
            # Post renders deliberately defer text to the final overlay pass.
            assert (quoted in filter_complex) == (look is None)

    def measure(graph):
        measured_paths[:] = [graph.titles_ass, graph.subtitles_ass]
        assert writes == measured_paths
        assert all(p.parent == graph.work_dir for p in measured_paths)
        for path in measured_paths:
            measured_bytes[path] = path.read_bytes()
        check_filters(graph.filter_complex, measured_paths)
        assert "print_format=json" in _measurement_filter(graph)
        if have_stats:
            return {
                "input_i": "-18", "input_tp": "-2", "input_lra": "5",
                "input_thresh": "-28", "target_offset": "0",
            }
        return None

    def encode(args, **_kwargs):
        assert writes == measured_paths
        assert all(p.read_bytes() == measured_bytes[p] for p in measured_paths)
        filter_complex = args[args.index("-filter_complex") + 1]
        check_filters(filter_complex, measured_paths)
        assert ("measured_I=-18" in filter_complex) == have_stats
        Path(args[-1]).write_bytes(b"fresh compose")
        return SimpleNamespace(returncode=0, stderr="")

    def look_pass(src, dest, **_kwargs):
        assert Path(src).read_bytes() == b"fresh compose"
        Path(dest).write_bytes(b"fresh look")

    def burn(src, dest, *, titles_ass, subtitles_ass, fontsdir):
        assert Path(src).read_bytes() == b"fresh look"
        assert [titles_ass, subtitles_ass] == measured_paths
        assert writes == measured_paths
        assert all(p.read_bytes() == measured_bytes[p] for p in measured_paths)
        Path(dest).write_bytes(b"fresh overlay result")

    monkeypatch.setattr(compose, "write_titles_ass", record_titles)
    monkeypatch.setattr(compose, "write_ass", record_subtitles)
    monkeypatch.setattr(compose, "_measure_loudnorm", measure)
    monkeypatch.setattr(compose, "run_command", encode)
    monkeypatch.setattr(post, "_process_video_into", look_pass)
    monkeypatch.setattr(post, "burn_text_overlays", burn)

    graph = compose.render_project(recipe, output)
    assert len(writes) == 2
    assert [graph.titles_ass, graph.subtitles_ass] == measured_paths
    assert all(p.parent == graph.work_dir for p in measured_paths)
    assert not graph.work_dir.exists()
    assert output.read_bytes() == (b"fresh overlay result" if look else b"fresh compose")


@pytest.mark.parametrize("failure", ["missing", "empty", "nonzero"])
def test_failed_composition_cannot_reuse_or_damage_existing_delivery(tmp_path, monkeypatch, failure):
    recipe = _project(tmp_path, monkeypatch)
    output = tmp_path / "out.mp4"
    output.write_bytes(b"previous delivery")
    monkeypatch.setattr(compose, "_measure_loudnorm", lambda *_a: None)

    def encode(args, **_kwargs):
        staged = Path(args[-1])
        assert staged != output
        if failure != "missing":
            staged.write_bytes(b"" if failure == "empty" else b"partial")
        return SimpleNamespace(returncode=1 if failure == "nonzero" else 0, stderr="mock failure")

    monkeypatch.setattr(compose, "run_command", encode)
    with pytest.raises(RenderError):
        compose.render_project(recipe, output)
    assert output.read_bytes() == b"previous delivery"
    assert not list(tmp_path.glob(".framekit-*"))


def test_nonzero_measurement_stops_before_delivery(tmp_path, monkeypatch):
    recipe = _project(tmp_path, monkeypatch)
    output = tmp_path / "out.mp4"
    output.write_bytes(b"previous delivery")
    # Restore the real measurement planner, but mock its subprocess.
    monkeypatch.setattr(compose, "_measure_loudnorm", _REAL_MEASURE)
    calls = []

    def measure(args, **_kwargs):
        calls.append(args)
        assert args[-3:] == ["-f", "null", "-"]
        assert args.count("-map") == 1 and args[args.index("-map") + 1] == "[aout]"
        return SimpleNamespace(returncode=1, stderr="mock measurement failure")

    monkeypatch.setattr(compose, "run_command", measure)
    with pytest.raises(RenderError, match="mock measurement failure"):
        compose.render_project(recipe, output)
    assert len(calls) == 1
    assert output.read_bytes() == b"previous delivery"
    assert not list(tmp_path.glob(".framekit-*"))


def test_successful_nonpost_render_stages_then_replaces(tmp_path, monkeypatch):
    recipe = _project(tmp_path, monkeypatch, with_text=False)
    output = tmp_path / "out.mp4"
    output.write_bytes(b"previous delivery")
    monkeypatch.setattr(compose, "_measure_loudnorm", lambda *_a: None)

    def encode(args, **_kwargs):
        assert output.read_bytes() == b"previous delivery"
        staged = Path(args[-1])
        assert staged != output and staged.suffix == output.suffix
        staged.write_bytes(b"fresh delivery")
        return SimpleNamespace(returncode=0, stderr="")

    monkeypatch.setattr(compose, "run_command", encode)
    graph = compose.render_project(recipe, output)
    assert output.read_bytes() == b"fresh delivery"
    assert not graph.work_dir.exists()


def test_failed_replace_preserves_previous_delivery(tmp_path, monkeypatch):
    recipe = _project(tmp_path, monkeypatch, with_text=False)
    output = tmp_path / "out.mp4"
    output.write_bytes(b"previous delivery")
    monkeypatch.setattr(compose, "_measure_loudnorm", lambda *_a: None)
    attempts = []

    def encode(args, **_kwargs):
        Path(args[-1]).write_bytes(b"fresh staged delivery")
        return SimpleNamespace(returncode=0, stderr="")

    def locked_replace(staged, destination):
        attempts.append((staged, destination))
        assert staged.read_bytes() == b"fresh staged delivery"
        assert output.read_bytes() == b"previous delivery"
        raise PermissionError("mock destination locked")

    monkeypatch.setattr(compose, "run_command", encode)
    monkeypatch.setattr(Path, "replace", locked_replace)
    with pytest.raises(RenderError, match="Could not publish render"):
        compose.render_project(recipe, output)
    assert len(attempts) == 1
    staged, destination = attempts[0]
    assert destination == output and staged.parent.parent == tmp_path.resolve()
    assert not staged.parent.exists()
    assert output.read_bytes() == b"previous delivery"


@pytest.mark.parametrize("stage", ["look", "burn"])
def test_failed_post_cannot_publish_previous_or_partial_output(tmp_path, monkeypatch, stage):
    recipe = _project(tmp_path, monkeypatch, look="oil-baroque")
    output = tmp_path / "out.mp4"
    output.write_bytes(b"previous delivery")
    monkeypatch.setattr(compose, "_measure_loudnorm", lambda *_a: None)

    def encode(args, **_kwargs):
        Path(args[-1]).write_bytes(b"fresh compose")
        return SimpleNamespace(returncode=0, stderr="")

    def look_pass(_src, dest, **_kwargs):
        if stage == "burn":
            Path(dest).write_bytes(b"fresh look")

    def burn(_src, dest, **_kwargs):
        if stage == "look":
            pytest.fail("Look did not create a file; burn must not run")
        Path(dest).write_bytes(b"partial")
        raise RenderError("mock burn failure")

    monkeypatch.setattr(compose, "run_command", encode)
    monkeypatch.setattr(post, "_process_video_into", look_pass)
    monkeypatch.setattr(post, "burn_text_overlays", burn)
    with pytest.raises(RenderError):
        compose.render_project(recipe, output)
    assert output.read_bytes() == b"previous delivery"
    assert not list(tmp_path.glob(".framekit-*"))


@pytest.mark.parametrize("name", ["project.json", "input.wav", "input.srt"])
def test_output_cannot_replace_a_declared_input(tmp_path, monkeypatch, name):
    recipe = _project(tmp_path, monkeypatch)
    source = tmp_path / name
    before = source.read_bytes()
    with pytest.raises(RenderError, match="overwrite an input"):
        compose.render_project(recipe, source)
    assert source.read_bytes() == before


def test_output_hardlink_alias_is_rejected(tmp_path, monkeypatch):
    recipe = _project(tmp_path, monkeypatch)
    source = tmp_path / "input.wav"
    output = tmp_path / "linked.mp4"
    try:
        output.hardlink_to(source)
    except OSError:
        pytest.skip("Hard links are not supported in this test filesystem")
    before = source.read_bytes()
    with pytest.raises(RenderError, match="overwrite an input"):
        compose.render_project(recipe, output)
    assert source.read_bytes() == before


def test_output_symlink_is_rejected(tmp_path, monkeypatch):
    recipe = _project(tmp_path, monkeypatch)
    source = tmp_path / "input.wav"
    output = tmp_path / "linked.mp4"
    try:
        output.symlink_to(source)
    except OSError:
        pytest.skip("Symlinks are not supported in this test filesystem")
    with pytest.raises(RenderError, match="symlink"):
        compose.render_project(recipe, output)
    assert output.is_symlink()
    assert source.read_bytes() == b"synthetic source sentinel"
