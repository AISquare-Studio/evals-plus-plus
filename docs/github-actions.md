# Run your saved cases in GitHub Actions

`evals++ run` exits 1 when a case breaks, so one job in your workflow can fail a pull request that breaks a case you saved. What counts as a break is in the README, under [How it decides what is a break](../README.md#how-it-decides-what-is-a-break).

## What you need

- In your repo, the two things a run reads: `evals-plus-plus.json`, which names the command that calls your agent, and your cases in `evals/cases/`. A break round saves both, or you write them yourself; the README shows [each file](../README.md#how-it-decides-what-is-a-break).
- A runner that can run that command. The workflow below runs on Ubuntu with Python 3.12. Your agent's own packages, services and keys are yours to add.
- Calls to spare. A run calls your agent twice for each case, on every pull request and every push to `main`.

## The workflow

Copy [`examples/github-actions/evals-plus-plus.yml`](../examples/github-actions/evals-plus-plus.yml) to `.github/workflows/evals-plus-plus.yml` in your repo:

```yaml
# Runs your saved Evals++ cases on every pull request and every push to main, and fails the job
# when a case breaks. Copy this file to .github/workflows/evals-plus-plus.yml in your repo.
# https://github.com/AISquare-Studio/evals-plus-plus/blob/main/docs/github-actions.md
name: Evals++

on:
  pull_request:
  push:
    branches: [main]

permissions:
  contents: read

jobs:
  evals:
    name: Evals++ (saved cases)
    runs-on: ubuntu-latest
    timeout-minutes: 30
    steps:
      - uses: actions/checkout@v7
        with:
          persist-credentials: false
      - uses: actions/setup-python@v7
        with:
          python-version: "3.12"
      # Before the first PyPI release: from GitHub, at one commit you chose.
      # After the first release: python -m pip install "evals-plus-plus==X.Y.Z"
      - name: Install Evals++
        run: python -m pip install "evals-plus-plus @ git+https://github.com/AISquare-Studio/evals-plus-plus@5d27b19da98f077957487d4fb0feb3ed634b0bdf"
      # Your agent's own setup goes here: what the command in evals-plus-plus.json needs to run.
      - name: Run the saved cases
        run: evals++ run --json > evals-plus-plus-result.json
      - name: Say which cases did not pass
        if: ${{ !cancelled() }}
        shell: python
        run: |
          import json
          import os

          try:
              with open("evals-plus-plus-result.json", encoding="utf-8") as f:
                  result = json.load(f)
          except (OSError, ValueError):
              raise SystemExit("No result: the step above says what went wrong.") from None
          lines = []
          for case in result["cases"]:
              if case["verdict"] != "PASS":
                  failed = {c["type"] for run in case["runs"] for c in run["failed_checks"]}
                  lines.append(f"{case['verdict']}  {case['case_key']}  {', '.join(sorted(failed))}")
          lines.append(f"Survived {result['survived']} of {result['total']}.")
          print("\n".join(lines))
          with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
              f.write("### Evals++\n\n```text\n" + "\n".join(lines) + "\n```\n")
```

## What each step does

<!-- RELEASE FLIP. After the first PyPI release, the install step in the example file and the
paragraph below change to the PyPI form. -->
**Install Evals++.** Evals++ is not on PyPI yet, so this step installs it from GitHub at one commit of `main`, the one that holds 0.2.0. A pinned commit cannot change under you: move it on purpose. After the first PyPI release, use the line the comment gives, `python -m pip install "evals-plus-plus==X.Y.Z"`, with the version you want.

**Your agent's setup.** After the install, add the steps the command in `evals-plus-plus.json` needs: its packages, a local service, a model key. Give a key from a repository secret to the step that needs it, with `env:`. GitHub does not pass secrets to a workflow that a pull request from a fork starts, so there an agent that needs a key cannot answer.

**Run the saved cases.** Runs every case in `evals/cases/` twice against the agent `evals-plus-plus.json` names, and writes the result to `evals-plus-plus-result.json`. Both are read from the folder the step runs in: if yours sit in a subfolder, give this step and the next one `working-directory:` that folder. The exit code decides the job:

| Exit | When | The job |
|---|---|---|
| 0 | no case broke | passes |
| 1 | a case broke | fails |
| 2 | something is set up wrong, before any call to your agent: no `evals-plus-plus.json`, no `evals/cases/` folder, a case file it cannot read | fails |

An `evals/cases/` folder with no case in it is a run of 0 cases, and exit 0. Do not add `--exit-zero`: it makes every finished run exit 0, so the job would never fail on a break.

**Say which cases did not pass.** Runs even when the step before it failed. It prints one line for each case that did not pass, with its verdict, its name and the checks that failed, then how many cases survived, and puts the same lines on the run's summary page. On the sample agent in this repo it prints:

```text
FLIP  angry-customer-ticket  tool_called
FAIL  card-not-echoed  not_contains
FAIL  store-hours-no-punt  contains, no_refusal
Survived 3 of 5.
```

That output, and the counts under [How this repo tests it](#how-this-repo-tests-it), come from the sample agent with `SAMPLE_AGENT_SEED=2`: it is flaky on purpose, so without the seed its counts differ from run to run.

It prints none of your agent's answers: in a public repository, anyone can read the log.

## Keep the result file

`evals-plus-plus-result.json` holds each case's verdict, the checks that failed and the start of each of your agent's answers. It goes when the job ends. To keep it with the run, add this step at the end:

```yaml
      - uses: actions/upload-artifact@v7
        if: ${{ !cancelled() }}
        with:
          name: evals-plus-plus-result
          path: evals-plus-plus-result.json
```

Anyone who can read your repository can download it. Leave this step out if your agent's answers can hold anything private.

## Permissions

- `permissions: contents: read` is all the workflow needs: it reads your repo and writes nothing to GitHub.
- `persist-credentials: false` keeps the job's token out of the checkout, so your agent's command cannot use it.
- Evals++ needs no secret and makes no network call. The install step downloads from GitHub and PyPI, and your agent calls whatever it calls.
- The two actions are pinned to a major version, as this repo's own CI pins them. If your organisation asks for actions pinned to a full commit, pin them that way.

## How this repo tests it

On every pull request, this repo's CI runs these steps on two copies of the sample agent, with `SAMPLE_AGENT_SEED=2`: the `recipe` job in [`.github/workflows/ci.yml`](../.github/workflows/ci.yml). With all five cases the run exits 1; with the two that break left out, it exits 0. The job checks the `--json` result for the counts each should hold. It installs the wheel CI built from the same commit, where the workflow above installs a commit of `main`. No real agent has run this workflow yet.
