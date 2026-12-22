"""The figure's structure, decided by the frozen layout.

How the blueprint's content is organized depends on the drawing, so the
layout decides it, and the compiler and the layout check read it from here:

* **membership**: an object sits in the innermost group whose frame holds its
  center, so a group holds what the blueprint draws inside it;
* **insets**: a group that ``zooms`` into a module (a node or an extra) opens
  that module up; the module stays where the main flow draws it;
* **equivalent ends**: an arrow may attach to a module or to the parts its
  inset shows.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from figo.canvas.geometry import BBox


@dataclass(frozen=True)
class Structure:
    #: Object id -> id of the innermost group that holds it.
    parent: dict[str, str]
    #: Inset group id -> id of the module it zooms into.
    zooms: dict[str, str]

    @classmethod
    def of(
        cls, boxes: dict[str, BBox], groups: Iterable[str], zooms: dict[str, str]
    ) -> Structure:
        """The structure of objects at ``boxes``, of which ``groups`` are groups.

        A group holds an object when its box holds the object's center and is
        larger; of several, the smallest is the object's parent.
        """
        groups = [g for g in groups if g in boxes]
        parent = {}
        for object_id, item in boxes.items():
            holders = [
                g
                for g in groups
                if g != object_id
                and boxes[g].area > item.area
                and boxes[g].covers(item.cx, item.cy)
            ]
            if holders:
                parent[object_id] = min(holders, key=lambda g: boxes[g].area)
        return cls(parent, dict(zooms))

    def members(self, group: str) -> set[str]:
        """Every object inside ``group``, nested groups' contents included."""
        found: set[str] = set()
        for object_id in self.parent:
            current = object_id
            while current in self.parent:
                current = self.parent[current]
                if current == group:
                    found.add(object_id)
                    break
        return found

    def ends(self, object_id: str) -> set[str]:
        """The ids an arrow may attach to in place of ``object_id``."""
        found = {object_id}
        for inset, module in self.zooms.items():
            parts = self.members(inset) | {inset}
            if object_id in parts:
                found.add(module)
            elif object_id == module:
                found |= parts
        return found
