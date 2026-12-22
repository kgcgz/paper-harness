"""The reconstruction's gate: the figure held to the image it reproduces.

The figure task's scene checks (overlaps, overflow, arrow ends, ...) hold as
they are; three checks replace the blueprint's warnings (``docs/edit.md``):

- **text_recall**: every line of the original (``blueprint/target.json``,
  frozen OCR) is written as SVG ``<text>`` near where the original shows it,
  to within :func:`recall_edits` characters (1 per 10 chars, clamped to [1, 5]).
  Text in a crop is no ``<text>``,
  so cropping a labelled region does not pass.
- **original_position**: each node and group of the frozen layout has every
  edge within :data:`EDGE` of the canvas of its place in the original.
- **original_regions**: no region the original draws is missing from the
  figure, past :data:`MISSING` of the canvas.
- **crop_structure**: a crop of the original holds a picture, not the
  figure's structure: no arrow ends in it, no line of its text lies in it.

All four are errors: a reconstruction is judged by fidelity, not taste.

The original decides everything but one thing: when the pack comes from a
paper project, a target line that misspells a text of the frozen spec is
frozen with the spec's spelling (:func:`corrected`), because image models
misspell and the spec is what the user confirmed.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from figo.canvas.checks import CheckContext, Finding, register_check
from figo.canvas.geometry import BBox
from figo.canvas.regions import compare, differences
from figo.canvas.scene import Scene
from figo.vector.gate import FigureContext

#: Share of the canvas's width or height each edge of an object, and each line
#: of text, may lie off its place in the original.
EDGE = 0.02
#: Share of the canvas a region the original draws and the figure lacks may cover.
MISSING = 0.005
#: Letters a target line needs before it is corrected to the spec: shorter
#: lines are symbols, subscripts, and panel letters, which sit within an edit
#: or two of many short labels by coincidence.
CORRECT_MIN_LETTERS = 3


def recall_edits(text: str) -> int:
    """Edit budget for a text line: 1 per 10 chars, clamped to [1, 5].

    Longer lines tolerate more OCR noise while short labels stay strict.
    """
    return max(1, min(5, len(text) // 10))


#: Lines one finding lists.
LISTED = 12
#: Share of a crop's shorter side its rim is, where an arrow ending at its
#: frame or text beside it may reach without counting as inside.
CROP_EDGE = 0.1


@dataclass
class ReconstructContext(FigureContext):
    """The figure's check context, with the original's text lines in canvas units."""

    lines: list[tuple[str, BBox]] | None = None


def _lines(context: CheckContext) -> list[tuple[str, BBox]] | None:
    return context.lines if isinstance(context, ReconstructContext) else None


@register_check("text_recall", "coverage")
def _text_recall(scene: Scene, context: CheckContext) -> Iterable[Finding]:
    lines = _lines(context)
    if lines is None or scene.width <= 0:
        return
    reach = EDGE * max(scene.width, scene.height)
    runs = [(squash(run.text), run.bbox) for run in scene.texts if run.bbox]
    lost = []
    for text, where in lines:
        wanted = squash(text)
        if len(wanted) < 2:
            continue  # a stray mark the OCR read as a letter
        near = [t for t, box in runs if box.inset(-reach).intersection_area(where) > 0]
        if not any(within_edits(wanted, t, recall_edits(text)) for t in near):
            lost.append(text)
    if lost:
        listed = ", ".join(f"'{t}'" for t in lost[:LISTED])
        more = " ..." if len(lost) > LISTED else ""
        yield Finding(
            "text_recall",
            "error",
            f"{len(lost)} line(s) of the original are not written as SVG text where "
            f"it shows them: {listed}{more}. Write each as <text> near its place; "
            "text inside a crop does not count.",
        )


@register_check("original_position", "layout")
def _original_position(scene: Scene, context: CheckContext) -> Iterable[Finding]:
    figure = context if isinstance(context, ReconstructContext) else None
    if figure is None or not figure.targets or scene.width <= 0:
        return
    for object_id, target in figure.targets.items():
        obj = scene.objects.get(object_id)
        shape = obj.shape if obj else None
        if shape is None:
            continue  # not drawn: the text and region checks say what is missing
        off = {
            "left": (shape.x - target.x) / scene.width,
            "right": (shape.x2 - target.x2) / scene.width,
            "top": (shape.y - target.y) / scene.height,
            "bottom": (shape.y2 - target.y2) / scene.height,
        }
        bad = {side: gap for side, gap in off.items() if abs(gap) > EDGE}
        if bad:
            sides = ", ".join(f"{side} {gap:+.1%}" for side, gap in bad.items())
            yield Finding(
                "original_position",
                "error",
                f"{object_id} is off its place in the original ({sides} of the "
                f"canvas; at most {EDGE:.0%} per edge).",
                (object_id,),
            )


@register_check("original_regions", "layout")
def _original_regions(scene: Scene, context: CheckContext) -> Iterable[Finding]:
    figure = context if isinstance(context, ReconstructContext) else None
    if figure is None or figure.blueprint is None or figure.render is None:
        return
    area = scene.width * scene.height
    if area <= 0:
        return
    found = differences(
        figure.blueprint, figure.render, (scene.width, scene.height), limit=8
    )
    lacking = [
        d for d in found if d.kind == "missing" and d.canvas.area > MISSING * area
    ]
    if lacking:
        listed = "; ".join(
            f"{d.describe()} ({d.canvas.area / area:.1%} of the canvas)"
            for d in lacking
        )
        yield Finding(
            "original_regions",
            "error",
            f"The original draws {len(lacking)} region(s) the figure lacks: {listed}. "
            "Compare with compare_region([x, y, w, h]); draw it, or place_crop it if it "
            "is a picture.",
        )


@register_check("crop_structure", "layout")
def _crop_structure(scene: Scene, context: CheckContext) -> Iterable[Finding]:
    """A crop of the original holds a picture, not the figure's structure: no
    arrow ends in it and no line of the original's text lies in it. Arrows
    are drawn over pictures, so ones that end inside a crop cross what it
    shows; and what an arrow ends at is a box the figure should draw."""
    lines = _lines(context)
    if lines is None:
        return
    ends = [
        point
        for obj in scene.objects.values()
        if obj.endpoints
        for point in obj.endpoints
    ]
    for obj in scene.objects.values():
        if obj.tag != "image" or obj.bbox is None:
            continue
        if not (obj.source or "").startswith("blueprint/"):
            continue  # icons and generated pictures are not the original's
        # The edge of a crop may meet an arrow that ends at its frame.
        inner = obj.bbox.inset(min(obj.bbox.w, obj.bbox.h) * CROP_EDGE)
        arrows = sum(inner.boundary_offset(x, y) < 0 for x, y in ends)
        texts = [t for t, box in lines if inner.boundary_offset(box.cx, box.cy) < 0]
        if arrows or texts:
            held = ", ".join(filter(None, [
                f"the ends of {arrows} arrow(s)" if arrows else "",
                "the text " + ", ".join(f"'{t}'" for t in texts[:4]) if texts else "",
            ]))  # fmt: skip
            yield Finding(
                "crop_structure",
                "error",
                f"The crop {obj.id} holds {held}: draw what it shows as shapes and "
                "text (trace_part for grids, stacks, and cylinders); crop only pictures.",
                (obj.id,),
            )


def measures(scene: Scene, context: CheckContext) -> dict[str, float | int | None]:
    """How faithful a figure is, as shares for a report (not the gate's verdict):
    lines of the original written near their place, objects within EDGE of
    theirs, the crops of the original, by count and share of the canvas, and
    the residual: the share of the figure that still looks unlike the original
    (:func:`figo.canvas.regions.compare`)."""
    figure = context if isinstance(context, ReconstructContext) else None
    lines = figure.lines if figure else None
    out: dict[str, float | int | None] = {"text_recall": None, "position": None}
    if lines:
        reach = EDGE * max(scene.width, scene.height)
        runs = [(squash(run.text), run.bbox) for run in scene.texts if run.bbox]
        counted = [
            (orig, squash(orig), box) for orig, box in lines if len(squash(orig)) >= 2
        ]
        found = sum(
            any(within_edits(wanted, t, recall_edits(orig))
                for t, box in runs if box.inset(-reach).intersection_area(where) > 0)
            for orig, wanted, where in counted
        )  # fmt: skip
        out["text_recall"] = round(found / len(counted), 3) if counted else None
    if figure and figure.targets and scene.width > 0:
        within = 0
        for object_id, target in figure.targets.items():
            obj = scene.objects.get(object_id)
            shape = obj.shape if obj else None
            if shape is not None and max(
                abs(shape.x - target.x) / scene.width, abs(shape.x2 - target.x2) / scene.width,
                abs(shape.y - target.y) / scene.height, abs(shape.y2 - target.y2) / scene.height,
            ) <= EDGE:  # fmt: skip
                within += 1
        out["position"] = round(within / len(figure.targets), 3)
    crops = [
        o.bbox for o in scene.objects.values()
        if o.tag == "image" and o.bbox and (o.source or "").startswith("blueprint/")
    ]  # fmt: skip
    area = scene.width * scene.height
    out["crops"] = len(crops)
    out["crop_share"] = (
        round(sum(b.area for b in crops) / area, 3) if area > 0 else None
    )
    out["residual_share"] = (
        round(
            compare(figure.blueprint, figure.render, (scene.width, scene.height)).share,
            4,
        )
        if figure and figure.blueprint and figure.render and area > 0
        else None
    )
    return out


def squash(text: str) -> str:
    """Text without case, spaces, or the line breaks a run joins with " / "."""
    return re.sub(r"\s+", "", text.replace(" / ", " ").casefold())


def within_edits(needle: str, hay: str, limit: int) -> bool:
    """Whether ``needle`` occurs in ``hay`` with at most ``limit`` edits
    (insertions, deletions, substitutions; Sellers' approximate substring match)."""
    if needle in hay:
        return True
    previous = [0] * (len(hay) + 1)  # a match may start anywhere in hay
    for i, char in enumerate(needle, 1):
        current = [i] + [0] * len(hay)
        for j, other in enumerate(hay, 1):
            current[j] = min(
                previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (char != other)
            )
        previous = current
    return min(previous) <= limit


def distance(a: str, b: str) -> int:
    """Edits (insertions, deletions, substitutions) between ``a`` and ``b``."""
    previous = list(range(len(b) + 1))
    for i, char in enumerate(a, 1):
        current = [i]
        for j, other in enumerate(b, 1):
            current.append(
                min(
                    previous[j] + 1,
                    current[j - 1] + 1,
                    previous[j - 1] + (char != other),
                )
            )
        previous = current
    return previous[-1]


def corrected(text: str, labels: Sequence[str]) -> str | None:
    """The spec's spelling of an OCR line that misspells one of its texts, or
    ``None`` to keep the line as read.

    The whole line must be within :func:`recall_edits` of one spec text and
    strictly nearer to it than to any other, so a line that names a different
    module ("Decoder" beside a spec "Encoder") is kept. Exact matches, lines
    of fewer than :data:`CORRECT_MIN_LETTERS` letters, and texts with inline
    math (which the OCR reads unreliably) are left alone.
    """
    wanted = squash(text)
    if sum(char.isalpha() for char in wanted) < CORRECT_MIN_LETTERS:
        return None
    spelled: dict[str, str] = {}
    for label in labels:
        if "$" not in label:
            spelled.setdefault(squash(label), label)
    ranked = sorted((distance(wanted, key), key) for key in spelled)
    if not ranked or ranked[0][0] == 0:
        return None
    best, key = ranked[0]
    if best > recall_edits(spelled[key]):
        return None
    if len(ranked) > 1 and ranked[1][0] == best:
        return None  # two spec texts are as near: which one is meant is unknown
    return spelled[key]
