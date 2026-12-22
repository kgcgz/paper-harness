"""The plan session's tools and gate, for one round of one edit pack.

The agent reads the image and the user's request, asks what it cannot settle
(:meth:`PlanTools.ask_user`), writes ``rounds/N/plan.json``
(:mod:`figo.edit.revise.plan`), checks its regions on the image
(:meth:`PlanTools.preview_regions`), and has the user confirm it
(:meth:`PlanTools.confirm_plan`). The gate (:meth:`PlanTools.verdict`)
holds the session until the user confirmed the plan, unchanged since, or
cancelled.

The agent writes only ``plan.json`` and ``questions.json``; the answers and
the confirmations go to the round's ``round.json``
(:class:`~figo.edit.pack.RoundRecord`), figo's own.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

from figo.ask import Asker, Brief, Question, load_questions
from figo.canvas.diff import change_map
from figo.canvas.geometry import BBox
from figo.canvas.zoom import view as zoom_view
from figo.edit import SKILLS_DIR, Emit
from figo.edit.pack import RoundRecord
from figo.edit.revise import PHASE, paste
from figo.edit.revise.plan import Plan, load_plan, not_english, plan_problems
from figo.ocr import TextBox
from figo.skills import SkillTools, phase_skills
from figo.tools.base import ToolResult, iter_tools, tool, tool_error
from figo.tools.file_tools import FileAccess
from figo.tools.toolkit import Toolkit, Verdict
from figo.utils.images import encode_png, image_size, open_rgb
from figo.utils.io import sha256, write_bytes_atomic, write_json_atomic

YES, CANCEL = "Yes, draw it", "Cancel this edit"


class PlanTools(Toolkit):
    """The plan session's tools and gate, for one round of one edit pack."""

    def __init__(
        self,
        *,
        root: Path,
        round_dir: Path,
        image: Path,
        request: str,
        lines: Sequence[TextBox],
        asker: Asker,
        before: Path | None = None,
        trace_path: Path | None = None,
        events: Emit | None = None,
    ) -> None:
        self.root = root.resolve()
        self.round_dir = round_dir.resolve()
        self.plan_path = self.round_dir / "plan.json"
        self.questions_path = self.round_dir / "questions.json"
        self.regions_path = self.round_dir / "regions.png"
        access = FileAccess(
            base_dir=self.root,
            read_roots=(self.root,),
            write_roots=(self.plan_path, self.questions_path),
        )
        super().__init__(access=access, trace_path=trace_path, events=events)
        self.image = image
        #: The image a re-planned attempt was drawn from, when replanning: what
        #: ``diff_region`` compares the attempt with.
        self.before = before
        self.size = image_size(image)
        self.request = request
        self.lines = list(lines)
        self.asker = asker
        self.record = RoundRecord(self.round_dir)
        if not self.plan_path.is_file():
            write_json_atomic(self.plan_path, Plan(request=request).model_dump())
        self.add_tools(iter_tools(SkillTools(phase_skills(SKILLS_DIR, PHASE))))
        self.add_tool(self.ask_user)
        self.add_tool(self.preview_regions)
        self.add_tool(self.confirm_plan)
        self.add_tool(self.view_region)
        self.add_tool(self.measure_region)
        self.add_tool(self.diff_region)

    @property
    def last_confirmation(self) -> dict[str, Any]:
        """The user's last answer to the plan: ``yes`` (with the plan's hash),
        ``cancel``, or a correction; empty before the first."""
        confirmations = self.record.data["confirmations"]
        return confirmations[-1] if confirmations else {}

    @property
    def cancelled(self) -> bool:
        return self.last_confirmation.get("answer") == "cancel"

    def problems(self, plan: Plan) -> list[str]:
        return plan_problems(plan, self.request, self.size, self.lines)

    @tool
    def ask_user(self, question_id: str) -> ToolResult:
        """Ask the user one question from the round's questions.json and record the answer. Ask when you cannot tell what they mean, or a detail they left open would change the result: offer concrete options.

        Args:
            question_id: Id of a question in questions.json, written before the first ask.
        """
        try:
            questions = load_questions(self.questions_path)
        except ValueError as exc:
            return tool_error("bad_questions", str(exc))
        question = questions.get(question_id)
        if question is None:
            return tool_error(
                "unknown_question",
                f"no question {question_id!r} in questions.json",
                known=[q.id for q in questions.questions],
            )
        if foreign := not_english({
            "question": question.question, "why": question.why,
            **{f"options[{n}]": o for n, o in enumerate(question.options)},
        }):  # fmt: skip
            return tool_error("not_english", "\n".join(foreign))
        if (previous := self.record.data["answers"].get(question_id)) is not None:
            return ToolResult(data={"answer": previous, "note": "Already answered."})
        # A question may show pictures of this pack, e.g. regions.png from preview_regions.
        shown = []
        for name in question.images:
            path = (self.root / name).resolve()
            if not path.is_relative_to(self.root) or not path.is_file():
                return tool_error(
                    "bad_image", f"{name!r} is not a picture of this pack"
                )
            shown.append(str(path))
        answer = self.asker.ask(
            question.model_copy(update={"images": shown}), accepted=Brief()
        )
        self.record.answer(question_id, answer.answer)
        return ToolResult(data={"question_id": question_id, "answer": answer.answer})

    @tool
    def preview_regions(self) -> ToolResult:
        """Draw the regions of plan.json on the image, numbered by change, and list what keeps the plan from being drawn. Look at it before confirm_plan: each region holds its element whole and nothing beside it."""
        try:
            plan = load_plan(self.plan_path)
        except ValueError as exc:
            return tool_error("invalid_plan", str(exc))
        return ToolResult(
            data={"image": self.regions_path.relative_to(self.root).as_posix(),
                  "size": list(self.size), "problems": self.problems(plan)},
            images=[self._draw_regions(plan)],
        )  # fmt: skip

    @tool
    def confirm_plan(self) -> ToolResult:
        """Show the user your summary and the regions, and record their confirmation, correction, or cancellation. After a correction, update plan.json and call it again."""
        try:
            plan = load_plan(self.plan_path)
        except ValueError as exc:
            return tool_error("invalid_plan", str(exc))
        if problems := self.problems(plan):
            return tool_error("invalid_plan", "\n".join(problems))
        self._draw_regions(plan)
        answer = self.asker.ask(
            Question(
                id=f"q-plan-{len(self.record.data['confirmations']) + 1}",
                # The dialog holds the first paragraph: the regions' path, to open
                # them; the summary follows in the transcript.
                question=f"Is this the edit you want? Regions: {self.regions_path}\n\n"
                + plan.summary.strip(),
                why="Type what to change if not; the image model draws from this plan.",
                options=[YES, CANCEL],
                images=[str(self.regions_path)],
                reply="options_or_text",
            ),
            accepted=Brief(),
        )
        if answer.option == 0:
            digest = sha256(self.plan_path.read_bytes())
            self.record.add("confirmations", {"answer": "yes", "plan_sha256": digest})
            return ToolResult(data={"confirmed": True, "note": "Done: call finish."})
        if answer.option == 1:
            self.record.add("confirmations", {"answer": "cancel"})
            return ToolResult(
                data={"cancelled": True, "note": "The user cancelled: call finish."}
            )
        self.record.add("confirmations", {"answer": answer.answer})
        return ToolResult(data={
            "confirmed": False, "correction": answer.answer,
            "note": "Update plan.json with this correction and call confirm_plan again.",
        })  # fmt: skip

    @tool(readonly=True)
    def view_region(self, region: list[float]) -> ToolResult:
        """Zoom into one region of the image, enlarged with a grid labeled in the image's pixels. Use it to read colors, outlines, and text before you plan; the whole image is small.

        Args:
            region: [x, y, w, h] in the image's pixels.
        """
        area = _region(region, self.size)
        if isinstance(area, str):
            return tool_error("bad_region", area)
        image = zoom_view(
            [(_crop_png(self.image, area), "image")], area, pixels_per_unit=1.0
        )
        return ToolResult(
            data={"region": area.to_list(), "size": list(self.size)}, images=[image]
        )

    @tool(readonly=True)
    def measure_region(self, region: list[float]) -> ToolResult:
        """Measure one region of the image from its pixels, in the image's pixels: its main colors and their shares; the frame it boxes (fill, outline color and width, corner radius, dash); and the text in it (font size, cap height, weight, color). Plan numbers from it, not from guessing.

        Args:
            region: [x, y, w, h] in the image's pixels; box a frame tightly to measure it.
        """
        from figo.canvas.colors import rgb_color
        from figo.canvas.measure import Pixels, colors
        from figo.canvas.text_metrics import CAP_EM

        area = _region(region, self.size)
        if isinstance(area, str):
            return tool_error("bad_region", area)
        pixels = Pixels(self.image.read_bytes())
        frame = pixels.frame(area, shape="rounded")
        data: dict[str, Any] = {
            "region": area.to_list(),
            "colors": colors(pixels.region(area)),
            "frame": {
                "box": frame.box.to_list(),
                "fill": frame.fill,
                "stroke": frame.stroke,
                "stroke_width": round(frame.stroke_width, 1),
                "radius": round(frame.radius, 1),
                "dash": list(frame.dash) if frame.dash else None,
            },
            "text": None,
        }
        lines = [line for line in self.lines if area.covers(line.box.cx, line.box.cy)]
        if lines and (style := pixels.text(lines, behind=rgb_color(frame.fill))).size:
            data["text"] = {
                "lines": style.lines,
                "size": round(style.size, 1),
                "cap_height": round(style.size * CAP_EM, 1),
                "bold": style.bold,
                "color": style.color,
            }
        return ToolResult(data=data)

    @tool(readonly=True)
    def diff_region(self, region: list[float]) -> ToolResult:
        """Where the drawing you are looking at differs from the image before it: pixels that changed tinted red, the rest pale, and the share that changed. Use it when replanning: it shows what the last try did, including places it should have left alone.

        Args:
            region: [x, y, w, h] in the image's pixels.
        """
        area = _region(region, self.size)
        if isinstance(area, str):
            return tool_error("bad_region", area)
        if self.before is None:
            return tool_error(
                "no_before", "there is no earlier image to compare with in this session"
            )
        image, share = change_map(
            self.before.read_bytes(), self.image.read_bytes(), region=area
        )
        return ToolResult(
            data={"region": area.to_list(), "changed": share}, images=[image]
        )

    def _draw_regions(self, plan: Plan) -> bytes:
        image = open_rgb(self.image.read_bytes())
        png = paste.marked(image, plan.regions, plan.labels)
        write_bytes_atomic(self.regions_path, png)
        return png

    def verdict(self) -> Verdict:
        """Passes once the user confirmed plan.json, unchanged since, or cancelled."""
        findings = [] if self.cancelled else self._findings()
        return Verdict(
            passed=not findings,
            counts={"error": len(findings), "warning": 0, "info": 0},
            findings=findings,
        )

    def _findings(self) -> list[dict[str, Any]]:
        def error(check: str, message: str) -> dict[str, Any]:
            return {"check": check, "severity": "error", "message": message}

        try:
            plan = load_plan(self.plan_path)
        except ValueError as exc:
            return [error("plan", f"plan.json is invalid:\n{exc}")]
        found = [error("plan", p) for p in self.problems(plan)]
        confirmation = self.last_confirmation
        if confirmation.get("answer") != "yes":
            found.append(
                error("confirm", "Have the user confirm the plan with confirm_plan.")
            )
        elif sha256(self.plan_path.read_bytes()) != confirmation["plan_sha256"]:
            found.append(
                error(
                    "confirm",
                    "plan.json changed after the user confirmed it; call confirm_plan again.",
                )
            )
        return found


def _region(values: list[float], size: tuple[int, int]) -> BBox | str:
    """``values`` as a box inside an image of ``size``, or why it is not one."""
    if len(values) != 4:
        return "region is [x, y, w, h] in the image's pixels"
    area = BBox.from_list(values)
    x0, y0 = max(0.0, area.x), max(0.0, area.y)
    x1, y1 = min(float(size[0]), area.x2), min(float(size[1]), area.y2)
    if x1 - x0 < 2 or y1 - y0 < 2:
        return (
            f"the region {values} has no area inside the image ({size[0]} x {size[1]})"
        )
    return BBox(x0, y0, x1 - x0, y1 - y0)


def _crop_png(path: Path, area: BBox) -> bytes:
    """``area`` of the image at ``path`` as a PNG."""
    box = (round(area.x), round(area.y), round(area.x2), round(area.y2))
    return encode_png(open_rgb(path.read_bytes()).crop(box))
