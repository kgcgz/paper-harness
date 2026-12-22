"""Activate one palette card in ``preferences/preferences.md``.

The cards live beside this file (``pastel/``, ``journals/``, ``accessible/``).
The script replaces only the ``PALETTE`` section of the preferences file; the
``COLOR USE`` and ``TEXT`` sections stay. Without the file (figo then draws in
its default look), it writes one holding the palette alone.

    python preferences/palettes/use.py --list
    python preferences/palettes/use.py ggsci-npg
    python preferences/palettes/use.py ggsci-npg --dry-run
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PREFERENCES = ROOT.parent / "preferences.md"
HEADING = re.compile(r"^[A-Z][A-Z ]+$")
BLOCK = re.compile(r"## Palette block.*?\n```(?:text)?\n(.*?)\n```", re.DOTALL)


def cards() -> dict[str, Path]:
    """The card files by name, excluding the index."""
    return {
        path.stem: path
        for path in sorted(ROOT.rglob("*.md"))
        if path.name != "README.md"
    }


def title_of(path: Path) -> str:
    first = path.read_text(encoding="utf-8").splitlines()[0]
    return first.removeprefix("# ").strip()


def block_of(path: Path) -> str:
    match = BLOCK.search(path.read_text(encoding="utf-8"))
    if match is None:
        raise ValueError(f"{path}: no '## Palette block' with a text block")
    return match.group(1).strip()


def replace_palette(preferences: str, block: str) -> str:
    """Replace the PALETTE section and keep every other section as it was;
    a file without one gets the palette first."""
    lines = preferences.splitlines()
    start = next((i for i, line in enumerate(lines) if line.strip() == "PALETTE"), None)
    if start is None:
        return "\n".join([*block.splitlines(), "", *lines]).rstrip() + "\n"
    end = next(
        (i for i in range(start + 1, len(lines)) if HEADING.match(lines[i].strip())),
        len(lines),
    )
    result = lines[:start] + block.splitlines() + [""] + lines[end:]
    return "\n".join(result).rstrip() + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("card", nargs="?", help="card name, e.g. ggsci-npg")
    parser.add_argument("--list", action="store_true", help="list the cards")
    parser.add_argument(
        "--file",
        type=Path,
        default=PREFERENCES,
        help="preferences file to edit (default: preferences/preferences.md)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="show the result without writing",
    )
    args = parser.parse_args()

    available = cards()
    if args.list:
        groups: dict[str, list[str]] = {}
        for name, path in available.items():
            group = path.parent.name
            groups.setdefault(group, []).append(f"{name} — {title_of(path)}")
        for group in sorted(groups):
            print(group)
            for line in groups[group]:
                print(f"  {line}")
        return
    if not args.card:
        parser.error("give a card name, or use --list")
    path = available.get(args.card)
    if path is None:
        choices = ", ".join(sorted(available))
        parser.error(f"no card {args.card!r}; choose one of {choices}")

    block = block_of(path)
    before = args.file.read_text(encoding="utf-8") if args.file.is_file() else ""
    after = replace_palette(before, block)
    if args.dry_run:
        print(f"--- {args.file} (dry run, {args.card}) ---")
        print(after)
        return
    args.file.write_text(after, encoding="utf-8")
    print(f"activated {args.card} in {args.file}")


if __name__ == "__main__":
    main()
