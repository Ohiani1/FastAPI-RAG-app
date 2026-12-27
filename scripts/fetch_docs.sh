#!/usr/bin/env bash
# Fetch the FastAPI docs (docs/en and docs_src only) into data/fastapi.
#
# Pinned to the commit in .docs-commit (or $DOCS_COMMIT, or the first argument), so the eval
# always runs against the same docs. Without a pin it uses the latest master.
#   Pin your current clone:  git -C data/fastapi rev-parse HEAD > .docs-commit
set -euo pipefail

COMMIT="${1:-${DOCS_COMMIT:-$(cat .docs-commit 2>/dev/null || true)}}"
DEST=data/fastapi

if [ ! -d "$DEST/.git" ]; then
  git clone --quiet --filter=blob:none --no-checkout https://github.com/fastapi/fastapi.git "$DEST"
  git -C "$DEST" sparse-checkout set docs/en docs_src fastapi/openapi
fi

git -C "$DEST" fetch --quiet origin
git -C "$DEST" checkout --quiet "${COMMIT:-origin/master}"
echo "FastAPI docs at commit $(git -C "$DEST" rev-parse HEAD)"
