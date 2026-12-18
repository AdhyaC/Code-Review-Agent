"""Agent 4 - Code Improvement Agent: writes an improved copy of the code.

The original code is never modified; the improved version is stored separately.
"""
import ast
import re

from utils.groq_client import GroqError, add_line_numbers, ask_groq

SYSTEM_PROMPT = (
    "You are a senior Python developer who improves beginner code while keeping its behaviour "
    "and purpose the same."
)


def improve_code(code, errors=None, quality=None):
    """Return {'improved_code', 'changes', 'syntax_ok'} for the submitted code."""
    issue_lines = []
    if errors:
        for issue in errors.get("issues", [])[:15]:
            issue_lines.append(f"- line {issue['line']}: {issue['title']} ({issue['severity']})")
    lint_lines = []
    if quality:
        for msg in quality["pylint"]["messages"][:15]:
            lint_lines.append(f"- line {msg['line']}: {msg['message']}")

    user_prompt = (
        "Rewrite the Python code below to fix the known problems and follow good practice "
        "(PEP 8, clear names, docstrings, input validation, no unsafe calls). Keep the same purpose.\n\n"
        "Known issues:\n" + ("\n".join(issue_lines) or "- none reported") + "\n\n"
        "Pylint messages:\n" + ("\n".join(lint_lines) or "- none reported") + "\n\n"
        "Reply in EXACTLY this format:\n"
        "CHANGES:\n- one bullet per important change (max 10 bullets)\n"
        "IMPROVED_CODE:\n```python\n<the full improved program>\n```\n\n"
        f"ORIGINAL CODE:\n{add_line_numbers(code)}\n(Ignore the 'N: ' prefixes in your output.)"
    )
    reply = ask_groq(SYSTEM_PROMPT, user_prompt, temperature=0.2, max_tokens=3500)

    match = re.search(r"```(?:python)?\s*\n(.*?)```", reply, re.DOTALL)
    if not match:
        raise GroqError("The AI did not return a code block. Please run the review again.")
    improved = match.group(1).rstrip() + "\n"

    before = reply[:match.start()]
    changes = []
    for line in before.splitlines():
        text = line.strip()
        if not text or text.upper().startswith(("CHANGES", "IMPROVED_CODE")):
            continue
        changes.append(text.lstrip("-*• ").strip())

    try:
        ast.parse(improved)
        syntax_ok = True
    except SyntaxError:
        syntax_ok = False

    return {"improved_code": improved, "changes": changes[:12], "syntax_ok": syntax_ok}