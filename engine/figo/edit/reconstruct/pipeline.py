"""The reconstruct stage: an image redrawn as an editable SVG (``docs/edit.md``).

The image becomes the blueprint of a figure pack of its own,
``<edit pack>/svg/v<N>/`` for version N, and the figure task's draw machinery
reproduces it with no spec: the agent traces it into ``layout.json``, the
compiler measures the pixels and writes ``figure.svg``, and the agent refines
it. What differs from a figure task is what the figure answers to:

- ``blueprint/target.json``: the image's text lines as the OCR reads them,
  frozen when the pack is made (its hash is in ``pack.json``); when the edit
  pack carries a paper's spec, a line that misspells a spec text is frozen
  with the spec's spelling and keeps the OCR's in ``ocr``;
- the gate: the figure task's scene checks plus :mod:`figo.edit.reconstruct.gate`
  (every line written, every object in its place, no region missing);
- once the gate passes, residual rounds (:mod:`figo.edit.reconstruct.feedback`)
  point at what still looks unlike the original: it, not taste, is the standard;
- the skills listed for the ``reconstruct`` phase, here and in the figure task.

It asks the user nothing: the image decides every question. The session
itself is :mod:`figo.edit.reconstruct.session`; this module makes its pack and
delivers what it produced.
"""

from __future__ import annotations

import shutil

from figo.canvas.render import Renderer
from figo.edit.pack import EditPack
from figo.edit.reconstruct import session
from figo.edit.reconstruct.gate import corrected
from figo.figure.pack import FigureOptions, Pack
from figo.figure.session import AgentOptions
from figo.figure.spec import load_spec
from figo.ocr import TextBox, read_text
from figo.session.events import Emit
from figo.session.run_record import RunRecord
from figo.sources.paper import Paper
from figo.utils.images import image_size
from figo.utils.io import sha256, write_json_atomic, write_text_atomic
from figo.vector.pipeline import deliver, start_source


def svg_pack(edit: EditPack) -> Pack:
    """The figure pack reconstructing the edit pack's current version; made on
    first use, with the image as blueprint and its text frozen as the targets."""
    version = len(edit.versions) - 1
    root = edit.svg_dir(version)
    if Pack.is_pack(root):
        return Pack.open(root)
    png = edit.current.read_bytes()
    width, height = image_size(edit.current)
    pack = Pack.create(
        root,
        inputs={
            "kind": "image",
            "source": edit.relative(edit.current),
            "version": version,
        },
        options=FigureOptions(aspect_ratio=width / height),
    )
    # The report and the toolkit read the pack's "paper"; an image has none.
    paper = Paper(title=f"{edit.root.name} v{version}")
    write_json_atomic(pack.sections_path, paper.to_dict())
    write_text_atomic(pack.paper_path, paper.to_markdown())
    pack.blueprint_dir.mkdir(parents=True, exist_ok=True)
    pack.blueprint_path.write_bytes(png)
    read = read_text(png)
    write_json_atomic(
        pack.blueprint_ocr_path,
        {"blueprint": "original", "lines": [line.to_dict() for line in read]},
    )
    target = write_json_atomic(
        session.target_path(pack),
        {"blueprint": "original", "lines": target_lines(read, edit)},
    )
    pack.update(target={"sha256": sha256(target.read_bytes())})
    start_source(pack, session.canvas_of((width, height)))
    if edit.context_dir.is_dir():
        shutil.copytree(edit.context_dir, pack.root / "context", dirs_exist_ok=True)
    return pack


def target_lines(read: list[TextBox], edit: EditPack) -> list[dict[str, object]]:
    """The OCR's lines as the gate holds the figure to them: as read, except
    that with a paper's spec in the edit pack's context, a line misspelling a
    spec text takes the spec's spelling (the OCR's is kept in ``ocr``)."""
    spec_path = edit.context_dir / "figure_spec.json"
    labels = load_spec(spec_path).texts() if spec_path.is_file() else []
    out = []
    for line in read:
        item = line.to_dict()
        if labels and (spelled := corrected(line.text, labels)) is not None:
            item.update(text=spelled, ocr=line.text)
        out.append(item)
    return out


def reconstruct(
    pack: Pack,
    agent: AgentOptions,
    renderer: Renderer,
    *,
    events: Emit | None = None,
) -> RunRecord:
    """The reconstruct session, then delivery: exports and the report."""
    record = session.run(pack, agent, renderer, events=events)
    pack.record_session(record)
    deliver(pack, renderer, record)
    return record
