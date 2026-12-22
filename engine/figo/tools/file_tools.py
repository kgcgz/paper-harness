"""Shared file tools, scoped by an explicit path policy.

These tools give the agent a scoped view of its pack; pi's own file tools
are held to the same policy by the toolkit's hooks
(``Toolkit.guard_edit``, ``Toolkit.guard_read``).
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path

from figo.tools.base import ToolResult, tool, tool_error
from figo.utils.io import write_text_atomic

#: Image files ``view_image`` returns, by suffix.
IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg")


@dataclass(frozen=True)
class FileAccess:
    """Resolve agent-supplied paths against readable and writable roots."""

    #: Directory that relative paths resolve against (the pack root).
    base_dir: Path
    #: Readable roots in addition to the writable ones.
    read_roots: tuple[Path, ...] = ()
    write_roots: tuple[Path, ...] = ()
    #: Returns the subtrees and files under the writable roots that stay
    #: read-only: the inputs, harness state, and the spec once it is frozen.
    #: It is asked on every write, so the set can grow during a session.
    protected: Callable[[], Iterable[Path]] = lambda: ()

    def resolve(self, path: str | Path, *, write: bool) -> Path:
        """Return the absolute path, or raise ``PermissionError`` outside the policy."""
        candidate = Path(path).expanduser()
        if not candidate.is_absolute():
            candidate = self.base_dir / candidate
        # Resolve ``..`` and symlinks before the check, so neither can escape
        # the allowed roots.
        candidate = candidate.resolve()
        roots = self.write_roots if write else (*self.read_roots, *self.write_roots)
        if not any(_within(candidate, root) for root in roots):
            action = "write" if write else "read"
            raise PermissionError(f"{action} outside allowed directories: {candidate}")
        if write and any(_within(candidate, root) for root in self.protected()):
            raise PermissionError(f"read-only path: {candidate}")
        return candidate


def _within(path: Path, root: Path) -> bool:
    # Path equality follows the platform: case-insensitive on Windows.
    root = root.resolve()
    return path == root or root in path.parents


#: The tools of :class:`FileTools`, by name.
FILE_TOOLS = ("read_text_file", "write_text_file", "list_dir", "view_image")


class FileTools:
    """Read, write, and list files, and view images, under a ``FileAccess`` policy.

    They serve agents without file tools of their own, and agents whose own
    edits the harness cannot see (no hooks): there ``write_text_file`` is the
    guarded, recorded way to write. An agent whose own file tools pass through
    the harness's hooks does not get them
    (:attr:`~figo.planner.base.Planner.hooked_file_tools`).

    ``write_text_file`` is stateful in the toolkit's sense: it runs exclusively
    and is followed by an observation, so a write to the figure source records
    a revision like any other edit. The other tools are readonly.
    """

    def __init__(self, access: FileAccess) -> None:
        self._access = access

    @tool(readonly=True)
    def read_text_file(self, path: str, max_chars: int = 40_000) -> ToolResult:
        """Read a UTF-8 text file from the pack or the guides. Long files are truncated.

        Args:
            path: Absolute path, or a path relative to the pack.
            max_chars: Maximum characters to return.
        """
        resolved = self._access.resolve(path, write=False)
        if not resolved.is_file():
            return tool_error("not_found", f"not a file: {resolved}")
        text = resolved.read_text(encoding="utf-8", errors="replace")
        content = text[:max_chars]
        if len(text) > max_chars:
            content += (
                f"\n\n[truncated: file has {len(text)} chars, showed {max_chars}]"
            )
        return ToolResult(
            data={"path": str(resolved), "chars": len(text), "content": content}
        )

    @tool
    def write_text_file(self, path: str, content: str) -> ToolResult:
        """Write a UTF-8 text file in the pack, creating parent directories. Writing the figure source renders and checks it.

        Args:
            path: Absolute path, or a path relative to the pack.
            content: Complete new file content.
        """
        resolved = self._access.resolve(path, write=True)
        write_text_atomic(resolved, content)
        return ToolResult(
            data={"path": str(resolved), "bytes_written": len(content.encode("utf-8"))}
        )

    @tool(readonly=True)
    def list_dir(self, path: str = "") -> ToolResult:
        """List a directory non-recursively. Defaults to the pack.

        Args:
            path: Absolute path, or a path relative to the pack.
        """
        resolved = self._access.resolve(path or ".", write=False)
        if not resolved.is_dir():
            return tool_error("not_found", f"not a directory: {resolved}")
        entries = sorted(
            f"{child.name}/" if child.is_dir() else child.name
            for child in resolved.iterdir()
        )
        return ToolResult(data={"path": str(resolved), "entries": entries})

    @tool(readonly=True)
    def view_image(self, path: str) -> ToolResult:
        """Show a PNG or JPEG image from the pack, e.g. a paper page, the sketch, or a candidate.

        Args:
            path: Absolute path, or a path relative to the pack.
        """
        resolved = self._access.resolve(path, write=False)
        if resolved.suffix.lower() not in IMAGE_SUFFIXES or not resolved.is_file():
            return tool_error("not_found", f"not a PNG or JPEG file: {resolved}")
        return ToolResult(data={"path": str(resolved)}, images=[png_bytes(resolved)])


def png_bytes(path: Path) -> bytes:
    """A PNG or JPEG file as PNG bytes; tool results and the image model take PNG."""
    if path.suffix.lower() == ".png":
        return path.read_bytes()
    import pymupdf

    return pymupdf.Pixmap(str(path)).tobytes("png")
