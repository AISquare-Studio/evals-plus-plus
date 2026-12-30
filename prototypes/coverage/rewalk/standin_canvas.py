#!/usr/bin/env python3
"""A STAND-IN for what `/evals-plus-plus scan` inside Claude Code would write for the made-up
refund-bot repo, as the review's bin/standin_canvas.py made one: the round's day-one fixture,
keeping only the reply and the five tools the review kept, with nothing checked. It leaves the
new tool, cancel_order, out on purpose: the canvas is older than the tool.

    python3 standin_canvas.py REPO BUILD                  nothing checked
    python3 standin_canvas.py REPO BUILD prompt HASHES    the same, plus one made-up result: 3 cases
                                                          reached the system prompt and passed both runs.

HASHES is a file holding what the tool's --hashes printed when that made-up run started: the
hash of each node's content and of each case file. The engine would keep them with the result
when the check runs. This stand-in copies them in, and works no hash out itself.
"""
import json
import sys
from pathlib import Path

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures/fixture-agent.json"
KEEP = {"reply", "tool:lookup_order", "tool:check_policy", "tool:issue_refund", "tool:send_email", "tool:add_note"}

repo, build = Path(sys.argv[1]), sys.argv[2]
canvas = json.loads(FIXTURE.read_text(encoding="utf-8"))["days"]["day_one"]
canvas["generated_at"] = "2026-12-27T09:00:00+00:00"
canvas["build"] = build
canvas["next"] = []
for agent in canvas["agents"]:
    agent["steps"] = [s for s in agent["steps"] if s["id"] in KEEP]
    for step in agent["steps"]:
        step["links"] = [t for t in step.get("links") or [] if t in KEEP]
    if sys.argv[3:4] == ["prompt"]:
        kept = json.loads(Path(sys.argv[4]).read_text(encoding="utf-8"))
        agent["steps"].append({"id": "prompt:SYSTEM", "kind": "prompt", "name": "SYSTEM", "tier": None, "cases": 3,
                               "latest": {"run_id": "20261227T090000-made-up", "build": build, "passed_both": 3, "failed_both": 0, "flipped": 0},
                               "checked_at": "2026-12-27", "checked_hash": kept["on"]["prompt:SYSTEM"], "checked_files": kept["files"],
                               "source": "evals++", "links": []})
canvas.pop("tcov", None)
(repo / "evals").mkdir(exist_ok=True)
(repo / "evals/canvas.json").write_text(json.dumps(canvas, indent=1) + "\n", encoding="utf-8")
checked = sum(bool(s.get("cases")) for a in canvas["agents"] for s in a["steps"])
print(f"wrote evals/canvas.json: {sum(len(a['steps']) for a in canvas['agents'])} steps, build {build}, "
      + ("nothing checked" if not checked else f"{checked} with a made-up result"))
