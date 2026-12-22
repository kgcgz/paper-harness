"""``figo library``: fill, label, read, list, prune, and measure the exemplar library,
and fill, label, and list the poster library (``figo library poster``)."""

from __future__ import annotations

import argparse
from collections import Counter
from pathlib import Path
from typing import Any

from figo.cli import args as types
from figo.cli.catalog import Action, Arg
from figo.cli.output import show, table

SOURCES = ("paperbanana-ref", "figurebench-dev", "figo-ref")
JUDGE = Arg("--model", "Which judge reads?", source="judge", required=False)
HELP = {
    "library": "the exemplar library: list, label, analyze, import, prune; "
    "and the poster library: poster-list, poster-label, poster-analyze, poster-import"
}
ACTIONS = (
    Action("library", "list", ("library", "list"),
           "count the figures by source, topic, structure, and review"),
    Action("library", "label", ("library", "label"),
           "read each unlabeled figure's topics and structure with the judge",
           (JUDGE,), level="confirm",
           effect="one judge question per unlabeled figure (paid)", background=True),
    Action("library", "analyze", ("library", "analyze"),
           "read how each kept figure is drawn, once, with the judge",
           (JUDGE,), level="confirm",
           effect="one judge question per figure not yet read (paid)", background=True),
    Action("library", "import", ("library", "import"), "add a source's figures",
           (Arg("source", "Which source?", options=SOURCES),
            Arg("--images", "figurebench-dev: its downloaded image folder; figo-ref: "
                "paperdata's exported folder", required=False),
            Arg("--select", "figo-ref: the selection.json of picked figures",
                required=False)),
           level="confirm", effect="adds the source's figures (a paperdata folder comes "
           "in kept; the others unreviewed)",
           background=True),
    Action("library", "add", ("library", "add"),
           "add a folder of your own figures and posters to the libraries",
           (Arg("folder", "Which folder? (library.json and its pictures)"),),
           level="confirm", effect="adds the folder's figures and posters, kept",
           background=True),
    Action("library", "prune", ("library", "prune"),
           "delete a source's figures that were not kept",
           (Arg("source", "Which source?", options=SOURCES),),
           level="confirm", effect="deletes the figures of that source not marked keep"),
    Action("library", "poster-list", ("library", "poster", "list"),
           "count the posters by orientation, layout, columns, and topic"),
    Action("library", "poster-label", ("library", "poster", "label"),
           "read each unlabeled poster's layout, columns, and topics with the judge",
           (JUDGE,), level="confirm",
           effect="one judge question per four unlabeled posters (paid)", background=True),
    Action("library", "poster-analyze", ("library", "poster", "analyze"),
           "read how each kept poster is drawn, once, with the judge",
           (JUDGE,), level="confirm",
           effect="one judge question per poster not yet read (paid)", background=True),
    Action("library", "poster-import", ("library", "poster", "import"),
           "add a paperdata folder's conference posters",
           (Arg("--images", "paperdata's exported folder"),),
           level="confirm", effect="adds the folder's posters, kept", background=True),
    Action("library", "pull", ("library", "pull"),
           "download the published dataset into both libraries, and its "
           "benchmark into devset/test",
           (Arg("--hub", "Where from?", options=("huggingface", "modelscope"),
                required=False),),
           level="confirm", effect="downloads about 1.2 GB and replaces the dataset's "
           "records and pictures in both libraries and its items in devset/test",
           background=True),
)  # fmt: skip


def register(commands: Any) -> None:
    library = commands.add_parser(
        "library",
        help="the libraries: other papers' method figures (paper/) and "
        "conference posters (poster/)",
    )
    actions = library.add_subparsers(dest="action", required=True)
    imported = actions.add_parser(
        "import",
        help="add a source: paperbanana-ref (PaperBanana-Bench's reference split), "
        "figurebench-dev (FigureBench's development split, images downloaded first), "
        "or figo-ref (a paperdata folder of picked conference figures)",
    )
    imported.add_argument("source", choices=SOURCES)
    imported.add_argument(
        "--images",
        type=Path,
        help="figurebench-dev: the folder of its downloaded images; figo-ref: "
        "paperdata's exported folder (manifest.json and figures/)",
    )
    imported.add_argument(
        "--select",
        type=Path,
        help="figo-ref: a review page's selection.json; only its kept figures come in",
    )
    imported.add_argument(
        "--since",
        # Not "": argparse passes a string default through ``type``.
        default=None,
        type=types.arxiv_month,
        metavar="YYMM",
        help="figurebench-dev: keep papers from this arXiv month on, e.g. 2401",
    )
    added = actions.add_parser(
        "add",
        help="add a folder of your own figures and posters to the libraries: "
        "library.json and its pictures (docs/library-contributing.md)",
    )
    added.add_argument("folder", type=Path, help="the folder holding library.json")
    labeled = actions.add_parser(
        "label", help="read each figure's topics and structure with the judge's model"
    )
    labeled.add_argument(
        "--relabel", action="store_true", help="label every figure again"
    )
    labeled.add_argument("--model", help="a judge in [[judges]] (default: the first)")
    actions.add_parser(
        "list", help="count the figures by source, topic, structure, and review"
    )
    analyzed = actions.add_parser(
        "analyze",
        help="read how each kept figure is drawn, once, with the judge's model",
    )
    analyzed.add_argument("--id", action="append", help="only this figure (repeatable)")
    analyzed.add_argument("--redo", action="store_true", help="read figures again")
    analyzed.add_argument(
        "--workers", type=int, default=1, help="questions in flight at once"
    )
    analyzed.add_argument("--model", help="a judge in [[judges]] (default: the first)")
    pruned = actions.add_parser(
        "prune",
        help="delete a source's figures that were not kept (dropped or unreviewed)",
    )
    pruned.add_argument("source", help="e.g. paperbanana-ref")
    # Not in ACTIONS: publishing data is the maintainer's step, not pi's.
    exported = actions.add_parser(
        "export",
        help="write the dataset (Hugging Face or ModelScope Parquet): both "
        "libraries' kept figures and posters with their records",
    )
    exported.add_argument("out", type=Path, help="the folder to write (replaced)")
    exported.add_argument(
        "--test",
        type=Path,
        help="a folder of PaperBanana-Bench's test split (its Parquet shards); it "
        "ships as the `test` config",
    )
    pulled = actions.add_parser(
        "pull",
        help="download the published dataset into both libraries, and its "
        "benchmark into devset/test (set MODELSCOPE_API_TOKEN, or HF_TOKEN with "
        "--hub huggingface, if the hub refuses an anonymous download)",
    )
    pulled.add_argument(
        "--hub",
        choices=("huggingface", "modelscope"),
        default="modelscope",
        help="where to download from (default: modelscope)",
    )
    poster = actions.add_parser(
        "poster", help="the poster library: other papers' conference posters"
    )
    poster_actions = poster.add_subparsers(dest="poster_action", required=True)
    poster_import = poster_actions.add_parser(
        "import", help="add a paperdata folder's conference posters, kept"
    )
    poster_import.add_argument(
        "--images", type=Path, required=True,
        help="paperdata's exported folder (manifest.json and figures/)",
    )  # fmt: skip
    poster_import.add_argument(
        "--source", default="figo-ref", help="the id prefix (default: figo-ref)"
    )
    poster_label = poster_actions.add_parser(
        "label", help="read each poster's layout, columns, and topics with the judge"
    )
    poster_label.add_argument(
        "--relabel", action="store_true", help="label every poster again"
    )
    poster_label.add_argument(
        "--model", help="a judge in [[judges]] (default: the first)"
    )
    poster_label.add_argument(
        "--workers", type=int, default=1, help="questions in flight at once"
    )
    poster_analyzed = poster_actions.add_parser(
        "analyze", help="read how each kept poster is drawn, once, with the judge"
    )
    poster_analyzed.add_argument(
        "--id", action="append", help="only this poster (repeatable)"
    )
    poster_analyzed.add_argument(
        "--redo", action="store_true", help="read posters again"
    )
    poster_analyzed.add_argument(
        "--workers", type=int, default=1, help="questions in flight at once"
    )
    poster_analyzed.add_argument(
        "--model", help="a judge in [[judges]] (default: the first)"
    )
    poster_actions.add_parser(
        "list", help="count the posters by orientation, layout, columns, and topic"
    )
    library.set_defaults(handler=_library)


def _consult(model: str | None) -> Any:
    """The library's reader: the named judge of ``[[judges]]``, else the first."""
    from figo.judge import Judge

    return Judge.from_config(model).consult


def _library(args: argparse.Namespace) -> int:
    from figo.library.store import Library

    if args.action == "poster":
        return _posters(args)
    library = Library.default()
    if args.action == "analyze":
        from figo.figure.prompts import SKILLS_DIR
        from figo.library.importers import analyze
        from figo.skills import load_skills, section

        # The figure task's skill says what to read, so the rule lives once.
        (reader,) = [s for s in load_skills(SKILLS_DIR) if s.name == "read-exemplar"]
        done = analyze(
            library,
            _consult(args.model),
            section(reader, "Read"),
            ids=args.id,
            redo=args.redo,
            workers=args.workers,
        )
        show(f"Read {done} figures.", {"analyzed": done})
    elif args.action == "add":
        from figo.library.contribute import add, read
        from figo.library.posters import PosterLibrary

        contribution = read(args.folder)
        counts = add(contribution, library, PosterLibrary.default())
        show(
            f"Added {counts['figures']} figures and {counts['posters']} posters "
            f"from {args.folder} as source {contribution.source}. Run "
            "`figo library label` and `figo library poster label` to read what "
            "the records left out, then `figo library analyze` and "
            "`figo library poster analyze` to read how they are drawn.",
            {"source": contribution.source, **counts},
        )
    elif args.action == "prune":
        doomed = [
            e.id
            for e in library.all()
            if e.source == args.source and e.review != "keep"
        ]
        removed = library.remove(doomed)
        library.save()
        show(
            f"Removed {removed} figures of {args.source}.",
            {"removed": removed, "source": args.source},
        )
    elif args.action == "import":
        from figo.library.importers import (
            import_figurebench_dev,
            import_paperbanana_ref,
            import_paperdata,
        )

        if args.source != "paperbanana-ref" and args.images is None:
            raise ValueError(f"{args.source} needs --images, its folder")
        if args.source == "figurebench-dev":
            added = import_figurebench_dev(library, args.images, since=args.since or "")
        elif args.source == "figo-ref":
            added = import_paperdata(library, args.images, selection=args.select)
        else:
            added = import_paperbanana_ref(library)
        note = "" if args.source == "figo-ref" else "; review them before use"
        show(f"Imported {added} figures into {library.root}{note}.",
             {"imported": added, "library": str(library.root)})  # fmt: skip
    elif args.action == "export":
        from figo.library.dataset import UPLOAD, export
        from figo.library.posters import PosterLibrary

        counts = export(library, PosterLibrary.default(), args.out, test=args.test)
        show(
            f"Wrote the dataset to {args.out}: {counts.get('figures', 0)} figures, "
            f"{counts.get('posters', 0)} posters. Upload it with "
            f"{UPLOAD.format(out=args.out)}.",
            {"out": str(args.out), **counts},
        )
    elif args.action == "pull":
        from figo.library.dataset import REPOS, devset_dir, pull
        from figo.library.posters import PosterLibrary

        counts = pull(library, PosterLibrary.default(), args.hub)
        repo = REPOS[args.hub]
        devset = (
            f" {counts['test']} benchmark items are in {devset_dir()}."
            if counts.get("test")
            else ""
        )
        show(
            f"Pulled {counts.get('figures', 0)} figures and "
            f"{counts.get('posters', 0)} posters from {repo} ({args.hub}).{devset}",
            {"hub": args.hub, "dataset": repo, "devset": str(devset_dir()), **counts},
        )
    elif args.action == "label":
        from figo.library.importers import label

        done = label(library, _consult(args.model), relabel=args.relabel)
        show(f"Labeled {done} figures.", {"labeled": done})
    else:
        items = library.all()
        counts = {
            "sources": Counter(e.source for e in items),
            "topics": Counter(e.topic for e in items),
            "structures": Counter(e.structure or "unlabeled" for e in items),
            "reviews": library.review_counts(),
        }
        parts = [f"**{len(items)} figures**"]
        for name, counter in counts.items():
            rows = [
                {name: key, "figures": n} for key, n in Counter(counter).most_common()
            ]
            parts.append(table(rows, [name, "figures"]))
        show("\n\n".join(parts), {"figures": len(items), **counts})
    return 0


def _posters(args: argparse.Namespace) -> int:
    from figo.library import posters

    library = posters.PosterLibrary.default()
    if args.poster_action == "import":
        added = posters.import_posters(library, args.images, source=args.source)
        show(f"Imported {added} posters into {library.root}.",
             {"imported": added, "library": str(library.root)})  # fmt: skip
    elif args.poster_action == "label":
        done = posters.label(
            library, _consult(args.model), relabel=args.relabel, workers=args.workers
        )
        waiting = sum(1 for p in library.all() if not p.layout)
        show(f"Labeled {done} posters; {waiting} still unlabeled.",
             {"labeled": done, "unlabeled": waiting})  # fmt: skip
    elif args.poster_action == "analyze":
        from figo.poster import SKILLS
        from figo.skills import load_skills, section

        # The poster task's skill says what to read, so the rule lives once.
        (reader,) = [s for s in load_skills(SKILLS) if s.name == "read-poster"]
        done = posters.analyze(
            library,
            _consult(args.model),
            section(reader, "Read"),
            ids=args.id,
            redo=args.redo,
            workers=args.workers,
        )
        show(f"Read {done} posters.", {"analyzed": done})
    else:
        items = library.all()
        counts = {
            "orientations": Counter(p.orientation for p in items),
            "layouts": Counter(p.layout or "unlabeled" for p in items),
            "columns": Counter(str(p.columns or "unlabeled") for p in items),
            "topics": Counter(p.topics[0] if p.topics else "unlabeled" for p in items),
        }
        parts = [f"**{len(items)} posters**"]
        for name, counter in counts.items():
            rows = [{name: key, "posters": n} for key, n in counter.most_common()]
            parts.append(table(rows, [name, "posters"]))
        show("\n\n".join(parts), {"posters": len(items), **counts})
    return 0
