"""Style inputs of the image requests: references, favorites, built-in styles.

The image model decides how the figure looks (``docs/design.md`` §9), so every
style source acts on the image requests; the SVG follows the blueprint. In
order of precedence:

1. this run's reference images, ``references/`` in the pack (``--ref``);
2. the user's favorites, ``<home>/preferences/*.png``;
3. a built-in style (``--style-preset``), a prompt fragment from ``styles.toml``;
4. nothing: the image system prompt's default look.

At most :data:`MAX_REFERENCES` images go to the model. The user's standing
preferences (the hand-written ``preferences/preferences.md``) and the run's
one-line style note always apply. The harness writes all of it into the user
prompt, so a candidate's ``.txt`` shows exactly what was asked.
"""

from __future__ import annotations

import re
import shutil
import tomllib
from dataclasses import dataclass, replace
from functools import cache
from pathlib import Path

from figo.figure.pack import Pack
from figo.sources.figures import render_graphic
from figo.tools.file_tools import IMAGE_SUFFIXES, png_bytes
from figo.utils.config import home_dir

#: Reference images sent with one request: enough to show a style, few enough
#: that the model does not average them into mush or copy one.
MAX_REFERENCES = 3
STYLES_PATH = Path(__file__).resolve().parent / "styles.toml"
#: What a reference may be: an image, or a PDF page.
REFERENCE_SUFFIXES = (*IMAGE_SUFFIXES, ".pdf")
#: How the model is told to use the reference images.
REFERENCE_PROMPT = (
    "The attached reference image(s) show the wanted style. Match their layout "
    "conventions, palette, outline and arrow style, text size and weight, and use "
    "of icons; "
    "never copy their content, labels, or text."
)
#: Looks the image rules exclude (``guides/image_system.md``'s LOOK: no drop
#: shadow, glow, gloss, or 3D block; gradients, rounded corners, and curved
#: arrows are the style's to choose). A style contract or an
#: image prompt that asks for one contradicts the rules the image model gets,
#: so the style and spec sessions send it back. The patterns name the look, not
#: a word that also names content: "3D" alone may be a point cloud.
EXCLUDED_LOOKS = {
    "a shadow": r"\bshadows?\b",
    "a 3D block": (
        r"\b3-?d (?:blocks?|slabs?|boxes|cubes?|cards?|modules?|shapes?)\b"
        r"|\bextruded\b"
    ),
    "a glossy or glowing finish": r"\bglossy\b|\bglow(?:s|ing)?\b",
}
#: A hex color: a palette in the user's preferences.
HEX_COLOR = re.compile(r"#[0-9a-fA-F]{6}\b")


def look_violations(text: str) -> list[str]:
    """The excluded looks ``text`` asks for, each as ``look ('words')``."""
    found = []
    for look, pattern in EXCLUDED_LOOKS.items():
        match = re.search(pattern, text, flags=re.IGNORECASE)
        if match:
            found.append(f"{look} ({match.group(0)!r})")
    return found


@dataclass(frozen=True)
class Style:
    """A built-in style: a name, a title for people, and an image-prompt fragment."""

    name: str
    title: str
    prompt: str


def preset(name: str) -> Style:
    """The built-in style ``name``.

    Raises:
        ValueError: If there is no such style.
    """
    styles = builtin_styles()
    if name not in styles:
        raise ValueError(
            f"no built-in style {name!r}; choose one of {', '.join(styles)}"
        )
    return styles[name]


@cache
def builtin_styles() -> dict[str, Style]:
    table = tomllib.loads(STYLES_PATH.read_text(encoding="utf-8"))
    return {
        name: Style(name, entry["title"], " ".join(entry["prompt"].split()))
        for name, entry in table.items()
    }


def preferences_dir() -> Path:
    return home_dir() / "preferences"


def favorites() -> list[Path]:
    """The favorite images, newest first."""
    directory = preferences_dir()
    if not directory.is_dir():
        return []
    found = [p for p in directory.iterdir() if p.suffix.lower() in IMAGE_SUFFIXES]
    return sorted(found, key=lambda p: p.stat().st_mtime_ns, reverse=True)


def preferences_text() -> str:
    """The user's standing preferences, which every image request carries: the
    hand-written ``preferences.md``; empty without it."""
    path = preferences_dir() / "preferences.md"
    if not path.is_file():
        return ""
    return path.read_text(encoding="utf-8").strip()


#: How the standing preferences open in a prompt. The file is sectioned
#: (``PALETTE``, ``COLOR USE``, ...), so it follows as a block of its own.
PREFERENCES_HEADING = "The user's standing preferences:"


def preferences_block(text: str) -> str:
    """The standing preferences as a prompt paragraph."""
    return f"{PREFERENCES_HEADING}\n\n{text}"


def has_palette(text: str) -> bool:
    """Whether the preferences fix the palette (they name hex colors), so a
    shared style keeps only what each color marks."""
    return bool(HEX_COLOR.search(text))


@dataclass(frozen=True)
class StyleInputs:
    """What one run's image requests carry about style."""

    #: Reference images as ``(file name, PNG bytes)``.
    images: tuple[tuple[str, bytes], ...] = ()
    #: Where the look comes from: ``references``, ``favorites``, ``preset``, or
    #: ``default`` (the image system prompt alone).
    source: str = "default"
    preset: Style | None = None
    #: ``preferences.md``.
    preferences: str = ""
    #: The run's one-line style note (``--style``).
    note: str = ""

    @property
    def own(self) -> bool:
        """Whether the user's own style comes with the request: their images
        (``--ref`` or favorites), ``preferences.md``, or ``--style``."""
        return bool(self.images or self.preferences or self.note)

    def lines(self, *, preferences: bool = True) -> list[str]:
        """The paragraphs the user prompt ends with; ``preferences=False``
        leaves the standing preferences out (a picked figure sets the look)."""
        lines = [REFERENCE_PROMPT] if self.images else []
        if self.preset is not None:
            lines.append(f"Style ({self.preset.title}): {self.preset.prompt}")
        if self.preferences and preferences:
            lines.append(preferences_block(self.preferences))
        if self.note:
            lines.append(f"Style: {self.note}")
        return lines


def style_inputs(pack: Pack) -> StyleInputs:
    """The style of ``pack``'s image requests, by the precedence of this module."""
    options = pack.options
    base = StyleInputs(preferences=preferences_text(), note=options.style.strip())
    if references := references_of(pack):
        return replace(base, images=_read(references), source="references")
    if chosen := favorites()[:MAX_REFERENCES]:
        return replace(base, images=_read(chosen), source="favorites")
    if options.style_preset:
        return replace(base, source="preset", preset=preset(options.style_preset))
    return base


def references_of(pack: Pack) -> list[Path]:
    """The pack's reference images, in the order given, at most :data:`MAX_REFERENCES`."""
    return _reference_files(pack)[:MAX_REFERENCES]


def _reference_files(pack: Pack) -> list[Path]:
    """Every ``references/ref-<n>.png``, by ``n``."""
    if not pack.references_dir.is_dir():
        return []
    files = pack.references_dir.glob("ref-*.png")
    return sorted(files, key=lambda path: int(path.stem.removeprefix("ref-")))


def _read(paths: list[Path]) -> tuple[tuple[str, bytes], ...]:
    # A favorite may be a JPEG; the image APIs take every input as PNG.
    return tuple((f"style-{path.stem}.png", png_bytes(path)) for path in paths)


def add_reference(pack: Pack, given: str) -> Path:
    """Store a reference image (see :func:`parse_reference`) in the pack as
    ``references/ref-<n>.png``.

    Raises:
        ValueError: If the file is missing, of another kind, or unreadable.
    """
    path, page = parse_reference(given)
    pack.references_dir.mkdir(parents=True, exist_ok=True)
    destination = pack.references_dir / f"ref-{len(_reference_files(pack)) + 1}.png"
    render_graphic(path, destination, page=page)
    return destination


def parse_reference(given: str) -> tuple[Path, int]:
    """A reference as given: a PNG or JPEG file, or a PDF with an optional page
    after ``#``, ``paper.pdf#3`` (default the first page).

    Raises:
        ValueError: If the file is missing or of another kind.
    """
    text, _, page = (
        given.rpartition("#") if ".pdf#" in given.lower() else (given, "", "")
    )
    path = Path(text).expanduser()
    if not path.is_file():
        raise ValueError(f"no such reference image: {text}")
    if path.suffix.lower() not in REFERENCE_SUFFIXES:
        raise ValueError(f"a reference must be a PNG, JPEG, or PDF: {path.name}")
    if page and not page.isdigit():
        raise ValueError(f"the page after # must be a number: {given}")
    return path, int(page or 1)


def add_favorite(pack: Pack, candidate: str | None = None) -> Path:
    """Copy one of ``pack``'s images into the favorites.

    ``candidate`` names a blueprint candidate (``c1``, ``c1-e1``); without one
    the chosen blueprint is taken, else the delivered figure.

    Raises:
        ValueError: If the pack has no such image.
    """
    if candidate is not None:
        source = pack.candidate_image(candidate)
    elif pack.blueprint_path.is_file():
        source = pack.blueprint_path
    else:
        source = pack.figure_png_path
    if not source.is_file():
        raise ValueError(f"{pack.root.name} has no image {source.name} to keep")
    directory = preferences_dir()
    directory.mkdir(parents=True, exist_ok=True)
    # The candidate's name, not its file's: a chosen one's file is blueprint.png.
    destination = (
        directory / f"{pack.root.name}-{candidate or source.stem}{source.suffix}"
    )
    shutil.copyfile(source, destination)
    return destination
