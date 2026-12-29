#!/bin/bash
# The `lint and tests` job from .github/workflows/ci.yml, run on this Mac before a
# push. The pre-push hook runs it through scripts/local-check.sh, which posts the
# macos-local status that branch protection requires. About 8 minutes on an M-series Mac.
#   bash scripts/macos-gate.sh
#
# One difference from CI: the studio-video skill tests open Blender, so they run in full
# only when the branch changes something they cover. CI runs them on every pull request.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"

# The studio-video skill tests build and inspect synthetic media fixtures.
command -v ffmpeg >/dev/null || { echo "macos-gate: install ffmpeg (brew install ffmpeg)." >&2; exit 1; }

VIDEO_SKILL=plugins/open-imagine/skills/studio-video
# These read the studio's own code and configs, so a change outside the skill can break
# them. They open no Blender, and they run on every push.
VIDEO_TESTS_ON_STUDIO_CODE="test_h3_prompt_guide.py test_production_runner.py"

# Succeeds when the full studio-video tests must run. An unknown or empty change runs them.
video_tests_due() {
    local base changed
    base="$(git merge-base origin/main HEAD 2>/dev/null)" || return 0
    # --no-renames lists the old path too, so a file moved out of the skill counts.
    changed="$(git diff --name-only --no-renames "$base")" || return 0
    [ -n "$changed" ] || return 0
    # uv.lock holds the packages the tests import. The gate and the hook config decide
    # whether the tests run at all.
    grep -qE "^($VIDEO_SKILL/|scripts/macos-gate\.sh$|\.pre-commit-config\.yaml$|uv\.lock$)" <<<"$changed"
}

# --locked fails on a stale uv.lock, as CI does.
uv sync --locked --python 3.12
if video_tests_due; then
    prek run --all-files --show-diff-on-failure
else
    echo "macos-gate: this branch does not touch $VIDEO_SKILL, so its Blender tests are skipped." >&2
    prek run --all-files --show-diff-on-failure --skip studio-video-tests
    for tests in $VIDEO_TESTS_ON_STUDIO_CODE; do
        uv run --no-sync python -m unittest discover -s "$VIDEO_SKILL/scripts" -p "$tests"
    done
fi
uv run --no-sync pytest -q
