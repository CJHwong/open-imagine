"""scripts/macos-gate.sh: the studio-video tests run in full only when a branch can break them.

Each case builds a throwaway repository with fake `uv`, `prek` and `ffmpeg` first on PATH.
The fakes record their arguments, so a case reads exactly which checks would run.
"""

import os
import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "macos-gate.sh"
SKILL = "plugins/open-imagine/skills/studio-video"
SKIP = "--skip studio-video-tests"


class Gate:
    def __init__(self, root):
        self.repo = root / "repo"
        self.repo.mkdir()
        self.calls = root / "calls.txt"
        fakes = root / "bin"
        fakes.mkdir()
        for name in ("uv", "prek", "ffmpeg"):
            fake = fakes / name
            fake.write_text(
                f'#!/bin/bash\nprintf \'%s\\n\' "{name} $*" >> "{self.calls}"\n[[ "$*" != *"${{FAIL_ON:-none}}"* ]]\n'
            )
            fake.chmod(0o755)
        # A pre-push hook runs this suite with GIT_DIR and friends set for the real repository.
        self.env = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}
        self.env["PATH"] = f"{fakes}:{self.env['PATH']}"
        self.git("init", "-q")
        self.commit(f"{SKILL}/SKILL.md", "README.md")
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")

    def git(self, *args):
        isolated = ["-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null"]
        named = ["-c", "user.name=t", "-c", "user.email=t@t"]
        subprocess.run(["git", *isolated, *named, *args], cwd=self.repo, env=self.env, check=True, capture_output=True)

    def commit(self, *paths):
        for path in paths:
            target = self.repo / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(f"{path} changed\n" * 5 + os.urandom(4).hex())
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "change")

    def run(self, **env):
        self.calls.unlink(missing_ok=True)
        done = subprocess.run(
            ["bash", str(SCRIPT)], cwd=self.repo, env={**self.env, **env}, capture_output=True, text=True
        )
        return done, self.calls.read_text()


@pytest.fixture
def gate(tmp_path):
    return Gate(tmp_path)


def test_an_unrelated_change_skips_only_the_blender_tests_and_says_so(gate):
    gate.commit("README.md", "studio/page.py")
    done, calls = gate.run()
    assert done.returncode == 0
    assert calls.count("prek run --all-files") == 1
    assert SKIP in calls
    assert "test_h3_prompt_guide.py" in calls
    assert "test_production_runner.py" in calls
    assert "pytest -q" in calls
    assert "Blender tests are skipped" in done.stderr


@pytest.mark.parametrize(
    "path",
    [
        f"{SKILL}/scripts/stage.py",
        f"{SKILL}/references/blockout.md",
        "scripts/macos-gate.sh",
        ".pre-commit-config.yaml",
        "uv.lock",
    ],
)
def test_a_change_the_tests_cover_runs_them_in_full(gate, path):
    gate.commit("README.md", path)
    done, calls = gate.run()
    assert done.returncode == 0
    assert SKIP not in calls


def test_a_skill_change_in_an_earlier_commit_still_counts(gate):
    gate.commit(f"{SKILL}/scripts/stage.py")
    gate.commit("README.md")
    assert SKIP not in gate.run()[1]


def test_a_file_moved_out_of_the_skill_counts(gate):
    gate.git("mv", f"{SKILL}/SKILL.md", "moved.md")
    gate.git("commit", "-q", "-m", "move")
    assert SKIP not in gate.run()[1]


def test_an_unknown_base_runs_the_tests(gate):
    gate.commit("README.md")
    gate.git("update-ref", "-d", "refs/remotes/origin/main")
    assert SKIP not in gate.run()[1]


def test_no_change_at_all_runs_the_tests(gate):
    assert SKIP not in gate.run()[1]


@pytest.mark.parametrize("check", ["studio-video-tests", "test_h3_prompt_guide.py", "test_production_runner.py"])
def test_a_failed_check_fails_the_gate(gate, check):
    gate.commit("README.md")
    assert gate.run(FAIL_ON=check)[0].returncode != 0


def test_every_video_test_that_reads_studio_code_is_named_in_the_gate():
    outside = re.compile(r"parents\[5\]|studio\.toml|^\s*(?:from|import) studio\b", re.MULTILINE)
    readers = {path.name for path in (ROOT / SKILL / "scripts").glob("test_*.py") if outside.search(path.read_text())}
    named = re.search(r'^VIDEO_TESTS_ON_STUDIO_CODE="(.+)"$', SCRIPT.read_text(), re.MULTILINE)
    assert named
    assert readers == set(named.group(1).split())
