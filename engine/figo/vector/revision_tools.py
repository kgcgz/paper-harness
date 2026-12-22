"""The canvas tools: render a revision, restore one, and inspect the last one.

``render`` changes nothing itself; the capture that records a revision runs
after every stateful tool (:meth:`figo.vector.toolkit.FigureToolkit.observe`),
so its call is what makes the figure's current source a revision.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from figo.canvas.diff import diff_scenes
from figo.tools.base import ToolResult, tool, tool_error

if TYPE_CHECKING:
    from figo.vector.toolkit import FigureToolkit


class RevisionTools:
    """Rendering, history, and inspection tools bound to a ``FigureToolkit``."""

    def __init__(self, toolkit: FigureToolkit) -> None:
        self._toolkit = toolkit

    @tool
    def render(self, note: str = "") -> ToolResult:
        """Render the current source ({{source_name}}), record it as a new revision, and return the render, the ID overlay, and the check findings.

        Args:
            note: One line describing what changed since the last render.
        """
        # The capture happens in ``FigureToolkit.observe``, which runs after
        # every stateful tool; this tool only passes the note along.
        return ToolResult(data={"note": note} if note else {})

    @tool
    def restore_revision(self, revision: int) -> ToolResult:
        """Restore the source to an earlier revision (undo). The restored state becomes a new revision.

        Args:
            revision: Revision index to restore.
        """
        # History is append-only: the capture after this tool records the
        # restored source as a new revision.
        history = self._toolkit.history
        stored = history.get(revision)
        source = history.read_bytes(stored.index, stored.source_name)
        self._toolkit.pack.write_source(source.decode("utf-8"))
        return ToolResult(data={"restored_from": stored.index})

    @tool(readonly=True)
    def view_revision(
        self, revision: int = -1, overlay: bool = False, compare: bool = False
    ) -> ToolResult:
        """Show the stored render of a revision (default: latest).

        Args:
            revision: Revision index; negative values count from the latest.
            overlay: Show the ID overlay instead of the plain render, if stored.
            compare: Show the blueprint and the render side by side, if stored.
        """
        history = self._toolkit.history
        stored = history.get(revision)
        name = "overlay.png" if overlay else "compare.png" if compare else "render.png"
        if name not in stored.files:
            return tool_error("no_image", f"revision {stored.index} has no {name}")
        return ToolResult(
            data={
                "revision": stored.index,
                "action": stored.action,
                "summary": stored.summary,
            },
            images=[history.read_bytes(stored.index, name)],
        )

    @tool(readonly=True)
    def inspect_objects(
        self, ids: list[str] | None = None, role: str = ""
    ) -> ToolResult:
        """Return object details (role, box, frame, label, texts, edge endpoints) from the latest revision.

        Args:
            ids: Object IDs to show; all objects when omitted.
            role: Only objects with this role, e.g. 'node' or 'edge'.
        """
        toolkit = self._toolkit
        latest = toolkit.history.latest()
        scene = toolkit.scene_at(-1) if latest is not None else None
        if latest is None or scene is None:
            return tool_error("no_scene", "no measured revision yet; call render first")
        objects = [
            obj.to_dict()
            for obj in scene.objects.values()
            if (not ids or obj.id in ids) and (not role or obj.role == role)
        ]
        missing = sorted(set(ids or ()) - set(scene.objects))
        # The listing is capped at 200 objects; ``ids`` and ``role`` narrow it.
        data: dict[str, Any] = {"revision": latest.index, "objects": objects[:200]}
        if missing:
            data["missing_ids"] = missing
        if toolkit.pack.source_sha256() != latest.source_sha256:
            data["stale"] = (
                "the source changed after this revision; call render to refresh"
            )
        return ToolResult(data=data)

    @tool(readonly=True)
    def diff_revisions(self, base: int | None = None, target: int = -1) -> ToolResult:
        """Compare two revisions object by object: added, removed, and changed IDs.

        Args:
            base: Base revision; defaults to the revision this session started from.
            target: Target revision; defaults to the latest.
        """
        toolkit = self._toolkit
        base_index = (
            toolkit.baseline if base is None else toolkit.history.get(base).index
        )
        target_index = toolkit.history.get(target).index
        before, after = toolkit.scene_at(base_index), toolkit.scene_at(target_index)
        if before is None or after is None:
            return tool_error("no_scene", "one of the revisions has no measured scene")
        return ToolResult(
            data={
                "base": base_index,
                "target": target_index,
                **diff_scenes(before, after).to_dict(),
            }
        )
