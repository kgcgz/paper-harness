"""Pinned downloads: files from Hugging Face, or any URL, checked by hash.

A file is named by where it lives (a Hugging Face repository, commit, and
path; or a URL) and checked by its SHA-256, so every run reads exactly the
same bytes. Hugging Face files come from ``HF_ENDPOINT`` (Hugging Face's own
variable, e.g. a mirror), else huggingface.co. Everything is kept under
``<home>/cache/hub/`` and streamed to disk, not held in memory: a model's
weights are hundreds of MB.
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
from typing import NamedTuple

import httpx

from figo.utils.config import home_dir

#: Bytes read at a time, hashing and downloading.
CHUNK = 1 << 20


class Pinned(NamedTuple):
    #: The dataset, e.g. ``dwzhu/PaperBananaBench``.
    dataset: str
    revision: str
    name: str
    sha256: str


def hub_path(pinned: Pinned, transport: httpx.BaseTransport | None = None) -> Path:
    """The pinned file in the cache, downloaded first if missing or changed.

    Raises:
        RuntimeError: If it cannot be downloaded intact.
    """
    repo, revision, name, digest = pinned
    endpoint = os.environ.get("HF_ENDPOINT", "https://huggingface.co").rstrip("/")
    return pinned_download(
        f"{endpoint}/datasets/{repo}/resolve/{revision}/{name}", digest, name,
        transport=transport, hint="set HF_ENDPOINT to a mirror",
    )  # fmt: skip


def pinned_download(
    url: str,
    digest: str,
    name: str,
    *,
    headers: dict[str, str] | None = None,
    transport: httpx.BaseTransport | None = None,
    hint: str = "",
) -> Path:
    """The file at ``url`` whose SHA-256 is ``digest``, kept in
    ``<home>/cache/hub/`` under ``name``: read from there when intact, else
    streamed to disk and checked. ``headers`` (a token) are sent to ``url``
    only; a redirect to another host drops them.

    Raises:
        RuntimeError: If it cannot be downloaded intact.
    """
    cache = home_dir() / "cache" / "hub" / f"{digest[:16]}-{Path(name).name}"
    if cache.is_file() and file_sha256(cache) == digest:
        return cache
    part = cache.with_name(cache.name + ".part")
    part.parent.mkdir(parents=True, exist_ok=True)
    try:
        with (
            httpx.Client(
                timeout=600, transport=transport, follow_redirects=True
            ) as client,
            client.stream("GET", url, headers=headers or {}) as response,
        ):
            response.raise_for_status()
            with part.open("wb") as out:
                for chunk in response.iter_bytes(CHUNK):
                    out.write(chunk)
    except httpx.HTTPError as exc:
        part.unlink(missing_ok=True)
        raise RuntimeError(
            f"cannot download {url}: {exc}" + (f"; {hint}" if hint else "")
        ) from exc
    if file_sha256(part) != digest:
        part.unlink(missing_ok=True)
        raise RuntimeError(f"{url} does not match the pinned file")
    part.replace(cache)
    return cache


def hub_file(pinned: Pinned, transport: httpx.BaseTransport | None = None) -> bytes:
    """The pinned file's bytes (:func:`hub_path`).

    Raises:
        RuntimeError: If it cannot be downloaded intact.
    """
    return hub_path(pinned, transport).read_bytes()


def file_sha256(path: Path) -> str:
    """``path``'s SHA-256, read in chunks."""
    digest = hashlib.sha256()
    with path.open("rb") as file:
        while chunk := file.read(CHUNK):
            digest.update(chunk)
    return digest.hexdigest()
