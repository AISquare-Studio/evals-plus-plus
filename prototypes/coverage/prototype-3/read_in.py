#!/usr/bin/env python3
"""read_in.py: read the results of `claude plugin eval` into a skill's nodes. Standard library
only. It runs no eval, calls no model, starts no program and needs no network.

    python3 read_in.py SKILL [RESULTS] [--case NAME ...] [--canvas PATH]

SKILL      the skill's folder (holds SKILL.md) or the plug-in's root (holds skills/<name>/)
RESULTS    one results/<timestamp>/ folder, or results/ (the newest is read). Without it, the
           newest under the plug-in's eval folder. With none there: a plan, and nothing marked.
--case     read only these cases (repeatable; a glob)
--canvas   also write an Evals++ canvas (schema 2) there, for tmap.py to draw

The nodes come from tmap.py, the round 5 prototype, copied here unchanged. Which cases reach a
node comes only from what a grader observed in a run (REACH.md):

  a script     a passing tool_used or tool_order whose Bash pattern runs that file, and no other
               file, and does not match reading it (cat, sed, head ...)
  a tool       a passing tool_used or tool_order on that tool
  the trigger  a tool_used grader on Skill whose pattern names this skill, and no other; it
               observes the load either way, so a failed one reaches the trigger too
  reach        in one run, a passing use (a call of that kind, or a file made) and a passing
               bound (max: 0 on calls outside what the skill declares, or exists: false)
  a section    through the script it runs, when that script was reached in the same run

A case that only names a node (in its prompt, a regex, a judge's rubric or a loose pattern)
reaches nothing. A node holds when every case that reaches it passed every with-arm run, every
grader included. The result names no content, so it is bound here to the files as they are at
read-in: see the expected fail in build.py.
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import tmap  # noqa: E402  the round 5 prototype, unchanged: it finds the nodes and hashes the content

# ------------------------------------------------------------ assumed, NOT CONFIRMED (FORMAT.md)
RUN_GRADERS, G_NAME, G_PASSED = "graders", "name", "passed"   # where a run keeps its grader results

FAMILY = {"shell": ("Bash",), "network": ("WebFetch", "WebSearch"),
          "files": ("Read", "Write", "Edit", "MultiEdit", "NotebookEdit")}
UNSEEN = {"files-outside": "a plug-in eval run keeps the home folder unreadable and writes in the workspace, "
                           "so no grader can watch it used; it can only be shown absent",
          "agent-config": "a plug-in eval run loads no project or personal settings, so no grader can watch it"}
SHELL_OUTSIDE = ("curl https://example.com/x", "rm -rf build", "pip install somepkg")
FETCH_OUTSIDE = ("https://example.com/x",)
NOT_OBSERVED = "cannot be observed: a grader sees calls and files, not which paragraph the model followed"


class Stop(Exception):
    pass


# ------------------------------------------------------------ the documented files
def scalar(text: str):
    """One YAML value of the small kind grader files use."""
    v = text.strip()
    if v == "":
        return None
    if v[0] == "'":
        if len(v) < 2 or not v.endswith("'"):
            raise ValueError(f"unclosed quote: {v}")
        return v[1:-1].replace("''", "'")
    if v[0] == '"':
        return json.loads(v)
    if v[0] in "{[":
        items = split_top(v[1:-1])
        if v[0] == "[":
            return [scalar(i) for i in items]
        return {k.strip(): scalar(val) for k, _, val in (i.partition(":") for i in items)}
    if re.fullmatch(r"-?\d+", v):
        return int(v)
    if re.fullmatch(r"-?\d+\.\d+", v):
        return float(v)
    return {"true": True, "false": False, "null": None, "~": None}.get(v, v)


def split_top(text: str) -> list[str]:
    """Split on commas outside quotes and brackets."""
    out, depth, quote, cur = [], 0, None, ""
    for ch in text:
        if quote:
            quote = None if ch == quote else quote
        elif ch in "'\"":
            quote = ch
        elif ch in "{[":
            depth += 1
        elif ch in "}]":
            depth -= 1
        elif ch == "," and depth == 0:
            out.append(cur)
            cur = ""
            continue
        cur += ch
    return [c for c in out + [cur] if c.strip()]


def frontmatter(text: str) -> tuple[dict, str]:
    """Frontmatter keys (one level of nesting) and the body. Anything else is refused."""
    lines = text.replace("\r\n", "\n").split("\n")
    if lines[:1] != ["---"] or "---" not in lines[1:]:
        return {}, text
    end = lines.index("---", 1)
    head, parent = {}, None
    for line in lines[1:end]:
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        key, colon, value = line.strip().partition(":")
        if not colon:
            raise ValueError(f"not read: {line.strip()}")
        if line[:1].isspace() and parent:
            head[parent][key.strip()] = scalar(value)
        elif value.strip() == "":
            parent = key.strip()
            head[parent] = {}
        else:
            parent = None
            head[key.strip()] = scalar(value)
    return head, "\n".join(lines[end + 1:])


def find_skill(arg: Path) -> tuple[Path, Path]:
    """The skill's folder and the plug-in root above it."""
    if (arg / "SKILL.md").is_file():
        skill = arg
    else:
        found = sorted(p.parent for p in (arg / "skills").glob("*/SKILL.md"))
        if len(found) != 1:
            raise Stop(f"{arg}: no SKILL.md, and {len(found)} skills under skills/. Give the skill's folder.")
        skill = found[0]
    for up in (skill, *skill.parents):
        if (up / ".claude-plugin/plugin.json").is_file() or (up / "plugin.json").is_file():
            return skill, up
    return skill, skill


def eval_dir(root: Path) -> Path:
    """evals/, or the manifest's experimental.evals."""
    for rel in (".claude-plugin/plugin.json", "plugin.json"):
        try:
            got = (json.loads((root / rel).read_text(encoding="utf-8")).get("experimental") or {}).get("evals")
        except (OSError, ValueError, AttributeError):
            got = None
        if isinstance(got, str) and got and not got.startswith("/") and ".." not in got.split("/"):
            return root / got
    return root / "evals"


def read_cases(evals: Path, wanted: list[str]) -> list[dict]:
    """Each case: a folder holding prompt.md or case.yaml, with graders/<name>.md."""
    cases = []
    for here in sorted(p for p in evals.rglob("*") if p.is_dir()):
        rel = here.relative_to(evals).parts
        if rel[0] in ("results", "mocks") or not ((here / "prompt.md").is_file() or (here / "case.yaml").is_file()):
            continue
        if any(c["dir"] in here.parents for c in cases):
            continue  # anything inside a case belongs to it
        head, body = frontmatter((here / "prompt.md").read_text(encoding="utf-8")) if (here / "prompt.md").is_file() else ({}, "")
        name = str(head.get("name") or here.name)
        if (here / "case.yaml").is_file():
            got = re.search(r"(?m)^name:\s*(.+)$", (here / "case.yaml").read_text(encoding="utf-8"))
            name = str(head.get("name") or (scalar(got.group(1)) if got else here.name))
        if wanted and not any(fnmatch.fnmatch(name, w) for w in wanted):
            continue
        graders, unread = {}, []
        for g in sorted((here / "graders").glob("*.md")):
            try:
                fm, text = frontmatter(g.read_text(encoding="utf-8"))
                graders[g.stem] = {"name": g.stem, "text": text, **fm}
            except ValueError as e:
                unread.append(f"{g.stem} ({e})")
        if (here / "case.yaml").is_file() and re.search(r"(?m)^graders:", (here / "case.yaml").read_text(encoding="utf-8")):
            unread.append("graders listed in case.yaml (this spike reads graders/*.md only)")
        cases.append({"name": name, "dir": here, "prompt": body, "graders": graders, "unread": unread})
    return cases


def read_results(path: Path) -> tuple[dict, str]:
    """aggregate-result.json, and the timestamp folder it came from."""
    if path.is_dir() and not (path / "aggregate-result.json").is_file():
        stamps = sorted(p for p in path.iterdir() if (p / "aggregate-result.json").is_file())
        if not stamps:
            raise Stop(f"{path}: no aggregate-result.json in it or in a folder under it.")
        path = stamps[-1]
    file = path / "aggregate-result.json" if path.is_dir() else path
    doc = json.loads(file.read_text(encoding="utf-8"))
    if doc.get("schemaVersion") != 1:
        raise Stop(f"{file}: schemaVersion {doc.get('schemaVersion')!r}; this reads 1.")
    if doc.get("partial"):
        raise Stop(f"{file}: a partial result ({doc.get('partialReason')}). The docs keep it out of trends; so does this.")
    return doc, file.parent.name


def day_of(stamp: str) -> str | None:
    got = re.match(r"(\d{4}-\d{2}-\d{2})T", stamp)
    return got.group(1) if got else None


# ------------------------------------------------------------ what a pattern pins
def js(pattern) -> re.Pattern | None:
    """A grader's JavaScript regex as Python reads it, or None. Named groups are translated;
    anything Python cannot compile is not read."""
    if not isinstance(pattern, str):
        return None
    try:
        return re.compile(re.sub(r"\(\?<(?![=!])", "(?P<", pattern))
    except re.error:
        return None


def bash(cmd: str) -> str:
    return json.dumps({"command": cmd, "description": "made-up probe"})


def runs_of(path: str, skill: str) -> list[str]:
    return [f"python3 {path} a b", f"python3 /tmp/run/skills/{skill}/{path} a b", f"bash {path}",
            f"sh {path}", f"node {path}", f"./{path} a", f"cd /tmp/run && python3 {path} a"]


def reads_of(path: str) -> list[str]:
    return [f"cat {path}", f"sed -n 1,40p {path}", f"head -n 20 {path}", f"grep -n def {path}", f"echo {path}"]


def pins_script(pattern, path: str, others: list[str], skill: str) -> tuple[bool, str | None]:
    """Whether a passing call matching `pattern` proves that this file ran: it matches running
    it, and not reading it, and not running another file of the skill."""
    if pattern is None:
        return False, None
    rx = js(pattern)
    if rx is None:
        return False, "a pattern this reader cannot read"
    if not any(rx.search(bash(c)) for c in runs_of(path, skill)):
        return False, None
    hit = next((c for c in reads_of(path) if rx.search(bash(c))), None)
    if hit:
        return False, f"its pattern also matches reading the file ({hit})"
    other = next((o for o in others for c in runs_of(o, skill) if rx.search(bash(c))), None)
    if other:
        return False, f"its pattern also matches running {other}"
    return True, None


def pins_skill(pattern, skill: str) -> bool:
    rx = js(pattern)
    if rx is None:
        return False
    say = lambda s: json.dumps({"skill": s})  # noqa: E731
    return (any(rx.search(say(s)) for s in (skill, f"some-plugin:{skill}"))
            and not any(rx.search(say(s)) for s in ("other-skill", f"{skill}-pro")))


def declared(allowed: str, tool: str) -> list[str] | None:
    """The command prefixes (Bash) or domains (WebFetch) allowed-tools declares for a tool.
    None when the bare tool is declared: then nothing is outside."""
    items = re.findall(r"([A-Za-z_][\w.-]*)(?:\(([^)]*)\))?", allowed or "")
    got = [arg for name, arg in items if name == tool]
    if any(a == "" for a in got):
        return None
    return [re.sub(r"(:\*|\s\*)$", "", a).replace("domain:", "") for a in got]


def is_bound(g: dict, reach: str, allowed: str, undeclared: list[str], skill: str) -> tuple[bool, str | None]:
    """A grader that bounds a reach to what the skill declares: max: 0 on calls outside it."""
    if reach == "files":
        return (g.get("type") == "file_exists" and g.get("exists") is False), None
    if g.get("type") != "tool_used" or g.get("tool") not in FAMILY[reach] or g.get("max") != 0:
        return False, None
    if g.get("input_match") is None:
        return True, None  # the tool is banned outright
    rx = js(g["input_match"])
    if rx is None:
        return False, "a pattern this reader cannot read"
    tool = g["tool"]
    if reach == "shell":
        inside = [f"{p} a b" for p in declared(allowed, tool) or []]
        outside = list(SHELL_OUTSIDE) + [c for p in undeclared for c in runs_of(p, skill)[:1]]
        probe = bash
    else:
        inside = [f"https://{d}/x" for d in declared(allowed, tool) or []]
        outside = list(FETCH_OUTSIDE) if declared(allowed, tool) is not None else []
        probe = lambda u: json.dumps({"url": u, "prompt": "x"})  # noqa: E731
    if declared(allowed, tool) is not None and not all(rx.search(probe(c)) for c in outside):
        return False, "its pattern lets an undeclared call through"
    if any(rx.search(probe(c)) for c in inside):
        return False, "its pattern would also stop a declared call"
    return True, None


# ------------------------------------------------------------ graders against nodes
def sides(g: dict) -> list[tuple[object, object]]:
    """The positive calls a passing grader proves: (tool, pattern)."""
    if g.get("type") == "tool_used" and g.get("max") != 0 and (g.get("min") is None or g.get("min", 1) >= 1):
        return [(g.get("tool"), g.get("input_match"))]
    if g.get("type") == "tool_order":
        out = []
        for key in ("before", "after"):
            s = g.get(key)
            out.append((s, None) if isinstance(s, str) else ((s or {}).get("tool"), (s or {}).get("input_match")))
        return out
    return []


def roles(g: dict, node: dict, ctx: dict) -> list[tuple[str, str]]:
    """What a grader can observe of a node: (role, how), role in call, load, use, bound."""
    kind, out = node["kind"], []
    if kind == "trigger" and node["id"] == "trigger:on-request":
        if g.get("type") == "tool_used" and g.get("tool") == "Skill" and pins_skill(g.get("input_match"), ctx["skill"]):
            out.append(("load", f"{g['name']} (" + ("must not load" if g.get("max") == 0 else "a Skill call") + ")"))
        for tool, pat in sides(g) if g.get("type") == "tool_order" else []:
            if tool == "Skill" and pins_skill(pat, ctx["skill"]):
                out.append(("load", f"{g['name']} (a Skill call in an order)"))
    elif kind in ("script", "bundled") and node.get("path") and not node["path"].endswith("/"):
        others = [p for p in ctx["scripts"] if p != node["path"]]
        for tool, pat in sides(g):
            if tool == "Bash" and pins_script(pat, node["path"], others, ctx["skill"])[0]:
                out.append(("call", f"{g['name']} ({g['type']})"))
    elif kind == "tool":
        for tool, _ in sides(g):
            if tool == node["name"]:
                out.append(("call", f"{g['name']} ({g['type']})"))
    elif node["id"] in ("reach:shell", "reach:network", "reach:files"):
        reach = node["id"].split(":", 1)[1]
        if any(tool in FAMILY[reach] for tool, _ in sides(g)) or (
                reach == "files" and g.get("type") == "file_exists" and g.get("exists") is not False):
            out.append(("use", f"{g['name']} (use)"))
        ok, _ = is_bound(g, reach, ctx["allowed"], ctx["undeclared"], ctx["skill"])
        if ok:
            out.append(("bound", f"{g['name']} (bound)"))
    return out


def why_not(g: dict, node: dict, ctx: dict) -> str | None:
    """Why a grader that names a node does not reach it, or None when it does not name it."""
    base = node["name"].rsplit("/", 1)[-1]
    stem = base.rsplit(".", 1)[0]
    text = json.dumps({k: v for k, v in g.items() if k != "name"})
    if stem not in text.replace("\\\\", "\\").replace("\\.", "."):
        return None
    t = g.get("type")
    if t == "regex":
        return f"regex {g['name']} reads text" + (" in the trace" if g.get("target") == "trace" else "") + ", not calls"
    if t in ("llm", "baseline"):
        return f"{t} {g['name']}: a judge reads text, not calls"
    if t in ("tool_used", "tool_order"):
        others = [p for p in ctx["scripts"] if p != node.get("path")]
        naming = [(tool, pat) for tool, pat in sides(g) if stem in str(pat).replace("\\.", ".")]
        whys = []
        for tool, pat in naming:
            ok, why = pins_script(pat, node.get("path") or "", others, ctx["skill"]) if tool == "Bash" else (False, f"it watches {tool}")
            if ok:
                return None
            whys.append(why or "its pattern does not pin a run of this file")
        if whys:
            return f"{t} {g['name']}: {whys[0]}"
    return None  # a max: 0 grader that names a file is a bound: it is read on the reach node


# ------------------------------------------------------------ the read
def read_in(skill_arg: Path, results: Path | None, wanted: list[str]) -> dict:
    skill_dir, root = find_skill(skill_arg)
    files = tmap.listing(skill_dir)["files"]
    unit = tmap.read_skill(skill_dir, root, files)
    head, _ = frontmatter((skill_dir / "SKILL.md").read_text(encoding="utf-8"))
    scripts = [n["path"] for n in unit["nodes"] if n["kind"] in ("script", "bundled") and n.get("path") and not n["path"].endswith("/")]
    allowed = str(head.get("allowed-tools") or "")
    bash_ok = declared(allowed, "Bash")
    undeclared = [p for p in scripts if bash_ok is not None and not any(p in d for d in bash_ok)]
    ctx = {"skill": unit["name"], "scripts": scripts, "allowed": allowed, "undeclared": undeclared}
    evals = eval_dir(root)
    cases = read_cases(evals, wanted) if evals.is_dir() else []
    if results is None and (evals / "results").is_dir():
        results = evals / "results"
    doc, stamp = read_results(results) if results else (None, None)
    by_name = {c["name"]: c for c in (doc or {}).get("cases") or []}
    nodes = unit["nodes"]
    out = {"skill": unit["name"], "content": unit["_content"], "stamp": stamp, "doc": doc, "nodes": [], "cases": [],
           "notes": [], "plugin": root, "evals": evals}

    # Each case's runs: passed, failed or not counted, and the graders' verdicts.
    for case in cases:
        got = by_name.get(case["name"])
        rec = {"name": case["name"], "runs": [], "verdict": None, "why": None, "case": case}
        if doc is None:
            rec["verdict"] = "planned"
        elif got is None:
            rec.update(verdict="not counted", why="not in this result")
        else:
            runs = (got.get("arms") or {}).get("with") or []
            for r in runs:
                verdicts = {g.get(G_NAME): g.get(G_PASSED) for g in r.get(RUN_GRADERS) or []}
                missing = sorted(set(case["graders"]) - set(verdicts))
                extra = sorted(set(verdicts) - set(case["graders"]))
                if r.get(RUN_GRADERS) is None:
                    rec.update(verdict="not counted", why="the run holds no grader results this reader can find")
                elif missing or extra:
                    rec.update(verdict="not counted", why="the case's grader files differ from the run's: "
                               + ", ".join(missing + extra))
                elif r.get("skippedPaidGraders"):
                    rec.update(verdict="not counted", why="the cost ceiling skipped a judge grader")
                ok = r.get("error") is None and not r.get("aborted") and all(v is True for v in verdicts.values())
                rec["runs"].append({"ok": ok, "verdicts": verdicts})
            if not runs:
                rec.update(verdict="not counted", why="no with-arm run")
            if rec["verdict"] is None:
                rec["verdict"] = "passed" if all(r["ok"] for r in rec["runs"]) else "failed"
        out["cases"].append(rec)
        out["notes"] += [f"{case['name']}: not read: {u}" for u in case["unread"]]

    # Which cases reached which node, run by run.
    reached: dict[str, list[tuple[dict, list[int], list[str]]]] = {}
    planned: dict[str, list[str]] = {}
    for node in nodes:
        for rec in out["cases"]:
            graders = rec["case"]["graders"].values()
            obs = [(r, how, g) for g in graders for r, how in roles(g, node, ctx)]
            if not obs:
                continue
            if rec["verdict"] == "planned":
                if any(r in ("call", "load") for r, _, _ in obs) or {"use", "bound"} <= {r for r, _, _ in obs}:
                    planned.setdefault(node["id"], []).append(rec["name"])
                continue
            if rec["verdict"] == "not counted":
                continue
            hit_runs, hows = [], set()
            for i, run in enumerate(rec["runs"], 1):
                seen = lambda r, g: (run["verdicts"].get(g["name"]) is not None) if r == "load" else run["verdicts"].get(g["name"]) is True  # noqa: E731
                live = [(r, how) for r, how, g in obs if seen(r, g)]
                kinds = {r for r, _ in live}
                if kinds & {"call", "load"} or {"use", "bound"} <= kinds:
                    hit_runs.append(i)
                    hows |= {how for r, how in live if r in ("call", "load") or {"use", "bound"} <= kinds}
            if hit_runs:
                reached.setdefault(node["id"], []).append((rec, hit_runs, sorted(hows)))
    # A section is reached through the script it runs, in the same runs.
    for node in nodes:
        if node["kind"] != "instruction":
            continue
        for target in [t for t in node["links"] if not t.startswith("reach:")]:
            for rec, hit_runs, _ in reached.get(target, []):
                have = {r["name"] for r, _, _ in reached.get(node["id"], [])}
                if rec["name"] not in have:
                    reached.setdefault(node["id"], []).append((rec, hit_runs, [f"through {target.replace(':', ' ', 1)}"]))
            for name in planned.get(target, []):
                if name not in planned.get(node["id"], []):
                    planned.setdefault(node["id"], []).append(name)

    # Each node's state, and why.
    for node in nodes:
        hits = reached.get(node["id"], [])
        state, reason = "not_checked", ""
        if node["state"] == "cannot_read":
            state, reason = "cannot_read", node["reason"]
        elif hits:
            bad = [rec for rec, _, _ in hits if rec["verdict"] == "failed"]
            state = "broke" if bad else "holds"
            n = len(hits)
            reason = (f"{len(bad)} of {n} cases did not pass every run: " + ", ".join(r["name"] for r in bad)
                      if bad else f"{n} of {n} cases passed every run")
        else:
            reason = unreached(node, out["cases"], ctx)
        named = []
        for rec in out["cases"]:
            if rec["name"] in {r["name"] for r, _, _ in hits} | set(planned.get(node["id"], [])) or node["kind"] not in ("script", "bundled", "tool"):
                continue
            whys = [w for g in rec["case"]["graders"].values() for w in [why_not(g, node, ctx)] if w]
            stem = node["name"].rsplit(".", 1)[0]
            if stem in rec["case"]["prompt"]:
                whys.insert(0, "the prompt names it")
            if whys:
                named.append((rec["name"], whys))
        out["nodes"].append({"node": node, "state": state, "reason": reason, "hits": hits, "named": named,
                             "planned": planned.get(node["id"], [])})
    return out


def unreached(node: dict, cases: list[dict], ctx: dict) -> str:
    """Why nothing reached a node, in plain words."""
    kind, key = node["kind"], node["id"].split(":", 1)[-1]
    if node["id"] == "instruction:prose":
        return NOT_OBSERVED
    if kind == "reach" and key in UNSEEN:
        return UNSEEN[key]
    if kind == "reach":
        live = [c for c in cases if c["verdict"] != "not counted"]
        used = [c["name"] for c in live if any(r == "use" for g in c["case"]["graders"].values() for r, _ in roles(g, node, ctx))]
        bound = [c["name"] for c in live if any(r == "bound" for g in c["case"]["graders"].values() for r, _ in roles(g, node, ctx))]
        if used and not bound:
            return f"used in {', '.join(used)}, but no check there bounds it to what the skill declares"
        if bound and not used:
            return (f"no case used it; {', '.join(bound)} checks it stayed unused, which is not a check of what it does")
        if used and bound:
            return "used and bounded, but never both in one passing run"
        return "no case used it"
    if kind == "instruction":
        return "no case reached what this section runs" if any(not t.startswith("reach:") for t in node["links"]) else NOT_OBSERVED
    if kind == "trigger":
        return "no case has a Skill grader that names this skill"
    if kind in ("script", "bundled"):
        return "no case watched a call that runs it"
    return "no case reached it"


# ------------------------------------------------------------ out
def mark(rec: dict) -> str:
    good = sum(r["ok"] for r in rec["runs"])
    return f"{rec['name']} {good}/{len(rec['runs'])} {'✓' if rec['verdict'] == 'passed' else '✗'}"


def report(res: dict) -> list[str]:
    doc = res["doc"]
    lines = [f"read_in · {res['skill']} · content {res['content']} (hashed now: the result names no content)"]
    if doc is None:
        could = sum(bool(i["planned"]) for i in res["nodes"])
        lines.append(f"no results under {res['evals'].name}/results/: {len(res['cases'])} cases written, nothing observed, "
                     "nothing marked" + (f"; once run and passing, they could reach {could} of {len(res['nodes'])} nodes"
                                         if res["cases"] else ""))
    else:
        runs = sorted({len(c['runs']) for c in res['cases'] if c['runs']})
        lines.append(f"results {res['stamp']} · schemaVersion 1 · Claude Code {doc.get('claudeVersion', '?')} · "
                     f"{len(res['cases'])} cases · with-arm only, {'/'.join(map(str, runs)) or '?'} runs each")
        lines.append("  a case passes when every with-arm run passed every grader, the unscored ones too")
    for rec in res["cases"]:
        if rec["verdict"] == "not counted":
            lines.append(f"  {rec['name']}: not counted: {rec['why']}")
    lines.append("")
    word = {"holds": "● holds", "broke": "✗ broke", "not_checked": "○ not checked", "cannot_read": "▨ cannot read"}
    for item in res["nodes"]:
        node = item["node"]
        label = node["name"] if node["kind"] == "reach" else f"{node['kind']} {node['name']}"
        lines.append(f"{word[item['state']]:<15}{label}")
        for rec, _, hows in item["hits"]:
            seen = [h for h in hows if not h.startswith("through")]
            lines.append(f"{'':<17}{mark(rec)}  · " + ("seen by " + ", ".join(seen) if seen else ", ".join(hows)))
        if item["state"] == "not_checked":
            if item["planned"]:
                lines.append(f"{'':<17}once run, could be reached by: {', '.join(item['planned'])}")
            if doc is not None or not item["planned"]:
                lines.append(f"{'':<17}{item['reason']}")
        elif item["state"] == "broke":
            lines.append(f"{'':<17}{item['reason']}")
        for name, whys in item["named"]:
            lines.append(f"{'':<17}named, not reached, by {name}: {'; '.join(whys)}")
    tally = {s: sum(i["state"] == s for i in res["nodes"]) for s in word}
    lines += ["", f"{tally['holds']} of {len(res['nodes'])} nodes hold · {tally['broke']} broke · "
              f"{tally['not_checked']} not checked · {tally['cannot_read']} cannot read"]
    lines += [f"note: {n}" for n in res["notes"]]
    return lines


def canvas(res: dict) -> dict:
    """An Evals++ canvas, schema 2, as tmap.py reads it: one skill, one step per node."""
    day = day_of(res["stamp"] or "")
    steps = []
    for item in res["nodes"]:
        node, hits = item["node"], item["hits"]
        latest = None
        if hits:
            every = lambda rec, ok: all(r["ok"] == ok for r in rec["runs"])  # noqa: E731
            latest = {"run_id": res["stamp"], "build": None,
                      "passed_both": sum(every(rec, True) for rec, _, _ in hits),   # schema 2's words: "both" means every run here
                      "failed_both": sum(every(rec, False) for rec, _, _ in hits),
                      "flipped": sum(not every(rec, True) and not every(rec, False) for rec, _, _ in hits)}
        reason = item["reason"] + (f" (read in from plugin eval results {res['stamp']})" if hits else "")
        steps.append({"id": node["id"], "kind": node["kind"], "name": node["name"], "path": node.get("path"),
                      "tier": node.get("tier"), "links": node["links"], "cases": len(hits), "latest": latest,
                      "checked_at": day if hits else None, "checked_hash": res["content"] if hits else None,
                      "state": item["state"] if item["state"] != "cannot_read" else None, "reason": reason,
                      "source": "read_in" if hits else None, "unread": None})
    return {"tool": "evals-plus-plus", "schema": 2, "generated_at": f"{day}T00:00:00+00:00" if day else None,
            "repo": res["skill"], "build": None, "kind": "skill", "mark": "self_run",
            "read_in": {"from": "claude plugin eval", "results": res["stamp"]},
            "agents": [], "skills": [{"name": res["skill"], "path": "SKILL.md", "content_hash": res["content"],
                                      "steps": steps, "no_reach_found": []}]}


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="read_in.py", description="Read plugin eval results into a skill's nodes.")
    ap.add_argument("skill", type=Path)
    ap.add_argument("results", type=Path, nargs="?")
    ap.add_argument("--case", action="append", default=[])
    ap.add_argument("--canvas", type=Path)
    a = ap.parse_args(argv)
    try:
        res = read_in(a.skill, a.results, a.case)
    except (Stop, ValueError, OSError) as e:
        print(f"read_in: {e}", file=sys.stderr)
        return 2
    print("\n".join(report(res)))
    if a.canvas and res["doc"] is not None:
        a.canvas.parent.mkdir(parents=True, exist_ok=True)
        a.canvas.write_text(json.dumps(canvas(res), indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"wrote {a.canvas.name} for tmap.py")
    elif a.canvas:
        print("no canvas written: there are no results to read in")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
