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

# Desktop plugin (fleet pane + status chip): install the desktop half into the
# standalone root the renderer loads from. Appears within seconds (hot-reload);
# if it doesn't: ⌘K -> "Reload desktop plugins".
mkdir -p "$HOME_DIR/desktop-plugins/radiance"
cp -a "$SRC/plugins/radiance/desktop/plugin.js" "$HOME_DIR/desktop-plugins/radiance/plugin.js"

# Declared provider block: makes Radiance a first-class row in the desktop
# model picker (source: user-config) instead of a bare current-provider label.
hermes config set providers.radiance.base_url "${RADIANCE_INSTALL_URL:-http://127.0.0.1:8000/v1}"
hermes config set providers.radiance.name Radiance

echo "Installed to $HOME_DIR/plugins/{model-providers/,}radiance"
echo "Restart any running Hermes app/gateway so the provider profile and tools load."
