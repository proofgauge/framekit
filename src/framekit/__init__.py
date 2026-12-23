"""framekit: CPU-only, code-driven video production."""

from framekit.compose import compile_project, render_project
from framekit.models import Project, load_project

__version__ = "1.0.0"
__brand__ = "proofgauge"
__all__ = [
    "Project",
    "compile_project",
    "load_project",
    "render_project",
    "__version__",
    "__brand__",
]
