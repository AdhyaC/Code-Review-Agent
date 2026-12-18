"""Agent 5 - Test Generation Agent: creates test cases but NEVER executes them.

Submitted code is untrusted, so it is never run on this machine. Every test is
therefore labelled 'Generated — Not Executed'. Expected outputs are predictions
made by reading the code, not real results.
"""
from utils.groq_client import add_line_numbers, ask_groq_json

STATUS = "Generated — Not Executed"

SYSTEM_PROMPT = "You are a careful QA engineer who writes clear test cases for beginners."

TEST_FIELDS = '{"name": "short name", "input": "exact input / function call", "expected_output": "predicted result", "explanation": "why this test matters"}'
JSON_SCHEMA = '{"normal": [' + TEST_FIELDS + '], "boundary": [' + TEST_FIELDS + '], "invalid": [' + TEST_FIELDS + ']}'


def _clean_tests(items):
    """Keep only well-formed tests and attach the honest status label."""
    tests = []
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict):
            continue
        tests.append({
            "name": str(item.get("name", "Test case")),
            "input": str(item.get("input", "")),
            "expected_output": str(item.get("expected_output", "")),
            "explanation": str(item.get("explanation", "")),
            "status": STATUS,
        })
    return tests


def generate_tests(code):
    """Return normal, boundary and invalid-input test cases (not executed)."""
    user_prompt = (
        "Write test cases for the Python code below. Create 2-4 NORMAL tests, 2-3 BOUNDARY tests "
        "(empty, zero, one item, very large) and 2-3 INVALID-INPUT tests (wrong types, None, bad values). "
        "Expected outputs are predictions from reading the code - do not claim they were run.\n"
        f"Return JSON exactly in this shape: {JSON_SCHEMA}\n\n"
        f"CODE:\n{add_line_numbers(code)}"
    )
    data = ask_groq_json(SYSTEM_PROMPT, user_prompt, max_tokens=2500)
    normal = _clean_tests(data.get("normal"))
    boundary = _clean_tests(data.get("boundary"))
    invalid = _clean_tests(data.get("invalid"))
    return {
        "status": STATUS,
        "normal": normal,
        "boundary": boundary,
        "invalid": invalid,
        "total": len(normal) + len(boundary) + len(invalid),
    }