"""AI Code Review Assistant - Streamlit front end.

app.py shows the user interface and calls the six agents one after another.
Results are kept only in st.session_state (no database).
"""
import datetime
import html
import time
from pathlib import Path

import streamlit as st

from agents.error_agent import detect_errors
from agents.improvement_agent import improve_code
from agents.quality_agent import analyze_quality
from agents.report_agent import count_issues, rebuild_pdf, run_report_agent
from agents.submission_agent import prepare_submission, read_uploaded_file
from agents.testing_agent import generate_tests
from utils.groq_client import get_model, is_configured

st.set_page_config(page_title="CodeReview AI", page_icon="🧠", layout="wide")

PAGES = ["Dashboard", "New Code Review", "Agent Activity", "Review Results", "PDF Report", "About Project"]

AGENTS = [
    ("Submission Agent", "📥", "Validates and prepares your code"),
    ("Error Detection Agent", "🐞", "Finds syntax and logical errors"),
    ("Code Quality Agent", "📏", "Pylint + AI quality score"),
    ("Code Improvement Agent", "✨", "Writes an improved version"),
    ("Test Generation Agent", "🧪", "Creates test cases (not executed)"),
    ("Report Generation Agent", "📄", "Bandit scan + PDF report"),
]

SAMPLE_CODE = '''import os
import pickle

password = "admin123"


def calculate_average(numbers):
    total = 0
    for n in numbers:
        total = total + n
    return total / len(numbers)


def find_max(lst):
    max = lst[0]
    for i in range(1, len(lst) + 1):
        if lst[i] > max:
            max = lst[i]
    return max


def run_command(user_input):
    os.system("echo " + user_input)


def load_data(path):
    f = open(path, "rb")
    data = pickle.load(f)
    return data


def calc(expr):
    return eval(expr)


print(calculate_average([10, 20, 30]))
print(find_max([3, 9, 2]))
'''

# ---------------------------------------------------------------- session state
if "history" not in st.session_state:
    st.session_state.history = []
if "page" not in st.session_state:
    st.session_state.page = "Dashboard"
if "goto" not in st.session_state:
    st.session_state.goto = None

# A button callback sets 'goto'; we apply it here BEFORE the sidebar radio is created.
if st.session_state.goto:
    st.session_state.page = st.session_state.goto
    st.session_state.goto = None


def go_to(page):
    """Button callback: remember which page to open on the next run."""
    st.session_state.goto = page


# ---------------------------------------------------------------- CSS + HTML helpers
css_file = Path(__file__).parent / "assets" / "style.css"
if css_file.exists():
    st.markdown(f"<style>{css_file.read_text(encoding='utf-8')}</style>", unsafe_allow_html=True)


def esc(value):
    """Escape text so it is safe to put inside HTML."""
    return html.escape(str(value if value is not None else ""))


def hero(title, subtitle):
    return f'<div class="hero"><h1>{esc(title)}</h1><p>{esc(subtitle)}</p></div>'


def notice(kind, text):
    """Show a styled success / warning / error / info message."""
    icons = {"success": "✅", "warning": "⚠️", "error": "❌", "info": "ℹ️"}
    st.markdown(f'<div class="notice notice-{kind}">{icons[kind]} {esc(text)}</div>', unsafe_allow_html=True)


def metric_card(label, value, icon, hint=""):
    return (f'<div class="metric-card"><div class="metric-icon">{icon}</div>'
            f'<div class="metric-label">{esc(label)}</div><div class="metric-value">{esc(value)}</div>'
            f'<div class="metric-hint">{esc(hint)}</div></div>')


def badge(text, kind):
    return f'<span class="badge badge-{kind}">{esc(text)}</span>'


def code_box(code, title=""):
    """Dark code viewer with line numbers (works in any Streamlit theme)."""
    rows = "\n".join(f'<span class="ln">{i}</span><span>{esc(line)}</span>'
                     for i, line in enumerate(code.split("\n"), start=1))
    head = f'<div class="code-title">{esc(title)}</div>' if title else ""
    return f'{head}<pre class="code-box">{rows}</pre>'


def agent_cards_html(statuses):
    labels = {"waiting": "Waiting", "running": "Running…", "done": "Completed", "failed": "Failed", "skipped": "Skipped"}
    cards = ""
    for name, icon, desc in AGENTS:
        s = statuses[name]
        took = f" · {s['seconds']}s" if s["seconds"] is not None else ""
        cards += (f'<div class="agent-card state-{s["state"]}"><div class="agent-top">'
                  f'<span class="agent-icon">{icon}</span><span class="agent-state">{labels[s["state"]]}</span></div>'
                  f'<div class="agent-name">{esc(name)}</div><div class="agent-desc">{esc(desc)}</div>'
                  f'<div class="agent-msg">{esc(s["message"])}{took}</div></div>')
    return f'<div class="agent-grid">{cards}</div>'


def new_statuses():
    return {name: {"state": "waiting", "message": "Waiting to start", "seconds": None} for name, _, _ in AGENTS}


# ---------------------------------------------------------------- review helpers
def quality_score(review):
    return review["quality"]["final_score"] if review.get("quality") else None


def pick_review(label="Select a review"):
    """Let the user choose a stored review. Returns None when there are none."""
    history = st.session_state.history
    if not history:
        notice("info", "No reviews yet. Open 'New Code Review' to analyse some code.")
        st.button("➕ Start a review", on_click=go_to, args=("New Code Review",))
        return None
    labels = [f"#{r['id']} · {r['filename']} · {r['time']}" for r in history]
    choice = st.selectbox(label, labels, index=len(labels) - 1)
    return history[labels.index(choice)]


def agent_failed(review, agent_name):
    s = review["statuses"][agent_name]
    notice("error", f"{agent_name} did not complete: {s['message']}")


# ---------------------------------------------------------------- pipeline
def run_pipeline(code, filename, cards_ph, progress_ph):
    """Run the six agents one after another, updating the live cards for real."""
    statuses = new_statuses()
    review = {"id": len(st.session_state.history) + 1,
              "time": datetime.datetime.now().strftime("%d %b %Y, %H:%M"),
              "filename": filename, "code": code, "statuses": statuses, "pdf_bytes": None,
              "submission": None, "errors": None, "quality": None,
              "improvement": None, "tests": None, "report": None}

    def refresh():
        cards_ph.markdown(agent_cards_html(statuses), unsafe_allow_html=True)
        finished = sum(1 for s in statuses.values() if s["state"] in ("done", "failed", "skipped"))
        progress_ph.progress(finished / len(AGENTS), text=f"{finished} of {len(AGENTS)} agents finished")

    def run_step(name, func, done_message, *args):
        statuses[name].update(state="running", message="Working…")
        refresh()
        started = time.time()
        try:
            result = func(*args)
            statuses[name].update(state="done", message=done_message(result))
        except Exception as exc:  # show the real reason instead of crashing the app
            result = None
            statuses[name].update(state="failed", message=str(exc))
        statuses[name]["seconds"] = round(time.time() - started, 1)
        refresh()
        return result

    refresh()
    submission = run_step("Submission Agent", prepare_submission,
                          lambda r: f"{r['line_count']} lines accepted", code, filename)
    if submission is None:
        for name, _, _ in AGENTS[1:]:
            statuses[name].update(state="skipped", message="Skipped - submission was rejected")
        refresh()
        return review
    review["submission"] = submission
    code = review["code"] = submission["code"]

    review["errors"] = run_step("Error Detection Agent", detect_errors,
                                lambda r: f"{len(r['issues'])} issue(s) found", code)
    review["quality"] = run_step("Code Quality Agent", analyze_quality,
                                 lambda r: f"Quality score {r['final_score']}/100", code)
    review["improvement"] = run_step("Code Improvement Agent", improve_code,
                                     lambda r: "Improved version ready", code, review["errors"], review["quality"])
    review["tests"] = run_step("Test Generation Agent", generate_tests,
                               lambda r: f"{r['total']} tests generated (not executed)", code)
    review["report"] = run_step("Report Generation Agent", run_report_agent,
                                lambda r: "Bandit scan done, PDF built", review)
    if review["report"]:
        review["pdf_bytes"] = review["report"].pop("pdf_bytes", None)
    return review


# ---------------------------------------------------------------- sidebar
with st.sidebar:
    st.markdown('<div class="brand">🧠 <span>CodeReview AI</span></div>'
                '<div class="brand-sub">Multi-Agent Code Review Assistant</div>', unsafe_allow_html=True)
    st.radio("Navigation", PAGES, key="page", label_visibility="collapsed")
    if is_configured():
        st.markdown(f'<span class="api-pill api-ok">● Groq connected · {esc(get_model())}</span>', unsafe_allow_html=True)
    else:
        st.markdown('<span class="api-pill api-bad">● GROQ_API_KEY missing</span>', unsafe_allow_html=True)
    st.caption("Reviews are kept in memory for this session only.")


# ---------------------------------------------------------------- pages
def page_dashboard():
    st.markdown(hero("Dashboard", "Your review activity for this session at a glance."), unsafe_allow_html=True)
    history = st.session_state.history
    scores = [quality_score(r) for r in history if quality_score(r) is not None]
    average = f"{sum(scores) / len(scores):.0f}" if scores else "–"
    cols = st.columns(4)
    cards = [("Total reviews", len(history), "📚", "this session"),
             ("Average quality score", average, "🎯", "out of 100"),
             ("Issues detected", sum(count_issues(r) for r in history), "🐞", "AI + Pylint + Bandit"),
             ("Test cases generated", sum((r["tests"] or {}).get("total", 0) for r in history), "🧪", "not executed")]
    for col, card in zip(cols, cards):
        col.markdown(metric_card(*card), unsafe_allow_html=True)

    st.markdown("### Recent reviews")
    if not history:
        notice("info", "No reviews yet - start your first one from 'New Code Review'.")
        st.button("➕ New Code Review", on_click=go_to, args=("New Code Review",))
        return
    for r in reversed(history[-6:]):
        score = quality_score(r)
        kind = "low" if score is None else ("low" if score >= 75 else "medium" if score >= 50 else "high")
        st.markdown(
            f'<div class="history-row"><div><b>#{r["id"]} {esc(r["filename"])}</b></div><div>{esc(r["time"])}</div>'
            f'<div>{badge("Score " + (str(score) if score is not None else "n/a"), kind)}</div>'
            f'<div>{count_issues(r)} issue(s)</div></div>', unsafe_allow_html=True)


def page_new_review():
    st.markdown(hero("New Code Review", "Submit Python code and let six AI agents review it."), unsafe_allow_html=True)
    if not is_configured():
        notice("error", "GROQ_API_KEY is missing. Put your key in the .env file, then restart the app.")

    method = st.radio("How do you want to submit code?",
                      ["✍️ Paste code", "📁 Upload .py file", "🧪 Load sample code"], horizontal=True)
    code, filename = "", "pasted_code.py"
    if method.startswith("✍️"):
        code = st.text_area("Paste your Python code", height=340, key="pasted_code",
                            placeholder="def hello():\n    print('Hello, world!')")
    elif method.startswith("📁"):
        uploaded = st.file_uploader("Upload a Python file", type=["py"])
        if uploaded is not None:
            code, filename = read_uploaded_file(uploaded)
            st.markdown(code_box(code, f"Preview: {filename}"), unsafe_allow_html=True)
    else:
        code, filename = SAMPLE_CODE, "sample_program.py"
        notice("info", "This sample contains deliberate bugs and security problems so every agent has something to find.")
        st.markdown(code_box(code, "Preview: sample_program.py"), unsafe_allow_html=True)

    if code.strip():
        st.caption(f"{len(code.splitlines())} lines · {len(code):,} characters · {filename}")

    start = st.button("🚀 Start Review", type="primary", disabled=not is_configured())
    if not start:
        return

    st.markdown("### Live agent execution")
    progress_ph = st.empty()
    cards_ph = st.empty()
    review = run_pipeline(code, filename, cards_ph, progress_ph)

    if review["submission"] is None:
        notice("error", "Review stopped: " + review["statuses"]["Submission Agent"]["message"])
        return
    st.session_state.history.append(review)
    failed = [n for n, s in review["statuses"].items() if s["state"] == "failed"]
    if failed:
        notice("warning", "Review finished, but some agents failed: " + ", ".join(failed) +
               ". Open 'Agent Activity' for details.")
    else:
        notice("success", "All six agents completed successfully.")
    c1, c2, _ = st.columns([1, 1, 3])
    c1.button("📊 View results", on_click=go_to, args=("Review Results",))
    c2.button("📄 PDF report", on_click=go_to, args=("PDF Report",))


def page_agent_activity():
    st.markdown(hero("Agent Activity", "Real status of every agent from your latest review."), unsafe_allow_html=True)
    if not st.session_state.history:
        notice("info", "No agent has run yet. Start a review first.")
        st.button("➕ New Code Review", on_click=go_to, args=("New Code Review",))
        return
    review = st.session_state.history[-1]
    st.caption(f"Latest review: #{review['id']} · {review['filename']} · {review['time']}")
    done = sum(1 for s in review["statuses"].values() if s["state"] == "done")
    st.progress(done / len(AGENTS), text=f"{done} of {len(AGENTS)} agents completed successfully")
    st.markdown(agent_cards_html(review["statuses"]), unsafe_allow_html=True)


def render_errors(review):
    errors = review["errors"]
    if not errors:
        return agent_failed(review, "Error Detection Agent")
    notice("success" if errors["syntax_ok"] else "error", errors["syntax_message"])
    if errors["summary"]:
        st.markdown(f'<div class="card"><h4>Summary</h4><p>{esc(errors["summary"])}</p></div>', unsafe_allow_html=True)
    if not errors["issues"]:
        notice("success", "No issues were reported for this code.")
    for issue in errors["issues"]:
        line = f"Line {issue['line']}" if issue["line"] else "Line n/a"
        st.markdown(
            f'<div class="card">{badge(issue["severity"].upper(), issue["severity"])}{badge(line, "line")}'
            f'<b>{esc(issue["title"])}</b> <span style="color:#93a0c8">· {esc(issue["type"])}</span>'
            f'<p>{esc(issue["explanation"])}</p><p>🔧 <b>Fix:</b> {esc(issue["fix"])}</p></div>', unsafe_allow_html=True)


def render_quality(review):
    quality = review["quality"]
    if not quality:
        return agent_failed(review, "Code Quality Agent")
    left, right = st.columns([1, 2])
    with left:
        st.markdown(f'<div class="card" style="text-align:center"><div class="score-ring" style="--pct:{quality["final_score"]}">'
                    f'<span>{quality["final_score"]}</span></div><b>Quality score / 100</b>'
                    f'<p style="font-size:.78rem">{esc(quality["formula"])}</p></div>', unsafe_allow_html=True)
    with right:
        bars = ""
        for name, value in quality["breakdown"].items():
            bars += (f'<div class="bar-row">{esc(name)} <b style="float:right">{value}</b>'
                     f'<div class="bar"><div class="bar-fill" style="width:{value}%"></div></div></div>')
        lint_score = quality["pylint"]["score"]
        lint_text = f"{lint_score}/10" if lint_score is not None else "unavailable"
        st.markdown(f'<div class="card"><h4>Score breakdown (AI review)</h4>{bars}'
                    f'<p>Pylint score: <b>{esc(lint_text)}</b></p></div>', unsafe_allow_html=True)
    st.markdown(f'<div class="card"><h4>Why this score?</h4><p>{esc(quality["explanation"])}</p></div>', unsafe_allow_html=True)
    if quality["suggestions"]:
        items = "".join(f"<p>• {esc(s)}</p>" for s in quality["suggestions"])
        st.markdown(f'<div class="card"><h4>Suggestions</h4>{items}</div>', unsafe_allow_html=True)
    lint = quality["pylint"]
    st.markdown("#### Pylint messages")
    if not lint["ok"]:
        notice("warning", "Pylint unavailable: " + lint["error"])
    elif not lint["messages"]:
        notice("success", "Pylint reported no messages.")
    else:
        for m in lint["messages"][:30]:
            st.markdown(f'<div class="history-row" style="grid-template-columns:1fr 1fr 5fr"><div>{badge("Line " + str(m["line"]), "line")}</div>'
                        f'<div>{esc(m["id"])}</div><div>{esc(m["message"])}</div></div>', unsafe_allow_html=True)


def render_security(review):
    report = review["report"]
    if not report:
        return agent_failed(review, "Report Generation Agent")
    bandit = report["bandit"]
    st.caption("Security findings come from Bandit, a separate static analysis tool (not the AI).")
    if not bandit["ok"]:
        return notice("warning", "Bandit unavailable: " + bandit["error"])
    if not bandit["findings"]:
        return notice("success", "Bandit found no security issues.")
    notice("warning", f"Bandit found {len(bandit['findings'])} security finding(s).")
    for f in bandit["findings"]:
        kind = {"HIGH": "high", "MEDIUM": "medium"}.get(f["severity"], "low")
        st.markdown(
            f'<div class="card">{badge(f["severity"], kind)}{badge("Line " + str(f["line"]), "line")}'
            f'<b>{esc(f["test_id"])} · {esc(f["test_name"])}</b><p>{esc(f["text"])}</p>'
            f'<p>Confidence: {esc(f["confidence"])}</p></div>', unsafe_allow_html=True)


def render_improvements(review):
    improvement = review["improvement"]
    if not improvement:
        return agent_failed(review, "Code Improvement Agent")
    if not improvement["syntax_ok"]:
        notice("warning", "The improved code has a syntax problem. Review it carefully before using it.")
    items = "".join(f"<p>• {esc(c)}</p>" for c in improvement["changes"]) or "<p>No change list returned.</p>"
    st.markdown(f'<div class="card"><h4>Important changes</h4>{items}</div>', unsafe_allow_html=True)


def render_compare(review):
    improvement = review["improvement"]
    if not improvement:
        return agent_failed(review, "Code Improvement Agent")
    notice("info", "Your original code is kept unchanged. The improved version is a separate suggestion.")
    left, right = st.columns(2)
    left.markdown(code_box(review["code"], "Original code"), unsafe_allow_html=True)
    right.markdown(code_box(improvement["improved_code"], "Improved code"), unsafe_allow_html=True)
    st.download_button("⬇️ Download improved code", improvement["improved_code"],
                       file_name=f"improved_{review['filename']}", mime="text/x-python")


def render_tests(review):
    tests = review["tests"]
    if not tests:
        return agent_failed(review, "Test Generation Agent")
    notice("warning", "Generated — Not Executed. These tests were written by AI and were NOT run. "
                      "Expected outputs are predictions, not real results.")
    for title, key in (("Normal tests", "normal"), ("Boundary tests", "boundary"), ("Invalid-input tests", "invalid")):
        st.markdown(f"#### {title} ({len(tests[key])})")
        for t in tests[key]:
            st.markdown(
                f'<div class="card">{badge(t["status"], "status")}<b>{esc(t["name"])}</b>'
                f'<p><b>Input:</b> {esc(t["input"])}</p><p><b>Expected output (predicted):</b> {esc(t["expected_output"])}</p>'
                f'<p>{esc(t["explanation"])}</p></div>', unsafe_allow_html=True)


def page_results():
    st.markdown(hero("Review Results", "Detailed findings from all agents."), unsafe_allow_html=True)
    review = pick_review("Choose a review")
    if review is None:
        return
    tabs = st.tabs(["🐞 Errors", "📏 Quality", "🔒 Security", "✨ Improvements", "↔️ Original vs Improved", "🧪 Tests"])
    renderers = [render_errors, render_quality, render_security, render_improvements, render_compare, render_tests]
    for tab, render in zip(tabs, renderers):
        with tab:
            render(review)


def page_pdf():
    st.markdown(hero("PDF Report", "Generate and download the complete review report."), unsafe_allow_html=True)
    review = pick_review("Choose a review to export")
    if review is None:
        return
    score = quality_score(review)
    st.markdown(
        f'<div class="card"><h4>{esc(review["filename"])}</h4><p>Quality score: <b>{score if score is not None else "n/a"}</b> · '
        f'Issues: <b>{count_issues(review)}</b> · Tests: <b>{(review["tests"] or {}).get("total", 0)}</b> (not executed)</p>'
        f'<p>The PDF contains the score, issues, security findings, improvements, generated tests and the original code.</p></div>',
        unsafe_allow_html=True)
    if st.button("📄 Generate PDF report"):
        try:
            review["pdf_bytes"] = rebuild_pdf(review)
            notice("success", "PDF generated successfully.")
        except Exception as exc:
            notice("error", f"Could not generate the PDF: {exc}")
    if review.get("pdf_bytes"):
        st.download_button("⬇️ Download PDF", review["pdf_bytes"], file_name=f"code_review_{review['id']}.pdf",
                           mime="application/pdf")
    else:
        notice("info", "Click 'Generate PDF report' to create the file.")


def page_about():
    st.markdown(hero("About Project", "A multi-agent AI assistant that reviews Python code."), unsafe_allow_html=True)
    st.markdown('<div class="card"><h4>What it does</h4><p>Paste, upload or load Python code and six simple Python agents analyse it in sequence: '
                'errors, quality, improvements, tests, security and a PDF report. No agent framework and no database are used.</p></div>',
                unsafe_allow_html=True)
    stack = [("Python", "Core language"), ("Streamlit", "Web interface"), ("Groq API", "AI responses"),
             ("Pylint", "Code quality analysis"), ("Bandit", "Security analysis"),
             ("ReportLab", "PDF generation"), ("python-dotenv", "Reads the API key from .env")]
    cols = st.columns(4)
    for i, (name, desc) in enumerate(stack):
        cols[i % 4].markdown(f'<div class="card"><h4>{esc(name)}</h4><p>{esc(desc)}</p></div>', unsafe_allow_html=True)
    st.markdown("### The six agents")
    details = ["Validates input, checks it is a .py file and prepares it.",
               "Combines Python's parser with Groq to explain syntax and logic errors with line numbers.",
               "Runs Pylint, asks Groq for a review and combines both into a score out of 100.",
               "Writes an improved copy and explains the changes. The original is never overwritten.",
               "Generates normal, boundary and invalid-input tests. They are never executed.",
               "Runs Bandit, writes a summary and builds the PDF with ReportLab."]
    for (name, icon, _), detail in zip(AGENTS, details):
        st.markdown(f'<div class="card"><h4>{icon} {esc(name)}</h4><p>{esc(detail)}</p></div>', unsafe_allow_html=True)
    st.markdown("### Workflow")
    st.markdown('<div class="card"><p><b>Code input</b> → Submission → Error Detection → Code Quality → Improvement → '
                'Test Generation → Report (Bandit + PDF) → Dashboard, Results and PDF download</p></div>', unsafe_allow_html=True)


# ---------------------------------------------------------------- router
{
    "Dashboard": page_dashboard,
    "New Code Review": page_new_review,
    "Agent Activity": page_agent_activity,
    "Review Results": page_results,
    "PDF Report": page_pdf,
    "About Project": page_about,
}[st.session_state.page]()