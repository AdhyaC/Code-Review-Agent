"""Agent 2 - Error Detection Agent: syntax and logical errors (ast + Groq)."""
import ast

from utils.groq_client import add_line_numbers, ask_groq_json

SYSTEM_PROMPT = (
    "You are a friendly senior Python mentor reviewing code written by a beginner. "
    "Explain problems in simple language and always say how to fix them."
)

JSON_SCHEMA = (
    '{"summary": "2-3 sentence overview", '
    '"issues": [{"line": 12, "severity": "high|medium|low", '
    '"type": "Syntax Error|Logical Error|Runtime Risk|Bad Practice", '
    '"title": "short title", "explanation": "simple explanation", "fix": "how to fix it"}]}'
)


def find_syntax_error(code):
    """Use Python's parser to find a real syntax error (or None)."""
    try:
        ast.parse(code)
        return None
    except SyntaxError as exc:
        return {"line": exc.lineno, "message": exc.msg}


def detect_errors(code):
    """Return syntax status plus a list of AI-detected issues."""
    syntax = find_syntax_error(code)
    if syntax:
        hint = f"Python's parser FOUND a syntax error at line {syntax['line']}: {syntax['message']}."
    else:
        hint = "Python's parser found NO syntax errors."

    user_prompt = (
        "Review the Python code below for syntax errors, logical errors and runtime risks "
        "(e.g. index errors, division by zero, wrong conditions).\n"
        f"{hint}\n"
        "Each line starts with its line number like '12: '. Use those numbers in your answer.\n"
        "If there are no problems return an empty issues list. Do not invent problems.\n"
        f"Return JSON exactly in this shape: {JSON_SCHEMA}\n\n"
        f"CODE:\n{add_line_numbers(code)}"
    )
    data = ask_groq_json(SYSTEM_PROMPT, user_prompt, max_tokens=2500)

    issues = []
    for item in data.get("issues", []):
        if not isinstance(item, dict):
            continue
        severity = str(item.get("severity", "medium")).lower()
        issues.append({
            "line": item.get("line"),
            "severity": severity if severity in ("high", "medium", "low") else "medium",
            "type": str(item.get("type", "Issue")),
            "title": str(item.get("title", "Issue")),
            "explanation": str(item.get("explanation", "")),
            "fix": str(item.get("fix", "")),
        })

    return {
        "syntax_ok": syntax is None,
        "syntax_message": (
            "No syntax errors found by Python's parser."
            if syntax is None
            else f"Syntax error at line {syntax['line']}: {syntax['message']}"
        ),
        "summary": str(data.get("summary", "")),
        "issues": issues,
    }