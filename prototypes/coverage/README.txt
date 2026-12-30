Evals++ node coverage: prototype 4 (round 7, 29 Dec 2026)

Not part of the package and not released. Every repo, case and result is made up.

Start with NOTE.md. Then:
  REDS.md           the review's two red findings, replayed on prototype 3 and on prototype 4
  YELLOWS.md        the 14 yellow findings: fixed, answered or open, each with a search string into DEMO.txt
  RULINGS.md        the ten points decided on 29 Dec: where each is in the code, and the output that shows it
  REWALK.md         the maintainer's 11 rows walked again, set beside prototype 3
  T1-CHECKLIST.md   each "done when" line of target T1
  ENGINE.md         what the engine has to write, and how the one file would split
  DEMO.txt          what the tool printed, section by section, and every check the build made
  snapshots/        the README view of the skill and the agent, by state, light and dark

Run the tool (Python 3.10 or later, standard library only, no network, no key)
  python3 -I proto_cov.py FOLDER            prints the map, writes nothing
  python3 -I proto_cov.py FOLDER --write    writes evals/cov.* and the README block
  python3 -I proto_cov.py FOLDER --check    recomputes and compares
  python3 -I proto_cov.py                   prints every form of the command
The module is proto_cov.py, not coverage.py: Python's code coverage package owns that name.

Run the two reds
  python3 reds.py        needs Python and git. It runs prototype-3/ (round 6's files; its tool is proto_cov.py)
                         and proto_cov.py side by side and writes REDS.md.

Rebuild everything
  python3 build.py                  about five minutes: the build, then the build twice more
  python3 build.py --no-snapshots   the same, with no PNG drawn
What the build needs
  git and bash      for the walk in three made-up repos. No remote is ever added.
                    The repos ship as text streams in rewalk/repos/: a git repo cannot hold
                    another. rewalk/unpack.py makes them, and build.py and reds.py run it first.
  pytest            used where the `pytest` command is on PATH. Where it is not, nothing is
                    installed: rewalk/tests.py stands in for it and says so. Only the walk's
                    steps on pdf-filler (caches) and refund-bot (a JUnit report) use it.
  Playwright        for the snapshots only. Without it, run with --no-snapshots.
  sed               not used. Every edit to a file is made in Python.
  samples/public-skills/    copies of eight public skills. They are other people's files, so
                    they are left out of any pack. Where the folder is not there, the build
                    skips those sections with a note and still exits 0.
The build runs itself three ways each time and shows all three at the top of DEMO.txt: as it
stands on the machine, with pytest hidden from PATH, and with the public skills folder not there.

Two things a reader could trip on
  The walk in DEMO.txt and REWALK.md starts a branch at each repo's first commit. The three
  repos in rewalk/repos/ stand at the review's HEAD (12, 6 and 8 nodes), which is what the
  commands above read. DEMO.txt shows both.
  Each build works in a new folder, runs/NNN/, and deletes nothing.

Before this folder goes into a pack, leave out
  runs/ and scratch/        work folders. Their git clones and logs hold this machine's paths.
  samples/public-skills/    other people's files.
  every __pycache__/        Python's caches hold this machine's paths too.

Limits: every reader is an AI model, not a person. The prototype matches patterns.
A full figure never means safe.
