"""Small repos holding another tool's evals, each built from that tool's documented minimal
example. Kept as text, not files, so this repo's own pytest never collects them."""

from __future__ import annotations

from pathlib import Path

# Each module-level line runs only if the file is imported or run: the finder must never do so.
TRIPWIRE = 'open("RAN", "w").write(__name__)\n'

# promptfoo's "Inline Tests" example (configuration/test-cases), with a prompt and a provider.
PROMPTFOO = {
    "promptfooconfig.yaml": """\
prompts:
  - 'Answer this question: {{question}}'
providers:
  - openai:gpt-4.1-mini
tests:
  - vars:
      question: 'What is the capital of France?'
    assert:
      - type: contains
        value: 'Paris'
""",
}

# DeepEval's getting-started `test_example.py`.
DEEPEVAL = {
    "test_example.py": TRIPWIRE
    + """\
from deepeval import assert_test
from deepeval.test_case import LLMTestCase, SingleTurnParams
from deepeval.metrics import GEval

def test_correctness():
    correctness_metric = GEval(
        name="Correctness",
        criteria="Determine if the 'actual output' is correct based on the 'expected output'.",
        evaluation_params=[SingleTurnParams.ACTUAL_OUTPUT, SingleTurnParams.EXPECTED_OUTPUT],
        threshold=0.5)
    test_case = LLMTestCase(
        input="I have a persistent cough and fever. Should I be worried?",
        actual_output="A persistent cough and fever could be a viral infection.",
        expected_output="A persistent cough and fever could indicate a range of illnesses.")
    assert_test(test_case, [correctness_metric])
""",
}

# pytest's parametrize example (how-to/parametrize), with the agent called inside it, the shape
# an LLM test takes in plain pytest.
PYTEST = {
    "agent.py": TRIPWIRE + "def reply(question):\n    return question\n",
    "tests/test_agent.py": TRIPWIRE
    + """\
import pytest
from agent import reply

@pytest.mark.parametrize("test_input,expected", [
    ("Where is order 1042?", "1042"), ("Return window?", "30 days"), ("Open on Sunday?", "10am")
])
def test_eval(test_input, expected):
    assert expected in reply(test_input)
""",
}

# LangSmith's pytest page, `tests/test_my_app.py`, with `generate_sql` as the page defines it.
LANGSMITH = {
    "tests/test_my_app.py": TRIPWIRE
    + """\
import openai
import pytest
from langsmith import wrappers
from langsmith import testing as t

oai_client = wrappers.wrap_openai(openai.OpenAI())

def generate_sql(user_query: str) -> str:
    result = oai_client.chat.completions.create(
        model="gpt-4o-mini",
        messages=[
            {"role": "system", "content": "Convert the user query to a SQL query."},
            {"role": "user", "content": user_query},
        ],
    )
    return result.choices[0].message.content

@pytest.mark.langsmith
def test_sql_generation_select_all() -> None:
    user_query = "Get all users from the customers table"
    t.log_inputs({"user_query": user_query})
    expected = "SELECT * FROM customers;"
    t.log_reference_outputs({"sql": expected})
    sql = generate_sql(user_query)
    t.log_outputs({"sql": sql})
    assert sql == expected
""",
}

# The same promptfoo example as a JSON config, which promptfoo also loads by default.
PROMPTFOO_JSON = {
    "promptfooconfig.json": """\
{
  "prompts": ["Answer this question: {{question}}"],
  "providers": ["openai:gpt-4.1-mini"],
  "tests": [
    {
      "vars": {"question": "What is the capital of France?"},
      "assert": [{"type": "contains", "value": "Paris"}]
    }
  ]
}
""",
}

# And as a JS config: code, so it is never run and its cases are not counted.
PROMPTFOO_JS = {
    "promptfooconfig.js": """\
module.exports = {
  prompts: ['Answer this question: {{question}}'],
  providers: ['openai:gpt-4.1-mini'],
  tests: [
    {
      vars: { question: 'What is the capital of France?' },
      assert: [{ type: 'contains', value: 'Paris' }],
    },
  ],
};
""",
}

# DeepEval's `evaluate()` example: a script, not a test file.
DEEPEVAL_SCRIPT = {
    "eval_agent.py": TRIPWIRE
    + """\
from deepeval import evaluate
from deepeval.test_case import LLMTestCase
from deepeval.metrics import AnswerRelevancyMetric

answer_relevancy_metric = AnswerRelevancyMetric(threshold=0.7)
test_case = LLMTestCase(
    input="What if these shoes don't fit?",
    actual_output="We offer a 30-day full refund at no extra cost.",
)
evaluate(test_cases=[test_case], metrics=[answer_relevancy_metric])
""",
}

# A repo with an app and plain unit tests: no model call, so no evals.
NONE = {
    "app.py": TRIPWIRE + "def add(a, b):\n    return a + b\n",
    "tests/test_app.py": TRIPWIRE
    + "from app import add\n\ndef test_add():\n    assert add(1, 2) == 3\n",
    "config.yaml": "name: app\nport: 8080\n",
}

TWO = {**PYTEST, **PROMPTFOO}

REPOS = {
    "promptfoo": PROMPTFOO,
    "promptfoo-json": PROMPTFOO_JSON,
    "promptfoo-js": PROMPTFOO_JS,
    "deepeval-script": DEEPEVAL_SCRIPT,
    "deepeval": DEEPEVAL,
    "pytest": PYTEST,
    "langsmith": LANGSMITH,
    "none": NONE,
    "two": TWO,
}


def build(folder: Path, files: dict[str, str]) -> Path:
    """Write `files` under `folder` and return it."""
    for name, text in files.items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    return folder
