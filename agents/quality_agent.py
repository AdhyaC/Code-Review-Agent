"""Agent 3 - Code Quality Agent: Pylint + Groq produce a score out of 100."""
import json
import os
import subprocess
import sys
import tempfile

from utils.groq_client import add_line_numbers, ask_groq_json

SYSTEM_PROMPT = (
    "You are a strict but kind Python code reviewer who explains quality to beginners."
)

JSON_SCHEMA = (
    '{"readability": 0-100, "naming": 0-100, "maintainability": 0-100, "practices": 0-100, '
    '"overall_score": 0-100, "explanation": "3-4 sentences explaining the score", '
    '"suggestions": ["specific improvement", "..."]}'
)


def _to_score(value, default=50):
    """Convert anything to an int between 0 and 100."""
    try:
        return max(0, min(100, int(round(float(value)))))
    except (TypeError, ValueError):
        return default


def run_pylint(code):
    """Run Pylint on the code (static analysis only - the code is NOT executed)."""
    empty = {"ok": False, "error": "", "messages": [], "score": None}
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "submitted_code.py")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(code)
        try:
            proc = subprocess.run(
                [sys.executable, "-m", "pylint", "--output-format=json2", path],
                capture_output=True, text=True, timeout=90,
            )
        except (subprocess.TimeoutExpired, OSError) as exc:
            empty["error"] = f"Pylint could not run: {exc}"
            return empty
    try:
        data = json.loads(proc.stdout)
    except json.JSONDecodeError:
        empty["error"] = proc.stderr.strip()[:300] or "Pylint produced no output (is it installed?)."
        return empty

    messages = [
        {
            "type": m.get("type", ""),
            "id": m.get("messageId", ""),
            "symbol": m.get("symbol", ""),
            "message": m.get("message", ""),
            "line": m.get("line"),
        }
        for m in data.get("messages", [])
    ]
    score = (data.get("statistics") or {}).get("score")
    return {
        "ok": True,
        "error": "",
        "messages": messages,
        "score": round(max(0.0, float(score)), 2) if score is not None else None,
    }


def analyze_quality(code):
    """Combine the Pylint result and an AI review into one score out of 100."""
    pylint_result = run_pylint(code)
    top = pylint_result["messages"][:25]
    lint_text = "\n".join(f"line {m['line']}: {m['id']} {m['message']}" for m in top) or "No Pylint messages."
    score_text = f"{pylint_result['score']}/10" if pylint_result["score"] is not None else "not available"

    user_prompt = (
        "Evaluate this Python code for readability, naming conventions, maintainability and "
        "coding practices. Give each a score from 0 to 100, then an overall_score from 0 to 100.\n"
        f"Pylint score: {score_text}\nPylint messages:\n{lint_text}\n"
        f"Return JSON exactly in this shape: {JSON_SCHEMA}\n\n"
        f"CODE:\n{add_line_numbers(code)}"
    )
    data = ask_groq_json(SYSTEM_PROMPT, user_prompt, max_tokens=1800)
    ai_score = _to_score(data.get("overall_score"))

    if pylint_result["ok"] and pylint_result["score"] is not None:
        final_score = round(0.5 * pylint_result["score"] * 10 + 0.5 * ai_score)
        formula = "Final score = 50% Pylint score (x10) + 50% AI review score"
    else:
        final_score = ai_score
        formula = "Final score = AI review score only (Pylint was unavailable)"

    suggestions = data.get("suggestions", [])
    return {
        "final_score": max(0, min(100, final_score)),
        "formula": formula,
        "ai_score": ai_score,
        "breakdown": {
            "Readability": _to_score(data.get("readability")),
            "Naming": _to_score(data.get("naming")),
            "Maintainability": _to_score(data.get("maintainability")),
            "Coding practices": _to_score(data.get("practices")),
        },
        "explanation": str(data.get("explanation", "")),
        "suggestions": [str(s) for s in suggestions] if isinstance(suggestions, list) else [],
        "pylint": pylint_result,
    }