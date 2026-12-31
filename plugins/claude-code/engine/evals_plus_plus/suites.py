"""Already have evals? The promptfoo, DeepEval, pytest and LangSmith tests a repo holds.

Found from file names, imports and config keys only. No test is run and no code is imported:
Python is read with `ast`, YAML with `yamlish`. No `.env` file is opened, no key is read and
nothing is sent. Four more tools are only named, by their imports. Standard library only.
"""

from __future__ import annotations

import ast
import configparser
import contextlib
import csv
import fnmatch
import json
import os
import re
import stat
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from evals_plus_plus import yamlish
from evals_plus_plus.look import cells, clean

KINDS = ("promptfoo", "deepeval", "pytest", "langsmith")
NAMES = {
    "promptfoo": "promptfoo",
    "deepeval": "DeepEval",
    "pytest": "pytest",
    "langsmith": "LangSmith",
}
# The file of ours each kind's kept failures go in, beside their own files.
OURS = {
    "promptfoo": "evals-plus-plus.tests.yaml",
    "deepeval": "test_evals_plus_plus_deepeval.py",
    "pytest": "test_evals_plus_plus.py",
    "langsmith": "test_evals_plus_plus_langsmith.py",
}
# How a promptfoo config that `keep --new` made calls the agent.
PROVIDER = "evals-plus-plus.provider.mjs"
SKIP = {
    ".git",
    "node_modules",
    ".venv",
    "venv",
    "env",
    "site-packages",
    "dist",
    "build",
    "vendor",
    ".evals-plus-plus",
    "__pycache__",
    ".tox",
    ".nox",
}
# A big repo is read up to here, so the first screen never waits on it.
MAX_FILES = 20000
MAX_BYTES = 1_000_000
WIDTH = 80
# A question box at 80 columns draws "│ " before each line.
QWIDTH = 78
DEFAULT_FILES = ("test_*.py", "*_test.py")
CONFIGS = ("pytest.toml", ".pytest.toml", "pytest.ini", "pyproject.toml", "tox.ini", "setup.cfg")
# Files that may hold the command a suite runs with, for its repeat flag.
COMMAND_FILES = ("Makefile", "makefile", "justfile", "package.json", "tox.ini", "noxfile.py")
MODEL_CLIENTS = (
    "openai",
    "anthropic",
    "litellm",
    "google.genai",
    "google.generativeai",
    "vertexai",
    "mistralai",
    "cohere",
    "groq",
    "langchain",
    "langchain_core",
    "langchain_openai",
    "langchain_anthropic",
    "langgraph",
    "llama_index",
    "crewai",
    "agno",
    "pydantic_ai",
    "smolagents",
    "autogen",
    "google.adk",
)
PROMPTFOO_TOOL_ASSERTS = (
    "tool-call-f1",
    "is-valid-openai-tools-call",
    "trajectory:tool-used",
    "trajectory:tool-args-match",
    "trajectory:tool-sequence",
)
# Words a plain pytest test uses when it reads the tool calls an agent made.
TOOL_WORDS = (
    "tool_calls",
    "tool_call",
    "tools_called",
    "tool_use",
    "function_call",
    "intermediate_steps",
)
# What each kind calls the two gaps, in its own words.
NO_TOOL_CHECK = {
    "promptfoo": "no tool-call-f1 or trajectory:tool-used assert",
    "deepeval": "no ToolCorrectnessMetric, no tools_called",
    "pytest": "no assert reads the tool calls",
    "langsmith": "no agentevals trajectory match",
}
RUNS_ONCE = {
    "promptfoo": "no --repeat or evaluateOptions.repeat",
    "deepeval": "no -r on deepeval test run",
    "pytest": "pytest runs each test once",
    "langsmith": "each test runs once",
}
# The same, shorter, for a line that names two kinds.
NO_TOOL_CHECK_SHORT = {
    "promptfoo": "no trajectory:tool-used",
    "deepeval": "no ToolCorrectnessMetric",
    "pytest": "no tool-call assert",
    "langsmith": "no trajectory match",
}
RUNS_ONCE_SHORT = {
    "promptfoo": "no --repeat",
    "deepeval": "no -r",
    "pytest": "runs once",
    "langsmith": "runs once",
}
# The names promptfoo loads with no -c, in its order: DEFAULT_CONFIG_EXTENSIONS in its source.
PROMPTFOO_DEFAULTS = tuple(
    f"promptfooconfig.{ext}"
    for ext in ("yaml", "yml", "json", "cjs", "cts", "js", "mjs", "mts", "ts")
)
PROMPTFOO_YAML = (*PROMPTFOO_DEFAULTS[:2], "redteam.yaml", "redteam.yml")
PROMPTFOO_JSON = PROMPTFOO_DEFAULTS[2:3]
PROMPTFOO_JS = PROMPTFOO_DEFAULTS[3:]
_SECRET = re.compile(r"(^\.env)|(\.env$)|(\.(pem|key|p12|pfx)$)", re.IGNORECASE)
_DEEPEVAL = re.compile(r"^[^\S\n]*(from|import)\s+deepeval\b", re.MULTILINE)
_LANGSMITH = re.compile(
    r"^[^\S\n]*(from|import)\s+langsmith\b|@pytest\.mark\.langsmith\b", re.MULTILINE
)
_PROMPTFOO_KEYS = re.compile(r"^(tests|providers|targets)\s*:", re.MULTILINE)
_JS_LANGSMITH = re.compile(r"""["']langsmith/(vitest|jest)["']""")
_JS_TEST = re.compile(r"\bls\.test(\.each)?\s*[(\[]")
# Found by their imports and named, not read: no format of theirs is known here.
OTHERS = {
    "Phoenix/Arize": re.compile(
        r"^[^\S\n]*(?:import\s+phoenix\s+as\s+px\b|(?:from|import)\s+(?:arize\b|"
        r"phoenix\.(?:client|evals|experiments|otel|session|trace)\b))"
        r"""|(?:\bfrom|\bimport|\brequire\(|\bimport\()\s*["']@arizeai/""",
        re.MULTILINE,
    ),
    "ragas": re.compile(r"^[^\S\n]*(?:from|import)\s+ragas\b", re.MULTILINE),
    "inspect_ai": re.compile(r"^[^\S\n]*(?:from|import)\s+inspect_ai\b", re.MULTILINE),
    "braintrust": re.compile(
        r"^[^\S\n]*(?:from|import)\s+braintrust\b"
        r"""|(?:\bfrom|\bimport|\brequire\(|\bimport\()\s*["']braintrust["']""",
        re.MULTILINE,
    ),
}
_TEMPLATE_VAR = re.compile(r"\{\{\s*([A-Za-z_]\w*)")
_JS_REPEAT = re.compile(r"\brepeat\s*:\s*(\d+)")
_JS_VAR = re.compile(r"""\bvars\s*:\s*\{\s*["']?([A-Za-z_]\w*)""")
# The tool a kept promptfoo test checks, in the code keep writes where our provider calls the agent.
_KEPT_JS = re.compile(r'^return !?calls\.some\(\(c\) => c\.name === ("(?:[^"\\\n]|\\.)*")', re.M)
_REPEAT = {
    "promptfoo": re.compile(r"promptfoo(@\S+)?\s+(redteam\s+)?eval\b[^\n]*?--repeat[\s=]+(\d+)"),
    "deepeval": re.compile(r"deepeval\s+test\s+run\b[^\n]*?\s(-r|--repeat)[\s=]+(\d+)"),
    "pytest": re.compile(r"(\bpytest\b|addopts)[^\n]*?--count[\s=]+(\d+)"),
}


@dataclass
class Suite:
    """One kind of eval found here: its files, its cases and what they check."""

    kind: str
    files: list = field(default_factory=list)
    cases: int = 0
    exact: bool = True
    tool_check: bool = False
    twice: bool = False
    reached: set = field(default_factory=set)
    remote: list = field(default_factory=list)
    exports: list = field(default_factory=list)
    exported: list = field(default_factory=list)
    var: str = ""
    config: str = ""
    # promptfoo only: what the config's tests: is, "list", "none", "string" or "code", and the
    # one string it holds when it is a string.
    tests_shape: str = "list"
    tests_ref: str = ""
    # promptfoo only: the config's tests: lists our file, and a provider of its is ours, which
    # gives back the agent's tool calls.
    listed: bool = False
    calls_agent: bool = False
    # A test Evals++ kept checks a tool call. It is apart from tool_check, by which keep takes a
    # LangSmith suite to have agentevals.
    kept_check: bool = False

    @property
    def name(self) -> str:
        return NAMES[self.kind]

    @property
    def checks_a_tool(self) -> bool:
        return self.tool_check or self.kept_check

    @property
    def writable(self) -> bool:
        """Kept failures can go beside its files: a promptfoo config, or a Python test file."""
        if self.kind == "promptfoo":
            return bool(self.config)
        return any(f.endswith(".py") for f in self.files if f not in self.exports)


def _read(path: Path) -> str | None:
    try:
        held = path.stat()
        # A pipe or a device under a file's name would keep the reader waiting.
        if not stat.S_ISREG(held.st_mode) or held.st_size > MAX_BYTES:
            return None
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def _walk(root: Path, unopened: Callable[[OSError], None] | None = None) -> list[Path]:
    """Every file under `root` a finder may read, in a stable order: no link is followed, no
    folder in SKIP or starting with a dot (but `.github`) is entered, no secret file is kept.
    `unopened` is told of each folder that cannot be listed."""
    found: list[Path] = []
    for here, dirs, files in os.walk(root, onerror=unopened):
        dirs[:] = sorted(
            d
            for d in dirs
            if d not in SKIP
            and (not d.startswith(".") or d == ".github")
            and not os.path.islink(os.path.join(here, d))
        )
        for name in sorted(files):
            if _SECRET.search(name) or os.path.islink(os.path.join(here, name)):
                continue
            found.append(Path(here) / name)
            if len(found) >= MAX_FILES:
                return found
    return found


def _rel(path: Path, root: Path) -> str:
    return path.relative_to(root).as_posix()


def python_files(root: Path) -> tuple[str, ...]:
    """The test file patterns pytest uses here: `python_files` from its config, else its own."""
    for name in CONFIGS:
        text = _read(root / name)
        if text is None:
            continue
        if name.endswith(".toml"):
            m = re.search(
                r"^[^\S\n]*python_files\s*=\s*(\[[^\]]*\]|\"[^\"]*\"|'[^']*')", text, re.M
            )
            if m:
                return tuple(re.findall(r"[\"']([^\"']+)[\"']", m.group(1))) or DEFAULT_FILES
            continue
        parser = configparser.ConfigParser(interpolation=None)
        try:
            parser.read_string(text)
        except configparser.Error:
            continue
        section = "tool:pytest" if name == "setup.cfg" else "pytest"
        if parser.has_option(section, "python_files"):
            return tuple(parser.get(section, "python_files").split()) or DEFAULT_FILES
    return DEFAULT_FILES


def _modules(tree: ast.AST) -> set[str]:
    out = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            out.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            out.add(node.module)
            out.update(f"{node.module}.{a.name}" for a in node.names)
    return out


def _imports(modules: set[str], names: tuple[str, ...] | set[str]) -> bool:
    return any(m == n or m.startswith(n + ".") for m in modules for n in names)


def _dotted(node: ast.AST) -> str:
    if isinstance(node, ast.Call):
        node = node.func
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
    return ".".join(reversed(parts))


def _int(node: ast.AST) -> int | None:
    if isinstance(node, ast.Constant) and type(node.value) is int:
        return node.value
    return None


def _tests(tree: ast.Module) -> list[ast.AST]:
    """The functions pytest collects: `test*` at the top, and in `Test*` classes with no
    `__init__`."""
    out = []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith(
            "test"
        ):
            out.append(node)
        elif isinstance(node, ast.ClassDef) and node.name.startswith("Test"):
            body = [n for n in node.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
            if not any(n.name == "__init__" for n in body):
                out.extend(n for n in body if n.name.startswith("test"))
    return out


def _runs(fn: ast.AST) -> tuple[int, bool, int]:
    """How many cases one test function makes, whether that count is exact, and its
    `pytest.mark.repeat` count (1 without one)."""
    n, exact, repeat = 1, True, 1
    for dec in fn.decorator_list:
        name = _dotted(dec)
        if name.endswith("mark.parametrize") and isinstance(dec, ast.Call):
            values = dec.args[1] if len(dec.args) > 1 else None
            for kw in dec.keywords:
                if kw.arg == "argvalues":
                    values = kw.value
            if isinstance(values, (ast.List, ast.Tuple)):
                n *= len(values.elts)
            else:
                exact = False
        elif name.endswith("mark.repeat") and isinstance(dec, ast.Call) and dec.args:
            repeat = _int(dec.args[0]) or 1
    return n, exact, repeat


def _evaluated(tree: ast.AST) -> tuple[int, bool] | None:
    """The test cases a DeepEval script hands to `evaluate()`, and whether that count is exact:
    a literal list is counted, else each `LLMTestCase(...)` in the file is, as a floor. None when
    the script calls no `evaluate()`."""
    calls = [
        n
        for n in ast.walk(tree)
        if isinstance(n, ast.Call) and _dotted(n).split(".")[-1] in ("evaluate", "a_evaluate")
    ]
    if not calls:
        return None
    n, exact = 0, True
    for call in calls:
        given = call.args[0] if call.args else None
        for kw in call.keywords:
            if kw.arg in ("test_cases", "goldens"):
                given = kw.value
        if isinstance(given, (ast.List, ast.Tuple)) and not any(
            isinstance(e, ast.Starred) for e in given.elts
        ):
            n += len(given.elts)
        else:
            exact = False
    if not exact:
        made = sum(
            1
            for c in ast.walk(tree)
            if isinstance(c, ast.Call) and _dotted(c).split(".")[-1] == "LLMTestCase"
        )
        n = max(n, made)
    return n, exact


def _names_file(refs: list, name: str) -> bool:
    """Whether a promptfoo list names the file `name` beside the config."""
    return any(r in (f"file://{name}", f"file://./{name}") for r in refs)


def _strings(node: ast.AST) -> set[str]:
    return {
        n.value for n in ast.walk(node) if isinstance(n, ast.Constant) and isinstance(n.value, str)
    }


def _words(node: ast.AST) -> set[str]:
    out = set()
    for n in ast.walk(node):
        if isinstance(n, ast.Name):
            out.add(n.id)
        elif isinstance(n, ast.Attribute):
            out.add(n.attr)
        elif isinstance(n, ast.Constant) and isinstance(n.value, str):
            out.add(n.value)
        elif isinstance(n, ast.keyword) and n.arg:
            out.add(n.arg)
    return out


def _asks(fn: ast.AST) -> bool:
    """Whether a test in our file is one keep wrote: each sends its input through `_ask`."""
    return any(isinstance(n, ast.Call) and _dotted(n) == "_ask" for n in ast.walk(fn))


def _kept_tools(fn: ast.AST) -> set[str]:
    """The tools a kept Python test checks, from the lines keep writes for a tool check and no
    other: a check of the answer's text, or a tool's argument, may hold a tool's name too."""
    named: list[ast.AST] = []
    for n in ast.walk(fn):
        if isinstance(n, ast.Compare) and _dotted(n.comparators[0]) == "names":
            named.append(n.left)
        elif isinstance(n, ast.Call) and _dotted(n) == "_called_with":
            named += n.args[1:2]
        elif isinstance(n, ast.Call) and _dotted(n) == "_trajectory":
            named += [v for d in ast.walk(n) if isinstance(d, ast.Dict) for v in d.values]
        elif isinstance(n, ast.keyword) and n.arg == "expected_tools":
            tools = [k for k in ast.walk(n.value) if isinstance(k, ast.keyword)]
            named += [k.value for k in tools if k.arg == "name"]
    return {n.value for n in named if isinstance(n, ast.Constant) and isinstance(n.value, str)}


def _keyword_ints(tree: ast.AST, arg: str) -> list[int]:
    return [
        v
        for n in ast.walk(tree)
        if isinstance(n, ast.keyword) and n.arg == arg
        for v in [_int(n.value)]
        if v is not None
    ]


def _keyword_strings(tree: ast.AST, calls: tuple[str, ...], args: tuple[str, ...]) -> list[str]:
    """The string given to one of `args`, or first, in a call whose name ends in one of
    `calls`: a dataset's name, read without running anything."""
    out = []
    for n in ast.walk(tree):
        if not isinstance(n, ast.Call) or _dotted(n).split(".")[-1] not in calls:
            continue
        for kw in n.keywords:
            if (
                kw.arg in args
                and isinstance(kw.value, ast.Constant)
                and isinstance(kw.value.value, str)
            ):
                out.append(kw.value.value)
    return out


def _count_rows(path: Path) -> int | None:
    """Cases in a JSON list, a JSONL file, a CSV file (less its header) or a YAML list."""
    text = _read(path)
    if text is None:
        return None
    suffix = path.suffix.lower()
    try:
        if suffix == ".jsonl":
            return sum(1 for line in text.splitlines() if line.strip())
        if suffix == ".csv":
            rows = [r for r in csv.reader(text.splitlines()) if any(c.strip() for c in r)]
            return max(0, len(rows) - 1)
        data = json.loads(text) if suffix == ".json" else yamlish.load(text)
    except (ValueError, csv.Error, RecursionError):
        return None
    if isinstance(data, list):
        return len(data)
    if isinstance(data, dict) and isinstance(data.get("tests"), list):
        return len(data["tests"])
    return None


class _Finder:
    def __init__(self, root: Path, tools: list[str], agent_module: str, ours: bool = True):
        self.root, self.tools, self.agent_module = root, set(tools), agent_module
        self.suites = {k: Suite(k) for k in KINDS}
        # Without `ours`, the files Evals++ wrote beside theirs are left out.
        self.left_out = () if ours else tuple(OURS.values())
        self.files = [p for p in _walk(root) if p.name not in self.left_out]
        self.others: set[str] = set()
        self.patterns = python_files(root)
        # Our promptfoo files, counted once every config is read: a config may list one.
        self.kept: list[tuple[Path, list]] = []
        self.tables = {p.stem: p for p in self.files if p.suffix.lower() in (".csv", ".jsonl")}

    def run(self) -> list[Suite]:
        for path in self.files:
            name, suffix = path.name, path.suffix.lower()
            if suffix == ".py":
                self.python(path)
            elif (
                suffix in (".yaml", ".yml") and ".github" not in path.parts
            ) or name.lower() in PROMPTFOO_JSON:
                self.promptfoo(path)
            elif name.lower() in PROMPTFOO_JS:
                self.promptfoo_js(path)
            elif suffix in (".ts", ".js", ".mjs", ".cjs", ".mts", ".cts"):
                self.javascript(path)
            if name in COMMAND_FILES + CONFIGS or suffix == ".sh" or ".github" in path.parts:
                self.commands(path)
        suite = self.suites["promptfoo"]
        for path, data in self.kept:
            if _rel(path, self.root) not in suite.files:
                suite.files.append(_rel(path, self.root))
                self.tests(suite, data, path.parent, depth=0)
        for suite in self.suites.values():
            self.exports(suite)
        found = [s for s in self.suites.values() if s.files or s.remote]
        for s in found:
            s.files = sorted(set(s.files))
        return found

    def other(self, text: str) -> None:
        for name, found in OTHERS.items():
            # Its name in lower case is in any import of it, and far quicker to look for.
            if any(w in text for w in name.lower().split("/")) and found.search(text):
                self.others.add(name)

    def may_call(self, text: str) -> bool:
        """A test file with none of these words imports no model client and not the agent, so it
        is not worth parsing: a big repo has thousands."""
        words = {n.split(".")[0] for n in (*MODEL_CLIENTS, self.agent_module) if n}
        return "evals-plus-plus.json" in text or any(w in text for w in words)

    def python(self, path: Path) -> None:
        text = _read(path)
        if text is None:
            return
        self.other(text)
        rel = _rel(path, self.root)
        deepeval, langsmith = _DEEPEVAL.search(text), _LANGSMITH.search(text)
        # Our own file counts whatever names the repo's pytest looks for: its command names it.
        test_file = path.name in OURS.values() or any(
            fnmatch.fnmatch(path.name, p) for p in self.patterns
        )
        if not (deepeval or langsmith or (test_file and self.may_call(text))):
            return
        try:
            tree = ast.parse(text)
        except (SyntaxError, ValueError, RecursionError):
            return
        modules = _modules(tree)
        if deepeval:
            kind = "deepeval"
        elif langsmith:
            kind = "langsmith"
        elif test_file and (
            _imports(modules, MODEL_CLIENTS)
            or (self.agent_module and _imports(modules, {self.agent_module}))
            or "evals-plus-plus.json" in text
        ):
            kind = "pytest"
        else:
            return
        suite = self.suites[kind]
        tests = _tests(tree)
        remote = _keyword_strings(tree, ("pull",), ("alias",)) + _keyword_strings(
            tree,
            ("evaluate", "aevaluate", "create_dataset", "read_dataset", "list_examples"),
            ("data", "dataset_name"),
        )
        scripted = _evaluated(tree) if kind == "deepeval" else None
        if not tests and not remote and scripted is None:
            return
        suite.remote.extend(r for r in remote if r not in suite.remote)
        if tests or scripted is not None:
            suite.files.append(rel)
        if scripted is not None:
            n, exact = scripted
            suite.cases += n
            suite.exact = suite.exact and exact
        for fn in tests:
            n, exact, repeat = _runs(fn)
            suite.cases += n
            suite.exact = suite.exact and exact
            suite.twice = suite.twice or repeat >= 2
        if any(
            v >= 2
            for v in _keyword_ints(tree, "num_repetitions") + _keyword_ints(tree, "repetitions")
        ):
            suite.twice = True
        if path.name in OURS.values():
            for fn in tests:
                self.kept_tools(suite, _kept_tools(fn))
            # The rest of our file is helpers, and any test somebody added by hand.
            tests = [fn for fn in tests if not _asks(fn)]
            tree = ast.Module(body=tests, type_ignores=[])
        words = _words(tree)
        if kind == "deepeval":
            checked = bool(words & {"ToolCorrectnessMetric", "tools_called", "expected_tools"})
        elif kind == "langsmith":
            checked = _imports(modules, {"agentevals"})
        else:
            checked = any(
                set(TOOL_WORDS) & _words(fn)
                and any(isinstance(n, ast.Assert) for n in ast.walk(fn))
                for fn in tests
            )
        if checked:
            suite.tool_check = True
            suite.reached |= _strings(tree) & self.tools

    def kept_tools(self, suite: Suite, names: set[str]) -> None:
        """What one kept test checks: the tools it names, if it checks a tool at all."""
        suite.kept_check = suite.kept_check or bool(names)
        suite.reached |= names & self.tools

    def promptfoo(self, path: Path) -> None:
        json_config = path.name.lower() in PROMPTFOO_JSON
        named = json_config or path.name.lower() in (*PROMPTFOO_YAML, OURS["promptfoo"])
        text = _read(path)
        if text is None or not (named or _PROMPTFOO_KEYS.search(text)):
            return
        try:
            data = json.loads(text) if json_config else yamlish.load(text)
        except (yamlish.YamlError, ValueError, RecursionError):
            data = None
        if isinstance(data, list) and path.name == OURS["promptfoo"]:
            self.kept.append((path, data))
            return
        if not isinstance(data, dict):
            if named:
                suite = self.suites["promptfoo"]
                suite.files.append(_rel(path, self.root))
                suite.exact = False
            return
        if not named and not (("providers" in data or "targets" in data) and "tests" in data):
            return
        suite = self.suites["promptfoo"]
        rel = _rel(path, self.root)
        suite.files.append(rel)
        if path.name != OURS["promptfoo"] and not suite.config:
            suite.config = rel
            tests = data.get("tests")
            if isinstance(tests, str):
                suite.tests_shape, suite.tests_ref = "string", tests
            elif tests is None:
                suite.tests_shape = "none"
            refs = tests if isinstance(tests, list) else [tests]
            suite.listed = _names_file(refs, OURS["promptfoo"])
            called = data.get("providers", data.get("targets"))
            called = called if isinstance(called, list) else [called]
            ids = [c.get("id") if isinstance(c, dict) else c for c in called]
            suite.calls_agent = _names_file(ids, PROVIDER)
        for key in ("evaluateOptions", "commandLineOptions"):
            options = data.get(key)
            if isinstance(options, dict) and isinstance(options.get("repeat"), int):
                suite.twice = suite.twice or options["repeat"] >= 2
        default = data.get("defaultTest")
        if isinstance(default, dict):
            self.asserts(suite, default.get("assert"))
        self.tests(suite, data.get("tests"), path.parent, depth=0)
        if not suite.var:
            m = _TEMPLATE_VAR.search(text)
            suite.var = m.group(1) if m else ""

    def promptfoo_js(self, path: Path) -> None:
        """A config in code is never run, so its cases are not counted: only its file is named,
        and its words say whether a case checks a tool or repeats."""
        text = _read(path)
        if text is None:
            return
        suite = self.suites["promptfoo"]
        rel = _rel(path, self.root)
        suite.files.append(rel)
        suite.exact = False
        if not suite.config:
            suite.config, suite.tests_shape = rel, "code"
        if any(int(m.group(1)) >= 2 for m in _JS_REPEAT.finditer(text)):
            suite.twice = True
        if any(a in text for a in PROMPTFOO_TOOL_ASSERTS):
            suite.tool_check = True
            quoted = set(re.findall(r"""["'`]([^"'`\n]+)["'`]""", text))
            suite.reached |= quoted & self.tools
        if not suite.var:
            m = _JS_VAR.search(text) or _TEMPLATE_VAR.search(text)
            suite.var = m.group(1) if m else ""

    def tests(self, suite: Suite, tests: object, base: Path, depth: int) -> None:
        if isinstance(tests, str):
            tests = [tests]
        if not isinstance(tests, list):
            return
        for item in tests:
            if isinstance(item, dict):
                suite.cases += 1
                options = item.get("options")
                if isinstance(options, dict) and isinstance(options.get("repeat"), int):
                    suite.twice = suite.twice or options["repeat"] >= 2
                vars_ = item.get("vars")
                if not suite.var and isinstance(vars_, dict) and vars_:
                    suite.var = str(next(iter(vars_)))
                self.asserts(suite, item.get("assert"))
            elif isinstance(item, str) and item.startswith("file://") and depth < 2:
                self.referenced(suite, item[len("file://") :], base, depth)
            else:
                suite.exact = False

    def referenced(self, suite: Suite, ref: str, base: Path, depth: int) -> None:
        # A generator is named as `file://make_tests.py:create_tests`: the file is before the colon.
        ref = re.sub(r"\.(py|js|ts|mjs|cjs):\w+\Z", r".\1", ref)
        if Path(ref).anchor:
            # Only files inside the repo are read, and Path.glob raises on an absolute pattern.
            suite.exact = False
            return
        matches = sorted(base.glob(ref)) if any(c in ref for c in "*?[") else [base / ref]
        for p in matches:
            if p.name in self.left_out:
                continue
            try:
                inside = p.resolve().relative_to(self.root.resolve())
            except (OSError, ValueError):
                suite.exact = False
                continue
            if not p.is_file() or _SECRET.search(p.name):
                suite.exact = False
                continue
            suite.files.append(inside.as_posix())
            suffix = p.suffix.lower()
            if suffix in (".yaml", ".yml"):
                text = _read(p)
                try:
                    data = yamlish.load(text) if text is not None else None
                except yamlish.YamlError:
                    data = None
                if isinstance(data, dict):
                    data = data.get("tests")
                if isinstance(data, list):
                    self.tests(suite, data, p.parent, depth + 1)
                else:
                    suite.exact = False
            elif suffix in (".json", ".jsonl", ".csv"):
                rows = _count_rows(p)
                if rows is None:
                    suite.exact = False
                else:
                    suite.cases += rows
                    if suffix == ".csv" and not suite.var:
                        head = next(csv.reader((_read(p) or "").splitlines()), [])
                        suite.var = next((h for h in head if not h.startswith("__")), "")
                    elif suffix == ".jsonl":
                        self.jsonl_asserts(suite, p)
            else:
                suite.exact = False

    def jsonl_asserts(self, suite: Suite, path: Path) -> None:
        for line in (_read(path) or "").splitlines():
            try:
                item = json.loads(line)
            except ValueError:
                continue
            if isinstance(item, dict):
                self.asserts(suite, item.get("assert"))

    def asserts(self, suite: Suite, asserts: object) -> None:
        if not isinstance(asserts, list):
            return
        for a in asserts:
            if not isinstance(a, dict) or not isinstance(a.get("type"), str):
                continue
            kind = a["type"][4:] if a["type"].startswith("not-") else a["type"]
            if kind == "javascript" and isinstance(a.get("value"), str):
                with contextlib.suppress(ValueError):  # changed by hand: keep writes JSON there
                    named = map(json.loads, _KEPT_JS.findall(a["value"]))
                    self.kept_tools(suite, set(named))
            if kind not in PROMPTFOO_TOOL_ASSERTS:
                continue
            suite.tool_check = True
            value = a.get("value")
            if isinstance(value, dict):
                value = value.get("name") or value.get("steps")
            names = value if isinstance(value, list) else [value]
            suite.reached |= {n for n in names if isinstance(n, str)} & self.tools

    def javascript(self, path: Path) -> None:
        text = _read(path)
        if text is None:
            return
        self.other(text)
        if not _JS_LANGSMITH.search(text):
            return
        suite = self.suites["langsmith"]
        suite.files.append(_rel(path, self.root))
        for m in _JS_TEST.finditer(text):
            suite.cases += 1
            if m.group(1):
                suite.exact = False
        if "agentevals" in text:
            suite.tool_check = True

    def commands(self, path: Path) -> None:
        text = _read(path)
        if text is None:
            return
        for kind, pattern in _REPEAT.items():
            if any(int(m.group(m.lastindex)) >= 2 for m in pattern.finditer(text)):
                self.suites[kind].twice = True

    def exports(self, suite: Suite) -> None:
        """A dataset kept in a service, exported into the repo under its own name, is counted."""
        for name in suite.remote:
            for stem in (name, re.sub(r"[^A-Za-z0-9_.-]+", "-", name).strip("-")):
                p = self.tables.get(stem)
                rows = _count_rows(p) if p else None
                if rows is not None:
                    rel = _rel(p, self.root)
                    suite.exported.append(name)
                    suite.exports.append(rel)
                    suite.files.append(rel)
                    suite.cases += rows
                    break


def agent_module(command: list) -> str:
    """The module the agent's command runs, as a test imports it: `agent` for `agent.py`."""
    for i, part in enumerate(command):
        part = str(part)
        if part == "-m" and i + 1 < len(command):
            return str(command[i + 1])
        if part.endswith(".py"):
            return Path(part).stem
    return ""


def find(root: Path, tools: list[str] | tuple = (), command: list | tuple = ()) -> list[Suite]:
    """The evals found under `root`, one Suite per kind, in KINDS order."""
    return look(root, tools, command)[0]


def look(
    root: Path, tools: list[str] | tuple = (), command: list | tuple = (), ours: bool = True
) -> tuple[list[Suite], list[str]]:
    """What `find` gives, and the names of the OTHERS found, in their order. With `ours` False,
    the files Evals++ keeps failures in are left out: their cases are its own."""
    finder = _Finder(root.resolve(), list(tools), agent_module(list(command)), ours)
    return finder.run(), [name for name in OTHERS if name in finder.others]


def target(suites: list[Suite]) -> Suite | None:
    """Where kept failures go: the writable suite with the most cases, ties in KINDS order."""
    writable = [s for s in suites if s.writable]
    if not writable:
        return None
    return max(writable, key=lambda s: (s.cases, -KINDS.index(s.kind)))


def ours(suite: Suite) -> str:
    """The path of our file for `suite`, beside its config or its first Python test file."""
    if suite.kind == "promptfoo":
        first = suite.config
    else:
        first = next(f for f in suite.files if f.endswith(".py") and f not in suite.exports)
    folder = os.path.dirname(first)
    return f"{folder}/{OURS[suite.kind]}" if folder else OURS[suite.kind]


def _plural(n: int, word: str) -> str:
    return f"{n} {word}" if n == 1 else f"{n} {word}s"


def _fit(text: str, room: int) -> str:
    """Text in `room` cells: a path is cut at its start, so its file name stays."""
    text = clean(text)
    if cells(text) <= room:
        return text
    keep = ""
    for ch in reversed(text):
        if cells(keep) + cells(ch) > room - 1:
            break
        keep = ch + keep
    return "…" + keep


def _join(parts: list[str], indent: str) -> list[str]:
    """Parts joined by ` · ` on lines of at most WIDTH cells."""
    lines, line = [], ""
    for part in parts:
        part = _fit(part, WIDTH - cells(indent))
        if line and cells(indent + line + " · " + part) > WIDTH:
            lines.append(indent + line)
            line = part
        else:
            line = f"{line} · {part}" if line else part
    if line:
        lines.append(indent + line)
    return lines


def _names(items: list[str], room: int) -> str:
    """Names joined by commas in `room` cells, the rest counted."""
    shown = ""
    for i, item in enumerate(items):
        more = len(items) - i - 1
        tail = f" and {more} more" if more else ""
        nxt = f"{shown}, {clean(item)}" if shown else clean(item)
        if cells(nxt + tail) > room:
            return f"{shown} and {len(items) - i} more" if shown else _fit(item, room)
        shown = nxt
    return shown


def count(suite: Suite) -> str:
    word = "test"
    if suite.exact:
        return _plural(suite.cases, word)
    if suite.cases:
        return f"at least {_plural(suite.cases, word)}"
    return "cases not counted"


NONE_LINE = "Already have evals? None found here: kept failures go in evals/cases/."
ONLY_OTHERS = "Already have evals? None Evals++ can read: kept failures go in evals/cases/."


def others_line(others: list[str]) -> str:
    """The evals tools found whose files are not read, at most 70 cells for all four."""
    said = " and ".join(filter(None, [", ".join(others[:-1]), others[-1]]))
    return f"Also found, not read: {said}."


def _first(suites: list[Suite]) -> str:
    """The answer in one line: each kind with its count where that fits, else its name."""
    named = [s.name for s in suites]
    counted = [
        f"{s.name} ({count(s)})" if [f for f in s.files if f not in s.exports] else s.name
        for s in suites
    ]
    for kinds in (counted, named):
        said = ", ".join(kinds[:-1]) + " and " + kinds[-1] if len(kinds) > 1 else kinds[0]
        line = f"Already have evals? Yes: {said}, read here, not run."
        if cells(line) <= QWIDTH:
            return line
    return _fit(line, QWIDTH)


def _cut(text: str, room: int) -> str:
    """Prose in `room` cells: cut at its end, so its start stays."""
    text = clean(text)
    if cells(text) <= room:
        return text
    keep = ""
    for ch in text:
        if cells(keep) + cells(ch) > room - 1:
            break
        keep += ch
    return keep + "…"


def _reaches(tools: list[str]) -> list[str]:
    """`no case reaches <tools>`, longest first: all named, then fewer and the rest counted."""
    lead = "no case reaches "
    said = [clean(t) for t in tools]
    out = [lead + ", ".join(said)]
    for k in range(len(said) - 1, 0, -1):
        out.append(f"{lead}{', '.join(said[:k])} and {len(said) - k} more")
    return [*out, lead + _plural(len(said), "tool")]


def _parts(s: Suite, short: bool) -> list[str]:
    """What `s` misses, in its own words: a dataset it cannot read, then the two gaps."""
    parts = []
    kept = [r for r in s.remote if r not in s.exported]
    if kept:
        service = "Confident AI" if s.kind == "deepeval" else "LangSmith"
        parts.append(f"{_plural(len(kept), 'dataset')} in {service}, not read without a key")
    if [f for f in s.files if f not in s.exports]:
        if not s.checks_a_tool:
            parts.append((NO_TOOL_CHECK_SHORT if short else NO_TOOL_CHECK)[s.kind])
        if not s.twice:
            parts.append((RUNS_ONCE_SHORT if short else RUNS_ONCE)[s.kind])
    return parts


def _unreached(s: Suite, tools: list[str]) -> list[str]:
    if not [f for f in s.files if f not in s.exports]:
        return []
    return [t for t in tools if t not in s.reached]


def _pack(parts: list[str], lead: str, rows: int) -> list[str] | None:
    """`parts` joined by ` · ` after `lead` on at most `rows` lines of QWIDTH cells, or None."""
    lines, line = [], lead
    for part in parts:
        if line == lead:
            line += part
        elif cells(f"{line} · {part}") <= QWIDTH:
            line = f"{line} · {part}"
        else:
            lines.append(line)
            line = " " + part
    lines.append(line)
    if len(lines) > rows or any(cells(x) > QWIDTH for x in lines):
        return None
    return lines


def _gap_lines(s: Suite, tools: list[str], lead: str, rows: int) -> list[str]:
    """What `s` misses on at most `rows` lines: its own words where they fit, else shorter."""
    unreached = _unreached(s, tools)
    for short in (False, True):
        parts = _parts(s, short)
        for reach in _reaches(unreached) if unreached else [None]:
            said = [*parts, reach] if reach else parts
            if not _parts(s, False) and not s.remote:
                said = ["checks a tool call · runs twice", *said]
            packed = _pack(said, lead, rows)
            if packed:
                return packed
    said = _parts(s, True) + (_reaches(unreached)[-1:] if unreached else [])
    return [_cut(lead + " · ".join(said), QWIDTH)]


def question(
    suites: list[Suite], tools: list[str] | tuple = (), others: list[str] | tuple = ()
) -> list[str]:
    """The lines that end the Go? question, at most three of QWIDTH cells: the answer, then what
    each suite found misses, in its own words. `others` are named here only when no suite is."""
    if not suites:
        return [ONLY_OTHERS, " " + others_line(list(others))] if others else [NONE_LINE]
    tools = list(tools)
    out = [_first(suites)]
    if len(suites) == 1:
        return out + _gap_lines(suites[0], tools, " ", 2)
    rows = [_gap_lines(s, tools, f" {s.name}: ", 1)[0] for s in suites]
    if len(rows) > 2:
        rest = [_gap_lines(s, tools, f"{s.name}: ", 1)[0] for s in suites[1:]]
        rows = [rows[0], _cut(" " + " · ".join(rest), QWIDTH)]
    return out + rows


def kept_line(tgt: Suite | None) -> str:
    """Where kept failures go: a file of ours beside theirs, and evals/cases/ as well."""
    if tgt is None:
        return "No file of theirs to write beside: kept failures go in evals/cases/."
    lead, tail = "Kept failures go in ", " and evals/cases/."
    return lead + _fit(ours(tgt), WIDTH - cells(lead) - cells(tail)) + tail


def lines(
    suites: list[Suite], tools: list[str] | tuple = (), others: list[str] | tuple = ()
) -> list[str]:
    """The first screen's answer to "Already have evals?", each line at most WIDTH cells. Up to
    the blank line, the lines that end the Go? question; under it, the files read and, last, where
    kept failures go."""
    if not suites:
        return [*question(suites, tools, others), *(["", kept_line(None)] if others else [])]
    out = [*question(suites, tools), ""]
    for s in suites:
        local = [f for f in s.files if f not in s.exports] or s.files
        head = [s.name]
        if local:
            more = len(s.files) - 1
            head += [local[0] + (f" + {_plural(more, 'more file')}" if more else ""), count(s)]
        out += _join(head, " ")
        if s.remote:
            service = "Confident AI" if s.kind == "deepeval" else "LangSmith"
            kept = [r for r in s.remote if r not in s.exported]
            if kept:
                lead = f"   {_plural(len(kept), 'dataset')} kept in {service}, not read: "
                out.append(lead + _names(kept, WIDTH - cells(lead)))
                lead, tail = "   it needs a key. Export one here as ", ".jsonl to count it."
                room = WIDTH - cells(lead) - cells(tail)
                out.append(lead + _fit(kept[0], room) + tail)
        if len(suites) > 2 and [f for f in s.files if f not in s.exports]:
            # The question has room for two kinds' gaps: with more, each is said here.
            gaps = [NO_TOOL_CHECK[s.kind]] if not s.checks_a_tool else []
            gaps += [RUNS_ONCE[s.kind]] if not s.twice else []
            out += _join(gaps or ["checks a tool call · runs twice"], "   ")
            unreached = _unreached(s, list(tools))
            if unreached:
                lead = "   no case reaches "
                out.append(lead + _names(unreached, WIDTH - cells(lead)))
    if others:
        out.append(" " + others_line(list(others)))
    tgt = target(suites)
    if tgt is not None and tgt.kind == "promptfoo":
        out.append(" promptfoo has no known-failure mark, so your config is left as it is.")
    out.append(kept_line(tgt))
    return out
