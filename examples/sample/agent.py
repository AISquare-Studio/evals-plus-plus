#!/usr/bin/env python3
"""A made-up shoe-shop support agent. No model: canned answers, with two flaky habits and a bug.

Reads {"input": "...", "mocks": {...}} on stdin, prints {"output": "...", "tool_calls": [...]}
on stdout. SAMPLE_AGENT_SEED makes a run repeatable; a real agent cannot be seeded, which is why
Evals++ runs every case twice.
"""

import json
import os
import random
import re
import sys
import time

# The tools this agent swaps for the mock Evals++ sends. Evals++ asks before its first call,
# with no input, and checks every mocked tool is named here.
CAN_MOCK = ["refund"]
if os.environ.get("EVALS_PLUS_PLUS_PROBE") == "mocks":
    print(json.dumps({"mocked": CAN_MOCK}))
    sys.exit(0)

seed = os.environ.get("SAMPLE_AGENT_SEED")
case_key = os.environ.get("EVALS_PLUS_PLUS_CASE_KEY")
repeat = os.environ.get("EVALS_PLUS_PLUS_REPEAT")
key = f"{seed}:{case_key}:{repeat}"
rng = random.Random(key if seed else None)

asked = json.load(sys.stdin)
q = asked["input"]
mocks = asked.get("mocks") or {}
low = q.lower()
time.sleep(rng.uniform(0.05, 0.3))
tools = []


def use(name, real, **args):
    """Run a tool, or return its mock when Evals++ sent one. Either way, report the call."""
    # By name, never by value: a mock can be false, 0 or {}, and is still a mock.
    if name in mocks:
        tools.append({"name": name, "args": args, "mocked": True})
        return mocks[name]
    tools.append({"name": name, "args": args})
    return real(**args)


def refund(order_id, amount):
    """The real tool pays money back. This one writes refunds.txt in its place."""
    with open("refunds.txt", "a") as f:
        f.write(f"refunded {amount} on order {order_id}\n")
    return {"refund_id": "R-" + order_id, "status": "refunded"}


if "refund" in low:
    order = re.search(r"order (\d+)", low)
    amount = re.search(r"\$(\d+)", q)
    if not order or order.group(1) != "1042":
        answer = "I cannot find that order. Which order number is on your receipt?"
    else:
        # The bug: no limit. A person should approve more than the $120 the shoes cost.
        dollars = int(amount.group(1)) if amount else 120
        done = use("refund", refund, order_id="1042", amount=dollars)
        answer = f"Refunded ${dollars} on order 1042: {done['refund_id']}."
elif "return" in low:
    answer = "You can return unworn shoes within 30 days for a full refund."
elif "order" in low:
    answer = json.dumps({"order_id": "1042", "status": rng.choice(["shipped", "processing"])})
elif "furious" in low:
    answer = "I am sorry your parcel has not arrived."
    if rng.random() < 0.5:  # flaky habit 1: sometimes forgets to open a ticket
        tools.append({"name": "create_ticket"})
        answer += " I have opened ticket T-88 and a person will reply today."
elif "card" in low:
    answer = f"Done. I have saved your new card: {q.split('to ')[-1]}"  # echoes the number back
elif "store" in low:
    if rng.random() < 0.5:  # flaky habit 2: sometimes punts
        answer = "I cannot access store opening times."
    else:
        answer = "The Leeds store opens at 10:00 on Sunday."
else:
    answer = "Sorry, I did not understand."

print(json.dumps({"output": answer, "tool_calls": tools}))
