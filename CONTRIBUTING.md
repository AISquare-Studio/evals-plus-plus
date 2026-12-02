# Contributing to Evals++

Thanks for your interest. Evals++ is early: it has been tested on Claude Code
2.1.331 on macOS with sample agents only, and much of what comes next is not built
yet. The README says what works today.

## Find your way around

- `plugins/claude-code/engine/evals_plus_plus/` is the Python package, inside the plug-in so the
  plug-in carries its own engine: `engine.py` runs the cases and checks them,
  `cli.py` is the `evals++` and `evals-plus-plus` commands. The core uses the standard library only.
- `plugins/claude-code/` is the Claude Code plug-in, and `.claude-plugin/marketplace.json`
  lists it. It stays thin: skills explain, the package does the work.
  See [docs/claude-code-plugin.md](docs/claude-code-plugin.md).
- `examples/sample/` is a made-up agent with five cases.
- `tests/` never calls a model or the network.
- `scripts/scan.py` refuses secrets and personal data anywhere in the history.

## Development setup

Python 3.9 or later. CI tests on 3.10 to 3.13 and runs the engine on the macOS
system Python 3.9.

```sh
python3 -m venv .venv
source .venv/bin/activate
pip install -c ci/constraints.txt -e ".[dev]"
```

`ci/constraints.txt` pins ruff to the version CI runs.

## Before you open a PR

Run what CI runs:

```sh
ruff check .
ruff format --check .
pytest
python scripts/scan.py
```

Keep a PR to one change, with a test that fails without it. Add a line to
CHANGELOG.md under Unreleased. A change that makes Evals++ keep something new on
disk, run something new or send anything updates SECURITY.md in the same PR.

## Reporting bugs, proposing features

A security problem goes privately, as [SECURITY.md](SECURITY.md) says, never in an
issue. Questions and ideas go to Discussions. Everyone who takes part follows the
[Code of Conduct](CODE_OF_CONDUCT.md).
