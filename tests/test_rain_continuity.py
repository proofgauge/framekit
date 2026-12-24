"""Rain particles are time-based, bounded and reproducible across frame rates."""

from __future__ import annotations

import numpy as np
import pytest

from framekit import weather
from framekit.weather import WeatherContext, apply_weather, apply_wetness, rain_layer


def _layer(time: float, *, angle: float = 36, index: int = 0, seed: int = 13) -> np.ndarray:
    return rain_layer(
        180, 320, rain=0.8, wind_angle=angle, wind_strength=0.7,
        ctx=WeatherContext(time=time, frame_index=index, seed=seed, duration=900),
    )


def test_same_time_is_independent_of_frame_index_and_call_order():
    # A 1.5-second moment is frame 36 at 24 FPS and frame 90 at 60 FPS.
    at_24fps = _layer(1.5, index=36)
    assert np.count_nonzero(at_24fps) > 0
    _layer(900.0, index=27000)
    at_60fps = _layer(1.5, index=90)
    np.testing.assert_array_equal(at_24fps, at_60fps)
    assert not np.array_equal(at_24fps, _layer(1.5, index=36, seed=14))


def _capture(monkeypatch: pytest.MonkeyPatch, time: float, angle: float, index: int) -> np.ndarray:
    points = []

    def record(_canvas, x, y, dx, dy, length, alpha):
        points.append((x, y, dx, dy, length, alpha))

    monkeypatch.setattr(weather, "_draw_streak", record)
    _layer(time, angle=angle, index=index)
    return np.asarray(points, dtype=np.float64)


@pytest.mark.parametrize("angle", [-36, 0, 36])
def test_particle_identity_and_direction_between_adjacent_frames(monkeypatch, angle):
    before = _capture(monkeypatch, 0.0, angle, 0)
    after = _capture(monkeypatch, 1 / 60, angle, 1)
    # Every particle retains its direction, streak length and opacity.
    np.testing.assert_array_equal(before[:, 2:], after[:, 2:])
    interior = (
        (before[:, 0] > 20) & (before[:, 0] < 300)
        & (before[:, 1] > 20) & (before[:, 1] < 160)
    )
    assert np.count_nonzero(interior) > 10
    delta = after[interior, :2] - before[interior, :2]
    dx, dy = before[interior, 2], before[interior, 3]
    assert (delta[:, 1] > 0).all()
    # The motion follows the streak, rather than jittering independently.
    np.testing.assert_allclose(delta[:, 0] * dy, delta[:, 1] * dx, atol=1e-9)
    if angle == 0:
        assert np.all(delta[:, 0] == 0)
    else:
        assert (delta[:, 0] * angle > 0).all()
    assert np.all(np.linalg.norm(delta, axis=1) < 5.0)


@pytest.mark.parametrize("angle", [-70, 36, 70])
def test_long_timeline_does_not_lose_the_rain_field(angle):
    first = _layer(0.0, angle=angle)
    occupied = np.count_nonzero(first)
    assert occupied > 100
    for time in (60.0, 600.0, 900.0, 3600.0):
        later = _layer(time, angle=angle, index=int(time * 30))
        count = np.count_nonzero(later)
        # Keep a reasonable, broadly bounded coverage across the long timeline.
        # This is not an estimate of physical rainfall from image-plane pixels.
        assert 0.35 * occupied <= count <= 2.5 * occupied
        assert np.isfinite(later).all()
        assert float(later.min()) >= 0.0 and float(later.max()) <= 1.0


def test_particle_wraps_are_outside_the_visible_canvas(monkeypatch):
    real_draw = weather._draw_streak
    before = _capture(monkeypatch, 0.0, 48, 0)
    found = 0
    # Fine time steps keep displacement below the padding guard band. A jump
    # wider than one canvas can only be the off-canvas wrap of a particle.
    for i in range(1, 101):
        after = _capture(monkeypatch, i * 0.005, 48, i)
        wraps = (np.abs(after[:, 0] - before[:, 0]) > 320) | (
            np.abs(after[:, 1] - before[:, 1]) > 180
        )
        for previous, current in zip(before[wraps], after[wraps], strict=True):
            for point in (previous, current):
                canvas = np.zeros((180, 320), dtype=np.float32)
                real_draw(canvas, *point)
                assert not np.any(canvas), "A particle wrapped while still visible"
            found += 1
        before = after
    assert found > 0


def test_without_rain_and_wetness_output_is_unchanged():
    image = np.arange(32 * 48 * 3, dtype=np.int32).astype(np.uint8).reshape((32, 48, 3))
    context = WeatherContext(frame_index=30, time=1.0, seed=13)
    np.testing.assert_array_equal(apply_weather(image, ctx=context), image)
    np.testing.assert_array_equal(
        apply_weather(image, wetness=0.4, ctx=context), apply_wetness(image, 0.4)
    )
    empty = rain_layer(
        32, 48, rain=0.0, wind_angle=36, wind_strength=0.7, ctx=context
    )
    assert empty.shape == (32, 48) and not np.any(empty)


def test_nonfinite_weather_time_is_rejected():
    with pytest.raises(ValueError, match="time must be finite"):
        _layer(float("inf"))


@pytest.mark.parametrize(("field", "value"), [
    ("rain", float("nan")),
    ("rain", float("-inf")),
    ("wind_angle", float("inf")),
    ("wind_strength", float("nan")),
    ("wind_strength", float("inf")),
    ("wetness", float("inf")),
])
def test_weather_entry_point_rejects_nonfinite_active_controls(field, value):
    image = np.full((40, 60, 3), 48, dtype=np.uint8)
    options = {"rain": 0.8, "wind_angle": 32.0, "wind_strength": 0.5, "wetness": 0.4}
    options[field] = value
    with pytest.raises(ValueError, match=f"{field} must be finite"):
        apply_weather(image, **options)


def test_nonfinite_rain_duration_is_not_silently_used_for_wetness():
    image = np.full((40, 60, 3), 48, dtype=np.uint8)
    with pytest.raises(ValueError, match="duration must be finite"):
        apply_weather(image, rain=0.8, ctx=WeatherContext(duration=float("inf")))


@pytest.mark.parametrize("field", ["rain", "wind_angle", "wind_strength"])
def test_direct_rain_layer_rejects_nonfinite_controls(field):
    kwargs = {"rain": 0.5, "wind_angle": 32.0, "wind_strength": 0.5}
    kwargs[field] = float("inf")
    with pytest.raises(ValueError, match=f"{field} must be finite"):
        rain_layer(40, 60, ctx=WeatherContext(), **kwargs)


def test_finite_clipping_and_unused_no_rain_controls_are_preserved():
    image = np.full((40, 60, 3), 48, dtype=np.uint8)
    context = WeatherContext(time=0.5, duration=2.0)
    np.testing.assert_array_equal(
        apply_weather(image, rain=2.0, wind_strength=2.0, wetness=2.0, ctx=context),
        apply_weather(image, rain=1.0, wind_strength=1.0, wetness=1.0, ctx=context),
    )
    np.testing.assert_array_equal(
        apply_weather(image, rain=-1.0, wetness=-1.0, wind_angle=float("inf")),
        image,
    )
    with pytest.raises(ValueError, match="wetness must be finite"):
        apply_wetness(image, float("nan"))


def test_twenty_minute_full_hd_rain_is_present_and_repeatable():
    kwargs = dict(rain=0.8, wind_angle=70.0, wind_strength=0.7)
    start = rain_layer(1080, 1920, ctx=WeatherContext(seed=13), **kwargs)
    at_24fps = rain_layer(
        1080, 1920, ctx=WeatherContext(time=1200.0, frame_index=28800, seed=13), **kwargs
    )
    at_30fps = rain_layer(
        1080, 1920, ctx=WeatherContext(time=1200.0, frame_index=36000, seed=13), **kwargs
    )
    count = np.count_nonzero(start)
    assert count > 100
    assert 0.35 * count <= np.count_nonzero(at_24fps) <= 2.5 * count
    np.testing.assert_array_equal(at_24fps, at_30fps)
