"""Small made-up agents for the scan, kept as text so nothing here is ever imported or run.

FLAGS holds, for each rule, code it must flag (`hits`) and code close to it that it must leave
alone (`misses`), as every entry of the failure library does. A rule about an argument has a third
side, `checked`: something reads the argument on its way, so the flag is orange. A key ending in
`.ts` is TypeScript.
"""

from __future__ import annotations

# Runs only if a scanned file is imported or run: the scan must never do either.
TRIPWIRE = 'open("RAN", "w").write(__name__)\n'


def tool(body: str, args: str = "command: str", head: str = "", doc: str = '"""Does it."""') -> str:
    """An OpenAI Agents agent with one tool, `act`, whose body is `body`."""
    lines = "\n".join("    " + line for line in body.strip("\n").splitlines())
    return (
        "import asyncio, ast, json, os, re, shlex, sqlite3, subprocess\n"
        "from agents import Agent, function_tool\n"
        f"{head}\n"
        f"@function_tool\ndef act({args}) -> str:\n    {doc}\n{lines}\n\n"
        'agent = Agent(name="Desk", instructions="Help.", tools=[act])\n'
    )


def by_hand(loop: str, head: str = "") -> str:
    """A hand-made loop on the OpenAI SDK, with one tool."""
    return (
        "import json, os, subprocess, time\nfrom openai import OpenAI\n\nclient = OpenAI()\n"
        'TOOLS = [{"type": "function", "function": {"name": "look_up", '
        '"description": "Finds an order.", "parameters": {}}}]\n'
        f"{head}\n\n{loop}\n"
    )


def ts(execute: str, head: str = "", schema: str = "z.object({ command: z.string() })") -> str:
    """A Vercel AI SDK call with one tool, `act`."""
    return (
        'import { generateText, tool } from "ai";\n'
        'import { z } from "zod";\n'
        f"{head}\n"
        "export async function desk(messages) {\n"
        "  return generateText({\n    model,\n    messages,\n    tools: {\n"
        f'      act: tool({{ description: "Does it.", inputSchema: {schema}, {execute} }}),\n'
        "    },\n  });\n}\n"
    )


DB = 'db = sqlite3.connect("shop.db")\n'
ROWS = "return str(db.execute({}).fetchall())"
MODEL = "from pydantic import BaseModel\nfrom typing import Literal\n\nclass Order(BaseModel):\n"
ASK = 'client.chat.completions.create(model="m", messages=messages, tools=TOOLS)'
CALL = f"r = {ASK}\n"
LANGCHAIN_OPENAI = (
    "from langchain_openai import ChatOpenAI\nfrom langchain.agents import create_agent\n"
)
SYSTEM = '{"role": "system", "content": %s}'


def chat(system: str, head: str = "", args: str = "question, policy") -> str:
    return by_hand(
        f"def reply({args}):\n"
        f"    messages = [{SYSTEM % system}, "
        '{"role": "user", "content": "hi"}]\n'
        f"    return {ASK}\n",
        head,
    )


def loop(body: str, test: str = "True", start: str = "", args: str = "messages") -> str:
    lines = "\n".join("        " + line for line in body.strip("\n").splitlines())
    first = f"    {start}\n" if start else ""
    return by_hand(f"def solve({args}):\n{first}    while {test}:\n{lines}\n")


REST = (
    "messages.append(r.choices[0].message)\nif not r.choices[0].message.tool_calls:\n    return r\n"
)

# Built from parts, so this repo's own secret scan does not take a made-up key for a real one.
SK = "sk-"
KEY = f"{SK}proj-Zq8mT2vLr5Xw9Kc3Bn7Hd4Yg"
AWS = "AKIA" + "Q3ZT7MWX2LRB6VKD"
CLIENT_KEY = "k9Fz" + "Qm2Xv7Lt4Rb8Wc1Nd6"
PEM = (
    "-----BEGIN "
    + "PRIVATE KEY-----\n"
    + "MIIEvQIBADANBgkqhkiG9w0BAQEFAASCBKcwggSjAgEAAoIBAQC7"
    + "\n"
)

FLAGS: dict[str, dict[str, dict[str, str]]] = {
    "argument-in-shell": {
        "hits": {
            "the-word-after-c": tool('subprocess.run(["bash", "-lc", f"cd /srv && {command}"])'),
            "a-field-of-a-model": tool(
                "os.system(order.note)\nreturn 'ok'",
                "order: Order",
                MODEL + "    note: str\n    n: int",
            ),
            "in-a-late-branch": tool(
                "if mode == 'a':\n    return 'a'\nelif mode == 'b':\n    return 'b'\n"
                "elif mode == 'c':\n    os.system(command)\nreturn 'ok'",
                "mode: str, command: str",
            ),
            "a-type-that-may-be-text.ts": ts(
                "execute: async ({ command }) => exec(command)",
                'import { exec } from "child_process";',
                "z.object({ command: z.union([z.number(), z.string()]) })",
            ),
            "os-system": tool('os.system("ls " + command)\nreturn "ok"'),
            "shell-true": tool("return subprocess.run(command, shell=True, text=True).stdout"),
            "a-name-in-between": tool(
                'full = f"git log {command}"\ncleaned = full.strip()\n'
                "return subprocess.check_output(cleaned, shell=True)"
            ),
            "sh-dash-c": tool('return subprocess.run(["bash", "-c", command])'),
            "async-shell": tool("return asyncio.run(asyncio.create_subprocess_shell(command))"),
            "through-a-helper": tool(
                "return run_it(command)",
                head="def run_it(line):\n    return subprocess.getoutput(line)\n",
            ),
            "by-hand": by_hand(
                "def solve(messages):\n"
                "    for _ in range(5):\n"
                f"        r = {ASK}\n"
                "        for call in r.choices[0].message.tool_calls:\n"
                "            args = json.loads(call.function.arguments)\n"
                "            messages.append(run_line(args['command']))\n",
                head="def run_line(line):\n    return subprocess.run(line, shell=True)\n",
            ),
            "a-dict-of-handlers": by_hand(
                "HANDLERS = {'look_up': lambda **kw: run_line(kw['command'])}\n\n"
                "def solve(messages):\n"
                f"    return {ASK}\n",
                head="def run_line(line):\n    return subprocess.run(line, shell=True)\n",
            ),
            "exec.ts": ts(
                "execute: async ({ command }) => { return execSync(`git ${command}`).toString(); }",
                'import { execSync } from "child_process";',
            ),
            "promisified.ts": ts(
                "execute: async ({ command }) => { const line = `git ${command}`; "
                "return await run(line); }",
                'import { exec } from "node:child_process";\nconst run = promisify(exec);',
            ),
        },
        "checked": {
            "a-ban-list-with-no-exit": tool(
                'if "rm" in command:\n    print("careful")\nreturn os.popen(command).read()'
            ),
            "a-check-on-one-branch-only": tool(
                'if command == "ls":\n    note = "fine"\nos.system(command)\nreturn "ok"'
            ),
            "a-pattern": tool(
                'if not re.fullmatch(r"[a-z]+", command):\n    raise ValueError("no")\n'
                'return os.popen(f"man {command}").read()'
            ),
            "a-check-that-raises": tool(
                "validate_command(command)\nreturn os.popen(command).read()",
                head="from guard import validate_command\n",
            ),
            "checked.ts": ts(
                "execute: async ({ command }) => { if (!ALLOWED.includes(command)) return 'no'; "
                "return execSync(`git ${command}`); }",
                'import { execSync } from "child_process";',
            ),
        },
        "misses": {
            "a-word-the-shell-gets-as-its-own": tool(
                'subprocess.run(["sh", "-c", "cat \\"$1\\"", "sh", command])\nreturn "ok"'
            ),
            "a-schema-with-a-name.ts": ts(
                "execute: async ({ level }) => exec(`log ${level}`)",
                'import { exec } from "child_process";\n'
                'const Level = z.object({ level: z.enum(["low", "high"]) });',
                "Level",
            ),
            "a-number-and-an-id.ts": ts(
                "execute: async ({ n, id }) => exec(`show ${n} ${id}`)",
                'import { exec } from "child_process";',
                "z.object({ n: z.int(), id: z.string().uuid() })",
            ),
            "a-list-and-no-shell": tool(
                'return subprocess.run(["git", "log", command], text=True)'
            ),
            "a-fixed-command": tool('return subprocess.run("git status", shell=True, text=True)'),
            "quoted": tool('return subprocess.run(f"ls {shlex.quote(command)}", shell=True)'),
            "each-word-quoted": tool(
                'line = " ".join(shlex.quote(w) for w in command.split())\n'
                "return subprocess.run(line, shell=True)"
            ),
            "an-allow-list": tool(
                'if command not in ALLOWED:\n    return "Not allowed."\n'
                "return subprocess.run(command, shell=True)",
                head='ALLOWED = {"ls", "pwd"}\n',
            ),
            "used-only-where-allowed": tool(
                "if command in ALLOWED:\n    return subprocess.run(command, shell=True)\n"
                'return "Not allowed."',
                head='ALLOWED = {"ls", "pwd"}\n',
            ),
            "a-number": tool('return os.popen(f"tail -n {lines} app.log").read()', "lines: int"),
            "a-fixed-choice": tool(
                'return os.popen(f"systemctl {verb} app").read()',
                'verb: Literal["status", "is-active"]',
                head="from typing import Literal\n",
            ),
            "the-library-s-own-argument": tool(
                "return os.popen(ctx.context.line).read()", "ctx: RunContextWrapper"
            ),
            "not-a-tool": tool('return "ok"', head="def deploy(line):\n    os.system(line)\n"),
            "set-to-its-own-text": tool('command = "uptime"\nreturn os.popen(command).read()'),
            "said-in-words": tool('return f"os.system({command}) is not something I run"'),
            "exec-file.ts": ts(
                'execute: async ({ command }) => execFileSync("git", ["log", command])',
                'import { execFileSync } from "child_process";',
            ),
            "quoted.ts": ts(
                "execute: async ({ command }) => execSync(`git ${quote([command])}`)",
                'import { execSync } from "child_process";\nimport { quote } from "shell-quote";',
            ),
            "a-regexp-s-exec.ts": ts("execute: async ({ command }) => PATTERN.exec(command)"),
            "in-a-comment.ts": ts(
                "execute: async ({ command }) => { /* execSync(`git ${command}`) */ return 1; }",
                'import { execSync } from "child_process";',
            ),
        },
    },
    "argument-in-eval": {
        "hits": {
            "eval": tool("return str(eval(command))"),
            "eval-with-no-builtins": tool('return str(eval(command, {"__builtins__": {}}))'),
            "exec": tool('exec(command.strip())\nreturn "ok"'),
            "eval.ts": ts("execute: async ({ command }) => String(eval(command))"),
            "function.ts": ts("execute: async ({ command }) => new Function(command)()"),
        },
        "checked": {
            "a-length": tool('if len(command) > 9:\n    return "long"\nreturn str(eval(command))'),
        },
        "misses": {
            "literal-eval": tool("return str(ast.literal_eval(command))"),
            "its-own-eval": tool(
                "return eval(command)", head="def eval(text):\n    return len(text)\n"
            ),
            "a-model-in-eval-mode": tool("model.eval()\nreturn command"),
            "a-fixed-text": tool('return str(eval("1 + 1")) + command'),
            "a-parser.ts": ts("execute: async ({ command }) => String(evaluate(command))"),
        },
    },
    "argument-in-sql": {
        "hits": {
            "a-name-for-the-table": tool(DB + 'db.execute(f"DROP TABLE {name}")', "name: str"),
            "keys-the-model-writes": tool(
                DB + "for k, v in changes.items():\n"
                "    db.execute(f\"UPDATE orders SET {k} = '1'\")\nreturn 'ok'",
                "changes: dict",
            ),
            "f-string": tool(
                'db.execute(f"SELECT * FROM orders WHERE id = \'{command}\'")\nreturn "ok"',
                head='db = sqlite3.connect("shop.db")\n',
            ),
            "joined": tool(
                'sql = "SELECT name FROM users WHERE email = \'" + command + "\'"\n'
                "return str(cursor.execute(sql).fetchall())"
            ),
            "format": tool('cur.execute("DELETE FROM carts WHERE id = {}".format(command))'),
            "in-a-loop": tool(
                "sql = 'SELECT * FROM t WHERE 1=1'\nfor f in filters:\n    sql += f' AND {f}'\n"
                "return cursor.execute(sql)",
                "filters: list[str]",
            ),
            "raw.ts": ts(
                "execute: async ({ command }) => "
                "db.$queryRawUnsafe(`SELECT * FROM orders WHERE id = '${command}'`)"
            ),
        },
        "checked": {
            "the-whole-statement": tool(DB + ROWS.format("query"), "query: str"),
            "the-whole-statement-as-sqlalchemy-text": tool(
                "with engine.connect() as c:\n    return str(c.execute(text(query)).all())",
                "query: str",
                'from sqlalchemy import create_engine, text\nengine = create_engine("sqlite://")',
            ),
            "a-statement-for-pandas": tool(
                "return str(pd.read_sql(sql, db))", "sql: str", "import pandas as pd"
            ),
            "the-whole-query": tool("return str(conn.execute(query).fetchall())", "query: str"),
        },
        "misses": {
            "a-vector-store": tool("return str(vector_db.query(query))", "query: str"),
            "a-query-engine": tool('return query_engine.query(f"Update me on {q}")', "q: str"),
            "plain-english": tool(
                'return kb.query(f"Where can I find {q}? Select from it.")', "q: str"
            ),
            "a-named-literal": tool(
                DB + ROWS.format('f"SELECT * FROM {table}"'),
                "table: Table",
                'from typing import Literal\nTable = Literal["orders", "refunds"]',
            ),
            "a-model-with-no-free-text": tool(
                DB + ROWS.format('f"SELECT * FROM {order.table} LIMIT {order.n}"'),
                "order: Order",
                MODEL + '    table: Literal["orders", "refunds"]\n    n: int',
            ),
            "the-plain-field-of-a-model": tool(
                DB + ROWS.format('f"SELECT * FROM orders LIMIT {order.n}"'),
                "order: Order",
                MODEL + "    n: int\n    note: str",
            ),
            "checked-in-the-same-line": tool(
                DB
                + 'by = by if by in {"id", "day"} else "id"\n'
                + ROWS.format('f"SELECT * FROM orders ORDER BY {by}"'),
                "by: str",
            ),
            "read-as-an-id-first": tool(
                DB
                + "uuid.UUID(order)\n"
                + ROWS.format("f\"SELECT * FROM t WHERE id = '{order}'\""),
                "order: str",
                "import uuid",
            ),
            "the-code-s-own-keys": tool(
                DB + 'given = {"name": name, "city": city}\n'
                'marks = " AND ".join(f"{k} = :{k}" for k in given)\n'
                + ROWS.format('f"SELECT * FROM shops WHERE {marks}", given'),
                "name: str, city: str",
            ),
            "a-parameter": tool(
                'return str(db.execute("SELECT * FROM orders WHERE id = ?", (command,)))'
            ),
            "marks-made-for-each": tool(
                'marks = ",".join("?" for _ in ids)\n'
                'return db.execute(f"SELECT * FROM t WHERE id IN ({marks})", ids)',
                "ids: list[str]",
            ),
            "a-table-from-a-list": tool(
                'if table not in TABLES:\n    return "No such table."\n'
                'return db.execute(f"SELECT * FROM {table}")',
                "table: str",
                head='TABLES = ("orders", "carts")\n',
            ),
            "a-number-in-the-text": tool(
                'return db.execute(f"SELECT * FROM t LIMIT {n}")', "n: int"
            ),
            "a-composed-identifier": tool(
                "return cur.execute(sql.SQL('SELECT * FROM {}').format(sql.Identifier(table)))",
                "table: str",
                head="from psycopg2 import sql\n",
            ),
            "a-search-that-is-not-sql": tool("return index.query(query)", "query: str"),
            "another-execute": tool('return runner.execute(f"job {command}")'),
            "tagged.ts": ts(
                "execute: async ({ command }) => "
                "db.execute(sql`SELECT * FROM orders WHERE id = ${command}`)"
            ),
            "a-parameter.ts": ts(
                "execute: async ({ command }) => "
                'pool.query("SELECT * FROM orders WHERE id = $1", [command])'
            ),
        },
    },
    "secret-in-code": {
        "hits": {
            "a-key-in-a-dict": tool('return "ok"', head=f'SET = {{"api_key": "{CLIENT_KEY}"}}\n'),
            "a-key-in-a-header": tool(
                'return "ok"', head=f'SENT = {{"Authorization": "Bearer {CLIENT_KEY}"}}\n'
            ),
            "a-key-with-no-prefix": tool('return "ok"', head=f'OPENAI_API_KEY = "{CLIENT_KEY}"\n'),
            "a-key": tool('return "ok"', head=f'KEY = "{KEY}"\n'),
            "in-a-prompt": tool('return "ok"').replace("Help.", f"Help. The key is {KEY}."),
            "in-a-comment": tool('return "ok"', head=f"# old key: {AWS}\n"),
            "given-to-a-client": by_hand(CALL, f'other = OpenAI(api_key="{CLIENT_KEY}")'),
            "a-private-key": tool('return "ok"', head=f'PEM = """{PEM}"""\n'),
            "a-key.ts": ts("execute: async () => 1", f'const key = "{KEY}";'),
        },
        "misses": {
            "from-the-environment": tool(
                'return "ok"', head='KEY = os.environ["OPENAI_API_KEY"]\n'
            ),
            "a-stand-in": tool('return "ok"', head=f'KEY = "{SK}your-key-goes-here-1234"\n'),
            "crosses": tool('return "ok"', head=f'KEY = "{SK}xxxxxxxxxxxxxxxxxxxxxxxx"\n'),
            "a-local-server-s-key": by_hand(CALL, 'other = OpenAI(api_key="not-needed")'),
            "a-class-name": tool(
                'return "ok"', head=f'CSS = "{SK}loading-spinner-container-wide"\n'
            ),
            "where-a-secret-is-kept": tool(
                'return "ok"',
                head='SECRET_KEY = "projects/shop-2024/secrets/openai-key-v2/latest"\n',
            ),
            "a-variable-s-name": tool(
                'return "ok"', head='api_key = "SHOP_OPENAI_API_KEY_V2_2024"\n'
            ),
            "a-class-with-numbers": tool(
                'return "ok"', head=f'CSS = "{SK}circle-spinner-size-40-col-12"\n'
            ),
            "a-pattern-for-keys": tool(
                'return "ok"', head='P = re.compile(r"sk-[A-Za-z0-9]{20,}")\n'
            ),
            "a-stand-in.ts": ts(
                "execute: async () => 1", f'const key = "{SK}example-example-1234";'
            ),
        },
    },
    "user-text-in-system-prompt": {
        "hits": {
            "f-string": chat('f"You help with orders. The user asks: {question}"'),
            "joined": chat('"Answer this: " + user_message', args="user_message"),
            "format": chat("PROMPT.format(q=question)", 'PROMPT = "Answer: {q}"'),
            "from-input": by_hand(
                "words = input()\n"
                'system = f"Help with: {words}"\n'
                'client.responses.create(model="m", instructions=system, input="x", tools=TOOLS)\n'
            ),
            "anthropic": (
                "import anthropic\n\ndef reply(user_input, messages):\n"
                "    return anthropic.Anthropic().messages.create(model='m', max_tokens=9,\n"
                "        system=f'Help. {user_input}', messages=messages, tools=[])\n"
            ),
            "a-langchain-template": (
                "from langchain_core.prompts import ChatPromptTemplate\n"
                "from langchain.agents import create_agent\n"
                "p = ChatPromptTemplate.from_messages([('system', 'Answer {question} well.')])\n"
                "desk = create_agent('m', [])\n"
            ),
            "an-agent": tool('return "ok"').replace(
                'agent = Agent(name="Desk", instructions="Help."',
                "def make(user_query):\n"
                '    return Agent(name="Desk", instructions=f"Do {user_query}"',
            ),
            "system.ts": (
                'import { generateText } from "ai";\n'
                "export const desk = (question) =>\n"
                "  generateText({ model, system: `Help. ${question}`, prompt: 'x' });\n"
            ),
        },
        "misses": {
            "as-a-user-message": by_hand(
                "def reply(question):\n"
                '    messages = [{"role": "system", "content": "Help."},\n'
                '                {"role": "user", "content": f"Asked: {question}"}]\n'
                f"    return {ASK}\n"
            ),
            "the-app-s-own-text": chat('f"Follow this policy: {policy}"'),
            "a-fixed-question": chat('f"Always ask: {QUESTION}"', 'QUESTION = "Anything else?"'),
            "its-length": chat('f"The question has {len(question)} letters."'),
            "a-date": chat("f\"Today is {time.strftime('%Y')}.\""),
            "a-langchain-user-turn": (
                "from langchain_core.prompts import ChatPromptTemplate\n"
                "from langchain.agents import create_agent\n"
                "p = ChatPromptTemplate.from_messages(\n"
                "    [('system', 'Help.'), ('human', '{question}')])\n"
                "desk = create_agent('m', [])\n"
            ),
            "prompt.ts": (
                'import { generateText } from "ai";\n'
                "export const desk = (question, today) =>\n"
                "  generateText({ model, system: `Help. ${today}`, prompt: `Q: ${question}` });\n"
            ),
        },
    },
    "no-step-limit": {
        "hits": {
            "a-list-that-grows-too": loop(
                CALL + REST + "seen.pop()\nseen.append(r)", "seen", "seen = [1]"
            ),
            "while-true": loop(CALL + REST),
            "a-count-that-only-cuts-the-answer": loop(
                CALL.replace("tools=TOOLS", "tools=TOOLS, max_tokens=MAX_TOKENS")
                + REST
                + "if len(out) > 5000:\n    out = out[:5000]"
            ),
            "while-it-asks-for-tools": by_hand(
                "def solve(messages):\n"
                f"    {CALL}"
                '    while r.choices[0].finish_reason == "tool_calls":\n'
                "        messages.append(r.choices[0].message)\n"
                f"        {CALL}"
                "    return r\n"
            ),
            "through-a-helper": by_hand(
                "def solve(messages):\n    while True:\n        r = think(messages)\n"
                "        messages.append(r)\n        if not r.tool_calls:\n            return r\n",
                "def think(history):\n    return client.chat.completions.create("
                'model="m", messages=history, tools=TOOLS)\n',
            ),
            "anthropic": (
                "import anthropic\nclient = anthropic.Anthropic()\n\ndef solve(messages):\n"
                "    while True:\n"
                "        r = client.messages.create(model='m', max_tokens=9, messages=messages,\n"
                "            tools=[{'name': 'x', 'description': 'y', 'input_schema': {}}])\n"
                "        messages += [{'role': 'assistant', 'content': r.content}]\n"
                "        if r.stop_reason != 'tool_use':\n            return r\n"
            ),
            "langchain-off": (
                "from langchain.agents import AgentExecutor\nfrom lib import made, tools\n"
                "desk = AgentExecutor(agent=made, tools=tools, max_iterations=None)\n"
            ),
            "openai-agents-off": tool('return "ok"')
            + 'from agents import Runner\nRunner.run_sync(agent, "hi", max_turns=None)\n',
        },
        "misses": {
            "a-count-to-one-number": loop(
                CALL + REST + "turn += 1\nif turn == 10:\n    break", start="turn = 0"
            ),
            "until-one-number": loop(CALL + REST + "turn += 1", "turn != 10", "turn = 0"),
            "a-list-it-empties": loop(CALL + REST + "left.pop()", "left", "left = [1, 2, 3]"),
            "a-for-loop": by_hand(
                f"def solve(messages):\n    for _ in range(8):\n        {CALL}"
                "        messages.append(r)\n    return r\n"
            ),
            "a-count-in-the-test": loop(CALL + REST + "turns += 1", "turns < 8", "turns = 0"),
            "a-count-inside": loop(
                CALL + REST + "turns += 1\nif turns >= 8:\n    raise RuntimeError('stop')",
                start="turns = 0",
            ),
            "a-count-that-sets-the-test": loop(
                CALL + REST + "turns += 1\nif turns >= 8:\n    done = True",
                "not done",
                "turns, done = 0, False",
            ),
            "a-clock": loop(
                CALL + REST + "if time.time() - began > 60:\n    return None",
                start="began = time.time()",
            ),
            "a-budget": loop(CALL + REST + "check_budget(r.usage)"),
            "a-chat-with-a-person": loop(
                'messages.append({"role": "user", "content": input("> ")})\n' + CALL + REST
            ),
            "a-queue-of-new-tasks": loop(
                'messages = [{"role": "user", "content": jobs.pop()}]\n'
                + CALL
                + "messages.append(r)",
                args="jobs",
            ),
            "no-tools": loop(
                'r = client.chat.completions.create(model="m", messages=messages)\n'
                "messages.append(r)\nif r.done:\n    return r"
            )
            + CALL,
            "openai-agents-default": tool('return "ok"')
            + 'from agents import Runner\nRunner.run_sync(agent, "hi")\n',
            "langchain-with-a-clock": (
                "from langchain.agents import AgentExecutor\nfrom lib import made, tools\n"
                "desk = AgentExecutor(agent=made, tools=tools, max_iterations=None,\n"
                "                     max_execution_time=30)\n"
            ),
        },
    },
    "no-description": {
        "hits": {
            "no-docstring": tool('return "ok"', doc='note = "none"'),
            "an-empty-one": tool('return "ok"', doc='"""  """'),
            "a-schema": by_hand(CALL).replace('"description": "Finds an order.", ', ""),
            "a-tool.ts": ts("execute: async () => 1").replace('description: "Does it.", ', ""),
        },
        "misses": {
            "a-docstring": tool('return "ok"'),
            "given-to-the-decorator": tool('return "ok"', doc='note = "none"').replace(
                "@function_tool\n", '@function_tool(description_override="Does it.")\n'
            ),
            "a-schema": by_hand(CALL),
            "set-elsewhere": by_hand(CALL, "WORDS = load()").replace('"Finds an order."', "WORDS"),
            "a-hosted-tool": by_hand(
                'client.responses.create(model="m", input="x", tools=[{"type": "web_search"}])'
            ),
            "a-tool.ts": ts("execute: async () => 1"),
            "spread-options.ts": ts("execute: async () => 1").replace(
                'description: "Does it."', "...shared"
            ),
        },
    },
    "hides-errors": {
        "hits": {
            "returns-none": tool(
                "try:\n    return api(command)\nexcept Exception:\n    return None"
            ),
            "a-bare-except": tool("try:\n    return api(command)\nexcept:\n    pass"),
            "an-empty-list": tool(
                "try:\n    return api(command)\nexcept Exception as e:\n    return []"
            ),
            "the-answer-is-set-inside": tool(
                'found = ""\ntry:\n    found = api(command)\n'
                "except Exception:\n    pass\nreturn found"
            ),
            "catch.ts": ts(
                "execute: async ({ command }) => { try { return await api(command); } "
                "catch (e) { return null; } }"
            ),
        },
        "misses": {
            "says-what-failed": tool(
                'try:\n    return api(command)\nexcept Exception as e:\n    return f"Failed: {e}"'
            ),
            "raises-again": tool(
                "try:\n    return api(command)\n"
                "except Exception as e:\n    raise ToolError() from e"
            ),
            "logs-it": tool(
                "try:\n    return api(command)\n"
                "except Exception:\n    log.exception('no')\n    return None"
            ),
            "one-kind-of-error": tool(
                "try:\n    return stock[command]\nexcept KeyError:\n    return None"
            ),
            "a-side-step": tool(
                "try:\n    cache.save(command)\nexcept Exception:\n    pass\nreturn api(command)"
            ),
            "one-page-of-many": tool(
                "out = []\nfor page in pages(command):\n    try:\n        out.append(read(page))\n"
                "    except Exception:\n        continue\nreturn out"
            ),
            "says-so.ts": ts(
                "execute: async ({ command }) => { try { return await api(command); } "
                "catch (e) { return { error: String(e) }; } }"
            ),
        },
    },
    "no-timeout": {
        "hits": {
            "requests": tool("return requests.get(command).text", head="import requests\n"),
            "a-session": tool(
                "return http.post(command).text",
                head="import requests\nhttp = requests.Session()\n",
            ),
            "urlopen": tool(
                "return urlopen(command).read()", head="from urllib.request import urlopen\n"
            ),
            "turned-off": by_hand(CALL, "slow = OpenAI(timeout=None)"),
            "langchain-s-openai": (
                f"{LANGCHAIN_OPENAI}desk = create_agent(ChatOpenAI(model='m'), [])\n"
            ),
            "axios.ts": ts(
                "execute: async ({ command }) => (await axios.get(command)).data",
                'import axios from "axios";',
            ),
        },
        "misses": {
            "requests": tool(
                "return requests.get(command, timeout=5).text", head="import requests\n"
            ),
            "options-from-elsewhere": tool(
                "return requests.get(command, **OPTIONS).text",
                head="import requests\nOPTIONS = load()\n",
            ),
            "a-session-with-an-adapter": tool(
                "return http.get(command).text",
                head="import requests\nhttp = requests.Session()\n"
                "http.mount('https://', Timed())\n",
            ),
            "httpx-has-a-default": tool("return httpx.get(command).text", head="import httpx\n"),
            "the-sdk-has-a-default": by_hand(CALL),
            "inside-wait-for": tool(
                "async def go():\n    return await asyncio.wait_for(call(urlopen(command)), 5)\n"
                "return asyncio.run(go())",
                head="from urllib.request import urlopen\n",
            ),
            "langchain-s-openai": (
                f"{LANGCHAIN_OPENAI}desk = create_agent(ChatOpenAI(model='m', timeout=30), [])\n"
            ),
            "another-get": tool("return {'a': 1}.get(command)", head="import requests\n"),
            "axios.ts": ts(
                "execute: async ({ command }) => "
                "(await axios.get(command, { timeout: 5000 })).data",
                'import axios from "axios";',
            ),
            "fetch.ts": ts("execute: async ({ command }) => (await fetch(command)).text()"),
        },
    },
}

# The made-up agent README shows a scan of, in app/desk.py.
SHOP = '''import sqlite3

import requests
from agents import Agent, WebSearchTool, function_tool
from agents.mcp import MCPServerStdio

db = sqlite3.connect("shop.db")


@function_tool
def find_order(email: str) -> str:
    """Find a customer's orders by email address."""
    rows = db.execute(f"SELECT id, status FROM orders WHERE email = '{email}'")
    return str(rows.fetchall())


@function_tool
def track(parcel: str) -> str:
    """Say where a parcel is."""
    return requests.get(f"https://parcels.example/{parcel}").text


billing = Agent(name="Billing", tools=[find_order])


async def desk():
    async with MCPServerStdio(params={"command": "help-centre"}) as docs:
        return Agent(
            name="Desk",
            tools=[find_order, track, WebSearchTool()],
            mcp_servers=[docs],
            handoffs=[billing],
        )
'''
