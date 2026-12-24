# Framekit development guide

Framekit is a CPU-first video composition library and CLI. Preserve the documented public recipe, CLI, and offline workflows.

- Start with the task and relevant source/test files. Use [README](README.md) for the entry points and [parameters](docs/parameters.md) for the recipe contract.
- Prefer one shared definition of clip timing, frame count, camera parameters, color transforms, and render behavior. Reuse focused primitives instead of duplicate pipelines.
- Keep features deterministic where a seed or fixed recipe is promised. Do not add a dependency, parallel renderer, configuration layer, or new file tree without a concrete user benefit.
- Validate external inputs at their boundary. Keep useful errors and non-destructive behavior. Do not remove supported targets, tests, CLI options, or accessibility/security checks merely to lower the source size.
- For video appearance, use [reference quality gates](docs/visual-quality-reference.md), [look parameters](docs/looks.md), and [weather](docs/weather.md) only when relevant to the task. Distinguish an artist-inspired post-process from a verified reconstruction.
- Run the affected tests and the supported full suite (`pytest`; `ruff check src tests examples`) in an authorized writable environment. For timing or appearance changes, compare actual decoded frames, duration, memory/CPU, and the intended perceptual difference. Do not claim tests or a render succeeded without executing them. Preserve source media and keep generated artifacts out of version control unless they are required, licensed deliverables.
- Keep README/specification synchronized with behavior. For substantial multi-step work, record decision and validation evidence beside the relevant design doc; do not accumulate redundant startup instructions.

Design references: [NVIDIA Nano Code2Video](https://github.com/NVlabs/nanolize/blob/main/nano-skill/nano-code2video/SKILL.md) (compact deterministic procedural deliverables), [OpenAI Harness Engineering](https://openai.com/index/harness-engineering/) and [OpenAI's guidance on lean agent prompts](https://developers.openai.com/blog/rethinking-skills-and-prompts-for-gpt-6-astra). Use their relevant principles rather than applying a standalone-film file-count target to a general-purpose library.
