"""Check the sdist and the wheel in a dist folder before anything installs them.

usage: python scripts/check_dist.py DIST   (from the repository root)

Both files must be the version pyproject.toml names. The wheel must be built by the hatchling
ci/constraints.txt pins and hold the engine and the catalogue as committed, and nothing else.
The sdist must hold only what builds the wheel. Prints one line per problem and exits 1;
exits 0 when both files pass.
"""

from __future__ import annotations

import re
import subprocess
import sys
import tarfile
import zipfile
from email.parser import HeaderParser
from pathlib import Path

NAME = "evals-plus-plus"
# What pyproject.toml's [tool.hatch.build] tables put in each file: change both together.
ENGINE = "plugins/claude-code/engine/evals_plus_plus"  # the wheel's evals_plus_plus/
CATALOGUE = "plugins/claude-code/catalogue"  # the wheel's evals_plus_plus/catalogue/
SDIST_ONLY = (ENGINE, CATALOGUE, "docs/pypi.md", "LICENSE")
SDIST_ALWAYS = ("PKG-INFO", "pyproject.toml", ".gitignore")  # hatchling adds these to any sdist


def committed(path: str) -> dict[str, bytes]:
    """Every committed file at or under path, by its path from the repository root."""
    out = subprocess.run(
        ["git", "ls-files", "-z", "--", path], capture_output=True, check=True
    ).stdout.decode()
    return {name: Path(name).read_bytes() for name in out.split("\0") if name}


def compare(label: str, got: dict[str, bytes], want: dict[str, bytes]) -> list[str]:
    problems = [f"{label}: {n} is missing" for n in sorted(set(want) - set(got))]
    problems += [f"{label}: {n} should not be there" for n in sorted(set(got) - set(want))]
    changed = sorted(n for n in set(want) & set(got) if got[n] != want[n])
    return problems + [f"{label}: {n} differs from the commit" for n in changed]


def name_and_version(label: str, metadata: bytes | None, version: str) -> list[str]:
    if metadata is None:
        return [f"{label}: no metadata file"]
    meta = HeaderParser().parsestr(metadata.decode("utf-8"))
    if (meta["Name"], meta["Version"]) != (NAME, version):
        return [f"{label}: {meta['Name']} {meta['Version']}, not {NAME} {version}"]
    return []


def check_wheel(path: Path, version: str, hatchling: str) -> list[str]:
    info = f"evals_plus_plus-{version}.dist-info/"
    with zipfile.ZipFile(path) as z:
        files = {n: z.read(n) for n in z.namelist() if not n.endswith("/")}
    problems = name_and_version(path.name, files.get(info + "METADATA"), version)
    generator = f"Generator: hatchling {hatchling}"
    if generator not in files.get(info + "WHEEL", b"").decode("utf-8").splitlines():
        problems.append(f"{path.name}: not built by hatchling {hatchling}, the pinned one")
    engine, catalogue = committed(ENGINE), committed(CATALOGUE)
    if not engine or not catalogue:
        return [*problems, f"nothing committed under {ENGINE} or {CATALOGUE}: run from the root"]
    want = {"evals_plus_plus" + n[len(ENGINE) :]: data for n, data in engine.items()}
    for n, data in catalogue.items():
        want["evals_plus_plus/catalogue" + n[len(CATALOGUE) :]] = data
    got = {n: data for n, data in files.items() if not n.startswith(info)}
    return problems + compare(path.name, got, want)


def check_sdist(path: Path, version: str) -> list[str]:
    top = f"evals_plus_plus-{version}/"
    problems, files = [], {}
    with tarfile.open(path) as t:
        for m in t.getmembers():
            if not m.name.startswith(top) or not (m.isfile() or m.isdir()):
                problems.append(f"{path.name}: {m.name} should not be there")
            elif m.isfile():
                data = t.extractfile(m)
                files[m.name[len(top) :]] = data.read() if data else b""
    problems += name_and_version(path.name, files.get("PKG-INFO"), version)
    want = {}
    for part in SDIST_ONLY:
        want.update(committed(part))
    got = {n: data for n, data in files.items() if n not in SDIST_ALWAYS}
    return problems + compare(path.name, got, want)


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print("usage: python scripts/check_dist.py DIST", file=sys.stderr)
        return 2
    dist = Path(argv[0])
    names = sorted(p.name for p in dist.iterdir())
    wheels = [n for n in names if n.endswith(".whl")]
    sdists = [n for n in names if n.endswith(".tar.gz")]
    if len(wheels) != 1 or len(sdists) != 1 or len(names) != 2:
        print(f"{dist} holds {names}, not one wheel and one sdist")
        return 1
    pyproject = Path("pyproject.toml").read_text(encoding="utf-8")
    pins = Path("ci/constraints.txt").read_text(encoding="utf-8")
    version = re.search(r'^version = "([^"]+)"$', pyproject, re.M)
    hatchling = re.search(r"^hatchling==(\S+)$", pins, re.M)
    if not version or not hatchling:
        print("no version in pyproject.toml, or no hatchling pin in ci/constraints.txt")
        return 1
    problems = check_wheel(dist / wheels[0], version[1], hatchling[1])
    problems += check_sdist(dist / sdists[0], version[1])
    for problem in problems:
        print(problem)
    if problems:
        return 1
    print(f"{wheels[0]}: built by hatchling {hatchling[1]}, the engine and catalogue as committed")
    print(f"{sdists[0]}: only what builds the wheel, as committed")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
