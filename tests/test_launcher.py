from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from test_engine import SAMPLE, SEED_2_RESULT, split_result

PLUGIN = Path(__file__).resolve().parent.parent / "plugins" / "claude-code"
LAUNCHER = PLUGIN / "scripts" / "evals-plus-plus"
SH = shutil.which("sh") or ""
DIRNAME = shutil.which("dirname") or ""

pytestmark = pytest.mark.skipif(not (SH and DIRNAME), reason="needs a POSIX sh")


def interpreters() -> list[str]:
    # /usr/bin/python3 is the system Python a Mac ships (3.9.6 on recent macOS).
    found = [sys.executable]
    if Path("/usr/bin/python3").exists():
        found.append("/usr/bin/python3")
    return found


def launch(tmp_path: Path, bin_dir: Path, *args: str, **env: str):
    return subprocess.run(
        [SH, str(LAUNCHER), *args],
        capture_output=True,
        text=True,
        cwd=tmp_path,
        env={"PATH": str(bin_dir), "HOME": str(tmp_path), **env},
        timeout=120,
    )


def bin_with(tmp_path: Path, python: str | None) -> Path:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "dirname").symlink_to(DIRNAME)
    if python:
        (bin_dir / "python3").symlink_to(python)
    return bin_dir


def test_the_launcher_is_posix_sh():
    assert subprocess.run([SH, "-n", str(LAUNCHER)]).returncode == 0


@pytest.mark.parametrize("python", interpreters())
def test_the_plugin_runs_the_sample_on_the_python_it_finds(tmp_path, python):
    version = subprocess.run(
        [python, "-c", "import sys; print(sys.version_info >= (3, 9))"],
        capture_output=True,
        text=True,
    ).stdout.strip()
    if version != "True":
        pytest.skip(f"{python} is older than 3.9")
    work = tmp_path / "sample"
    shutil.copytree(SAMPLE, work)
    bin_dir = bin_with(tmp_path, python)

    p = launch(work, bin_dir, "run", SAMPLE_AGENT_SEED="2")

    assert p.returncode == 1, p.stderr
    assert p.stderr == ""
    run_id, rest = split_result(p.stdout)
    assert rest == SEED_2_RESULT.replace("<RUN_ID>", run_id)


def test_a_too_old_python_gets_one_line_not_a_traceback(tmp_path):
    bin_dir = bin_with(tmp_path, None)
    fake = bin_dir / "python3"
    fake.write_text('#!/bin/sh\ncase "$*" in *print*) echo 3.8 ;; *) exit 1 ;; esac\n')
    fake.chmod(0o755)

    p = launch(tmp_path, bin_dir, "run")

    assert p.returncode == 127
    assert p.stderr == (
        "evals-plus-plus: needs Python 3.9 or later, found 3.8. "
        "Install a newer Python, then run this again.\n"
    )


def test_no_python_gets_one_line(tmp_path):
    p = launch(tmp_path, bin_with(tmp_path, None), "run")

    assert p.returncode == 127
    assert p.stderr == (
        "evals-plus-plus: needs Python 3.9 or later. Install a newer Python, then run this again.\n"
    )
