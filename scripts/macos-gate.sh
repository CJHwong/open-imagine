#!/bin/bash
# The `lint and tests` job from .github/workflows/ci.yml, run on this Mac before a
# push. The pre-push hook runs it through scripts/local-check.sh, which posts the
# macos-local status that branch protection requires. About 8 minutes on an M-series Mac.
#   bash scripts/macos-gate.sh
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"

# The studio-video skill tests build and inspect synthetic media fixtures.
command -v ffmpeg >/dev/null || { echo "macos-gate: install ffmpeg (brew install ffmpeg)." >&2; exit 1; }

# --locked fails on a stale uv.lock, as CI does.
uv sync --locked --python 3.12
prek run --all-files --show-diff-on-failure
uv run --no-sync pytest -q
