"""Shared exception types for framekit."""

from __future__ import annotations


class FramekitError(Exception):
    """Base error for recoverable framekit failures."""


class SchemaError(FramekitError):
    """Project JSON failed schema or model validation."""


class AssetError(FramekitError):
    """A referenced media asset is missing or unreadable."""


class CompileError(FramekitError):
    """The timeline could not be compiled into an FFmpeg graph."""


class RenderError(FramekitError):
    """FFmpeg or ffprobe exited with a failure."""


class ProbeError(FramekitError):
    """Media probing failed."""
