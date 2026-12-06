#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026-present Kaspar Winckler
# SPDX-License-Identifier: GPL-3.0-or-later

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TARGET_DIR="${SCRIPT_DIR}/resources/lib"

echo "Cleaning existing websockets package in ${TARGET_DIR}..."
rm -rf "${TARGET_DIR}/websockets"
mkdir -p "${TARGET_DIR}"

echo "Installing websockets into ${TARGET_DIR}..."
python3 -m pip install \
    --target="${TARGET_DIR}" \
    --no-compile \
    --only-binary=:all: \
    --platform any \
    --implementation py \
    --abi none \
    websockets

echo "Removing metadata and CLI entry points..."
rm -rf "${TARGET_DIR:?}"/*.dist-info "${TARGET_DIR:?}/bin"

echo "Done! Contents of ${TARGET_DIR}:"
ls -1 "${TARGET_DIR}"
