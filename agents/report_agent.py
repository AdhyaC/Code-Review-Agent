"""Agent 6 - Report Generation Agent: Bandit security scan, summary and PDF."""
import json
import os
import subprocess
import sys
import tempfile

from utils.groq_client import GroqError, ask_groq
from utils.pdf_generator import generate_pdf

SYSTEM_PROMPT = "You write short, clear executive summaries of code reviews for students."
SEVERITY_ORDER = {"HIGH": 0, "MEDIUM": 1, "LOW": 2}


def run_bandit(code):
    """Run Bandit (static security analysis - the code is NOT executed)."""
    failed = {"ok": False, "error": "", "findings": []}
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "submitted_code.py")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(code)
        try:
            proc = subprocess.run(
                [sys.executable, "-m", "bandit", "-f", "json", "-q", path],
                capture_output=True, text=True, timeout=60,
            )
        except (subprocess.TimeoutExpired, OSError) as exc:
            failed["error"] = f"Bandit could not run: {exc}"
            return failed
    try:
        data = json.loads(proc.stdout)
    except json.JSONDecodeError:
        failed["error"] = proc.stderr.strip()[:300] or "Bandit produced no output (is it installed?)."
        return failed

    findings = [
        {
            "severity": str(r.get("issue_severity", "LOW")).upper(),
            "confidence": str(r.get("issue_confidence", "LOW")).upper(),
            "text": r.get("issue_text", ""),
            "line": r.get("line_number"),
            "test_id": r.get("test_id", ""),
            "test_name": r.get("test_name", ""),
        }
        for r in data.get("results", [])
    ]
    findings.sort(key=lambda f: SEVERITY_ORDER.get(f["severity"], 3))
    return {"ok": True, "error": "", "findings": findings}


def count_issues(review):
    """Total issues = AI-detected issues + Pylint messages + Bandit findings."""
    ai_issues = len((review.get("errors") or {}).get("issues", []))
    lint = len((((review.get("quality") or {}).get("pylint")) or {}).get("messages", []))
    security = len((((review.get("report") or {}).get("bandit")) or {}).get("findings", []))
    return ai_issues + lint + security


def _make_summary(review, issue_count, bandit):
    """Ask Groq for a short summary; fall back to a plain sentence if that fails."""
    quality = review.get("quality")
    score = quality["final_score"] if quality else "n/a"
    tests = (review.get("tests") or {}).get("total", 0)
    prompt = (
        f"Write a 3-4 sentence summary of this code review. File: {review['filename']}. "
        f"Quality score: {score}/100. Total issues: {issue_count}. "
        f"Bandit security findings: {len(bandit['findings'])}. Test cases generated (not executed): {tests}. "
        f"Review notes: {(review.get('errors') or {}).get('summary', '')} "
        f"{(quality or {}).get('explanation', '')}\n"
        "Plain text only. Mention the biggest risks and the next step."
    )
    try:
        return ask_groq(SYSTEM_PROMPT, prompt, max_tokens=400)
    except GroqError:
        return (
            f"Review of {review['filename']}: quality score {score}/100, {issue_count} issue(s) "
            f"found, {len(bandit['findings'])} Bandit security finding(s), {tests} generated test case(s)."
        )


def run_report_agent(review):
    """Run Bandit, write the summary and build the PDF. Returns the report dict."""
    bandit = run_bandit(review["code"])
    temp = dict(review)
    temp["report"] = {"bandit": bandit}
    issue_count = count_issues(temp)

    report = {
        "bandit": bandit,
        "issue_count": issue_count,
        "summary": _make_summary(review, issue_count, bandit),
    }
    temp["report"] = report
    report["pdf_bytes"] = generate_pdf(temp)
    return report


def rebuild_pdf(review):
    """Regenerate the PDF from a stored review (used by the PDF Report page)."""
    return generate_pdf(review)