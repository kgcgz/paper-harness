"""The libraries as a Hugging Face or ModelScope dataset (``figo library export``).

The public repository carries no third-party figures; this dataset carries
every figure and poster the user picked for the libraries, with its labels
and analysis, as Parquet, the hubs' own format: their viewers show each row
with its picture, and ``datasets.load_dataset(<repo>, "paper")`` reads it.

    <out>/
      README.md                                 the dataset card: configs, sources, licenses
      manifest.json                             every other file's SHA-256, for `figo library pull`
      paper/train-00000-of-0000N.parquet        the kept exemplars, one row each
      poster/train-00000-of-0000N.parquet       the kept posters, one row each
      test/train-00000-of-0000N.parquet         PaperBanana-Bench's test split, when exported with it

A row is the record's fields plus ``image``, the picture's bytes as the file
holds them (PNG for an exemplar, JPEG for a poster), so a pull writes back
the same file. ``origin`` varies by source, so it is a JSON string. Each
exemplar names the license its figure came under (:func:`figure_license`);
the card counts them.

The test split is a benchmark, not a library: a pull writes each of its rows
as a run's input under ``<home>/devset/test/<id>/`` (:func:`write_benchmark`).
"""

from __future__ import annotations

import json
import os
import shutil
from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

from figo.library.posters import Poster, PosterLibrary
from figo.library.store import Exemplar, Library
from figo.utils.config import home_dir
from figo.utils.hub import file_sha256, pinned_download

if TYPE_CHECKING:
    import httpx
    import pyarrow as pa

#: Lists every other file of the dataset with its SHA-256; a pull pins this
#: file's own hash and checks each file against it.
MANIFEST = "manifest.json"
#: A shard holds pictures up to this many bytes, under the hubs' advice for
#: Parquet files (about 500 MB), so each downloads and previews well.
SHARD_BYTES = 400_000_000
#: Rows per row group: the viewers page through a file by row group.
ROW_GROUP = 32

#: The license each imported dataset is published under.
DATASET_LICENSES = {
    "WestlakeNLP/FigureBench": "CC-BY-4.0",
    "dwzhu/PaperBananaBench": "Apache-2.0",
}
#: The uploads, for the person who owns the dataset (never run here).
UPLOAD = (
    "`hf upload <user>/<dataset> {out} . --repo-type=dataset` (Hugging Face) or "
    "`modelscope upload <owner>/<dataset> {out} --repo-type dataset` (ModelScope)"
)
#: Where each hub's copy of the libraries is published; ``figo library pull``
#: reads the copy on the hub the user picks.
REPOS = {
    "huggingface": "jzx116/figo-libraries",
    "modelscope": "jzx005/figo-libraries",
}
#: The export a pull trusts, by its manifest's SHA-256. Re-exporting changes
#: the manifest, so this constant is updated with the export that is published;
#: a pull against a newer dataset says so instead of reading it.
MANIFEST_SHA256 = "25780f63d8117b60a40b0d0b50623bc70184849b3d1b1f497f6a414982c27272"
#: Each hub's URL for one file of :data:`REPOS`, ``{repo}`` and ``{path}`` filled in.
HUBS = {
    "huggingface": "https://huggingface.co/datasets/{repo}/resolve/main/{path}",
    "modelscope": "https://www.modelscope.cn/api/v1/datasets/{repo}/repo"
    "?Revision=master&FilePath={path}",
}


def figure_license(origin: dict[str, Any]) -> str:
    """The figure's license as an SPDX-like id, or "" when it is unknown."""
    if dataset := DATASET_LICENSES.get(origin.get("dataset", "")):
        return dataset
    # paperdata records the paper's license as arXiv shows it, e.g. "CC BY 4.0".
    return str(origin.get("license", "")).strip().replace(" ", "-")


def export(
    papers: Library, posters: PosterLibrary, out: Path, *, test: Path | None = None
) -> dict[str, int]:
    """Write the dataset to ``out`` (replacing what is there); returns its counts.

    ``test`` is a folder of PaperBanana-Bench's test split (its Parquet
    shards); it ships as the ``test`` config, outside the libraries, so the
    evaluation set travels with the dataset instead of the repository.

    Raises:
        ImportError: Without pyarrow (the ``library`` extra).
        ValueError: If ``test`` holds no shards.
    """
    if out.exists():
        shutil.rmtree(out)
    exemplars = sorted(papers.usable(), key=lambda e: e.id)
    kept = sorted(posters.usable(), key=lambda p: p.id)
    _write(
        out / "paper",
        [(papers.image_path(e.id), lambda e=e: _paper_row(e)) for e in exemplars],
        _schema(PAPER_COLUMNS),
    )
    _write(
        out / "poster",
        [(posters.image_path(p.id), lambda p=p: _poster_row(p)) for p in kept],
        _schema(POSTER_COLUMNS),
    )
    counts = Counter(figures=len(exemplars), posters=len(kept))
    if test is not None:
        rows = _test_rows(test)
        if not rows:
            raise ValueError(f"{test} holds no Parquet shards")
        _write_rows(out / "test", rows, _schema(TEST_COLUMNS))
        counts["test"] = len(rows)
    licenses = Counter(figure_license(e.origin) or "unknown" for e in exemplars)
    (out / "README.md").write_text(_card(counts, licenses), encoding="utf-8")
    files = {
        path.relative_to(out).as_posix(): file_sha256(path)
        for path in sorted(out.rglob("*"))
        if path.is_file()
    }
    (out / MANIFEST).write_text(
        json.dumps({"files": files}, indent=1, sort_keys=True) + "\n", encoding="utf-8"
    )
    return dict(counts)


def pull(
    papers: Library,
    posters: PosterLibrary,
    hub: str = "modelscope",
    *,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, int]:
    """Write both libraries from the published dataset, and its benchmark
    into :func:`devset_dir` when it carries one; returns its counts.

    The manifest is checked against :data:`MANIFEST_SHA256` and every file
    against the manifest, so a pull reads the export this version expects.
    Records already in the libraries are replaced; anything else stays.

    Raises:
        ImportError: Without pyarrow (the ``library`` extra).
        RuntimeError: If the dataset cannot be downloaded intact.
    """
    manifest = _dataset_file(MANIFEST, MANIFEST_SHA256, hub, transport)
    files: dict[str, str] = json.loads(manifest.read_text(encoding="utf-8"))["files"]
    counts = Counter()
    for shard in _shards(files, "paper"):
        for row in _read(_dataset_file(shard, files[shard], hub, transport)):
            papers.add(_exemplar(row), row["image"]["bytes"])
            counts["figures"] += 1
    papers.save()
    for shard in _shards(files, "poster"):
        for row in _read(_dataset_file(shard, files[shard], hub, transport)):
            posters.add(_poster(row), row["image"]["bytes"])
            counts["posters"] += 1
    posters.save()
    # The test config is optional: an export without --test has none.
    for shard in sorted(path for path in files if path.startswith("test/")):
        rows = _read(_dataset_file(shard, files[shard], hub, transport))
        counts["test"] += write_benchmark(rows, devset_dir())
    return dict(counts)


def devset_dir() -> Path:
    """Where a pull writes the benchmark's items: ``<home>/devset/test``."""
    return home_dir() / "devset" / "test"


def write_benchmark(rows: Iterable[dict[str, Any]], out: Path) -> int:
    """Write each benchmark row as a run's input; returns how many.

    ``<out>/<id>/`` holds ``<paper title>.md`` (the method section, which
    ``/figo-paper <out>/<id>`` reads as an idea), ``figure<ext>`` (the paper's
    own figure, to compare a run with, never its input), and ``meta.json``
    (the caption and every other field). A folder already there is rewritten.

    Raises:
        ValueError: If an id or a paper title would leave its folder.
    """
    written = 0
    for row in rows:
        item = out / _plain_name(row["id"], "id")
        item.mkdir(parents=True, exist_ok=True)
        title = _plain_name(Path(row["source_pdf"] or "method.pdf").stem, "title")
        (item / f"{title}.md").write_text(row["content"], encoding="utf-8")
        suffix = Path(row["path_to_gt_image"] or "").suffix.lower() or ".jpg"
        (item / f"figure{suffix}").write_bytes(row["image"]["bytes"])
        meta = {k: v for k, v in row.items() if k not in ("content", "image")}
        (item / "meta.json").write_text(
            json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        written += 1
    return written


def _plain_name(name: str, what: str) -> str:
    """``name`` as one path component; the dataset is not trusted to name files."""
    if not name or name in (".", "..") or "/" in name or "\\" in name or "\0" in name:
        raise ValueError(f"the benchmark's {what} {name!r} is not a file name")
    return name


def _shards(files: dict[str, str], config: str) -> list[str]:
    """A config's shard names, in order; a config without shards is an error
    rather than an empty success."""
    names = sorted(path for path in files if path.startswith(f"{config}/"))
    if not names:
        raise RuntimeError(f"the dataset has no {config} shards")
    return names


def _read(path: Path) -> list[dict[str, Any]]:
    import pyarrow.parquet as pq

    return pq.read_table(path).to_pylist()


def _exemplar(row: dict[str, Any]) -> Exemplar:
    """A record from one row of the paper config (:func:`_paper_row`)."""
    return Exemplar(
        id=row["id"],
        paper=row["paper"],
        caption=row["caption"],
        text=row["text"],
        topics=list(row["topics"] or ()),
        structure=row["structure"],
        origin=json.loads(row["origin"] or "{}"),
        review=row["review"],
        analysis=row["analysis"],
    )


def _poster(row: dict[str, Any]) -> Poster:
    """A record from one row of the poster config (:func:`_poster_row`)."""
    return Poster(
        id=row["id"],
        paper=row["paper"],
        abstract=row["abstract"],
        orientation=row["orientation"],
        width=row["width"],
        height=row["height"],
        layout=row["layout"],
        columns=row["columns"],
        topics=list(row["topics"] or ()),
        origin=json.loads(row["origin"] or "{}"),
        review=row["review"],
        analysis=row["analysis"],
    )


def _dataset_file(
    name: str, digest: str, hub: str, transport: httpx.BaseTransport | None
) -> Path:
    """The dataset's ``name``, downloaded and checked against ``digest``."""
    return pinned_download(
        HUBS[hub].format(repo=REPOS[hub], path=name),
        digest,
        name,
        headers=_token(hub),
        transport=transport,
        hint="if the hub refused the download: set MODELSCOPE_API_TOKEN "
        "(ModelScope) or HF_TOKEN (Hugging Face)",
    )


def _token(hub: str) -> dict[str, str]:
    """The hub's token from the environment, in the form it wants it: Hugging
    Face a bearer header, ModelScope the session cookie its API reads."""
    if hub == "huggingface":
        token = os.environ.get("HF_TOKEN", "")
        return {"Authorization": f"Bearer {token}"} if token else {}
    token = os.environ.get("MODELSCOPE_API_TOKEN") or os.environ.get(
        "MODELSCOPE_TOKEN", ""
    )
    return {"Cookie": f"m_session_id={token}"} if token else {}


#: Each config's columns, in order: name -> Arrow type name. ``image`` is the
#: picture; the rest are the record's fields.
PAPER_COLUMNS = {
    "id": "string", "source": "string", "paper": "string", "caption": "string",
    "text": "string", "topics": "list", "structure": "string", "origin": "string",
    "license": "string", "review": "string", "analysis": "string", "image": "image",
}  # fmt: skip
#: The benchmark's columns, in order; ``image`` is the paper's own figure.
TEST_COLUMNS = {
    "id": "string", "split": "string", "category": "string", "content": "string",
    "visual_intent": "string", "image": "image", "path_to_gt_image": "string",
    "source_pdf": "string", "diagram_page_num": "int",
    "method_section_title": "string", "width": "int", "height": "int",
    "rounded_ratio": "string",
}  # fmt: skip
POSTER_COLUMNS = {
    "id": "string", "paper": "string", "abstract": "string", "orientation": "string",
    "width": "int", "height": "int", "layout": "string", "columns": "int",
    "topics": "list", "origin": "string", "review": "string", "analysis": "string",
    "image": "image",
}  # fmt: skip


def _paper_row(exemplar: Exemplar) -> dict[str, Any]:
    return {
        **exemplar.to_dict(),
        "source": exemplar.source,
        "origin": json.dumps(exemplar.origin, ensure_ascii=False, sort_keys=True),
        "license": figure_license(exemplar.origin),
    }


def _poster_row(poster: Poster) -> dict[str, Any]:
    return {
        **poster.to_dict(),
        "origin": json.dumps(poster.origin, ensure_ascii=False, sort_keys=True),
    }


def _schema(columns: dict[str, str]) -> pa.Schema:
    """The Arrow schema, with the ``datasets`` features in its metadata so the
    hubs' viewers and ``load_dataset`` read ``image`` as a picture."""
    import pyarrow as pa

    types = {
        "string": pa.string(),
        "int": pa.int64(),
        "list": pa.list_(pa.string()),
        # The datasets Image feature: the file's bytes and its name.
        "image": pa.struct([("bytes", pa.binary()), ("path", pa.string())]),
    }
    features = {
        "string": {"dtype": "string", "_type": "Value"},
        "int": {"dtype": "int64", "_type": "Value"},
        "list": {"feature": {"dtype": "string", "_type": "Value"}, "_type": "Sequence"},
        "image": {"_type": "Image"},
    }
    metadata = {"info": {"features": {n: features[k] for n, k in columns.items()}}}
    return pa.schema(
        [(name, types[kind]) for name, kind in columns.items()],
        metadata={"huggingface": json.dumps(metadata)},
    )


def _write(
    folder: Path,
    items: Sequence[tuple[Path, Callable[[], dict[str, Any]]]],
    schema: pa.Schema,
) -> None:
    """Write the rows as ``train-XXXXX-of-NNNNN.parquet`` shards under
    ``folder``, a shard per :data:`SHARD_BYTES` of pictures; a row's record
    is built and its picture read only while its row group is written."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    shards: list[list[tuple[Path, Callable[[], dict[str, Any]]]]] = [[]]
    size = 0
    for item in items:
        file_size = item[0].stat().st_size
        if shards[-1] and size + file_size > SHARD_BYTES:
            shards.append([])
            size = 0
        shards[-1].append(item)
        size += file_size
    folder.mkdir(parents=True, exist_ok=True)
    for number, shard in enumerate(shards):
        path = folder / f"train-{number:05d}-of-{len(shards):05d}.parquet"
        with pq.ParquetWriter(path, schema) as writer:
            for start in range(0, len(shard), ROW_GROUP):
                rows = [
                    {
                        **record(),
                        "image": {"bytes": image.read_bytes(), "path": image.name},
                    }
                    for image, record in shard[start : start + ROW_GROUP]
                ]
                writer.write_table(pa.Table.from_pylist(_only(rows, schema), schema))


def _test_rows(folder: Path) -> list[dict[str, Any]]:
    """The benchmark's rows, its pictures read into the same ``image`` struct."""
    import pyarrow.parquet as pq

    rows: list[dict[str, Any]] = []
    for shard in sorted(folder.glob("*.parquet")):
        for row in pq.read_table(shard).to_pylist():
            image = row["image"]
            rows.append(
                {**row, "image": {"bytes": image["bytes"], "path": image["path"] or ""}}
            )
    return rows


def _write_rows(
    folder: Path, rows: Sequence[dict[str, Any]], schema: pa.Schema
) -> None:
    """Write rows already in memory, sharded by their pictures' size."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    shards: list[list[dict[str, Any]]] = [[]]
    size = 0
    for row in rows:
        picture = len(row["image"]["bytes"])
        if shards[-1] and size + picture > SHARD_BYTES:
            shards.append([])
            size = 0
        shards[-1].append(row)
        size += picture
    folder.mkdir(parents=True, exist_ok=True)
    for number, shard in enumerate(shards):
        path = folder / f"train-{number:05d}-of-{len(shards):05d}.parquet"
        with pq.ParquetWriter(path, schema) as writer:
            for start in range(0, len(shard), ROW_GROUP):
                group = _only(shard[start : start + ROW_GROUP], schema)
                writer.write_table(pa.Table.from_pylist(group, schema))


def _only(rows: Iterable[dict[str, Any]], schema: pa.Schema) -> list[dict[str, Any]]:
    """The rows with only the schema's columns, so a field added to a record
    must be added to its config's columns too."""
    return [{name: row[name] for name in schema.names} for row in rows]


def _card(counts: Counter[str], licenses: Counter[str]) -> str:
    table = "\n".join(
        f"| {license_} | {n} |" for license_, n in sorted(licenses.items())
    )
    rows = (
        "| `paper`: method figures | {figures} |\n"
        "| `poster`: conference posters | {posters} |"
    ).format(**counts)
    configs = (
        "- config_name: paper\n  data_files: paper/train-*.parquet\n"
        "- config_name: poster\n  data_files: poster/train-*.parquet"
    )
    if "test" in counts:
        # The benchmark ships beside the libraries, not in them.
        rows += f"\n| `test`: PaperBanana-Bench's test split | {counts['test']} |"
        configs += "\n- config_name: test\n  data_files: test/train-*.parquet"
    return f"""---
license: other
license_name: per-record
pretty_name: Figo exemplar and poster libraries
task_categories:
- text-to-image
tags:
- scientific-figures
- method-figure
- posters
configs:
{configs}
---

# Figo exemplar and poster libraries

The references [Figo](https://github.com/jzx05/PaperHarness) retrieves and
shows its image model: other papers' method figures labeled by topic and
structure, with a read of how each is drawn, and conference posters labeled
by orientation and layout. Every record was picked by a person.

| Config | Rows |
|---|---|
{rows}

```python
from datasets import load_dataset

figures = load_dataset("<this dataset>", "paper", split="train")
```

Each row is a record plus `image`, the picture. `origin` (where it came from)
is a JSON string; `analysis` is a model's read of how the picture is drawn.

## Sources and licenses

Each record names the license its figure came under (`license`; empty when
the paper states none). Reuse a figure only as its license allows.

| License | Method figures |
|---|---|
{table}

- Figures from [FigureBench](https://huggingface.co/datasets/WestlakeNLP/FigureBench)
  (CC-BY-4.0) and [PaperBanana-Bench](https://huggingface.co/datasets/dwzhu/PaperBananaBench)
  (Apache-2.0) carry their dataset's license; the rest (`figo-ref`) were
  picked from CCF-A 2026 papers and carry their paper's license.
- Posters were picked from ICLR and ICML 2026's conference sites, which state
  no license; `origin` links each to its poster and paper.

Figo's own work in this dataset (the labels, analyses, and reviews) is
under CC-BY-4.0.
"""
