# Coverage badge, prototype 4 (for review)

A review prototype of the coverage badge and map. It reads what a skill or an agent is made of (its nodes) and shows which nodes a current, passing check covers. It is not part of the `evals-plus-plus` package and is not released. Every repo, case and result here is made up.

## Run it

Python 3.10 or later, standard library only. No network and no key.

```
python3 -I proto_cov.py FOLDER    # print the map (--write, --check)
python3 reds.py                   # replay the two red findings
python3 build.py                  # rebuild and check every page
```

`build.py` also needs git and bash. It uses pytest if it is on PATH, and Playwright only for the snapshots (`--no-snapshots` skips them). The three made-up repos in `rewalk/repos/` ship as `git fast-export` streams, since a git repo cannot hold another one: `python3 rewalk/unpack.py` makes them, and both scripts run it first. Runs write `runs/` and `scratch/`, which git ignores.

## The review docs

- `NOTE.md`: what changed from prototype 3. Start here.
- `REDS.md`, `YELLOWS.md`: the review's findings, replayed and answered.
- `RULINGS.md`: the rulings of 29 Dec, in code and output.
- `REWALK.md`, `T1-CHECKLIST.md`: the maintainer's walk, and target T1.
- `ENGINE.md`: what the engine has to write.
- `DEMO.txt`: what the tool printed, and every check the build made.
- `README.txt`: the folder's own guide. `snapshots/`: the README view, light and dark.

Every reader in a test is an AI model, not a person.
