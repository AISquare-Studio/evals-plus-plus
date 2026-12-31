# Eval coverage in CI

`evals++ report --write` saves your eval coverage in `evals/canvas.json`. After the next change to your agent that figure is about an agent you no longer have. `evals++ coverage --check` says so, and the GitHub Action in [`action/`](../action/action.yml) runs it on each pull request.

The check reads files that are in your repo. It calls no agent and no model, needs no key and sends nothing, so it takes seconds and costs nothing.

## The check

In the folder with `evals-plus-plus.json`, where `evals++` is the launcher from [In a plain terminal](../README.md#in-a-plain-terminal):

```sh
evals++ coverage --check --min 60
```

| Exit code | When |
|---|---|
| 0 | The saved coverage holds. |
| 1 | It is out of date, a saved case broke at a step, or the percentage is under `--min`. Each reason is one line. |
| 2 | There is nothing to read: no `evals/canvas.json`, one Evals++ cannot read, or one saved before any case ran. |

`--min` takes a whole number from 0 to 100 and is met when the percentage reaches it. The percentage is rounded down, so 2 of 3 steps is 66. Without `--min` no percentage is too low. `--json` prints one object, with `exit`, `reasons`, `covered`, `steps`, `percent` and `not_covered`; when there is nothing to read it holds `exit`, `reason` and `hint`.

## The workflow

Save this as `.github/workflows/eval-coverage.yml`. Put the full commit SHA of a version of this repo that you have looked at where it says `FULL_COMMIT_SHA`:

```yaml
name: Eval coverage

on:
  pull_request:
  push:
    branches: [main]

permissions:
  contents: read

jobs:
  coverage:
    runs-on: ubuntu-latest
    timeout-minutes: 10
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1
        with:
          # The whole history, so the action can name the agent files a pull request changes.
          fetch-depth: 0
          persist-credentials: false
      - uses: AISquare-Studio/evals-plus-plus/action@FULL_COMMIT_SHA
        with:
          min: 60
```

It needs `python3`, 3.9 or later, on the runner, which GitHub's Linux and macOS runners have. It installs nothing: the engine comes from the same checkout as the action. Check out the whole tree, not a sparse one: the check reads your agent's files, your saved cases and the tests of yours that the figure counts.

The job summary shows the figure, the steps no case reached, what is out of date or broken, and the agent files that changed.

### Inputs

| Input | What it takes |
|---|---|
| `folder` | The folder that holds `evals-plus-plus.json`. The top of the repo when you leave it out. |
| `min` | The lowest percentage that passes, as `--min`. None when you leave it out. |
| `base` | The commit to compare the agent files with. The pull request's base, or the commit before a push, when you leave it out. |
| `run` | `true` to run the saved cases too. `false` when you leave it out. See [Run the saved cases too](#run-the-saved-cases-too). |
| `max-calls` | The most calls to your agent a run may make. `run: true` needs it. |

### Outputs

| Output | What it holds |
|---|---|
| `percent` | The percentage, rounded down. Empty when there is nothing to read. |
| `covered` | How many steps are covered. Empty when there is nothing to read. |
| `steps` | How many steps the agent has. Empty when there is nothing to read. |
| `state` | `ok`, or `nothing-to-read`, or the first that holds of `broken`, `out-of-date` and `below-min`. |
| `changed` | Whether an agent file changed since the base: `true`, `false` or `unknown`. `unknown` is never a "no". |

They are set when the check fails, too.

## Refresh the saved coverage

The action never writes to your repo. When it says out of date, refresh the figure on your machine:

1. Commit the change to your agent. A run on uncommitted changes does not count as proof.
2. Run every case: `evals++ run`. This calls your agent twice for each case.
3. Save the report: `evals++ report --write`.
4. Commit `evals/` on the same branch, and push it yourself.

Do not use `evals++ report --commit` for this: it puts the report on a branch of its own, where the check on your code does not see it.

A squash merge or a rebase keeps the figure up to date, as the check compares what is in the agent's files and not a commit.

When the reason says that it cannot be told whether the agent changed, a refresh does not help. The most common cause is a command that names a build output git ignores, such as `node dist/index.js`: list the files your agent is made from in [`watch`](../README.md#run-only-when-the-agent-changed), then refresh.

## A gate, or only a report

As a gate, the check asks something of everyone who changes the agent: the pull request is red until someone runs the saved cases, saves the report and commits `evals/` with it. That is the point of it, as the figure is then always about the agent on the branch. It also means a run of your cases for each such pull request, on a machine that can call your agent.

If that is too much, make it a report. With `continue-on-error: true` the job summary still says all of it, and the step fails nothing. To fail only on some reasons, read the `state` output after it. This one fails when a saved case broke, and lets an old figure pass:

```yaml
      - uses: AISquare-Studio/evals-plus-plus/action@FULL_COMMIT_SHA
        id: coverage
        continue-on-error: true
      - if: steps.coverage.outputs.state == 'broken'
        run: exit 1
```

`state` says `broken` also when the figure is out of date as well.

## Run the saved cases too

With `run: true` the action also runs your saved cases when an agent file changed since the base, or when git cannot tell. This step does call your agent, twice for each case, and so its model:

```yaml
      - uses: AISquare-Studio/evals-plus-plus/action@FULL_COMMIT_SHA
        env:
          MY_MODEL_KEY: ${{ secrets.MY_MODEL_KEY }}
        with:
          min: 60
          run: true
          max-calls: 40
```

- **`max-calls` is a hard limit.** A run that needs more calls makes none and fails.
- **Install what your agent needs in a step before it.** The action installs nothing.
- **It fails when a saved case breaks,** and still fails when the saved coverage is out of date: a run in CI does not refresh the file.
- **The log shows what your agent said,** cut short, for each case that breaks. On a public repo anyone can read it.
- **A pull request's code runs with the keys you give the step.** GitHub gives a pull request from a fork no secrets on `pull_request`. Do not run this on `pull_request_target`, which does.

## What it cannot see

- **A file edited by hand.** The check works the figure out again from the steps in `evals/canvas.json`, but anyone who can change your repo can write a better result in that file. Review a change to it as you review code.
- **A change that is not in the agent's files,** such as a new version of the model behind the same name. [Run only when the agent changed](../README.md#run-only-when-the-agent-changed) lists what counts as an agent file and what does not.
- **An edited case.** A case that was deleted makes the figure out of date. One that was edited does not: it counts as it was before the edit until you run every case and save the report. A new case does not count until then.
- **How well a covered step does.** Covered means that a saved case reached it.

## What ran

The workflow [`coverage-action.yml`](../.github/workflows/coverage-action.yml) runs the action on copies of the sample on GitHub's Linux and macOS runners, where it must pass and where it must fail. It has not run on Windows, on a self-hosted runner or with a real agent.
