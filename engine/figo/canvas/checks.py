"""Deterministic checks over a measured scene, grouped into the gate's classes.

Checks are the environment's own judgement, independent of any model. Every
scene they read was measured by the browser, so geometric findings are exact.
Each check belongs to one class of the hard gate (``docs/design.md`` §8) and
yields findings with a severity:

* ``error``: the figure is not done (dangling edge, text outside its box,
  overlapping nodes, content off the canvas). Errors fail the gate.
* ``warning``: likely a problem worth a look.
* ``info``: context for the agent.

Register a check with :func:`register_check`. :data:`SCENE_CHECKS` are the
canvas's own, which need nothing but the scene; a task adds checks of its own
and passes what they need in a subclass of :class:`CheckContext`.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from itertools import pairwise
from pathlib import Path
from typing import Any, Literal

from figo.canvas.geometry import BBox, crossings, length_inside
from figo.canvas.scene import (
    EDGE_ROLES,
    FRAMED_ROLES,
    SEMANTIC_ROLES,
    Scene,
    SceneObject,
    simplify,
)

Severity = Literal["error", "warning", "info"]
#: Sort rank of severities: errors first.
_ORDER = {"error": 0, "warning": 1, "info": 2}
#: Classes of the hard gate, in report order.
GATE_CLASSES = ("coverage", "layout", "size", "assets", "export")


@dataclass(frozen=True)
class Finding:
    """One problem or observation about the scene."""

    check: str
    severity: Severity
    message: str
    #: IDs of the objects the finding concerns.
    ids: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "check": self.check,
            "severity": self.severity,
            "message": self.message,
        }
        if self.ids:
            data["ids"] = list(self.ids)
        return data


#: Allowed slack in canvas units for containment and anchoring.
TOLERANCE = 2.0
#: Overlap, as a fraction of the smaller box's area, above which two nodes
#: (or a text and a picture) count as overlapping.
OVERLAP_RATIO = 0.02


@dataclass
class CheckContext:
    """Task options that parameterize checks."""

    #: Directory that relative asset references resolve against.
    base_dir: Path | None = None


@dataclass
class CheckReport:
    """All findings of one check run."""

    findings: list[Finding] = field(default_factory=list)
    #: Names of the checks that ran, in order.
    checks: list[str] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return not any(f.severity == "error" for f in self.findings)

    def counts(self) -> dict[str, int]:
        counter = Counter(f.severity for f in self.findings)
        return {
            severity: counter.get(severity, 0)
            for severity in ("error", "warning", "info")
        }

    def classes(self) -> dict[str, dict[str, Any]]:
        """Errors and warnings per gate class of the checks that ran."""
        ran = {gate_class(name) for name in self.checks}
        summary = {
            name: {"passed": True, "errors": 0, "warnings": 0}
            for name in GATE_CLASSES
            if name in ran
        }
        for finding in self.findings:
            entry = summary.setdefault(
                gate_class(finding.check), {"passed": True, "errors": 0, "warnings": 0}
            )
            if finding.severity == "error":
                entry["errors"] += 1
                entry["passed"] = False
            elif finding.severity == "warning":
                entry["warnings"] += 1
        return summary

    def to_dict(self, *, limit: int | None = None) -> dict[str, Any]:
        """Serialize with findings sorted by severity, errors first.

        Args:
            limit: Maximum findings to list; the rest are counted in
                ``omitted_findings``. Counts always cover every finding.
        """
        findings = sorted(self.findings, key=lambda f: _ORDER[f.severity])
        shown = findings if limit is None else findings[:limit]
        data: dict[str, Any] = {
            "passed": self.passed,
            "counts": self.counts(),
            "classes": self.classes(),
            "checks": self.checks,
            "findings": [f.to_dict() for f in shown],
        }
        if limit is not None and len(findings) > limit:
            data["omitted_findings"] = len(findings) - limit
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> CheckReport:
        return cls(
            findings=[
                Finding(
                    check=item["check"],
                    severity=item["severity"],
                    message=item["message"],
                    ids=tuple(item.get("ids", ())),
                )
                for item in data.get("findings", [])
            ],
            checks=list(data.get("checks", [])),
        )


#: A check reads the scene and the task options and yields findings. It must not
#: modify the scene, which is stored after the checks run.
Check = Callable[[Scene, CheckContext], Iterable[Finding]]
#: Registered checks by name, with the gate class each belongs to.
CHECKS: dict[str, tuple[str, Check]] = {}

#: The canvas's own scene checks, in report order.
SCENE_CHECKS = (
    "canvas_defined", "duplicate_ids", "semantic_ids", "unknown_roles",
    "annotation_coverage", "edge_references", "edge_anchors", "edge_markers",
    "node_overlap",
    "text_overflow", "text_collision", "group_containment", "canvas_bounds",
    "edge_crosses_node", "edge_crosses_text", "edge_label_overlap",
    "edge_crossing", "edge_group_reentry", "edge_crosses_image", "text_over_image",
    "image_order", "missing_assets",
)  # fmt: skip


def register_check(name: str, gate: str) -> Callable[[Check], Check]:
    """Register a check under ``name`` in gate class ``gate``."""
    if gate not in GATE_CLASSES:
        raise ValueError(f"unknown gate class {gate!r}")

    def decorate(check: Check) -> Check:
        if name in CHECKS:
            raise ValueError(f"check already registered: {name}")
        CHECKS[name] = (gate, check)
        return check

    return decorate


def gate_class(check: str) -> str:
    """Gate class of a check; findings that come from no registered check
    (the export and measurement steps) carry their class as the check name."""
    return CHECKS[check][0] if check in CHECKS else check


def run_checks(
    scene: Scene, names: Sequence[str], context: CheckContext
) -> CheckReport:
    """Run the named checks and collect their findings."""
    report = CheckReport(checks=list(names))
    for name in names:
        report.findings.extend(CHECKS[name][1](scene, context))
    return report


# ---------------------------------------------------------------------------
# Structure
# ---------------------------------------------------------------------------


@register_check("canvas_defined", "layout")
def _canvas_defined(scene: Scene, context: CheckContext) -> Iterable[Finding]:
    if scene.width <= 0 or scene.height <= 0:
        yield Finding("canvas_defined", "error", "Canvas size is unknown; set viewBox.")


@register_check("duplicate_ids", "layout")
def _duplicate_ids(scene: Scene, context: CheckContext) -> Iterable[Finding]:
    if scene.duplicate_ids:
        yield Finding(
            "duplicate_ids", "error", "IDs must be unique.", tuple(scene.duplicate_ids)
        )


@register_check("semantic_ids", "layout")
def _semantic_ids(scene: Scene, context: CheckContext) -> Iterable[Finding]:
    if scene.unnamed_semantic:
        sample = ", ".join(scene.unnamed_semantic[:5])
        yield Finding(
            "semantic_ids", "error", f"Elements with ph-role need an id: {sample}"
        )


@register_check("unknown_roles", "layout")
def _unknown_roles(scene: Scene, context: CheckContext) -> Iterable[Finding]:
    unknown = [
        o.id
        for o in scene.objects.values()
        if o.role != "element" and o.role not in SEMANTIC_ROLES
    ]
    if unknown:
        roles = ", ".join(SEMANTIC_ROLES)
        yield Finding(
            "unknown_roles",
            "warning",
            f"Unknown ph-role values; use one of: {roles}.",
            tuple(unknown),
        )


@register_check("annotation_coverage", "layout")
def _annotation_coverage(scene: Scene, context: CheckContext) -> Iterable[Finding]:
    if not scene.semantic():
        yield Finding(
            "annotation_coverage",
            "warning",
            "No ph-role annotations found; structural checks and diffs are limited.",
        )


@register_check("edge_references", "layout")
def _edge_references(scene: Scene, context: CheckContext) -> Iterable[Finding]:
    for edge in scene.by_role(*EDGE_ROLES):
        for side, target in (
            ("ph-from", edge.edge_from),
            ("ph-to", edge.edge_to),
        ):
            if not target:
                yield Finding(
                    "edge_references", "error", f"Edge lacks {side}.", (edge.id,)
                )
            elif target not in scene.objects:
                yield Finding(
                    "edge_references",
                    "error",
                    f"Edge {side}={target!r} names no object.",
                    (edge.id,),
                )


# ---------------------------------------------------------------------------
# Layout
# ---------------------------------------------------------------------------


@register_check("node_overlap", "layout")
def _node_overlap(scene: Scene, context: CheckContext) -> Iterable[Finding]:
    boxes = [o for o in scene.by_role(*FRAMED_ROLES) if o.shape]
    for i, first in enumerate(boxes):
        first_ancestors = set(scene.ancestors(first.id))
        for second in boxes[i + 1 :]:
            # Nesting is not overlap: skip pairs where one is an ancestor of the other.
            if second.id in first_ancestors or first.id in scene.ancestors(second.id):
                continue
            box_a, box_b = first.shape, second.shape
            assert box_a is not None and box_b is not None
            ratio = box_a.overlap_ratio(box_b)
            if ratio > OVERLAP_RATIO:
                yield Finding(
                    "node_overlap",
                    "error",
                    f"{first.id} and {second.id} overlap ({ratio:.0%} of the smaller one).",
                    (first.id, second.id),
                )


@register_check("text_overflow", "layout")
def _text_overflow(scene: Scene, context: CheckContext) -> Iterable[Finding]:
    for run in scene.texts:
        # Only text owned by a framed node or legend has a box to stay in; the
        # owner is the nearest ancestor with a role and an id.
        owner = scene.objects.get(run.owner) if run.owner else None
        if (
            owner is None
            or owner.role not in (*FRAMED_ROLES, "legend")
            or not owner.frame
            or not run.bbox
        ):
            continue
        if not owner.frame.contains(run.bbox, TOLERANCE):
            yield Finding(
                "text_overflow",
                "error",
                f"Text {run.text[:40]!r} extends outside its {owner.role} frame "
                f"by {_overhang(owner.frame, run.bbox):.0f} units.",
                (owner.id,),
            )


def _overhang(outer: BBox, inner: BBox) -> float:
    """How far ``inner`` sticks out of ``outer`` at its worst side."""
    return max(
        outer.x - inner.x,
        inner.x2 - outer.x2,
        outer.y - inner.y,
        inner.y2 - outer.y2,
        0.0,
    )


@register_check("text_collision", "layout")
def _text_collision(scene: Scene, context: CheckContext) -> Iterable[Finding]:
    runs = [run for run in scene.texts if run.bbox]
    for i, first in enumerate(runs):
        for second in runs[i + 1 :]:
            assert first.bbox is not None and second.bbox is not None
            # Texts collide when they share more than 15% of the smaller box.
            if first.bbox.overlap_ratio(second.bbox) > 0.15:
                ids = tuple(sorted({o for o in (first.owner, second.owner) if o}))
                yield Finding(
                    "text_collision",
                    "error",
                    f"Texts {first.text[:25]!r} and {second.text[:25]!r} overlap.",
                    ids,
                )


@register_check("edge_anchors", "layout")
def _edge_anchors(scene: Scene, context: CheckContext) -> Iterable[Finding]:
    # Allowed gap: twice the containment slack, or 0.6% of the canvas's longer
    # side when that is larger, so the slack grows with the canvas.
    tolerance = max(TOLERANCE * 2, 0.006 * max(scene.width, scene.height))
    for edge in scene.by_role(*EDGE_ROLES):
        source, target = (
            scene.objects.get(edge.edge_from or ""),
            scene.objects.get(edge.edge_to or ""),
        )
        if edge.endpoints is None or source is None or target is None:
            continue
        box_s, box_t = source.shape, target.shape
        if box_s is None or box_t is None:
            continue
        # Offsets are signed distances to each node's shape: positive outside
        # (a gap), negative inside.
        start, end = edge.endpoints
        forward = (box_s.boundary_offset(*start), box_t.boundary_offset(*end))
        backward = (box_t.boundary_offset(*start), box_s.boundary_offset(*end))
        # If the path fits the reversed pairing better by more than the
        # tolerance, it was drawn from target to source: warn about the
        # arrowhead and judge the anchors on the reversed pairing, so the
        # reversal is not also reported as two gaps.
        if max(map(abs, backward)) + tolerance < max(map(abs, forward)):
            yield Finding(
                "edge_anchors",
                "warning",
                f"{edge.id} runs from target to source; its arrowhead may point the wrong way.",
                (edge.id,),
            )
            forward = backward
        for label, offset, node in (
            ("start", forward[0], edge.edge_from),
            ("end", forward[1], edge.edge_to),
        ):
            if offset > tolerance:
                yield Finding(
                    "edge_anchors",
                    "error",
                    f"{edge.id} {label}s {offset:.0f} units away from {node}.",
                    (edge.id,),
                )
            elif offset < -tolerance:
                yield Finding(
                    "edge_anchors",
                    "warning",
                    f"{edge.id} {label}s {-offset:.0f} units inside {node}; the arrowhead may be hidden.",
                    (edge.id,),
                )


#: The arrowheads the compiler draws: one marker per measured color and size.
_COMPILER_MARKER = re.compile(r"url\(#ph-arrow(?:-\d+)?\)")


@register_check("edge_markers", "layout")
def _edge_markers(scene: Scene, context: CheckContext) -> Iterable[Finding]:
    """A layout edge keeps the compiler's measured arrowhead, not a hand one."""
    for edge in scene.by_role("edge"):
        for marker in edge.markers:
            if not _COMPILER_MARKER.fullmatch(marker.strip()):
                yield Finding(
                    "edge_markers",
                    "error",
                    f"{edge.id} uses its own arrowhead ({marker}); keep the compiler's "
                    "measured arrow (ph-arrow), or redraw the edge with draw_arrow; "
                    "do not write an arrow marker yourself.",
                    (edge.id,),
                )


@register_check("group_containment", "layout")
def _group_containment(scene: Scene, context: CheckContext) -> Iterable[Finding]:
    for obj in scene.objects.values():
        # ``parent`` is the nearest annotated ancestor, so only direct members
        # of a framed group are checked against it.
        if obj.role not in (*FRAMED_ROLES, "label") or not obj.parent:
            continue
        group = scene.objects.get(obj.parent)
        shape = obj.shape
        if group is None or group.role != "group" or not group.frame or shape is None:
            continue
        if not group.frame.contains(shape, TOLERANCE):
            yield Finding(
                "group_containment",
                "error",
                f"{obj.id} sticks out of group {group.id} by "
                f"{_overhang(group.frame, shape):.0f} units.",
                (obj.id, group.id),
            )


@register_check("canvas_bounds", "layout")
def _canvas_bounds(scene: Scene, context: CheckContext) -> Iterable[Finding]:
    if scene.width <= 0 or scene.height <= 0:
        return
    canvas = scene.canvas
    outside = [
        obj.id
        for obj in scene.semantic()
        if obj.bbox is not None and not canvas.contains(obj.bbox, TOLERANCE)
    ]
    if outside:
        yield Finding(
            "canvas_bounds",
            "error",
            "Objects extend beyond the canvas.",
            tuple(outside),
        )
    # Text runs are checked on their own too, which covers text outside any
    # annotated object.
    clipped = [
        run.text[:30]
        for run in scene.texts
        if run.bbox and not canvas.contains(run.bbox, TOLERANCE)
    ]
    if clipped:
        yield Finding(
            "canvas_bounds", "error", f"Text extends beyond the canvas: {clipped[:5]}"
        )


# ---------------------------------------------------------------------------
# Edges against nodes, text, and each other
# ---------------------------------------------------------------------------

#: Length, in canvas units, an edge may run inside a frame or across text
#: before it counts as crossing it: antialiased ends and a line's own width
#: graze shapes they merely touch.
CROSS_SLACK = 4.0


@dataclass(frozen=True)
class _Route:
    """An edge's drawn path with its bounding box, which lets the checks skip
    boxes the path cannot reach before walking its ~400 points."""

    edge: SceneObject
    points: list[tuple[float, float]]
    bounds: BBox

    def inside(self, box: BBox) -> float:
        """Length of the path strictly inside ``box``."""
        return length_inside(self.points, box) if self.bounds.touches(box) else 0.0


def _routes(scene: Scene) -> list[_Route]:
    """Every edge with a measured path of at least two points."""
    routes = []
    for edge in scene.by_role(*EDGE_ROLES):
        if len(edge.route) < 2:
            continue
        routes.append(_Route(edge, list(edge.route), BBox.from_points(edge.route)))
    return routes


def _shaped(objects: Iterable[SceneObject]) -> list[tuple[SceneObject, BBox]]:
    """The objects that have a shape, paired with it."""
    return [(obj, shape) for obj in objects if (shape := obj.shape) is not None]


@register_check("edge_crosses_node", "layout")
def _edge_crosses_node(scene: Scene, context: CheckContext) -> Iterable[Finding]:
    nodes = _shaped(scene.by_role(*FRAMED_ROLES))
    for route in _routes(scene):
        edge = route.edge
        # An edge may run inside the objects it connects and their ancestors
        # (it leaves a node nested in another node through the outer one).
        allowed = {edge.edge_from, edge.edge_to}
        for end in (edge.edge_from, edge.edge_to):
            allowed.update(scene.ancestors(end or ""))
        for node, shape in nodes:
            if node.id in allowed:
                continue
            inside = route.inside(shape.inset(TOLERANCE))
            if inside > CROSS_SLACK:
                yield Finding(
                    "edge_crosses_node",
                    "error",
                    f"{edge.id} passes through {node.id} for {inside:.0f} units; route it "
                    "around the frame.",
                    (edge.id, node.id),
                )


@register_check("edge_crosses_text", "layout")
def _edge_crosses_text(scene: Scene, context: CheckContext) -> Iterable[Finding]:
    routes = _routes(scene)
    for run in scene.texts:
        owner = scene.objects.get(run.owner) if run.owner else None
        # Edge labels have their own check, which also names the edge they sit on.
        if run.bbox is None or (owner is not None and owner.role in EDGE_ROLES):
            continue
        # Text boxes include the line's ascent and descent; trim a fifth of the
        # height so a line passing just above the glyphs is not a crossing.
        glyphs = BBox(
            run.bbox.x, run.bbox.y + run.bbox.h * 0.2, run.bbox.w, run.bbox.h * 0.6
        )
        for route in routes:
            if route.inside(glyphs) > CROSS_SLACK / 2:
                yield Finding(
                    "edge_crosses_text",
                    "error",
                    f"{route.edge.id} crosses the text {run.text[:30]!r}.",
                    tuple(i for i in (route.edge.id, run.owner) if i),
                )


@register_check("edge_label_overlap", "layout")
def _edge_label_overlap(scene: Scene, context: CheckContext) -> Iterable[Finding]:
    routes = _routes(scene)
    nodes = _shaped(scene.by_role(*FRAMED_ROLES))
    for run in scene.texts:
        owner = scene.objects.get(run.owner) if run.owner else None
        if run.bbox is None or owner is None or owner.role not in EDGE_ROLES:
            continue
        for route in routes:
            if route.edge.id != owner.id and route.inside(run.bbox) > CROSS_SLACK / 2:
                yield Finding(
                    "edge_label_overlap",
                    "error",
                    f"The label {run.text[:30]!r} of {owner.id} lies on {route.edge.id}.",
                    (owner.id, route.edge.id),
                )
        for node, shape in nodes:
            if run.bbox.overlap_ratio(shape) > OVERLAP_RATIO:
                yield Finding(
                    "edge_label_overlap",
                    "error",
                    f"The label {run.text[:30]!r} of {owner.id} covers {node.id}.",
                    (owner.id, node.id),
                )


@register_check("edge_crossing", "layout")
def _edge_crossing(scene: Scene, context: CheckContext) -> Iterable[Finding]:
    # Simplified to their corners, routes compare segment by segment cheaply.
    edges = [(r.edge, simplify(r.points, 0.5)) for r in _routes(scene)]
    near = max(TOLERANCE * 3, 6.0)
    for i, (first, route_a) in enumerate(edges):
        for second, route_b in edges[i + 1 :]:
            ends = [route_a[0], route_a[-1], route_b[0], route_b[-1]]
            # Edges that meet at a shared node touch there; that is not a crossing.
            points = [
                p
                for p in crossings(route_a, route_b)
                if all(abs(p[0] - e[0]) + abs(p[1] - e[1]) > near for e in ends)
            ]
            if points:
                x, y = points[0]
                yield Finding(
                    "edge_crossing",
                    "warning",
                    f"{first.id} and {second.id} cross {len(points)} time(s), first at "
                    f"({x:.0f}, {y:.0f}).",
                    (first.id, second.id),
                )


@register_check("edge_group_reentry", "layout")
def _edge_group_reentry(scene: Scene, context: CheckContext) -> Iterable[Finding]:
    groups = _shaped(scene.by_role("group"))
    for route in _routes(scene):
        for group, shape in groups:
            inside = [shape.holds(x, y) for x, y in route.points]
            changes = sum(1 for a, b in pairwise(inside) if a != b)
            # Leaving or entering once, or passing through once, is fine.
            if changes > 2:
                yield Finding(
                    "edge_group_reentry",
                    "warning",
                    f"{route.edge.id} crosses the frame of {group.id} {changes} times; "
                    "route it in or out once.",
                    (route.edge.id, group.id),
                )


# ---------------------------------------------------------------------------
# Pictures
# ---------------------------------------------------------------------------
# A picture is drawn content like a frame: an arrow or a text that lands on a
# picture not its own cuts into it. Pictures are ``<image>`` elements with an
# id; one belongs to the objects that hold it.


def _pictures(scene: Scene) -> list[tuple[SceneObject, BBox]]:
    return [
        (obj, obj.bbox)
        for obj in scene.objects.values()
        if obj.tag == "image" and obj.bbox is not None
    ]


@register_check("edge_crosses_image", "layout")
def _edge_crosses_image(scene: Scene, context: CheckContext) -> Iterable[Finding]:
    pictures = _pictures(scene)
    for route in _routes(scene):
        edge = route.edge
        for picture, shape in pictures:
            if {edge.edge_from, edge.edge_to} & set(scene.ancestors(picture.id)):
                continue  # the picture of an end: the arrow may reach into it
            inside = route.inside(shape.inset(TOLERANCE))
            if inside > CROSS_SLACK:
                yield Finding(
                    "edge_crosses_image",
                    "error",
                    f"{edge.id} passes over the picture {picture.id} for {inside:.0f} "
                    "units; route it around the picture.",
                    (edge.id, picture.id),
                )


@register_check("text_over_image", "layout")
def _text_over_image(scene: Scene, context: CheckContext) -> Iterable[Finding]:
    pictures = _pictures(scene)
    for run in scene.texts:
        if run.bbox is None:
            continue
        # Text may sit on pictures of its own object or of the objects holding it.
        related = {run.owner, *scene.ancestors(run.owner or "")} - {None}
        for picture, shape in pictures:
            if related & set(scene.ancestors(picture.id)):
                continue
            if run.bbox.overlap_ratio(shape) > 0.15:
                yield Finding(
                    "text_over_image",
                    "warning",
                    f"The text {run.text[:30]!r} lies on the picture {picture.id}.",
                    tuple(i for i in (run.owner, picture.id) if i),
                )


@register_check("image_order", "layout")
def _image_order(scene: Scene, context: CheckContext) -> Iterable[Finding]:
    """Pictures go below arrows and text: one drawn later covers them."""
    routes = _routes(scene)
    for picture, shape in _pictures(scene):
        covered = [
            route.edge.id
            for route in routes
            if route.edge.element_index < picture.element_index
            and route.inside(shape) > CROSS_SLACK
        ] + [
            repr(run.text[:20])
            for run in scene.texts
            if run.bbox is not None
            and run.element_index < picture.element_index
            and run.bbox.overlap_ratio(shape) > 0.15
        ]
        if covered:
            yield Finding(
                "image_order",
                "warning",
                f"The picture {picture.id} is drawn over {', '.join(covered[:5])}; move "
                "it before them in the file (pictures, then arrows, then text).",
                (picture.id,),
            )


# ---------------------------------------------------------------------------
# Assets
# ---------------------------------------------------------------------------


@register_check("missing_assets", "assets")
def _missing_assets(scene: Scene, context: CheckContext) -> Iterable[Finding]:
    if context.base_dir is None:
        return
    # Data URIs, remote URLs, and same-document references need no file; a
    # fragment after a file name is dropped before the lookup.
    missing = [
        ref
        for ref in scene.assets
        if not ref.startswith(("data:", "http://", "https://", "#"))
        and not (context.base_dir / ref.split("#", 1)[0]).is_file()
    ]
    if missing:
        yield Finding(
            "missing_assets", "error", f"Referenced files do not exist: {missing[:10]}"
        )
