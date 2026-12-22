"""Runtime wiring, dual-mode configuration, aspect ratios, and ToolResult helpers."""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path
from typing import Any

from figo.imagegen import ImageModel, ImageSettings
from figo.tools.base import ToolResult
from figo.utils.config import home_dir, load_config
from figo.utils.io import write_bytes_atomic

#: Engine directory holding figo/, icons/, preferences/, pyproject.toml.
ENGINE_ROOT = Path(__file__).resolve().parents[1]
#: Plugin root directory holding plugin.json, skills/, rules/, agents/, engine/.
PLUGIN_ROOT = ENGINE_ROOT.parent

#: Aspect ratios supported by Antigravity's built-in `generate_image` tool.
BUILTIN_ASPECTS: dict[str, float] = {
    "1:1": 1.0,
    "2:3": 2.0 / 3.0,
    "3:2": 3.0 / 2.0,
    "3:4": 3.0 / 4.0,
    "4:3": 4.0 / 3.0,
    "9:16": 9.0 / 16.0,
    "16:9": 16.0 / 9.0,
}

#: Aspect ratios supported by Gemini image API (includes 4:5, 5:4, 21:9).
GEMINI_API_ASPECTS: dict[str, float] = {
    **BUILTIN_ASPECTS,
    "4:5": 4.0 / 5.0,
    "5:4": 5.0 / 4.0,
    "21:9": 21.0 / 9.0,
}


def ensure_home() -> Path:
    """Ensure Figo's active home_dir exists (bundled icons & palettes resolve directly from ENGINE_ROOT)."""
    home = home_dir()
    home.mkdir(parents=True, exist_ok=True)
    return home


def closest_aspect_str(ratio: float, *, builtin: bool = True) -> str:
    """Closest aspect-ratio string (e.g. '16:9') for a numeric width/height ratio."""
    table = BUILTIN_ASPECTS if builtin else GEMINI_API_ASPECTS
    return min(table.items(), key=lambda kv: abs(kv[1] - ratio))[0]


def parse_aspect_arg(value: str | float | None) -> float | None:
    """Parse '16:9', '21:9', or '1.78' into float width/height."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip()
    if not text:
        return None
    if ":" in text:
        w_str, h_str = text.split(":", 1)
        w, h = float(w_str), float(h_str)
        if w <= 0 or h <= 0:
            raise ValueError(f"aspect ratio parts must be positive: {text!r}")
        return w / h
    return float(text)


def effective_config() -> dict[str, Any]:
    """Load config.toml and synthesize image/edit models from env vars if absent."""
    ensure_home()
    cfg = load_config()
    image_models = (cfg.get("image") or {}).get("models") or []
    edit_models = (cfg.get("edit") or {}).get("models") or []

    gemini_key = (
        os.environ.get("FIGO_IMAGE_API_KEY")
        or os.environ.get("GEMINI_API_KEY")
        or os.environ.get("GOOGLE_API_KEY")
    )
    openai_key = os.environ.get("OPENAI_API_KEY")
    base_url = os.environ.get("FIGO_BASE_URL", "").strip()

    if not image_models:
        if gemini_key:
            cfg.setdefault("image", {})["models"] = [
                {
                    "api": "gemini",
                    "base_url": base_url
                    or "https://generativelanguage.googleapis.com/v1beta",
                    "model": os.environ.get("FIGO_IMAGE_MODEL", "gemini-3-pro-image"),
                    "size": os.environ.get("FIGO_IMAGE_SIZE", "2K"),
                    "api_key": gemini_key,
                    "enabled": True,
                }
            ]
        elif openai_key:
            cfg.setdefault("image", {})["models"] = [
                {
                    "api": "openai",
                    "base_url": base_url or "https://api.openai.com/v1",
                    "model": os.environ.get("FIGO_IMAGE_MODEL", "gpt-image-1.5"),
                    "api_key": openai_key,
                    "enabled": True,
                }
            ]

    if not edit_models:
        if gemini_key:
            cfg.setdefault("edit", {})["models"] = [
                {
                    "api": "gemini",
                    "base_url": base_url
                    or "https://generativelanguage.googleapis.com/v1beta",
                    "model": os.environ.get(
                        "FIGO_EDIT_MODEL",
                        os.environ.get("FIGO_IMAGE_MODEL", "gemini-3-pro-image"),
                    ),
                    "size": os.environ.get("FIGO_IMAGE_SIZE", "2K"),
                    "api_key": gemini_key,
                    "enabled": True,
                }
            ]
        elif openai_key:
            cfg.setdefault("edit", {})["models"] = [
                {
                    "api": "openai",
                    "base_url": base_url or "https://api.openai.com/v1",
                    "model": os.environ.get("FIGO_EDIT_MODEL", "gpt-image-1.5"),
                    "api_key": openai_key,
                    "enabled": True,
                }
            ]
    return cfg


def configured_image_settings(cfg: dict[str, Any] | None = None) -> ImageSettings:
    """ImageSettings with any env-var or config.toml models resolved."""
    cfg = cfg if cfg is not None else effective_config()
    try:
        return ImageSettings.from_config(cfg)
    except Exception:
        return ImageSettings()


def configured_edit_models(cfg: dict[str, Any] | None = None) -> list[ImageModel]:
    """Enabled edit models from config.toml or environment variables."""
    cfg = cfg if cfg is not None else effective_config()
    entries = (cfg.get("edit") or {}).get("models") or []
    out: list[ImageModel] = []
    for raw in entries:
        if not raw.get("enabled", True):
            continue
        key = raw.get("api_key") or (
            os.environ.get(raw["key_env"], "") if raw.get("key_env") else ""
        )
        if not key:
            continue
        out.append(
            ImageModel(
                api=raw.get("api", "openai"),
                base_url=raw.get("base_url", "https://api.openai.com/v1"),
                model=raw["model"],
                api_key=key,
                size=raw.get("size", ""),
            )
        )
    return out


def image_generation_mode(cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    """Describe whether external API models are configured or Antigravity built-in is active."""
    cfg = cfg if cfg is not None else effective_config()
    settings = configured_image_settings(cfg)
    enabled_img = [
        m.model for m in settings.models if getattr(m, "api_key", "")
    ]
    enabled_edit = [m.model for m in configured_edit_models(cfg)]
    if enabled_img:
        return {
            "mode": "dual-api-and-builtin",
            "default_driver": "api",
            "image_models": enabled_img,
            "edit_models": enabled_edit,
            "note": "External image API is configured (`generate-candidates` / `edit draw` ready), and Antigravity built-in `generate_image` (`prepare-prompts` -> `register-candidate`) is also supported.",
        }
    return {
        "mode": "antigravity-builtin",
        "default_driver": "antigravity-generate-image",
        "image_models": [],
        "edit_models": [],
        "note": "Zero-key built-in mode active: use `prepare-prompts` -> Antigravity's `generate_image` tool -> `register-candidate` (or set GEMINI_API_KEY / config.toml for direct API batching).",
    }


def save_tool_result(
    result: ToolResult,
    out_dir: Path,
    prefix: str,
) -> dict[str, Any]:
    """Persist any PNG images in a Figo ToolResult to disk and return JSON-friendly dict."""
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    saved: list[str] = []
    safe_prefix = "".join(c if c.isalnum() or c in "-_" else "_" for c in prefix)
    for idx, png in enumerate(result.images, 1):
        target = out_dir / f"{stamp}-{safe_prefix}-{idx}.png"
        # Disambiguate within the same second
        counter = 1
        while target.exists():
            counter += 1
            target = out_dir / f"{stamp}-{safe_prefix}-{idx}-{counter}.png"
        write_bytes_atomic(target, png)
        saved.append(str(target.resolve()))

    payload: dict[str, Any] = {
        "ok": not result.is_error,
        "is_error": result.is_error,
        "data": result.data,
    }
    if saved:
        payload["saved_images"] = saved
    return payload


def apply_palette_to_home(palette_name: str, target_dir: Path | None = None) -> dict[str, Any]:
    """Activate one of the 22 bundled palettes into preferences/preferences.md (or return its block)."""
    palettes_root = ENGINE_ROOT / "preferences" / "palettes"
    matches = list(palettes_root.glob(f"*/{palette_name}.md"))
    if not matches:
        available = sorted(p.stem for p in palettes_root.glob("*/*.md") if p.name != "README.md")
        raise ValueError(
            f"Unknown palette {palette_name!r}. Available ({len(available)}): {', '.join(available)}"
        )
    card_md = matches[0]
    card_png = card_md.with_suffix(".png")
    content = card_md.read_text(encoding="utf-8").strip()

    dest_prefs_dir = (target_dir or (ensure_home() / "preferences"))
    dest_prefs_dir.mkdir(parents=True, exist_ok=True)
    prefs_file = dest_prefs_dir / "preferences.md"

    if prefs_file.is_file():
        existing = prefs_file.read_text(encoding="utf-8")
        # Replace PALETTE section if present, else prepend
        import re

        pattern = re.compile(r"(?ms)^#*\s*PALETTE\b.*?(?=^#|\Z)")
        if pattern.search(existing):
            updated = pattern.sub(content + "\n\n", existing).strip() + "\n"
        else:
            updated = content + "\n\n" + existing.strip() + "\n"
    else:
        updated = content + "\n"

    prefs_file.write_text(updated, encoding="utf-8")
    return {
        "palette": palette_name,
        "group": card_md.parent.name,
        "card_markdown": str(card_md),
        "preview_png": str(card_png) if card_png.is_file() else None,
        "preferences_file": str(prefs_file),
        "block": content,
    }


def emit_output(payload: Any, *, as_json: bool = True) -> None:
    """Print structured JSON output cleanly to stdout."""
    if as_json or not isinstance(payload, str):
        sys.stdout.write(json.dumps(payload, ensure_ascii=False, indent=2, default=str) + "\n")
    else:
        sys.stdout.write(payload + ("\n" if not payload.endswith("\n") else ""))
    sys.stdout.flush()
