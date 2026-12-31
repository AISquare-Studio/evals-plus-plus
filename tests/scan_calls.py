"""One made-up tool for each call in the scan's tables, kept as text: nothing here is imported or
run.

CALLS and JS_CALLS are keyed as the tables are: the table's name, the library, the call. A test
holds the two sets of keys against the tables in the engine, so a call added there needs its code
here, and README.md needs its row.
"""

from __future__ import annotations

from scan_fixtures import tool, ts

LINE = 'f"ls {command}"'
SHELL = '["bash", "-c", command]'
ROWS = "f\"SELECT * FROM orders WHERE id = '{command}'\""

# How each library's object is made, and the name the call is made on.
_CURSOR = "import {0}\ncur = {0}.connect('x').cursor()\n"
DATABASES = {
    **{
        name: (_CURSOR.format(name), "cur")
        for name in (
            "sqlite3",
            "psycopg",
            "psycopg2",
            "pymysql",
            "MySQLdb",
            "pyodbc",
            "oracledb",
            "pymssql",
            "databricks",
        )
    },
    "aiosqlite": ("import aiosqlite\ndb = aiosqlite.connect('x')\n", "db"),
    "mysql": ("import mysql.connector\ncur = mysql.connector.connect().cursor()\n", "cur"),
    "trino": ("from trino.dbapi import connect\ncur = connect().cursor()\n", "cur"),
    "django.db": ("from django.db import connection\ncur = connection.cursor()\n", "cur"),
    "asyncpg": ("import asyncpg\nconn = asyncpg.connect('x')\n", "conn"),
    "databases": ("from databases import Database\ndb = Database('x')\n", "db"),
    "duckdb": ("import duckdb\ndb = duckdb.connect('x')\n", "db"),
    "sqlalchemy": (
        "import sqlalchemy\nengine = sqlalchemy.create_engine('x')\nconn = engine.connect()\n",
        "conn",
    ),
    "sqlmodel": ("import sqlmodel\nconn = sqlmodel.Session(engine)\n", "conn"),
    "pandas": ("import pandas\n", "pandas"),
    "polars": ("import polars\n", "polars"),
    "google.cloud.bigquery": ("from google.cloud import bigquery\nc = bigquery.Client()\n", "c"),
    "snowflake": (_CURSOR.format("snowflake.connector"), "cur"),
    "clickhouse_connect": (
        "import clickhouse_connect\nc = clickhouse_connect.get_client(host='x')\n",
        "c",
    ),
    "databricks": ("from databricks import sql\ncur = sql.connect().cursor()\n", "cur"),
    "pyspark": (
        "from pyspark.sql import SparkSession\nspark = SparkSession.builder.getOrCreate()\n",
        "spark",
    ),
    "boto3": ("import boto3\nathena = boto3.client('athena')\n", "athena"),
    "langchain_community.utilities": (
        "from langchain_community.utilities import SQLDatabase\ndb = SQLDatabase.from_uri('x')\n",
        "db",
    ),
}
_ON = {"text": {"sqlalchemy": "sqlalchemy", "sqlmodel": "sqlmodel"}}  # on the module itself


def _starts(library: str, name: str) -> str:
    if library == "subprocess":
        return f"return subprocess.{name}({SHELL})"
    if library == "asyncio":
        return f'return asyncio.{name}("sh", "-c", command)'
    if library == "docker":
        return f"return docker.from_env().containers.get('box').{name}({SHELL})"
    if library == "pty":
        return f"return pty.{name}({SHELL})"
    words = name.replace("spawn", "exec").startswith("execl")  # one by one, and not in a list
    given = '"/bin/sh", "sh", "-c", command' if words else '"/bin/sh", ["sh", "-c", command]'
    return f"return os.{name}({'os.P_WAIT, ' if name.startswith('spawn') else ''}{given})"


def calls(line: dict, with_shell: dict, starts: dict, code: dict, later: dict, sql: dict) -> dict:
    """A tool for each call in the tables of flow.py."""
    out = {}
    for library, names in line.items():
        for name in names:
            on, head = library, f"import {library}\n"
            if library == "fabric":
                on, head = "box", "from fabric import Connection\nbox = Connection('x')\n"
            out["LINE", library, name] = tool(f"return {on}.{name}({LINE})", head=head)
    for library, names in with_shell.items():
        for name in names:
            body = f"return {library}.{name}({LINE}, shell=True)"
            out["WITH_SHELL", library, name] = tool(body)
    for library, names in starts.items():
        for name in names:
            out["STARTS", library, name] = tool(_starts(library, name), head=f"import {library}\n")
    for library, names in code.items():
        for name in names:
            out["CODE", library, name] = tool(f"return {name}(command)")
    for library, names in later.items():
        for name in names:
            given = (
                "os.system, command" if name == "to_thread" else "target=os.system, args=(command,)"
            )
            out["LATER", library, name] = tool(
                f"return {library}.{name}({given})", head=f"import {library}\n"
            )
    for library, names in sql.items():
        head, on = DATABASES[library]
        for name in names:
            to = _ON.get(name, {}).get(library, on)
            key = "QueryString=" if library == "boto3" else ""
            out["DATABASE", library, name] = tool(f"return {to}.{name}({key}{ROWS})", head=head)
    return out


JS_LINE = "`ls ${command}`"
JS_SHELL = '"bash", ["-c", command]'
JS_ROWS = "`SELECT * FROM orders WHERE id = '${command}'`"
JS_DATABASES = {
    "pg": ('import { Pool } from "pg";\nconst db = new Pool();', "db"),
    "mysql": ('import mysql from "mysql";\nconst db = mysql.createConnection({});', "db"),
    "mysql2": ('import mysql from "mysql2/promise";\nconst db = mysql.createPool({});', "db"),
    "better-sqlite3": (
        'import Database from "better-sqlite3";\nconst db = new Database("x");',
        "db",
    ),
    "sqlite3": ('import sqlite3 from "sqlite3";\nconst db = new sqlite3.Database("x");', "db"),
    "postgres": ('import postgres from "postgres";\nconst sql = postgres("x");', "sql"),
    "knex": ('import knex from "knex";\nconst db = knex({});', "db"),
    "drizzle-orm": ('import { sql } from "drizzle-orm";', "sql"),
    "@prisma/client": (
        'import { PrismaClient } from "@prisma/client";\nconst db = new PrismaClient();',
        "db",
    ),
    "@neondatabase/serverless": (
        'import { Pool } from "@neondatabase/serverless";\nconst db = new Pool();',
        "db",
    ),
    "sequelize": ('import { Sequelize } from "sequelize";\nconst db = new Sequelize("x");', "db"),
}


def js_calls(line: dict, starts: dict, code: dict, sql: dict) -> dict:
    """A tool for each call in the tables of jsflow.py."""
    out = {}

    def add(table: str, library: str, name: str, call: str, head: str = "") -> None:
        out[table, library, name] = ts(f"execute: async ({{ command }}) => {call}", head)

    for library, names in line.items():
        for name in names:
            head = f'import {{ {name} }} from "{library}";'
            add("LINE", library, name, f"{name}({JS_LINE})", head)
    for library, names in starts.items():
        for name in names:
            head = f'import {{ {name} }} from "{library}";'
            add("STARTS", library, name, f"{name}({JS_SHELL})", head)
    for library, names in code.items():
        for name in names:
            made = f"new {name}" if name == "Function" else f"{library}.{name}".lstrip(".")
            add(
                "CODE",
                library,
                name,
                f"{made}(command)",
                f'import {library} from "{library}";' if library else "",
            )
    for library, names in sql.items():
        head, on = JS_DATABASES[library]
        for name in names:
            add("DATABASE", library, name, f"{on}.{name}({JS_ROWS})", head)
    return out
