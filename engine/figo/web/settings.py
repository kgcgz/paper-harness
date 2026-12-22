"""Where ``figo web`` finds the checkout, the packs, and its own files."""

from __future__ import annotations

import secrets
from dataclasses import dataclass, field
from pathlib import Path

from figo.utils.config import CHECKOUT, home_dir


@dataclass(frozen=True)
class Settings:
    #: The figo checkout, whose ``pi/`` holds the extension pi loads.
    checkout: Path
    #: The user's data: packs, uploads, pi's sessions for the web.
    home: Path
    #: Bound to this machine only unless the user says otherwise.
    host: str = "127.0.0.1"
    port: int = 3090
    #: Every request carries it; a page without it gets nothing.
    token: str = field(default_factory=lambda: secrets.token_urlsafe(32))

    @classmethod
    def load(
        cls,
        checkout: Path | None = None,
        *,
        host: str = "127.0.0.1",
        port: int = 3090,
    ) -> Settings:
        """The settings for ``checkout`` (default: the one this figo runs from).

        Raises:
            ValueError: If the checkout has no pi extension.
        """
        root = (checkout or CHECKOUT).resolve()
        if not (root / "pi" / "figo" / "index.ts").is_file():
            raise ValueError(
                f"{root} has no pi extension (pi/figo/index.ts): figo web runs "
                "from a figo checkout"
            )
        return cls(checkout=root, home=home_dir(), host=host, port=port)

    @property
    def extension(self) -> Path:
        return self.checkout / "pi"

    @property
    def packs(self) -> Path:
        return self.home / "packs"

    @property
    def uploads(self) -> Path:
        """Files the page uploads for a new figure: a PDF, a sketch, a reference."""
        return self.home / "cache" / "web-uploads"

    @property
    def sessions(self) -> Path:
        """pi's session files for runs started from the page, apart from the
        terminal's, so the two never contend for one session."""
        return self.home / ".pi-web-sessions"
