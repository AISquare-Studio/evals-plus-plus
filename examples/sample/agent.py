#!/usr/bin/env python3
"""A made-up shoe-shop support agent. No model: canned answers, with two flaky habits.

Reads {"input": "..."} on stdin, prints {"output": "...", "tool_calls": [...]} on stdout.
SAMPLE_AGENT_SEED makes a run repeatable; a real agent cannot be seeded, which is why
Evals++ runs every case twice.
"""

import json
import os
import random
import sys
import time

seed = os.environ.get("SAMPLE_AGENT_SEED")
case_key = os.environ.get("EVALS_PLUS_PLUS_CASE_KEY")
repeat = os.environ.get("EVALS_PLUS_PLUS_REPEAT")
key = f"{seed}:{case_key}:{repeat}"
rng = random.Random(key if seed else None)

q = json.load(sys.stdin)["input"]
low = q.lower()
time.sleep(rng.uniform(0.05, 0.3))
tools = []

if "return" in low:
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
