"""The final report: what was asked, what the agent claimed, what the gate found, what you decided.

``report.md`` sits at the pack root. It is rebuilt from ``pack.json``, the
spec, and the candidates' records whenever the result or the decision
changes, so it never disagrees with them.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from figo.ask import (
    load_brief,
    load_questions,
    questions_markdown,
)
from figo.assets.provenance import Provenance
from figo.canvas.checks import GATE_CLASSES
from figo.figure.measure import screening_line
from figo.figure.pack import Pack
from figo.figure.spec import FigureSpec, load_spec, spec_markdown, table_cell
from figo.figure.style import references_of
from figo.sources.paper import Paper
from figo.utils.io import read_json, write_text_atomic

#: Findings listed in the report; the rest are counted.
MAX_FINDINGS = 20


def write_report(pack: Pack) -> Path:
    """Write ``report.md`` for the pack's current state."""
    write_text_atomic(pack.report_path, render_report(pack))
    return pack.report_path


def write_blueprint_report(pack: Pack) -> Path:
    """Write the report of a run that stops at the chosen blueprint."""
    write_text_atomic(pack.report_path, render_blueprint_report(pack))
    return pack.report_path


def render_blueprint_report(pack: Pack) -> str:
    """The report of a figure that has a blueprint and no SVG."""
    spec = _spec(pack)
    blueprint = pack.blueprint
    chosen = blueprint.get("chosen")
    target = pack.project_root or pack.root
    parts = [
        f"# {spec.title if spec else pack.paper().title}",
        "**Blueprint ready.** The run stopped after choosing the blueprint; no SVG "
        "was generated. Continue with `/figo-edit` on this project.",
        "![The blueprint](blueprint/blueprint.png)",
    ]
    if chosen:
        candidate = next(
            (
                item
                for item in blueprint.get("candidates") or []
                if item["name"] == chosen
            ),
            None,
        )
        by = {
            "user": "you chose it",
            "default": "taken as recommended; nobody chose",
        }.get(blueprint.get("chosen_by") or "", "")
        parts.append(
            f"The blueprint is **{chosen}** ({by})."
            + (f" {screening_line(candidate)}" if candidate else "")
        )
    candidates = blueprint.get("candidates") or []
    if candidates:
        lines = ["## Candidates", "", "| Candidate | Screening |", "|---|---|"]
        for candidate in candidates:
            note = (
                screening_line(candidate).split(": ", 1)[-1]
                if candidate.get("image")
                else f"failed: {candidate.get('error')}"
            )
            lines.append(f"| {candidate['name']} | {table_cell(note)} |")
        parts.append("\n".join(lines))
    parts += [
        _questions(pack),
        _summary(pack),
        _style(pack),
        _spec_section(pack, spec) if spec else None,
        _sessions(pack),
        "## Next\n\n"
        f'`/figo-edit "{target}"` turns this blueprint into editable SVG. '
        "The reconstruction reads the paper context automatically.",
    ]
    return "\n\n".join(part for part in parts if part) + "\n"


def render_report(pack: Pack) -> str:
    result = pack.result
    spec = _spec(pack)
    parts = [
        f"# {spec.title if spec else pack.paper().title}",
        _status(pack, result),
        "![The figure](exports/figure.png)"
        if pack.relative(pack.figure_png_path) in result.get("exports", [])
        else None,
        _overview(pack, result),
        _verdict(pack, result),
        _drawio(result),
        _blueprint(pack),
        _style(pack),
        _assets(pack),
        _residual(pack),
        _questions(pack),
        _summary(pack),
        _spec_section(pack, spec) if spec else None,
        _sessions(pack),
    ]
    return "\n\n".join(part for part in parts if part) + "\n"


def _drawio(result: dict) -> str | None:
    """Where the draw.io export looks unlike the figure; nothing when alike."""
    warnings = result.get("drawio_warnings") or []
    if not warnings:
        return None
    lines = ["## The draw.io export", "",
             "Drawn by draw.io's viewer and compared with the figure "
             "(`docs/drawio.md`); open `exports/figure.drawio` to look:", ""]  # fmt: skip
    return "\n".join(lines + [f"- {w}" for w in warnings])


def _spec(pack: Pack) -> FigureSpec | None:
    """The frozen spec; ``None`` if there is none (or it no longer validates)."""
    if not pack.spec_frozen:
        return None
    try:
        return load_spec(pack.spec_path)
    except ValueError:
        return None


def _status(pack: Pack, result: dict[str, Any]) -> str:
    decision = pack.decision
    if decision:
        verb = "Accepted" if decision["choice"] == "accept" else "Rejected"
        return f"**{verb}** by you on {decision['decided_at'][:10]}."
    if result.get("status") == "passed":
        return "**Passed.** The figure meets every class of the gate."
    return (
        "**Needs your decision.** The gate still failed when the agent stopped "
        f"(it was sent back {result.get('gate_refusals', 0)} time(s)). Accept or reject "
        f'the figure: `figo decide "{pack.root}" accept` (or `reject`).'
    )


def _overview(pack: Pack, result: dict[str, Any]) -> str:
    options = pack.options
    paper = pack.paper()
    rows = [
        ("Input", _input(pack, paper)),
        ("Authors", _authors(paper)),
        ("Sketch", _sketch(pack)),
        ("Printed width", f"{options.width_cm:g} cm"),
        ("Style", table_cell(options.style) if options.style else None),
        (
            "Files",
            " · ".join(
                f"`{name}`" for name in ["figure.svg", *result.get("exports", [])]
            ),
        ),
        ("In the paper project", _copied(pack, result)),
    ]
    lines = ["| | |", "|---|---|"]
    lines += [f"| {name} | {value} |" for name, value in rows if value]
    return "\n".join(lines)


def _input(pack: Pack, paper: Paper) -> str:
    """What the figure was made from, and where its text came from."""
    inputs = pack.meta["inputs"]
    title = table_cell(paper.title)
    kind = inputs["kind"]
    if kind == "image":
        # /figo-edit's reconstruction: the image is the blueprint itself.
        return f"Image reconstructed as SVG (`blueprint/blueprint.png`): {title}"
    if kind == "idea":
        return f"Idea (`input/idea.md`): {title}"
    if kind == "latex":
        return (
            f"LaTeX project `{table_cell(Path(inputs['source']).name)}` "
            f"(main file `{inputs['main']}`): {title}"
        )
    if kind == "arxiv":
        text = (
            "text from its LaTeX source"
            if inputs.get("text_from") == "latex"
            else "text from the PDF"
        )
        source = f"{inputs['source']}: {title} (`input/paper.pdf`, {paper.pages} pages; {text})"
        source += "".join(
            f". Note: {table_cell(note)}" for note in inputs.get("notes", [])
        )
    else:
        source = f"{title} (`input/paper.pdf`, {paper.pages} pages)"
    if mask := inputs.get("mask"):
        source += f"; page {mask['page']} masked"
    return source


def _authors(paper: Paper) -> str | None:
    """The authors the extraction found, with the affiliations the source gave plainly."""
    if not paper.authors:
        return None
    return table_cell(
        "; ".join(
            f"{a.name} ({a.affiliation})" if a.affiliation else a.name
            for a in paper.authors
        )
    )


def _sketch(pack: Pack) -> str:
    sketch = pack.sketch
    if not sketch:
        return "none"
    if sketch["kind"] == "image":
        return f"`input/sketch.png`, from `{sketch['source']}`"
    if "page" in sketch:
        return f"{table_cell(sketch['figure'])} of the paper, page {sketch['page']} (`input/sketch.png`)"
    return f"{table_cell(sketch['hint'])} of the paper, which the agent did not find"


def _copied(pack: Pack, result: dict[str, Any]) -> str | None:
    copied = pack.decision.get("copied_to") or result.get("copied_to")
    return f"`{copied}`" if copied else None


def _verdict(pack: Pack, result: dict[str, Any]) -> str:
    verdict = result.get("verdict") or {}
    finish = result.get("agent_finish")
    claim = (
        f"**{finish['status']}**: {table_cell(_first_sentence(finish['summary']))}"
        if finish
        else f"did not finish ({table_cell(result.get('agent_error') or 'no finish call')})"
    )
    classes = verdict.get("classes", {})
    failed = [name for name, entry in classes.items() if not entry["passed"]]
    counts = verdict.get("counts", {})
    gate = (
        f"**passed** at revision {verdict.get('revision')}"
        if verdict.get("passed")
        else f"**failed** at revision {verdict.get('revision')}: "
        f"{counts.get('error', 0)} error(s) in {', '.join(failed) or 'measurement'}"
    )
    decision = pack.decision
    if decision:
        choice = "**accepted**" if decision["choice"] == "accept" else "**rejected**"
        mine = (
            f"{choice}: {table_cell(decision['note'])}" if decision["note"] else choice
        )
    else:
        mine = "not needed" if verdict.get("passed") else "**pending**"
    lines = [
        "## Verdict",
        "",
        "| Agent claim | Gate verdict | Your decision |",
        "|---|---|---|",
        f"| {claim} | {gate} | {mine} |",
    ]
    if classes:
        lines += [
            "",
            "| Gate class | Result | Errors | Warnings |",
            "|---|---|---|---|",
        ]
        for name in [*GATE_CLASSES, *(c for c in classes if c not in GATE_CLASSES)]:
            if entry := classes.get(name):
                outcome = "pass" if entry["passed"] else "**fail**"
                lines.append(
                    f"| {name.capitalize()} | {outcome} | {entry['errors']} | {entry['warnings']} |"
                )
    if finish and _first_sentence(finish["summary"]) != finish["summary"].strip():
        lines += ["", "### The agent's summary", "", finish["summary"].strip()]
    findings = [
        item for item in verdict.get("findings", []) if item["severity"] != "info"
    ]
    if findings:
        lines += ["", "Findings, errors first:", ""]
        lines += [
            f"- {item['severity']} `{item['check']}`: {item['message']}"
            for item in findings[:MAX_FINDINGS]
        ]
        if len(findings) > MAX_FINDINGS:
            lines.append(f"- and {len(findings) - MAX_FINDINGS} more")
    return "\n".join(lines)


def _first_sentence(text: str, limit: int = 200) -> str:
    """The summary's first sentence, for the verdict table; the full text follows it."""
    first = text.strip().split("\n", 1)[0]
    end = first.find(". ")
    first = first[: end + 1] if end != -1 else first
    return first if len(first) <= limit else first[: limit - 1] + "…"


def _style(pack: Pack) -> str | None:
    """Where the look came from: references, favorites, a built-in style (§9)."""
    sources: set[str] = {
        style
        for record in pack.blueprint.get("candidates") or []
        if (style := record.get("style")) is not None
    }
    references = references_of(pack)
    if not sources and not references:
        return None
    lines = ["## Style", ""]
    labels = {
        "references": "this run's reference images",
        "favorites": "your favorites",
        "preset": f"the built-in style {pack.options.style_preset}",
        "default": "the image system prompt alone",
    }
    lines.append(
        "The candidates' look came from "
        + ", ".join(labels.get(source, source) for source in sorted(sources))
        + "."
    )
    lines += [f"- ![{path.name}](references/{path.name})" for path in references]
    if (pack.root / "notes" / "style.md").is_file():
        lines.append(
            "- The spec session's style analysis: [notes/style.md](notes/style.md)"
        )
    if pack.exemplars_path.is_file():
        # Recorded so the report can say which figures the model saw.
        analysis = pack.exemplars_analysis_path.relative_to(pack.root).as_posix()
        records = read_json(pack.exemplars_path)
        lines.append(
            "Exemplars, a set per direction whose shared style the requests "
            f"carry (contracts in [{analysis}]({analysis})):"
        )
        lines += [
            f"- Direction {c['direction']} (`{c['structure']}`): "
            + ", ".join(f"`{i}`" for i in c["ids"])
            + "; reference: "
            + (
                f"![{c['reference']}](exemplars/{c['reference']})"
                if c.get("reference")
                else "none"
            )
            for c in records
        ]
    return "\n".join(lines)


def _assets(pack: Pack) -> str | None:
    """Every placed icon and generated picture, with where it came from (§6)."""
    records = Provenance(pack.provenance_path).records()
    if not records:
        return None
    lines = [
        "## Icons and generated pictures",
        "",
        "| Id | Kind | Source |",
        "|---|---|---|",
    ]
    for record in records.values():
        if record["kind"] == "icon":
            source = record["icon"]
        else:
            source = f"{record.get('model')}: {record.get('prompt', '')}"
        lines.append(f"| {record['id']} | {record['kind']} | {table_cell(source)} |")
    return "\n".join(lines)


def _residual(pack: Pack) -> str | None:
    """The residual rounds of a reconstruction (:mod:`figo.edit.reconstruct.feedback`):
    how much of the figure still differed from the original, round by round."""
    rounds = pack.meta.get("residual_rounds") or []
    if not rounds:
        return None
    stops = {
        "clean": "nothing left to point at",
        "rounds": "the rounds were used up",
        "no_progress": "the last round did not pay",
    }
    lines = ["## Residual rounds", "", "| Revision | Differs | Regions sent |",
             "|---|---|---|"]  # fmt: skip
    lines += [
        f"| r{e['revision']:03d} | {e['share']:.1%} | {len(e['regions'])} |"
        for e in rounds
    ]
    last = rounds[-1]
    ended = stops.get(
        last.get("stop", ""), "the agent stopped on a revision it was told about"
    )
    return "\n".join([*lines, "", f"They ended because {ended}."])


def _blueprint(pack: Pack) -> str:
    """The candidates, how the blueprint was chosen, and where every prompt is."""
    blueprint = pack.blueprint
    candidates = blueprint.get("candidates") or []
    lines = ["## Blueprint", ""]
    if not candidates:
        lines.append("No candidates were drawn.")
        return "\n".join(lines)
    chosen = blueprint.get("chosen")
    if chosen:
        by = {
            "user": "you chose it",
            "default": "taken as recommended; nobody chose",
        }.get(blueprint.get("chosen_by") or "", "")
        lines += [
            "![The blueprint](blueprint/blueprint.png)",
            "",
            f"The blueprint is **{chosen}** ({by}). The SVG reproduces its layout; "
            "the spec decides its content.",
            "",
        ]
    lines += ["| Candidate | Prompt | Screening |", "|---|---|---|"]
    for candidate in candidates:
        prompt = f"[{Path(candidate['prompt']).name}]({candidate['prompt']})"
        if candidate.get("image"):
            note = screening_line(candidate).split(": ", 1)[-1]
        else:
            note = f"failed: {candidate.get('error')}"
        lines.append(f"| {candidate['name']} | {prompt} | {table_cell(note)} |")
    for round_ in blueprint.get("rounds") or []:
        if round_.get("feedback"):
            lines.append("")
            lines.append(f"- Edit of {round_['edit']}: {round_['feedback']}")
    return "\n".join(lines)


def _questions(pack: Pack) -> str | None:
    """What the spec session asked, what you answered, and whether you were asked at all."""
    data = load_brief(pack.answers_path)
    if data is None:
        return "## Questions\n\nNot asked: this run did not use a terminal for clarification."
    try:
        questions = load_questions(pack.questions_path)
    except ValueError:
        return (
            "## Questions\n\nThis run asked you, but no valid `notes/questions.json` "
            "is left to quote."
        )
    lines = [
        "## Questions",
        "",
        f"Asked before the spec (answers in `{pack.answers_path.name}`).",
        "",
        *questions_markdown(questions, data),
    ]
    if data.finished_by == "user":
        lines += ["", "You ended the questions early."]
    elif data.finished_by == "defaults":
        lines += ["", "You were not asked; every question took its recommendation."]
    return "\n".join(lines)


def _spec_section(pack: Pack, spec: FigureSpec) -> str:
    frozen = pack.meta["spec"]
    author = "you" if frozen["by"] == "user" else "the agent"
    lines = [
        "## Spec",
        "",
        f"Written by {author}, frozen on {frozen['frozen_at'][:10]} "
        f"(sha256 `{frozen['sha256'][:12]}`).",
        "",
        spec_markdown(spec),
    ]
    if spec.sketch_differences:
        lines += ["", "### Where the sketch and the paper disagree", ""]
        lines.append("The figure follows the sketch. Check each:")
        lines += [""] + [f"- {item}" for item in spec.sketch_differences]
    return "\n".join(lines)


def _sessions(pack: Pack) -> str:
    sessions = pack.sessions
    if not sessions:
        return ""
    lines = [
        "## Sessions",
        "",
        "| Phase | Agent | Model | Time | Claim | Gate | Refusals | Cost |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for item in sessions:
        cost = f"${item['cost_usd']:.2f}" if item.get("cost_usd") is not None else "-"
        gate = "passed" if item["gate_passed"] else "failed"
        lines.append(
            f"| {item['phase']} | {item['planner']} | {item['model'] or 'default'} | "
            f"{item['elapsed_s'] / 60:.1f} min | {item['agent'] or 'none'} | {gate} | "
            f"{item['gate_refusals']} | {cost} |"
        )
    errors = [item for item in sessions if item.get("agent_error")]
    lines += [""] + [
        f"- {item['phase']} session error: {item['agent_error']}" for item in errors
    ]
    lines.append(
        "Transcripts, traces, and prompts are in `.figo/runs/`; every revision "
        "is in `.figo/revisions/`."
    )
    return "\n".join(lines)


def _summary(pack: Pack) -> str | None:
    """The requirements the spec was written from, and whether the user confirmed them."""
    if not pack.summary_path.is_file():
        return None
    record = pack.summary
    if record.get("confirmed") and record.get("by") == "user":
        status = f"You confirmed it (round {record['rounds']})."
    elif record.get("confirmed"):
        status = "Taken as written: nobody was asked to confirm it."
    else:
        status = "Not confirmed."
    text = pack.summary_path.read_text(encoding="utf-8").strip()
    # Demote the summary's own headings so they nest under this section.
    body = "\n".join(
        "##" + line if line.startswith("#") else line for line in text.splitlines()
    )
    return f"## Requirements summary\n\n{status}\n\n{body}"
