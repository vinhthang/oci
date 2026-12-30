#!/usr/bin/env bash
set -euo pipefail

# Command-restricted SSH receiver for dual-edge Hugo static site mirroring (amd10 -> gce10).
# Extracts the incoming gzipped tar stream into a sibling staging directory, verifies
# index.html exists (failing closed on truncated transfers), and syncs into public/
# via rsync --delete so stale posts/assets are removed while preserving SELinux labels.

BASE_DIR="${BLOG_BASE_DIR:-/opt/hugo-blog}"
PUBLIC_DIR="${BASE_DIR}/public"
mkdir -p "${PUBLIC_DIR}"

STAGE_DIR="$(mktemp -d "${BASE_DIR}/.public-stage.XXXXXX")"
trap 'rm -rf "${STAGE_DIR}"' EXIT

tar -xzf - -C "${STAGE_DIR}"

if [[ ! -f "${STAGE_DIR}/index.html" ]]; then
  echo "ERROR: staged Hugo archive missing index.html; aborting swap" >&2
  exit 1
fi

rsync -a --delete "${STAGE_DIR}/" "${PUBLIC_DIR}/"
