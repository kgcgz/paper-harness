#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PLUGIN_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
ENGINE_DIR="${PLUGIN_ROOT}/engine"

if [[ -w "${ENGINE_DIR}" ]]; then
  VENV_DIR="${ENGINE_DIR}/.venv"
else
  VENV_DIR="${PLUGIN_DATA:-${HOME}/.cache/paper-harness}/.venv"
  mkdir -p "$(dirname "${VENV_DIR}")"
fi
export UV_PROJECT_ENVIRONMENT="${VENV_DIR}"

if ! command -v uv >/dev/null 2>&1; then
  echo "[paper-harness] Installing uv..." >&2
  curl -LsSf https://astral.sh/uv/install.sh | sh
  export PATH="${HOME}/.local/bin:${HOME}/.cargo/bin:${PATH}"
fi

echo "[paper-harness] Syncing Python environment in ${VENV_DIR}..." >&2
(cd "${ENGINE_DIR}" && uv sync --all-extras --quiet)

# Install Playwright Chromium only if neither system Chrome nor Chromium is available
if ! command -v google-chrome >/dev/null 2>&1 && ! command -v chromium >/dev/null 2>&1 && ! command -v chromium-browser >/dev/null 2>&1; then
  echo "[paper-harness] Installing Playwright Chromium for geometry measurement..." >&2
  "${VENV_DIR}/bin/playwright" install chromium >&2 || true
fi

# Optional TeX formula packages on Debian/Ubuntu when passwordless sudo is available
if ! command -v xelatex >/dev/null 2>&1 || ! command -v dvisvgm >/dev/null 2>&1; then
  if command -v apt-get >/dev/null 2>&1 && sudo -n true 2>/dev/null; then
    echo "[paper-harness] Installing optional XeLaTeX + dvisvgm for SVG vector math..." >&2
    sudo apt-get update -qq && sudo apt-get install -y -qq --no-install-recommends \
      texlive-xetex dvisvgm fonts-liberation tex-gyre fonts-texgyre fonts-texgyre-math >&2 || true
  fi
fi

echo "[paper-harness] Environment ready." >&2
