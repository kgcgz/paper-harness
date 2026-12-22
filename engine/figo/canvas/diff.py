"""Diffs: between two scenes by stable IDs, and between two pictures pixel by
pixel.

``diff_revisions`` uses it to show what changed between two revisions: which
objects were added, removed, or changed, and which fields changed.

The scene diff shows what changed between revisions: which objects were
added, removed, or changed, and which fields. An object counts as changed
only when its *own* content changes: its
attributes, its directly owned text, or its own frame (or box when it has no
frame). A group whose member node was renamed is not itself changed, so a
diff names the objects that actually changed rather than their containers.
The pixel diff (:func:`change_map`) shows where two renders of one region
differ, for an agent looking for what it missed.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from figo.canvas.geometry import BBox
from figo.canvas.scene import Scene, SceneObject


@dataclass
class SceneDiff:
    """Objects added, removed, and changed between a base and a target scene."""

    added: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    #: Changed object ID to the names of the changed fields: ``role``, ``tag``,
    #: ``label``, ``parent``, ``edge_from``, ``edge_to``, ``source``, ``style``
    #: (presentation attributes), ``geometry`` (frame, else box), ``texts``.
    changed: dict[str, list[str]] = field(default_factory=dict)
    unchanged: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable summary; unchanged objects are only counted."""
        return {
            "added": self.added,
            "removed": self.removed,
            "changed": self.changed,
            "unchanged_count": len(self.unchanged),
        }


def diff_scenes(base: Scene, target: Scene, *, tolerance: float = 0.5) -> SceneDiff:
    """Compare two scenes object by object.

    Args:
        base: Scene to compare from.
        target: Scene to compare to.
        tolerance: Geometry changes up to this many canvas units are ignored.

    Returns:
        The diff. Plain ``element`` objects take part like semantic ones.
    """
    own_before, own_after = _own_texts(base), _own_texts(target)
    diff = SceneDiff()
    for object_id, before in base.objects.items():
        after = target.objects.get(object_id)
        if after is None:
            diff.removed.append(object_id)
            continue
        fields = _changed_fields(before, after, tolerance)
        if own_before.get(object_id, []) != own_after.get(object_id, []):
            fields.append("texts")
        if fields:
            diff.changed[object_id] = fields
        else:
            diff.unchanged.append(object_id)
    diff.added = [
        object_id for object_id in target.objects if object_id not in base.objects
    ]
    return diff


def _own_texts(scene: Scene) -> dict[str, list[str]]:
    """Text grouped by its nearest owning object."""
    owned: dict[str, list[str]] = {}
    for run in scene.texts:
        if run.owner:
            owned.setdefault(run.owner, []).append(run.text)
    return owned


def _changed_fields(
    before: SceneObject, after: SceneObject, tolerance: float
) -> list[str]:
    fields: list[str] = [
        name
        for name in ("role", "tag", "label", "parent", "edge_from", "edge_to", "source")
        if getattr(before, name) != getattr(after, name)
    ]
    if before.attrs != after.attrs:
        fields.append("style")
    if _moved(before.shape, after.shape, tolerance):
        fields.append("geometry")
    return fields


def _moved(a: BBox | None, b: BBox | None, tolerance: float) -> bool:
    """Whether x, y, w, or h differ by more than ``tolerance``, or only one box exists."""
    if a is None or b is None:
        return (a is None) != (b is None)
    return any(
        abs(p - q) > tolerance for p, q in zip(a.to_list(3), b.to_list(3), strict=True)
    )


#: Pixels whose channels all moved less than this are unchanged (0-255).
SAME = 24
#: How strongly a changed pixel is tinted toward red, at full difference.
TINT = 0.75


def change_map(
    before: bytes, after: bytes, *, region: BBox | None = None
) -> tuple[bytes, float]:
    """``before`` and ``after`` (PNGs of one region) compared: a picture where
    pixels that differ are tinted toward red in proportion to how far they
    moved, the unchanged ones show ``before`` pale gray, and the share of
    pixels that differ beyond :data:`SAME`.

    Args:
        before: The original, or the earlier render.
        after: The render to compare it with; scaled to ``before``'s size.
        region: ``[x, y, w, h]`` to compare, in ``before``'s pixels; the whole
            picture when omitted.
    """
    import numpy as np

    from figo.utils.images import encode_png, open_rgb

    a = open_rgb(before)
    b = open_rgb(after).resize(a.size)
    if region is not None:
        box = (round(region.x), round(region.y), round(region.x2), round(region.y2))
        a, b = a.crop(box), b.crop(box)
    moved = np.abs(np.asarray(a, dtype=np.int16) - np.asarray(b, dtype=np.int16)).max(
        axis=2
    )
    strength = np.clip((moved - SAME) / (255 - SAME), 0.0, 1.0)[..., None]
    pale = np.asarray(a, dtype=np.float32) * 0.25 + 255 * 0.75
    tinted = (
        strength * np.array([255, 40, 40], dtype=np.float32) + (1 - strength) * pale
    )
    picture = a.copy()
    picture.paste(_from_array(tinted, a.mode, a), (0, 0))
    share = float((moved > SAME).mean())
    return encode_png(picture), round(share, 3)


def _from_array(array: Any, mode: str, like: Any) -> Any:
    from PIL import Image

    return Image.fromarray(array.astype("uint8"), "RGB").convert(mode)
