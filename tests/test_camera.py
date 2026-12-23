from framekit.camera import camera_zoompan_filter, ease_expr, is_static
from framekit.models import CameraMove, CameraPose


def test_easing_expressions() -> None:
    assert "clip(" in ease_expr("on/10", "linear")
    assert "3-2*" in ease_expr("on/10", "ease-in-out")
    assert "pow(" in ease_expr("on/10", "cubic")


def test_static_camera_detection() -> None:
    move = CameraMove(
        type="static",
        **{"from": CameraPose(zoom=1.0), "to": CameraPose(zoom=1.0)},
    )
    assert is_static(move)
    moving = CameraMove(
        type="kenburns",
        **{"from": CameraPose(zoom=1.0), "to": CameraPose(zoom=1.2)},
    )
    assert not is_static(moving)


def test_zoompan_filter_contains_canvas() -> None:
    move = CameraMove(
        type="kenburns",
        easing="cubic",
        **{
            "from": CameraPose(x=0.5, y=0.5, zoom=1.0),
            "to": CameraPose(x=0.55, y=0.45, zoom=1.2),
        },
    )
    filt = camera_zoompan_filter(move, width=1280, height=720, fps=24, duration=2.0)
    assert "zoompan=" in filt
    assert "s=1280x720" in filt
    assert "d=1" in filt
