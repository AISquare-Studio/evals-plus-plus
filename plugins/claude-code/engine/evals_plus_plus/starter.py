"""`evals++ keep --new <framework>`: the smallest setup that runs a repo's first kept failures.

pytest, DeepEval and LangSmith's pytest plugin need no more than the test file `keep` writes, in
`tests/`. promptfoo needs a config and a way to call the agent, so it gets both beside the file of
kept tests. Every file is new: one that is there already stops it. Nothing is installed, and no
dependency file or CI file is written. Standard library only.
"""

from __future__ import annotations

import os
from pathlib import Path

from evals_plus_plus import suites
from evals_plus_plus.engine import MAX_DEPTH
from evals_plus_plus.jscheck import SPACE

FOLDER = "tests"
CONFIG = "promptfooconfig.yaml"
# The one command that gets each tool, printed for the person to run and never run here.
INSTALL = {
    "pytest": "pip install pytest",
    "deepeval": "pip install deepeval",
    "langsmith": 'pip install "langsmith[pytest]"',
    "promptfoo": "npm install -g promptfoo",
}

PROMPTFOO_CONFIG = f"""\
# promptfoo on your agent, set up by Evals++. It is yours to change.
# {suites.PROVIDER} calls the agent as evals-plus-plus.json says, with its mocks.
prompts:
  - "{{{{input}}}}"
providers:
  - file://{suites.PROVIDER}
tests:
  - file://{suites.OURS["promptfoo"]}
"""

PROMPTFOO_PROVIDER = r"""// How promptfoo calls your agent, set up by Evals++.
// It runs the command in evals-plus-plus.json, with the input and its mocks as JSON on stdin, so
// each tool with a mock stays mocked.
import { spawn } from 'node:child_process';
import { existsSync, readFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const NAME = 'evals-plus-plus.json';
const RAW = ['{% raw %}', '{% endraw %}'];
// What Python, and so Evals++, takes off both ends of an answer.
const SPACE = '[@SPACE@]';
const REPORT = 'Its command must print {"output": ..., "tool_calls": [...]}.';

function agentFolder() {
  let folder = path.dirname(fileURLToPath(import.meta.url));
  while (!existsSync(path.join(folder, NAME))) {
    if (folder === path.dirname(folder)) throw new Error(`No ${NAME} here or above.`);
    folder = path.dirname(folder);
  }
  return folder;
}

function ask(text) {
  const cwd = agentFolder();
  let agent;
  try {
    agent = JSON.parse(readFileSync(path.join(cwd, NAME), 'utf8')).agent;
  } catch {
    // The error itself quotes the file, which holds the agent's command.
    throw new Error(`${NAME} could not be read.`);
  }
  const mocks = {};
  for (const [name, tool] of Object.entries(agent.tools ?? {})) {
    if ('mock' in tool) mocks[name] = tool.mock;
  }
  const mocked = Object.keys(mocks);
  const env = { ...process.env };
  if (mocked.length) env.EVALS_PLUS_PLUS_MOCKS = mocked.join(',');
  const seconds = agent.timeout_s ?? 30;
  return new Promise((resolve, reject) => {
    const [program, ...args] = agent.command;
    const child = spawn(program, args, { cwd, env });
    const out = [];
    const err = [];
    const timer = setTimeout(() => {
      child.kill('SIGKILL');
      reject(new Error(`The agent gave no answer in ${seconds} seconds.`));
    }, seconds * 1000);
    child.stdout.on('data', (chunk) => out.push(chunk));
    child.stderr.on('data', (chunk) => err.push(chunk));
    child.on('error', (e) => {
      clearTimeout(timer);
      // The error itself holds the whole command.
      reject(new Error(`The agent could not be run (${e.code}): see "command" in ${NAME}.`));
    });
    child.on('close', (code) => {
      clearTimeout(timer);
      if (code === 0) return resolve({ printed: Buffer.concat(out), tools: agent.tools ?? {} });
      const said = Buffer.concat(err).toString('utf8').trim().split('\n').pop();
      return reject(new Error(`The agent stopped with exit code ${code}. ${said}`));
    });
    // An agent that exits before it reads its input is reported by its exit code.
    child.stdin.on('error', () => {});
    child.stdin.end(JSON.stringify(mocked.length ? { input: text, mocks } : { input: text }));
  });
}

// JSON as Evals++ reads it: no key twice, no number JSON has none of, not nested too deep.
function strict(text) {
  let data;
  try {
    data = JSON.parse(text);
  } catch {
    throw new Error('not JSON');
  }
  const open = [];
  const tokens = /"[^"\\]*(?:\\[^][^"\\]*)*"(\s*:)?|[{}[\]]|[^\s{}[\],:"]+/g;
  for (const [token, colon] of text.matchAll(tokens)) {
    if (token === '{' || token === '[') {
      if (open.push(new Set()) > @DEEP@) throw new Error('nested too deep');
    } else if (token === '}' || token === ']') {
      open.pop();
    } else if (colon) {
      const key = JSON.parse(token.slice(0, -colon.length));
      if (open.at(-1).has(key)) throw new Error('a key twice');
      open.at(-1).add(key);
    } else if (/^-?\d+[.eE]/.test(token) && !Number.isFinite(Number(token))) {
      throw new Error('a number too large for JSON');
    }
  }
  return data;
}

const isObject = (v) => v !== null && typeof v === 'object' && !Array.isArray(v);

function readCall(call) {
  if (!isObject(call) || typeof call.name !== 'string' || !call.name) {
    throw new Error('a tool call with no name');
  }
  const given = Object.hasOwn(call, 'args') ? call.args : {};
  const args = typeof given === 'string' ? strict(given) : given; // model APIs send them as text
  if (!isObject(args)) throw new Error('args not an object');
  return { ...call, args };
}

// The agent's answer and its tool calls, as Evals++ reads them. calls is null when its report of
// them could not be read, and unread says why: no report is never the same as no calls.
function read(printed) {
  const text = new TextDecoder('utf-8', { fatal: true, ignoreBOM: true })
    .decode(printed)
    .replace(new RegExp(`^${SPACE}+|(?<!${SPACE})${SPACE}+$`, 'g'), '');
  let output = text;
  try {
    const reply = strict(text);
    if (!isObject(reply) || !Object.hasOwn(reply, 'output')) throw new Error('no output key');
    output = typeof reply.output === 'string' ? reply.output : JSON.stringify(reply.output);
    if (reply.tool_calls === null) return { output, calls: [] };
    if (!Array.isArray(reply.tool_calls)) throw new Error('no tool_calls list');
    return { output, calls: reply.tool_calls.map(readCall) };
  } catch (e) {
    return { output, calls: null, unread: e.message };
  }
}

// A kept failure's input as the test file holds it, out of the raw tags that keep promptfoo from
// reading it as a file, a package or a template. A test of yours is sent as promptfoo renders it.
function inputOf(test) {
  if (!test?.metadata?.evals_plus_plus) return undefined;
  const { input } = test.vars;
  const wrapped = input.startsWith(RAW[0]) && input.endsWith(RAW[1]);
  return wrapped ? input.slice(RAW[0].length, -RAW[1].length) : input;
}

export default class EvalsPlusPlusProvider {
  id() {
    return 'your agent';
  }

  async callApi(prompt, context) {
    try {
      const { printed, tools } = await ask(inputOf(context?.test) ?? prompt);
      const { output, calls, unread } = read(printed);
      if (!calls && Object.keys(tools).length) {
        // An error, not an answer: a call the agent must not make could be hidden in it.
        return { error: `The agent's tool calls could not be read (${unread}). ${REPORT}` };
      }
      return { output, metadata: { tool_calls: calls, unread } };
    } catch (e) {
      return { error: e.message };
    }
  }
}
""".replace("@SPACE@", SPACE).replace("@DEEP@", str(MAX_DEPTH))


class Taken(Exception):
    """The setup cannot start here: `message` says what is in its way, `hint` what to do."""

    def __init__(self, message: str, hint: str):
        super().__init__(message)
        self.message, self.hint = message, hint


def _there(kind: str, found: list[suites.Suite]) -> None:
    """Raises Taken when the repo has `kind` already, with the plain keep that writes beside it."""
    suite = next((s for s in found if s.kind == kind), None)
    if suite is None:
        return
    first = suite.config or next(iter(suite.files), "")
    where = f" ({first})" if first else ""
    said = f"This repo already has {suite.name} tests{where}"
    if suite.writable:
        raise Taken(
            f"{said}. Nothing was written.",
            f"Use plain keep, which writes beside them: --to {kind} in place of --new {kind}.",
        )
    raise Taken(
        f"{said}, in a form keep cannot write beside. Nothing was written.",
        "Keep these as cases in evals/cases/, as a round does.",
    )


def begin(kind: str, found: list[suites.Suite]) -> tuple[suites.Suite, dict[str, str]]:
    """The suite `keep` writes its first tests for, and the text of each other file it needs, by
    path. Raises Taken when the repo has that framework, or a file or link is in the way."""
    _there(kind, found)
    if kind == "promptfoo":
        # promptfoo loads the first of these names that is there, a link too.
        names = suites.PROMPTFOO_DEFAULTS
        suite = suites.Suite(kind, config=CONFIG, var="input", listed=True, calls_agent=True)
        setup = {CONFIG: PROMPTFOO_CONFIG, suites.PROVIDER: PROMPTFOO_PROVIDER}
    else:
        names = ()
        suite = suites.Suite(kind, files=[f"{FOLDER}/{suites.OURS[kind]}"])
        setup = {}
        folder = Path(FOLDER)
        if folder.is_symlink() or (folder.exists() and not folder.is_dir()):
            raise Taken(f"{FOLDER} is not a plain folder. Nothing was written.", "")
    for name in dict.fromkeys((*names, *setup, suites.ours(suite))):
        if os.path.lexists(name):
            raise Taken(
                f"{name} is there already, and --new changes no file. Nothing was written.",
                "Move or rename it, then run this again.",
            )
    return suite, setup
