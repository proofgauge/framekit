"""Ken Burns, pan, and zoom camera moves compiled to FFmpeg expressions."""

from __future__ import annotations

from framekit.models import CameraKeyframe, CameraMove, CameraPose, EasingName


def ease_expr(progress: str, easing: EasingName) -> str:
    """Return an FFmpeg expression that eases a 0..1 progress value."""
    p = f"clip({progress},0,1)"
    if easing == "linear":
        return p
    if easing == "ease-in-out":
        # Smoothstep: 3p^2 - 2p^3
        return f"({p})*({p})*(3-2*({p}))"
    # Cubic ease-in-out
    return (
        f"if(lt({p},0.5),"
        f"4*({p})*({p})*({p}),"
        f"1-pow(-2*({p})+2,3)/2)"
    )


def lerp_expr(a: float, b: float, t_expr: str) -> str:
    return f"({a:.6f}+({b:.6f}-{a:.6f})*({t_expr}))"


def _sorted_keyframes(move: CameraMove) -> list[CameraKeyframe]:
    if move.keyframes:
        frames = sorted(move.keyframes, key=lambda item: item.t)
        if frames[0].t > 0:
            frames.insert(
                0,
                CameraKeyframe(
                    t=0.0,
                    x=move.from_pose.x,
                    y=move.from_pose.y,
                    zoom=move.from_pose.zoom,
                    easing=move.easing,
                ),
            )
        if frames[-1].t < 1:
            frames.append(
                CameraKeyframe(
                    t=1.0,
                    x=move.to_pose.x,
                    y=move.to_pose.y,
                    zoom=move.to_pose.zoom,
                    easing=frames[-1].easing,
                )
            )
        return frames
    return [
        CameraKeyframe(
            t=0.0,
            x=move.from_pose.x,
            y=move.from_pose.y,
            zoom=move.from_pose.zoom,
            easing=move.easing,
        ),
        CameraKeyframe(
            t=1.0,
            x=move.to_pose.x,
            y=move.to_pose.y,
            zoom=move.to_pose.zoom,
            easing=move.easing,
        ),
    ]


def _channel_expr(frames: list[CameraKeyframe], attr: str, progress: str) -> str:
    expr = f"{getattr(frames[-1], attr):.6f}"
    for index in range(len(frames) - 2, -1, -1):
        left = frames[index]
        right = frames[index + 1]
        span = max(1e-6, right.t - left.t)
        local = f"(({progress})-{left.t:.6f})/{span:.6f}"
        eased = ease_expr(local, right.easing)
        value = lerp_expr(getattr(left, attr), getattr(right, attr), eased)
        expr = f"if(lt({progress},{right.t:.6f}),{value},{expr})"
    return expr


def is_static(move: CameraMove | None) -> bool:
    """Whether the renderer can omit the camera transform entirely."""
    if move is None or move.type == "static":
        return True
    frames = _sorted_keyframes(move)
    first = frames[0]
    # A constant nonidentity zoom still requests a crop. Bypass only poses
    # with no magnification, retaining the explicit static-camera contract.
    return abs(first.zoom - 1.0) < 1e-6 and all(
        abs(frame.x - first.x) < 1e-6
        and abs(frame.y - first.y) < 1e-6
        and abs(frame.zoom - first.zoom) < 1e-6
        for frame in frames
    )


def camera_zoompan_filter(
    move: CameraMove,
    *,
    width: int,
    height: int,
    fps: float,
    duration: float,
) -> str:
    """Build a zoompan filter that evaluates the camera path per output frame."""
    frames = _sorted_keyframes(move)
    total = max(1, int(round(duration * fps)) - 1)
    progress = f"on/{total}"
    zoom = _channel_expr(frames, "zoom", progress)
    cx = _channel_expr(frames, "x", progress)
    cy = _channel_expr(frames, "y", progress)
    # zoompan x/y are the top-left of the crop window in input pixels.
    x_expr = f"({cx})*iw-(iw/zoom/2)"
    y_expr = f"({cy})*ih-(ih/zoom/2)"
    return (
        f"zoompan=z='{zoom}':x='{x_expr}':y='{y_expr}':"
        f"d=1:s={width}x{height}:fps={fps:.4f}"
    )


def default_kenburns() -> CameraMove:
    return CameraMove(
        type="kenburns",
        **{
            "from": CameraPose(x=0.5, y=0.5, zoom=1.0),
            "to": CameraPose(x=0.52, y=0.48, zoom=1.12),
        },
        easing="ease-in-out",
    )
