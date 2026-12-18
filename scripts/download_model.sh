#!/usr/bin/env bash
# Download PLaMo 3 Translate GGUF weights (Q4_K_M) into models/.
#
# Usage:
#   ./scripts/download_model.sh            # both 2B and 8B
#   ./scripts/download_model.sh 2b         # 2B only
#   ./scripts/download_model.sh 8b         # 8B only
#
# Requires the Hugging Face CLI (`hf`, from huggingface_hub).
# Model weights are governed by the PLaMo Community License, not by this
# repository's MIT license. See the official license notice before use.

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
MODELS_DIR="${MODELS_DIR:-$ROOT_DIR/models}"
TARGET="${1:-all}"

case "$TARGET" in
  all | 2b | 8b) ;;
  *)
    echo "usage: $0 [all|2b|8b]" >&2
    exit 2
    ;;
esac

if ! command -v hf >/dev/null 2>&1; then
  echo "error: 'hf' command was not found." >&2
  echo "Install the Hugging Face CLI first, for example:" >&2
  echo "  uv tool install huggingface_hub" >&2
  echo "  # or: pipx install huggingface_hub" >&2
  exit 1
fi

mkdir -p "$MODELS_DIR"

download_one() {
  local repo="$1"
  local filename="$2"
  local dest="$MODELS_DIR/$filename"

  if [ -f "$dest" ]; then
    echo "[skip] $dest already exists (delete it first to re-download)."
    return 0
  fi

  echo "[download] $repo / $filename -> $MODELS_DIR"
  hf download "$repo" "$filename" --local-dir "$MODELS_DIR"

  if [ ! -f "$dest" ]; then
    echo "error: download completed but $dest was not found." >&2
    exit 1
  fi
}

if [ "$TARGET" = "all" ] || [ "$TARGET" = "2b" ]; then
  download_one "pfnet/plamo-3-translate-2b-GGUF" "plamo-3-translate-2b-Q4_K_M.gguf"
fi

if [ "$TARGET" = "all" ] || [ "$TARGET" = "8b" ]; then
  download_one "pfnet/plamo-3-translate-8b-GGUF" "plamo-3-translate-8b-Q4_K_M.gguf"
fi

echo
echo "Done. Model files are in: $MODELS_DIR"
echo "Note: PLaMo 3 Translate weights are provided under the PLaMo Community License."
echo "      Review https://www.preferred.jp/ja/news/pr20261105 before use."
echo "      If an older GGUF was downloaded before 2026-11-08, re-download it"
echo "      because the chat template was updated."
