#!/bin/bash
# Makes dist/Audiothecary.flatpak. Needs flatpak and flatpak-builder, and downloads about 2 GB from Flathub the first time.
set -euo pipefail

id=io.github.rinkerbel.Audiothecary
flathub=https://dl.flathub.org/repo/flathub.flatpakrepo
cd "$(dirname "$0")/../.."
mkdir -p build dist
flatpak remote-add --user --if-not-exists flathub "$flathub"
flatpak-builder --user --force-clean --install-deps-from=flathub --state-dir=build/flatpak-state --repo=build/flatpak-repo \
    build/flatpak "packaging/flatpak/$id.yaml"
# With the address of Flathub in it, installing the file also gets the runtime.
flatpak build-bundle --runtime-repo="$flathub" build/flatpak-repo dist/Audiothecary.flatpak "$id" stable
echo "Done: dist/Audiothecary.flatpak. To install it: flatpak install --user dist/Audiothecary.flatpak"
