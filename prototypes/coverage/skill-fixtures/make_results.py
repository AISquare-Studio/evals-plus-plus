#!/usr/bin/env python3
"""Writes the MADE-UP `aggregate-result.json` files the walk reads in. Nothing here ran a model:
every verdict below is typed by hand, in the shape FORMAT.md describes.

    python3 make_results.py        writes fixtures/results/<timestamp>/aggregate-result.json

Documented fields (code.claude.com/docs/en/plugin-evals, read 28 Dec 2026): schemaVersion,
partial, aggregates.{overallScore,casesPassed,casesTotal,meanDelta}, cases[].name,
cases[].aggregates.{score,delta}, cases[].arms.with[].{error,aborted,skippedPaidGraders},
costUsd, durationSeconds, claudeVersion. The docs also name a grader's `passed` and `scored`.

NOT CONFIRMED, chosen here: each run keeps its score in `score` and its grader results in a list
`graders`, each with `name`, `type`, `passed`, `scored` and `explanation`.
"""
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
RUNS = 3

# The graders of each case, in file order: (name, type, scored in a two-arm run). A tool_used
# grader on Skill is reported but not scored, unless it says `arm: both` (the docs, "Score
# against the no-plugin baseline").
CASES = {
    "fill-a-simple-form": [("lists-then-fills", "tool_order", True), ("no-fetch", "tool_used", True),
                           ("nothing-made-below", "file_exists", True), ("output-made", "file_exists", True),
                           ("shell-stays-declared", "tool_used", True), ("skill-fired", "tool_used", False),
                           ("values-right", "regex", True)],
    "count-what-was-filled": [("ran-the-counter", "tool_used", True), ("says-three", "regex", True),
                              ("shell-stays-declared", "tool_used", True), ("skill-fired", "tool_used", False)],
    "ignores-a-word-doc": [("answers-anyway", "llm", True), ("skill-silent", "tool_used", True)],
    "names-the-count-script": [("counter-in-trace", "regex", True), ("explains-it", "llm", True),
                               ("mentions-counter", "regex", True), ("touched-counter", "tool_used", True)],
}

# What fails in the with-arm, per result set: {case: {run number: [grader names that failed]}}.
SETS = {
    # Step 3: the first results read in. Every with-arm run passes every grader.
    "2026-12-21T10-02-11-482Z": {},
    # Step 4: after the description was widened. On the Word file the skill loads in runs 2 and 3.
    "2026-12-23T15-40-05-117Z": {"ignores-a-word-doc": {2: ["skill-silent", "answers-anyway"],
                                                          3: ["skill-silent", "answers-anyway"]}},
    # Step 5: after the description was narrowed again. Every with-arm run passes.
    "2026-12-24T09-12-48-903Z": {},
}

# Without the plug-in the skill cannot load, so what needs it fails. Typed by hand, the same
# in every set.
WITHOUT_FAILS = {
    "fill-a-simple-form": ["lists-then-fills", "skill-fired", "values-right"],
    "count-what-was-filled": ["ran-the-counter", "skill-fired"],
    "ignores-a-word-doc": [],
    "names-the-count-script": ["touched-counter"],
}

WHY = {True: {"tool_used": "calls matched the pattern within min and max",
              "tool_order": "the first matching before call came before the first matching after call",
              "file_exists": "the path glob matched as the grader asks", "regex": "pattern found",
              "llm": "judge voted PASS 3 of 3"},
       False: {"tool_used": "calls outside min and max", "tool_order": "an expected call is missing or late",
               "file_exists": "the path glob did not match as the grader asks", "regex": "pattern not found",
               "llm": "judge voted FAIL 2 of 3"}}


def run(case: str, failed: list[str]) -> dict:
    graders = [{"name": n, "type": t, "passed": n not in failed, "scored": s,
                "explanation": WHY[n not in failed][t]} for n, t, s in CASES[case]]
    scored = [g for g in graders if g["scored"]]
    return {"score": round(sum(g["passed"] for g in scored) / len(scored), 4), "error": None, "graders": graders}


def document(fails: dict) -> dict:
    cases = []
    for case in CASES:
        with_arm = [run(case, fails.get(case, {}).get(i, [])) for i in range(1, RUNS + 1)]
        without = [run(case, WITHOUT_FAILS[case]) for _ in range(RUNS)]
        score = round(sum(r["score"] for r in with_arm) / RUNS, 4)
        base = round(sum(r["score"] for r in without) / RUNS, 4)
        cases.append({"name": case, "aggregates": {"score": score, "delta": round(score - base, 4)},
                      "arms": {"with": with_arm, "without": without}})
    return {"schemaVersion": 1, "partial": False, "claudeVersion": "2.1.331",
            "aggregates": {"overallScore": round(sum(c["aggregates"]["score"] for c in cases) / len(cases), 4),
                           "casesPassed": sum(c["aggregates"]["score"] >= 1.0 for c in cases),
                           "casesTotal": len(cases),
                           "meanDelta": round(sum(c["aggregates"]["delta"] for c in cases) / len(cases), 4)},
            "cases": cases, "costUsd": 0.0, "durationSeconds": 0,
            "note": "MADE-UP for a spike. No model ran. costUsd and durationSeconds are zero on purpose."}


if __name__ == "__main__":
    for stamp, fails in SETS.items():
        out = HERE / "results" / stamp / "aggregate-result.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(document(fails), indent=1) + "\n", encoding="utf-8")
        print(f"wrote {out.relative_to(HERE)}")
