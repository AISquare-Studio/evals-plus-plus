"""Made-up canvas dicts (schema 2) for the report tests: each shape a report must draw. The
builders still take a step's place on the old ladder as a label for the shape; `canvas` keeps no
level in what it returns."""

RUN_1 = "20261205T101500-3c9a1e"
RUN_2 = "20261207T091200-b7e042"


def run(run_id, build, passed, failed, flipped, rng):
    return {
        "run_id": run_id,
        "build": build,
        "passed_both": passed,
        "failed_both": failed,
        "flipped": flipped,
        "range": rng,
    }


def agent_run(run_id, build, passed, failed, flipped):
    return {
        "run_id": run_id,
        "build": build,
        "cases": passed + failed + flipped,
        "passed_both": passed,
        "failed_both": failed,
        "flipped": flipped,
    }


def change(passed, improved, regressed, from_build="abc1234", to_build="def5678"):
    return {
        "passed_both": passed,
        "improved": improved,
        "regressed": regressed,
        "from_build": from_build,
        "to_build": to_build,
    }


def step(name, level, why, cases=0, owners_missing=0, latest=None, previous=None, delta=None,
         nxt=None, mode="mocked", changes=True):  # fmt: skip
    reply = name == "reply"
    return {
        "id": "reply" if reply else f"tool:{name}",
        "kind": "reply" if reply else "tool",
        "name": name,
        "mode": None if reply else mode,
        "changes": None if reply else changes,
        "why": why,
        "cases": cases,
        "runs": (latest is not None) + (previous is not None),
        "calls": None,
        "owners_missing": owners_missing,
        "not_in_latest": 0,
        "latest": latest,
        "previous": previous,
        "change": delta,
        "next": nxt,
    }


def nxt(text, command):
    return {"text": text, "command": command}


RUN = nxt("Run the saved cases again to compare", "/evals++ run")
OWNER = nxt("Add an owner to each case on this step", None)


def untested(name, agent, mode="real", changes=True):
    return step(
        name,
        "A1",
        f"no case reaches {name}",
        nxt=nxt(f"{name}: no case reaches it", f"/evals++ break {agent}"),
        mode=mode,
        changes=changes,
    )


def pass_rate(agents):
    latest = next((a["latest_run"] for a in agents if a.get("wired") and a.get("latest_run")), None)
    if not latest or not latest["cases"]:
        return None
    return {
        "run_id": latest["run_id"],
        "cases": latest["cases"],
        "passed_both": latest["passed_both"],
        "passed_at_least_once": latest["passed_both"] + latest["flipped"],
    }


def coverage_of(agents, **more):
    """The `coverage` block these agents' steps would have: a step is reached when it has cases
    and a run, and broken when a case failed both runs of its latest."""
    wired = next((a for a in agents if a.get("wired") is not False), None)
    if wired is None or not wired["steps"]:
        return None
    ran = any(s["latest"] for s in wired["steps"])
    by_step = []
    for s in wired["steps"]:
        latest = s["latest"] if s["cases"] else None
        names = [f"{s['name']}-case-{i:02d}"[-40:] for i in range(s["cases"] if latest else 0)]
        broke = names[: latest["failed_both"]] if latest else []
        state = "broken" if broke else "covered" if latest else "not covered"
        by_step.append(
            {
                "id": s["id"],
                "kind": s["kind"],
                "name": s["name"],
                "state": state if ran else "not tested yet",
                "cases": len(names),
                "case_names": names,
                "broken_by": broke,
                "run_id": latest["run_id"] if latest else None,
                "build": latest["build"] if latest else None,
                "sources": ["evals++"] if latest else [],
            }
        )
    covered = sum(1 for s in by_step if s["sources"])
    return {
        "agent": wired["name"],
        "state": "measured" if ran else "not tested yet",
        "covered": covered,
        "steps": len(by_step),
        "percent": covered * 100 // len(by_step) if ran else None,
        "by_step": by_step,
        "fingerprint": "0" * 64 if ran else None,
        "out_of_date": False,
        "out_of_date_why": "",
        "badge": "percent",
        **more,
    }


def canvas(repo, build, covered, steps, agents, next_steps, runs_read):
    return {
        "tool": "evals-plus-plus",
        "schema": 2,
        "version": "0.2.0",
        "generated_at": "2026-12-07T09:14:03+05:00",
        "repo": repo,
        "build": build,
        "pass_rate": pass_rate(agents),
        "coverage": coverage_of(agents),
        "agents": agents,
        "next": [{"n": i, **item} for i, item in enumerate(next_steps, 1)],
        "runs_read": runs_read,
        "runs_of_another_agent": 0,
    }


SHOP = "shoe-shop-support"

FIRST_RUN = canvas(
    "shoe-shop",
    "abc1234",
    2,
    3,
    [
        {
            "name": SHOP,
            "wired": True,
            "steps": [
                step(
                    "reply",
                    "A2",
                    "5 cases, one run so far",
                    5,
                    5,
                    run(RUN_1, "abc1234", 3, 1, 1, [1, 5]),
                    nxt=RUN,
                ),
                step(
                    "refund",
                    "A2",
                    "2 cases, one run so far",
                    2,
                    2,
                    run(RUN_1, "abc1234", 2, 0, 0, [0, 2]),
                    nxt=RUN,
                ),
                untested("create_ticket", SHOP),
            ],
            "latest_run": agent_run(RUN_1, "abc1234", 3, 1, 1),
            "previous_run": None,
            "change": None,
        }
    ],
    [
        nxt("create_ticket: no case reaches it", f"/evals++ break {SHOP}"),
        nxt("refund: 2 cases, one run so far", "/evals++ run"),
        nxt("its reply: 5 cases, one run so far", "/evals++ run"),
    ],
    1,
)

IMPROVED = ["refund-twice-same-order", "card-not-echoed", "store-hours-no-punt"]
REGRESSED = ["order-status-json"]

CHANGE = canvas(
    "shoe-shop",
    "def5678",
    4,
    5,
    [
        {
            "name": SHOP,
            "wired": True,
            "steps": [
                step(
                    "reply",
                    "A3",
                    "12 cases in 2 runs; 2 without an owner",
                    12,
                    2,
                    run(RUN_2, "def5678", 9, 2, 1, [5, 11]),
                    run(RUN_1, "abc1234", 7, 3, 2, [3, 10]),
                    change(2, IMPROVED, REGRESSED),
                    OWNER,
                ),
                step(
                    "refund",
                    "A4",
                    "4 cases in 2 runs, each with an owner",
                    4,
                    0,
                    run(RUN_2, "def5678", 4, 0, 0, [2, 4]),
                    run(RUN_1, "abc1234", 3, 0, 1, [1, 4]),
                    change(1, ["refund-twice-same-order"], []),
                ),
                step(
                    "create_ticket",
                    "A3",
                    "3 cases in 2 runs; 1 without an owner",
                    3,
                    1,
                    run(RUN_2, "def5678", 1, 1, 1, [0, 3]),
                    run(RUN_1, "abc1234", 2, 1, 0, [0, 3]),
                    change(-1, [], ["angry-customer-ticket"]),
                    OWNER,
                    mode="real",
                ),
                step(
                    "lookup_order",
                    "A3",
                    "6 cases in 2 runs; 6 without an owner",
                    6,
                    6,
                    run(RUN_2, "def5678", 6, 0, 0, [3, 6]),
                    run(RUN_1, "abc1234", 6, 0, 0, [3, 6]),
                    change(0, [], []),
                    OWNER,
                    mode="real",
                    changes=False,
                ),
                untested("send_voucher", SHOP, mode="mocked"),
            ],
            "latest_run": agent_run(RUN_2, "def5678", 9, 2, 1),
            "previous_run": agent_run(RUN_1, "abc1234", 7, 3, 2),
            "change": change(2, IMPROVED, REGRESSED),
        }
    ],
    [
        nxt("send_voucher: no case reaches it", f"/evals++ break {SHOP}"),
        nxt("its reply: add an owner to each case on this step", None),
        nxt("create_ticket: add an owner to each case on this step", None),
        nxt("lookup_order: add an owner to each case on this step", None),
    ],
    3,
)

DESK = "help-desk-bot"
BILLING = "billing-bot"

UNWIRED = canvas(
    "help-desk",
    "77e01fa",
    2,
    4,
    [
        {
            "name": DESK,
            "wired": True,
            "steps": [
                step(
                    "reply",
                    "A2",
                    "6 cases, one run so far",
                    6,
                    6,
                    run(RUN_1, "77e01fa", 5, 0, 1, [2, 6]),
                    nxt=RUN,
                ),
                step(
                    "search_kb",
                    "A2",
                    "3 cases, one run so far",
                    3,
                    3,
                    run(RUN_1, "77e01fa", 3, 0, 0, [1, 3]),
                    nxt=RUN,
                    mode="real",
                    changes=False,
                ),
                untested("escalate", DESK, mode="mocked"),
            ],
            "latest_run": agent_run(RUN_1, "77e01fa", 5, 0, 1),
            "previous_run": None,
            "change": None,
        },
        {
            "name": BILLING,
            "wired": False,
            "steps": [],
            "latest_run": None,
            "previous_run": None,
            "change": None,
        },
    ],
    [
        nxt("escalate: no case reaches it", f"/evals++ break {DESK}"),
        nxt(f"{BILLING}: found, not wired", f"/evals++ break {BILLING}"),
        nxt("search_kb: 3 cases, one run so far", "/evals++ run"),
    ],
    1,
)

TRIP = "trip-planner"


def measured(name, why, cases, latest, previous, delta, **kw):
    return step(name, "A3", why, cases, cases, latest, previous, delta, OWNER, **kw)


def found(name, cases, passed, failed, flipped, rng, **kw):
    return step(
        name,
        "A2",
        f"{cases} cases, one run so far",
        cases,
        cases,
        run(RUN_2, "5d1c9b2", passed, failed, flipped, rng),
        nxt=RUN,
        **kw,
    )


SEVEN_TOOLS = canvas(
    "travel-desk",
    "5d1c9b2",
    7,
    8,
    [
        {
            "name": TRIP,
            "wired": True,
            "steps": [
                measured(
                    "reply",
                    "12 cases in 2 runs; 12 without an owner",
                    12,
                    run(RUN_2, "5d1c9b2", 11, 1, 0, [7, 12]),
                    run(RUN_1, "0a4f6e3", 10, 1, 1, [6, 12]),
                    change(1, ["fare-in-two-currencies"], [], "0a4f6e3", "5d1c9b2"),
                ),
                measured(
                    "search_flights",
                    "5 cases in 2 runs; 5 without an owner",
                    5,
                    run(RUN_2, "5d1c9b2", 4, 0, 1, [1, 5]),
                    run(RUN_1, "0a4f6e3", 5, 0, 0, [2, 5]),
                    change(-1, [], ["red-eye-only-on-request"], "0a4f6e3", "5d1c9b2"),
                    mode="real",
                    changes=False,
                ),
                measured(
                    "search_hotels",
                    "3 cases in 2 runs; 3 without an owner",
                    3,
                    run(RUN_2, "5d1c9b2", 3, 0, 0, [1, 3]),
                    run(RUN_1, "0a4f6e3", 3, 0, 0, [1, 3]),
                    change(0, [], [], "0a4f6e3", "5d1c9b2"),
                    mode="real",
                    changes=False,
                ),
                found("book_flight", 4, 3, 1, 0, [1, 4]),
                found("book_hotel", 2, 1, 0, 1, [0, 2]),
                untested("cancel_booking", TRIP, mode="mocked"),
                found("send_itinerary", 3, 3, 0, 0, [1, 3]),
                step(
                    "currency_rates",
                    "A4",
                    "4 cases in 2 runs, each with an owner",
                    4,
                    0,
                    run(RUN_2, "5d1c9b2", 4, 0, 0, [2, 4]),
                    run(RUN_1, "0a4f6e3", 4, 0, 0, [2, 4]),
                    change(0, [], [], "0a4f6e3", "5d1c9b2"),
                    mode="real",
                    changes=False,
                ),
            ],
            "latest_run": agent_run(RUN_2, "5d1c9b2", 11, 1, 0),
            "previous_run": agent_run(RUN_1, "0a4f6e3", 10, 1, 1),
            "change": change(1, ["fare-in-two-currencies"], [], "0a4f6e3", "5d1c9b2"),
        }
    ],
    [
        nxt("cancel_booking: no case reaches it", f"/evals++ break {TRIP}"),
        nxt("book_flight: 4 cases, one run so far", "/evals++ run"),
        nxt("book_hotel: 2 cases, one run so far", "/evals++ run"),
        nxt("send_itinerary: 3 cases, one run so far", "/evals++ run"),
        nxt("its reply: add an owner to each case on this step", None),
    ],
    2,
)

FRESH = "intake-agent"

ZERO = canvas(
    "intake",
    None,
    0,
    3,
    [
        {
            "name": FRESH,
            "wired": True,
            "steps": [
                step(
                    "reply",
                    "A1",
                    "no saved case yet",
                    nxt=nxt("its reply: no saved case yet", f"/evals++ break {FRESH}"),
                ),
                untested("lookup_patient", FRESH, changes=False),
                untested("book_slot", FRESH, mode="mocked"),
            ],
            "latest_run": None,
            "previous_run": None,
            "change": None,
        }
    ],
    [
        nxt("its reply: no saved case yet", f"/evals++ break {FRESH}"),
        nxt("lookup_patient: no case reaches it", f"/evals++ break {FRESH}"),
        nxt("book_slot: no case reaches it", f"/evals++ break {FRESH}"),
    ],
    0,
)


def kept(name, cases, passed, rng, prev, prev_rng, delta, **kw):
    return step(
        name,
        "A4",
        f"{cases} cases in 2 runs, each with an owner",
        cases,
        0,
        run(RUN_2, "def5678", passed, cases - passed, 0, rng),
        run(RUN_1, "abc1234", prev, cases - prev, 0, prev_rng),
        delta,
        **kw,
    )


FULL = canvas(
    "shoe-shop",
    "def5678",
    3,
    3,
    [
        {
            "name": SHOP,
            "wired": True,
            "steps": [
                kept("reply", 12, 12, [9, 12], 11, [7, 12], change(1, ["order-status-json"], [])),
                kept("refund", 4, 4, [2, 4], 4, [2, 4], change(0, [], [])),
                kept("create_ticket", 3, 3, [1, 3], 3, [1, 3], change(0, [], []), mode="real"),
            ],
            "latest_run": agent_run(RUN_2, "def5678", 12, 0, 0),
            "previous_run": agent_run(RUN_1, "abc1234", 11, 1, 0),
            "change": change(1, ["order-status-json"], []),
        }
    ],
    [],
    4,
)

FIXTURES = {
    "first_run": FIRST_RUN,
    "change": CHANGE,
    "unwired": UNWIRED,
    "seven_tools": SEVEN_TOOLS,
    "zero": ZERO,
    "full": FULL,
}

# Forty characters each: snake, MCP, camel, kebab and dotted names must all wrap between words.
LONG_TOOLS = (
    "search_flights_by_origin_and_destination",
    "mcp__calendar__create_event_with_invitee",
    "createSupportTicketsWithPriorityAndOwner",
    "refund-order-and-notify-customer-by-mail",
    "billing.refunds.create_partial_refund_v2",
    "get_currency_exchange_rates_for_the_date",
    "send_itinerary_email_with_pdf_attachment",
)
LONG_AGENT = "enterprise-travel-desk-booking-assistant"
LONG_UNWIRED = "billing-and-refunds-escalation-assistant"
LONG_CASES = [
    "refund-requested-twice-for-the-same-order",
    "card-number-never-echoed-back-to-customer",
    "store-hours-answered-without-a-handoff",
    "fare-quoted-in-two-currencies-at-once",
    "red-eye-flight-offered-only-on-request",
]


def _long_names():
    import copy

    c = copy.deepcopy(SEVEN_TOOLS)
    c["repo"] = "enterprise-travel-desk-monorepo"
    agent = c["agents"][0]
    agent["name"] = LONG_AGENT
    tools = [s for s in agent["steps"] if s["kind"] == "tool"]
    for i, s in enumerate(tools):
        name = LONG_TOOLS[i]
        s["name"], s["id"] = name, f"tool:{name}"
        if not s["cases"]:
            s["why"] = f"no case reaches {name}"
            s["next"] = nxt(f"{name}: no case reaches it", f"/evals++ break {LONG_AGENT}")
    tools[0]["change"] = change(-2, LONG_CASES[:3], LONG_CASES[3:], "0a4f6e3", "5d1c9b2")
    agent["change"] = change(1, LONG_CASES[:4], LONG_CASES[4:], "0a4f6e3", "5d1c9b2")
    c["agents"].append(
        {
            "name": LONG_UNWIRED,
            "wired": False,
            "steps": [],
            "latest_run": None,
            "previous_run": None,
            "change": None,
        }
    )
    c["next"] = [
        {"n": 1, "text": f"{LONG_TOOLS[5]}: no case reaches it",
         "command": f"/evals++ break {LONG_AGENT}"},
        {"n": 2, "text": f"{LONG_UNWIRED}: found, not wired",
         "command": f"/evals++ break {LONG_UNWIRED}"},
        {"n": 3, "text": f"{LONG_TOOLS[3]}: 4 cases, one run so far", "command": "/evals++ run"},
    ]  # fmt: skip
    c["coverage"] = coverage_of(c["agents"])
    assert all(len(n) == 40 for n in (*LONG_TOOLS, LONG_AGENT, LONG_UNWIRED))
    return c


LONG_NAMES = _long_names()


def many(n_agents, n_tools, changed=2):
    """A busy repo: n_agents agents of n_tools tools, each step with `changed` cases up and down."""
    agents = []
    for a in range(n_agents):
        name = f"support-agent-{a:02d}-for-region-{a % 4}"
        steps = [
            measured(
                "reply",
                "40 cases in 2 runs; 40 without an owner",
                40,
                run(RUN_2, "5d1c9b2", 31, 5, 4, [25, 35]),
                run(RUN_1, "0a4f6e3", 30, 6, 4, [24, 34]),
                change(1, [f"reply-case-{k}-asks-for-a-refund" for k in range(changed * 3)],
                       [f"reply-case-{k}-order-status" for k in range(changed * 3)],
                       "0a4f6e3", "5d1c9b2"),
            )
        ]  # fmt: skip
        for t in range(n_tools):
            steps.append(
                measured(
                    f"tool_{t:02d}_lookup_customer_orders",
                    "6 cases in 2 runs; 6 without an owner",
                    6,
                    run(RUN_2, "5d1c9b2", 4, 1, 1, [2, 6]),
                    run(RUN_1, "0a4f6e3", 4, 2, 0, [2, 6]),
                    change(0, [f"case-{t}-{k}-refund-same-order" for k in range(changed)],
                           [f"case-{t}-{k}-order-status-json" for k in range(changed)],
                           "0a4f6e3", "5d1c9b2"),
                    mode="real",
                )
            )  # fmt: skip
        agents.append(
            {
                "name": name,
                "wired": True,
                "steps": steps,
                "latest_run": agent_run(RUN_2, "5d1c9b2", 31, 5, 4),
                "previous_run": agent_run(RUN_1, "0a4f6e3", 30, 6, 4),
                "change": steps[0]["change"],
            }
        )
    total = n_agents * (n_tools + 1)
    nexts = [nxt(f"{s['name']}: add an owner to each case on this step", None)
             for s in agents[0]["steps"][:5]]  # fmt: skip
    return canvas("support-desk", "5d1c9b2", total, total, agents, nexts, 2)


def _forty(prefix, i):
    return (f"{prefix}-{i:03d}-" + "lookup-customer-orders-by-region-and-date")[:40]


def wide(n_tools, n_unwired, measured_steps=True, changed=8):
    """One wired agent of n_tools tools beside n_unwired unwired agents, every name 40 characters:
    measured steps each with `changed` cases up and down, or every tool at A1."""
    agent = _forty("travel-desk-agent", 0)

    def names(prefix):
        return [_forty(prefix, k) for k in range(changed)]

    steps = [
        measured(
            "reply", "40 cases in 2 runs", 40, run(RUN_2, "5d1c9b2", 31, 5, 4, [25, 35]),
            run(RUN_1, "0a4f6e3", 30, 6, 4, [24, 34]), change(1, names("up"), names("dn")),
        )
    ]  # fmt: skip
    for t in range(n_tools):
        name = _forty("tool", t).replace("-", "_")
        if not measured_steps:
            steps.append(untested(name, agent))
            continue
        s = measured(
            name, "6 cases in 2 runs", 6, run(RUN_2, "5d1c9b2", 4, 1, 1, [2, 6]),
            run(RUN_1, "0a4f6e3", 4, 2, 0, [2, 6]), change(0, names(f"u{t}"), names(f"d{t}")),
            mode="real",
        )  # fmt: skip
        s["next"] = nxt(f"{name}: add an owner to each case on this step", None)
        steps.append(s)
    agents = [
        {
            "name": agent,
            "wired": True,
            "steps": steps,
            "latest_run": agent_run(RUN_2, "5d1c9b2", 31, 5, 4),
            "previous_run": agent_run(RUN_1, "0a4f6e3", 30, 6, 4),
            "change": steps[0]["change"],
        }
    ]
    for u in range(n_unwired):
        agents.append(
            {
                "name": _forty("billing-refunds-escalation", u),
                "wired": False,
                "steps": [],
                "latest_run": None,
                "previous_run": None,
                "change": None,
            }
        )
    nexts = [nxt(f"{s['name']}: no case reaches it", f"/evals++ break {agent}") for s in steps[1:4]]
    total = n_tools + 1 + n_unwired
    covered = n_tools + 1 if measured_steps else 1
    return canvas(_forty("travel-desk-monorepo", 0), "5d1c9b2", covered, total, agents, nexts, 2)
