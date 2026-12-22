"""Skills: instructions an agent loads when its task calls for them.

The mechanism follows the Agent Skills format that Claude Code and Codex
share, with progressive disclosure:

- A skill is a directory with a ``SKILL.md``: YAML front matter with ``name``
  and ``description``, then the body. Files beside it (``references/``,
  ``assets/``) are read only when the body points to them.
- The session's prompt lists the catalog: each skill's name and description
  (:func:`catalog`), within :data:`CATALOG_CHARS`, with Codex's trigger
  rule: a task that matches a description must use that skill.
- The agent reads a skill with ``read_skill`` (:class:`SkillTools`), the same
  tool on every backend, so each load is counted in the run record.

``metadata.phases`` in the front matter (comma-separated, e.g. ``spec,
draw``) says which sessions list a skill; ``metadata`` is the standard's slot
for a client's own keys.

Skills live with the task that uses them: ``figo/figure/skills/`` (the method
figure), ``figo/edit/skills/`` (editing an image), and here, beside this
loader, the ones both use (tracing a picture into a layout, the layout
families, placing icons). A session lists its phase's skills from the shared
folder and its task's (:func:`phase_skills`); a name lives in one folder only.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from figo.tools.base import ToolResult, tool, tool_error
from figo.utils import frontmatter

SKILL_FILE = "SKILL.md"
#: Longest catalog in the prompt, as Codex's default; past it, descriptions
#: are dropped and the names stay.
CATALOG_CHARS = 8_000
CATALOG_RULES = (
    "Skills hold how to work. Below are the skills of this session, each with "
    "what it is for. If the task matches a skill's description, read it with "
    "`read_skill` before acting, completely, and follow it; read a file it "
    "points to (`read_skill` with `file`) only when the task needs it. If "
    "several apply, use the fewest that cover the task."
)
CATALOG_NAMES_RULES = (
    "Skills hold how to work. Descriptions are omitted here for length; read "
    "the skill whose name matches the task with `read_skill`, completely, and "
    "follow it."
)


@dataclass(frozen=True)
class Skill:
    name: str
    description: str
    path: Path
    phases: tuple[str, ...] = ()


#: The skills both tasks use.
SHARED_DIR = Path(__file__).resolve().parent


def phase_skills(task_dir: Path, phase: str) -> list[Skill]:
    """The skills a session of ``phase`` lists: the shared ones and its task's."""
    skills = [*load_skills(SHARED_DIR, phase), *load_skills(task_dir, phase)]
    names = [skill.name for skill in skills]
    duplicates = sorted({name for name in names if names.count(name) > 1})
    if duplicates:
        raise ValueError(f"duplicate skill names in phase {phase!r}: {duplicates}")
    return sorted(skills, key=lambda skill: skill.name)


def load_skills(root: Path, phase: str | None = None) -> list[Skill]:
    """The skills under ``root``, sorted by name; with ``phase``, those it lists."""
    skills = []
    for file in sorted(root.glob(f"*/{SKILL_FILE}")):
        fields, _ = frontmatter.split(file.read_text(encoding="utf-8"))
        phases = tuple(
            p.strip() for p in fields.get("phases", "").split(",") if p.strip()
        )
        skill = Skill(fields.get("name", file.parent.name), fields.get("description", ""), file.parent, phases)  # fmt: skip
        if phase is None or phase in skill.phases:
            skills.append(skill)
    return skills


def catalog(skills: Sequence[Skill]) -> str:
    """The prompt section that lists ``skills``; empty without any."""
    if not skills:
        return ""
    lines = [f"- `{s.name}`: {s.description}" for s in skills]
    listed = "\n".join(["# Skills", "", CATALOG_RULES, "", *lines])
    if len(listed) <= CATALOG_CHARS:
        return listed
    names = [f"- `{s.name}`" for s in skills]
    return "\n".join(["# Skills", "", CATALOG_NAMES_RULES, "", *names])


class SkillTools:
    """``read_skill`` over a fixed set of skills."""

    def __init__(self, skills: Sequence[Skill]) -> None:
        self._skills = {s.name: s for s in skills}

    @tool(readonly=True)
    def read_skill(self, name: str, file: str | None = None) -> ToolResult:
        """Read a skill listed in your prompt: its SKILL.md, or a file it points to.

        Args:
            name: The skill's name.
            file: A path relative to the skill's folder, e.g. references/x.md.
        """
        skill = self._skills.get(name)
        if skill is None:
            return tool_error(
                "unknown_skill", f"no skill {name!r}; listed: {sorted(self._skills)}"
            )
        target = (skill.path / (file or SKILL_FILE)).resolve()
        # A skill reads only its own folder, whatever the pack's file policy.
        # Agents guess that files near the skills (the guides) are skill files;
        # say where those are read so the next call lands.
        if not target.is_relative_to(skill.path.resolve()):
            return tool_error(
                "outside_skill",
                f"{file!r} is outside skill {name!r}; read_skill reads only "
                "files inside the skill's folder. Read other files, such as the "
                "guides named in your prompt, by their path with your file tool.",
            )
        if not target.is_file():
            return tool_error("no_file", f"{file!r} is not a file of skill {name!r}")
        try:
            text = target.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            return tool_error(
                "not_text", f"{file!r} is not a UTF-8 text file of skill {name!r}"
            )
        return ToolResult(
            data={"skill": name, "file": file or SKILL_FILE, "text": text}
        )


def section(skill: Skill, heading: str) -> str:
    """The text under ``## heading`` in a skill's SKILL.md, without the heading.

    Lets one rule serve a session and an offline step alike: the library's
    analysis reads the ``read-exemplar`` skill's "Read" section.

    Raises:
        KeyError: If the skill has no such section.
    """
    text = (skill.path / SKILL_FILE).read_text(encoding="utf-8")
    parts = re.split(r"^## +(.+?)\s*$", text, flags=re.MULTILINE)
    for name, body in zip(parts[1::2], parts[2::2], strict=True):
        if name == heading:
            return body.strip()
    raise KeyError(f"{skill.name} has no section {heading!r}")
