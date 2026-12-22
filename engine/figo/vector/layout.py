"""The layout: the blueprint as a scene graph, the target the SVG reproduces.

The agent reads the blueprint (``blueprint/blueprint.png``, the image a
reconstruction reproduces) and its OCR lines and writes ``layout.json``: a box
for every component and group it draws, other boxes (``extras``), the route of
every arrow, free-standing labels, the illustrations to crop from the
blueprint, and the parts to draw from its pixels (grids, stacks, cylinders).
Coordinates are blueprint pixels, ``[x, y, w, h]`` with the origin
at the top-left corner and y growing downward, so the agent can read them
straight off the image and the OCR boxes.

The layout also decides the structure: which group holds what, and which
group zooms into a module (:func:`structure`).

``submit_layout`` validates the file (:func:`layout_problems`), freezes it,
and compiles the first ``figure.svg`` from it (:mod:`figo.vector.compile`).
Frozen, it is also where the gate holds each object (:func:`targets`).
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field

from figo.canvas.geometry import BBox, length_inside
from figo.figure.spec import Strict, load_model
from figo.vector.parts import PartSpec
from figo.vector.structure import Structure

#: ``[x, y, w, h]`` in blueprint pixels.
Box = Annotated[list[float], Field(min_length=4, max_length=4)]
#: ``[x, y]`` in blueprint pixels.
Point = Annotated[list[float], Field(min_length=2, max_length=2)]
#: Pixels a route may graze a crop's edge, and the crop's border it may run
#: in, before it counts as crossing the picture.
CROP_MARGIN = 6.0
#: How a frame is drawn: ``auto`` fits a regular shape to the blueprint's
#: outline and traces it when none fits; ``traced`` always traces it.
Shape = Literal[
    "auto", "rect", "rounded", "ellipse", "circle", "diamond", "traced", "none"
]


class LayoutNode(Strict):
    """Where one component sits in the blueprint, and how it is drawn."""

    id: str = Field(description="An id you choose, e.g. 'node-encoder'.")
    box: Box = Field(description="The component's frame, tight around its outline.")
    shape: Shape = Field(
        "auto", description="Frame shape; 'none' for a component without a frame."
    )
    lines: list[str] = Field(
        default_factory=list,
        description="Visible text, one entry per line as the blueprint breaks it; "
        "empty reads it off the blueprint.",
    )


class LayoutGroup(Strict):
    """Where one group's frame sits, and its title."""

    id: str
    box: Box
    shape: Shape = "auto"
    title_box: Box | None = Field(None, description="Where the group's title is drawn.")
    title: str | None = Field(
        None, description="Visible title; empty reads it off the title box."
    )
    zooms: str | None = Field(
        None,
        description="Id of the node or extra this group is a zoom-in inset of; the "
        "module stays where the main flow draws it.",
    )


class LayoutExtra(Strict):
    """A box the blueprint draws that is no component of the flow (an
    overview of a stage, say), kept as drawn with its text."""

    id: str = Field(pattern=r"^extra-[a-z0-9][a-z0-9-]*$")
    box: Box
    shape: Shape = "auto"
    lines: list[str] = Field(
        default_factory=list,
        description="Visible text, one entry per line; empty reads it off the blueprint.",
    )


class LayoutEdge(Strict):
    """An arrow of the blueprint; with ``extra``, a line that only points at
    something (a callout), drawn as an extra edge."""

    source: str
    target: str
    points: list[Point] = Field(
        min_length=2,
        description="The arrow's route from source to target: its start, every bend, "
        "and its tip, at any angle. The ends are moved onto the frames when compiled.",
    )
    curve: bool = Field(False, description="Draw a smooth curve through the points.")
    head: Literal["filled", "open", "none"] = "filled"
    both: bool = Field(False, description="A head at the start too.")
    block: bool = Field(
        False, description="A broad filled arrow, traced from the blueprint as drawn."
    )
    dashed: bool | None = Field(None, description="Override the measured dashes.")
    extra: bool = Field(False, description="A callout line rather than a flow arrow.")
    label_box: Box | None = Field(None, description="Where the arrow's label sits.")


class LayoutLabel(Strict):
    """Free-standing text of the blueprint: a panel title, an annotation."""

    id: str = Field(pattern=r"^label-[a-z0-9][a-z0-9-]*$")
    text: str = Field(min_length=1)
    box: Box


class LayoutIllustration(Strict):
    """A picture cropped from the blueprint and embedded as is."""

    id: str = Field(pattern=r"^illus-[a-z0-9][a-z0-9-]*$")
    box: Box = Field(
        description="The crop: a picture. OCR lines the figure writes as SVG text are "
        "painted out of it."
    )
    inside: str | None = Field(
        None,
        description="Id of the node, extra, or group it belongs to, so it moves with it.",
    )


class LayoutPart(Strict):
    """A part made of flat shapes, measured from the blueprint and drawn as
    vectors (:mod:`figo.vector.parts`): you say what it is and count it; the
    compiler measures the rest."""

    id: str = Field(pattern=r"^part-[a-z0-9][a-z0-9-]*$")
    kind: Literal["grid", "stack", "cylinder"] = Field(
        description="grid: rows and columns of boxes (token rows, matrices, heatmaps, "
        "color bars, legend swatches); stack: layers stacked with an offset; cylinder: "
        "a database."
    )
    box: Box = Field(description="The whole part, its outline included.")
    inside: str | None = Field(
        None,
        description="Id of the node, extra, or group it belongs to, so it moves with it.",
    )
    rows: int | None = Field(
        None, ge=1, description="grid: rows of cells, as you count them."
    )
    cols: int | None = Field(
        None, ge=1, description="grid: columns of cells, as you count them."
    )
    layers: int | None = Field(None, ge=1, description="stack: how many layers.")
    style: Literal["sheets", "slices"] | None = Field(
        None,
        description="stack: sheets (flat layers, each shifted from the one behind) or "
        "slices (a block cut into slices, seen at an angle).",
    )


class Layout(Strict):
    nodes: list[LayoutNode] = Field(min_length=1)
    groups: list[LayoutGroup] = Field(default_factory=list)
    extras: list[LayoutExtra] = Field(default_factory=list)
    edges: list[LayoutEdge] = Field(default_factory=list)
    labels: list[LayoutLabel] = Field(default_factory=list)
    illustrations: list[LayoutIllustration] = Field(default_factory=list)
    parts: list[LayoutPart] = Field(default_factory=list)
    font: Literal[
        "serif", "latin-modern", "sans", "dejavu-sans", "carlito", "sans-modern"
    ] = Field(
        "serif",
        description="The face of all text: serif (Termes, Times-like), latin-modern "
        "(Computer Modern), sans (Arimo, Arial-like), dejavu-sans (matplotlib's "
        "default), carlito (Calibri-like), or sans-modern (Inter): the one closest "
        "to the blueprint's.",
    )


def load_layout(path: Path) -> Layout:
    """Read and validate a layout file against its schema.

    Raises:
        ValueError: With every problem listed.
    """
    return load_model(path, Layout, missing="; write it first")


def box(values: list[float]) -> BBox:
    return BBox.from_list(values)


def part_spec(part: LayoutPart) -> PartSpec:
    """The layout's part as :func:`~figo.vector.parts.draw_part` takes it."""
    return PartSpec(
        part.id, part.kind, box(part.box), part.rows, part.cols, part.layers, part.style
    )


def structure(layout: Layout) -> Structure:
    """Which group holds what, and which group zooms into which module."""
    boxes = {
        item.id: box(item.box)
        for item in (*layout.nodes, *layout.extras, *layout.groups)
    }
    zooms = {g.id: g.zooms for g in layout.groups if g.zooms}
    return Structure.of(boxes, (g.id for g in layout.groups), zooms)


def layout_problems(layout: Layout, size: tuple[int, int]) -> list[str]:
    """What keeps a layout from being compiled on a blueprint of ``size`` pixels:
    boxes and points off the blueprint, references to nothing, arrows across
    pictures, and ids used twice."""
    found = _Problems(size)
    owners = {item.id for item in (*layout.nodes, *layout.extras, *layout.groups)}
    for item in (*layout.nodes, *layout.extras, *layout.groups, *layout.labels):
        found.box(item.id, item.box)
    for group in layout.groups:
        if group.title_box is not None:
            found.box(f"{group.id} title_box", group.title_box)
    layout_structure = structure(layout)
    _check_insets(layout, layout_structure, found)
    for edge in layout.edges:
        _check_edge(edge, layout, layout_structure, found)
    for item in (*layout.illustrations, *layout.parts):
        found.box(item.id, item.box)
        if item.inside is not None and item.inside not in owners:
            found.add(f"{item.id}: inside={item.inside!r} is no node, extra, or group")
    for part in layout.parts:
        if problem := part_spec(part).problem():
            found.add(problem)
    names = [
        *(item.id for item in layout.parts),
        *(item.id for item in layout.illustrations),
        *(item.id for item in layout.labels),
        *(item.id for item in layout.extras),
        *(item.id for item in layout.nodes),
    ]
    found.problems += [
        f"{name} is used twice" for name in sorted(set(names)) if names.count(name) > 1
    ]
    return found.problems


class _Problems:
    """The problems of one layout, and the blueprint's bounds they are judged by."""

    #: Pixels a box or point may lie past the blueprint's edge (antialiasing).
    SLACK = 2

    def __init__(self, size: tuple[int, int]) -> None:
        self.width, self.height = size
        self.problems: list[str] = []

    def add(self, problem: str) -> None:
        self.problems.append(problem)

    def box(self, where: str, values: list[float]) -> None:
        item, slack = box(values), self.SLACK
        if item.w <= 0 or item.h <= 0:
            self.add(f"{where}: the box {values} has no area")
        elif (
            item.x < -slack or item.y < -slack
            or item.x2 > self.width + slack or item.y2 > self.height + slack
        ):  # fmt: skip
            self.add(
                f"{where}: the box {values} leaves the {self.width} x {self.height} blueprint"
            )

    def point(self, where: str, point: list[float]) -> None:
        slack = self.SLACK
        if not (
            -slack <= point[0] <= self.width + slack
            and -slack <= point[1] <= self.height + slack
        ):
            self.add(f"{where}: the point {point} leaves the blueprint")


def _check_insets(
    layout: Layout, layout_structure: Structure, found: _Problems
) -> None:
    """An inset zooms into a node or an extra, which sits outside it."""
    modules = {item.id for item in (*layout.nodes, *layout.extras)}
    for inset, module in layout_structure.zooms.items():
        if module not in modules:
            found.add(f"{inset}: zooms={module!r} is no node or extra")
        elif module in layout_structure.members(inset):
            found.add(
                f"{inset} zooms into {module} but holds it; the module sits outside its inset"
            )


def _check_edge(
    edge: LayoutEdge, layout: Layout, layout_structure: Structure, found: _Problems
) -> None:
    """An arrow stays on the blueprint and crosses no picture but its own ends'."""
    where = f"edge {edge.source} -> {edge.target}"
    # A picture is drawn over by no arrow except its own object's: what the
    # blueprint shows there is the picture, and the arrow would cut it.
    ends = layout_structure.ends(edge.source) | layout_structure.ends(edge.target)
    route = [(p[0], p[1]) for p in edge.points]
    for crop in layout.illustrations:
        if (
            crop.inside not in ends
            and length_inside(route, box(crop.box).inset(CROP_MARGIN)) > CROP_MARGIN
        ):
            found.add(
                f"{where} crosses the picture {crop.id}; route it around the crop, "
                "or tighten the crop"
            )
    for point in edge.points:
        found.point(where, point)
    if edge.label_box is not None:
        found.box(f"{where} label_box", edge.label_box)


@dataclass(frozen=True)
class Scale:
    """Blueprint pixels to canvas units, per axis.

    The axes scale separately: a blueprint whose aspect ratio is a little off
    the canvas's is stretched to it rather than letterboxed, so the layout
    fills the canvas the way it filled the image.
    """

    x: float
    y: float

    @classmethod
    def of(cls, size: tuple[int, int], canvas: tuple[float, float]) -> Scale:
        return cls(canvas[0] / size[0], canvas[1] / size[1])

    def box(self, values: list[float] | BBox) -> BBox:
        item = values if isinstance(values, BBox) else box(values)
        return BBox(item.x * self.x, item.y * self.y, item.w * self.x, item.h * self.y)

    def point(self, values: list[float] | tuple[float, float]) -> tuple[float, float]:
        return (values[0] * self.x, values[1] * self.y)

    @property
    def mean(self) -> float:
        """Scale of lengths that have no direction: font sizes, stroke widths, radii."""
        return (self.x + self.y) / 2


def targets(layout: Layout, scale: Scale) -> dict[str, BBox]:
    """Where each node, extra, and group should sit on the canvas, from the frozen layout."""
    return {
        item.id: scale.box(item.box)
        for item in (*layout.nodes, *layout.extras, *layout.groups)
    }
