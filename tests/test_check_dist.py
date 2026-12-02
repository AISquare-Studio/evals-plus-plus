"""scripts/check_dist.py on small archives built here, in a repo laid out as this one is."""

import io
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path

import pytest

CHECK = Path(__file__).resolve().parent.parent / "scripts" / "check_dist.py"
V = "1.2.3"
ENGINE = "plugins/claude-code/engine/evals_plus_plus/"
CATALOGUE = "plugins/claude-code/catalogue/"
FILES = {
    "pyproject.toml": f'[project]\nname = "evals-plus-plus"\nversion = "{V}"\n',
    "ci/constraints.txt": "ruff==1.0.0\nhatchling==9.9.9\n",
    ".gitignore": "dist/\n",
    "LICENSE": "MIT\n",
    "README.md": "Not in the sdist.\n",
    "docs/pypi.md": "# Evals++\n",
    ENGINE + "__init__.py": f'__version__ = "{V}"\n',
    ENGINE + "engine.py": "ENGINE = 1\n",
    CATALOGUE + "a-mode.json": '{"id": "a-mode"}\n',
    CATALOGUE + "b-mode.json": '{"id": "b-mode"}\n',
}
INFO = f"evals_plus_plus-{V}.dist-info/"
TOP = f"evals_plus_plus-{V}/"


def metadata(version: str = V) -> str:
    return f"Metadata-Version: 2.4\nName: evals-plus-plus\nVersion: {version}\n"


def good_wheel() -> dict:
    files = {
        "evals_plus_plus/" + n[len(ENGINE) :]: t for n, t in FILES.items() if n.startswith(ENGINE)
    }
    for n, t in FILES.items():
        if n.startswith(CATALOGUE):
            files["evals_plus_plus/catalogue/" + n[len(CATALOGUE) :]] = t
    files[INFO + "METADATA"] = metadata()
    files[INFO + "WHEEL"] = "Wheel-Version: 1.0\nGenerator: hatchling 9.9.9\nTag: py3-none-any\n"
    return files


def good_sdist() -> dict:
    keep = ("pyproject.toml", ".gitignore", "LICENSE", "docs/pypi.md", ENGINE, CATALOGUE)
    files = {TOP + n: t for n, t in FILES.items() if n.startswith(keep)}
    files[TOP + "PKG-INFO"] = metadata()
    return files


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    for name, text in FILES.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text)
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    subprocess.run(["git", "add", "."], cwd=tmp_path, check=True)
    (tmp_path / "dist").mkdir()
    return tmp_path


def check(repo: Path, wheel: dict, sdist: dict) -> subprocess.CompletedProcess:
    with zipfile.ZipFile(repo / "dist" / f"evals_plus_plus-{V}-py3-none-any.whl", "w") as z:
        for name, text in wheel.items():
            z.writestr(name, text)
    with tarfile.open(repo / "dist" / f"evals_plus_plus-{V}.tar.gz", "w:gz") as t:
        for name, text in sdist.items():
            info = tarfile.TarInfo(name)
            info.size = len(text.encode())
            t.addfile(info, io.BytesIO(text.encode()))
    return subprocess.run(
        [sys.executable, str(CHECK), "dist"], cwd=repo, capture_output=True, text=True
    )


def test_the_pair_a_build_makes_passes(repo: Path) -> None:
    done = check(repo, good_wheel(), good_sdist())
    assert done.returncode == 0, done.stdout
    assert "built by hatchling 9.9.9" in done.stdout


def test_a_wheel_without_a_catalogue_entry_fails(repo: Path) -> None:
    wheel = good_wheel()
    del wheel["evals_plus_plus/catalogue/b-mode.json"]
    done = check(repo, wheel, good_sdist())
    assert done.returncode == 1
    assert "evals_plus_plus/catalogue/b-mode.json is missing" in done.stdout


def test_a_wheel_with_an_engine_file_not_as_committed_fails(repo: Path) -> None:
    wheel = good_wheel()
    wheel["evals_plus_plus/engine.py"] = "ENGINE = 2\n"
    done = check(repo, wheel, good_sdist())
    assert done.returncode == 1
    assert "evals_plus_plus/engine.py differs from the commit" in done.stdout


def test_a_wheel_from_another_hatchling_fails(repo: Path) -> None:
    wheel = good_wheel()
    wheel[INFO + "WHEEL"] = "Wheel-Version: 1.0\nGenerator: hatchling 1.0.0\n"
    done = check(repo, wheel, good_sdist())
    assert done.returncode == 1
    assert "not built by hatchling 9.9.9" in done.stdout


def test_an_sdist_with_more_than_builds_the_wheel_fails(repo: Path) -> None:
    sdist = good_sdist()
    sdist[TOP + "README.md"] = FILES["README.md"]
    done = check(repo, good_wheel(), sdist)
    assert done.returncode == 1
    assert "README.md should not be there" in done.stdout


def test_files_of_another_version_fail(repo: Path) -> None:
    sdist = good_sdist()
    sdist[TOP + "PKG-INFO"] = metadata("1.2.4")
    done = check(repo, good_wheel(), sdist)
    assert done.returncode == 1
    assert f"evals-plus-plus 1.2.4, not evals-plus-plus {V}" in done.stdout
