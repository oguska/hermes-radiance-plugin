#!/usr/bin/env bash
# Install (or update) the Radiance plugin into the active Hermes home.
set -euo pipefail
SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HOME_DIR="${HERMES_HOME:-$HOME/.hermes}"

mkdir -p "$HOME_DIR/plugins/model-providers"
for pair in "model-providers/radiance" "plugins/radiance"; do
  dest="$HOME_DIR/plugins/${pair#plugins/}"
  rm -rf "$dest"
  mkdir -p "$dest"
  cp -a "$SRC/$pair/." "$dest/"
  find "$dest" -name __pycache__ -type d -exec rm -rf {} +
done

# The provider is discovered automatically; the fleet-tools plugin must be enabled (idempotent).
hermes plugins enable radiance

echo "Installed to $HOME_DIR/plugins/{model-providers/,}radiance"
echo "Restart any running Hermes app/gateway so the provider profile and tools load."
