"""The optional extras a run needs, checked before anything is spent.

figo's core installs without its heavy parts (``pyproject.toml``'s extras);
each part raises its own install hint where it is imported. A run, though,
reaches some of them only after a paid agent session: a missing Pillow once
failed the style session's exemplar search after the spec was written. The
run commands therefore check every extra the run will use first
(:func:`require`), and ``figo doctor`` lists what is missing. The modules are
found without importing them, so the check is fast and loads nothing.
"""

from __future__ import annotations

from importlib.util import find_spec

#: The modules each extra provides, by their import names.
EXTRAS: dict[str, tuple[str, ...]] = {
    "render": ("playwright",),
    "pdf": ("pymupdf",),
    "latex": ("pylatexenc",),
    "blueprint": ("rapidocr", "onnxruntime", "PIL", "numpy", "cv2"),
    "library": ("pyarrow", "PIL", "numpy"),
    "poster": ("segno",),
}

#: What each run command needs, from its first step to delivery.
FIGURE_RUN = ("render", "blueprint", "library")
EDIT_RUN = ("render", "blueprint")
POSTER_RUN = ("render", "pdf", "blueprint", "library", "poster")


def missing(extras: tuple[str, ...] = tuple(EXTRAS)) -> dict[str, list[str]]:
    """The extras among ``extras`` with modules not installed, and those modules."""
    found: dict[str, list[str]] = {}
    for extra in extras:
        absent = [module for module in EXTRAS[extra] if find_spec(module) is None]
        if absent:
            found[extra] = absent
    return found


def install_hint(extras: list[str]) -> str:
    """The command that installs ``extras``."""
    return (
        f"pip install 'figo[{','.join(extras)}]' (in a checkout: uv sync --all-extras)"
    )


def require(extras: tuple[str, ...], purpose: str) -> None:
    """Fail before ``purpose`` starts if any of ``extras`` is not installed.

    Raises:
        RuntimeError: Naming the missing modules and the command that installs them.
    """
    absent = missing(extras)
    if absent:
        modules = sorted({module for names in absent.values() for module in names})
        raise RuntimeError(
            f"{purpose} needs {', '.join(modules)}, which this Python "
            f"does not have: {install_hint(list(absent))}"
        )
