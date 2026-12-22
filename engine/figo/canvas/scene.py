"""The scene: an object-level view of a figure that checks and diffs read.

Objects come from source annotations (``ph-role`` and ``id``; see
``docs/representation.md``); their boxes, text boxes, font sizes, and edge
endpoints were measured by the browser. Coordinates are canvas units: the
SVG's user units, with the viewBox origin at (0, 0).
"""

from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from figo.canvas.geometry import BBox

#: Roles with layout meaning. Elements with an ``id`` but no role become ``element``.
SEMANTIC_ROLES = (
    "node", "extra", "edge", "extra-edge", "group", "label", "title", "legend",
)  # fmt: skip
#: Roles of framed boxes: what overlaps, overflow, and arrows are judged against.
FRAMED_ROLES = ("node", "extra")
#: Roles of arrows: an ``extra-edge`` is drawn and checked like an edge, but
#: stands for no relation of a task's spec.
EDGE_ROLES = ("edge", "extra-edge")


@dataclass
class TextRun:
    """One ``<text>`` element, its ``<tspan>`` lines included."""

    #: Whitespace-collapsed text; multiple lines are joined with " / ".
    text: str
    bbox: BBox | None
    #: Smallest font size of its runs, in canvas units (not points); checks
    #: convert with the print width.
    font_size: float | None
    #: Nearest enclosing object with a role and an id.
    owner: str | None
    #: Element index (``ph-idx``); not stored in ``scene.json``.
    element_index: int = -1

    def to_dict(self) -> dict[str, Any]:
        return {
            "text": self.text,
            "bbox": self.bbox.to_list() if self.bbox else None,
            "font_size": round(self.font_size, 2) if self.font_size else None,
            "owner": self.owner,
        }


@dataclass
class SceneObject:
    """An addressable object: a node, edge, group, label, or plain element."""

    id: str
    role: str
    tag: str
    #: The element's measured box; ``None`` when it renders nothing.
    bbox: BBox | None = None
    #: Outline of a node, group, or legend; its text and members must stay
    #: inside it.
    frame: BBox | None = None
    #: ``ph-label`` if set, else derived from the directly owned text.
    label: str | None = None
    #: Text inside the object in document order, nested objects included.
    texts: list[str] = field(default_factory=list)
    #: Nearest enclosing object with a role and an id.
    parent: str | None = None
    #: ``ph-source``: where in the input the object comes from.
    source: str | None = None
    #: ``ph-from`` and ``ph-to``: the objects an edge connects.
    edge_from: str | None = None
    edge_to: str | None = None
    #: Markers on the edge's drawn paths (``marker-start``/``marker-end``),
    #: as ``url(#id)``; empty for other objects.
    markers: list[str] = field(default_factory=list)
    #: First and last point of an edge's drawn path, in canvas coordinates.
    endpoints: tuple[tuple[float, float], tuple[float, float]] | None = None
    #: Points along an edge's drawn path, ends included, in canvas coordinates.
    route: list[tuple[float, float]] = field(default_factory=list)
    #: Presentation attributes compared by diffs (``svg.KEPT_ATTRS``).
    attrs: dict[str, str] = field(default_factory=dict)
    #: Smallest font size of text inside the object, in canvas units.
    #: Element index (``ph-idx``); not stored in ``scene.json``.
    element_index: int = -1

    @property
    def shape(self) -> BBox | None:
        """The box checks measure the object by: its frame, else its measured box."""
        return self.frame or self.bbox

    def to_dict(self) -> dict[str, Any]:
        """Compact JSON form for ``scene.json`` and ``inspect_objects``.

        Empty fields are left out, ``texts`` keeps its first 8 entries, and
        boxes and endpoints are rounded to 0.1 canvas units.
        """
        data: dict[str, Any] = {"id": self.id, "role": self.role, "tag": self.tag}
        if self.label:
            data["label"] = self.label
        if self.texts:
            data["texts"] = self.texts[:8]
        if self.bbox:
            data["bbox"] = self.bbox.to_list()
        if self.frame:
            data["frame"] = self.frame.to_list()
        for key in ("parent", "source", "edge_from", "edge_to"):
            if (value := getattr(self, key)) is not None:
                data[key] = value
        if self.endpoints:
            data["endpoints"] = [
                [round(v, 1) for v in point] for point in self.endpoints
            ]
        if self.route:
            # Stored simplified: an orthogonal route keeps only its corners.
            data["route"] = [
                [round(v, 1) for v in point] for point in simplify(self.route, 0.5)
            ]
        if self.attrs:
            data["attrs"] = self.attrs
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SceneObject:
        """Read back an object written by :meth:`to_dict`; ``element_index`` is lost."""
        endpoints = data.get("endpoints")
        return cls(
            id=data["id"],
            role=data["role"],
            tag=data.get("tag", ""),
            bbox=BBox.from_list(data["bbox"]) if data.get("bbox") else None,
            frame=BBox.from_list(data["frame"]) if data.get("frame") else None,
            label=data.get("label"),
            texts=list(data.get("texts", [])),
            parent=data.get("parent"),
            source=data.get("source"),
            edge_from=data.get("edge_from"),
            edge_to=data.get("edge_to"),
            endpoints=(tuple(endpoints[0]), tuple(endpoints[1])) if endpoints else None,
            route=[tuple(point) for point in data.get("route", [])],
            attrs=dict(data.get("attrs", {})),
        )


@dataclass
class Scene:
    """All objects and text of one figure, in canvas coordinates."""

    #: Canvas size in viewBox units.
    width: float
    height: float
    objects: dict[str, SceneObject] = field(default_factory=dict)
    texts: list[TextRun] = field(default_factory=list)
    #: IDs used by more than one element; the first one defines the object.
    duplicate_ids: list[str] = field(default_factory=list)
    #: Elements carrying ``ph-role`` without an ``id``.
    unnamed_semantic: list[str] = field(default_factory=list)
    #: Referenced external files (``<image href>``).
    assets: list[str] = field(default_factory=list)
    #: Problems met while building the scene, such as an unknown canvas size.
    warnings: list[str] = field(default_factory=list)

    @property
    def canvas(self) -> BBox:
        """The canvas; scene coordinates start at its top-left corner."""
        return BBox(0.0, 0.0, self.width, self.height)

    def semantic(self) -> list[SceneObject]:
        """Objects with a layout role (excludes plain ``element`` objects)."""
        return [obj for obj in self.objects.values() if obj.role != "element"]

    def by_role(self, *roles: str) -> list[SceneObject]:
        return [obj for obj in self.objects.values() if obj.role in roles]

    def ancestors(self, object_id: str) -> list[str]:
        """Return semantic ancestor IDs, nearest first."""
        chain: list[str] = []
        current = self.objects.get(object_id)
        while current is not None and current.parent and current.parent not in chain:
            chain.append(current.parent)
            current = self.objects.get(current.parent)
        return chain

    def summary(self) -> dict[str, Any]:
        """Canvas size, object counts by role, and the number of text runs.

        :meth:`to_dict` starts from these fields and replaces the counts with
        the full object list.
        """
        roles = Counter(obj.role for obj in self.objects.values())
        return {
            "canvas": [round(self.width, 1), round(self.height, 1)],
            "objects": dict(roles),
            "text_runs": len(self.texts),
        }

    def to_dict(self) -> dict[str, Any]:
        """Full JSON form, stored as a revision's ``scene.json``."""
        return {
            **self.summary(),
            "objects": [obj.to_dict() for obj in self.objects.values()],
            "texts": [run.to_dict() for run in self.texts],
            "duplicate_ids": self.duplicate_ids,
            "unnamed_semantic": self.unnamed_semantic,
            "assets": self.assets,
            "warnings": self.warnings,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Scene:
        """Read back a scene written by :meth:`to_dict`; element indices are lost."""
        canvas = data.get("canvas", [0, 0])
        objects = [SceneObject.from_dict(item) for item in data.get("objects", [])]
        texts = [
            TextRun(
                text=item["text"],
                bbox=BBox.from_list(item["bbox"]) if item.get("bbox") else None,
                font_size=item.get("font_size"),
                owner=item.get("owner"),
            )
            for item in data.get("texts", [])
        ]
        return cls(
            width=float(canvas[0]),
            height=float(canvas[1]),
            objects={obj.id: obj for obj in objects},
            texts=texts,
            duplicate_ids=list(data.get("duplicate_ids", [])),
            unnamed_semantic=list(data.get("unnamed_semantic", [])),
            assets=list(data.get("assets", [])),
            warnings=list(data.get("warnings", [])),
        )


def simplify(
    points: list[tuple[float, float]], tolerance: float
) -> list[tuple[float, float]]:
    """Ramer-Douglas-Peucker: drop points within ``tolerance`` of the line through their neighbors."""
    if len(points) < 3:
        return list(points)
    (x0, y0), (x1, y1) = points[0], points[-1]
    length = math.hypot(x1 - x0, y1 - y0)

    def gap(point: tuple[float, float]) -> float:
        if length == 0:
            return math.hypot(point[0] - x0, point[1] - y0)
        return abs((x1 - x0) * (y0 - point[1]) - (x0 - point[0]) * (y1 - y0)) / length

    index, worst = max(
        ((i, gap(point)) for i, point in enumerate(points[1:-1], 1)),
        key=lambda item: item[1],
    )
    if worst <= tolerance:
        return [points[0], points[-1]]
    return simplify(points[: index + 1], tolerance)[:-1] + simplify(
        points[index:], tolerance
    )
