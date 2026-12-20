#!/usr/bin/env bash
# Install (or update) the Radiance plugin into the active Hermes home.
set -euo pipefail
SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HOME_DIR="${HERMES_HOME:-$HOME/.hermes}"

mkdir -p "$HOME_DIR/plugins/model-providers"
rsync -a --delete --exclude '__pycache__' "$SRC/model-providers/radiance/" "$HOME_DIR/plugins/model-providers/radiance/"
rsync -a --delete --exclude '__pycache__' "$SRC/plugins/radiance/"          "$HOME_DIR/plugins/radiance/"

# The provider is discovered automatically; the fleet-tools plugin must be enabled (idempotent).
hermes plugins enable radiance

echo "Installed to $HOME_DIR/plugins/{model-providers/,}radiance"
echo "Restart any running Hermes app/gateway so the provider profile and tools load."
