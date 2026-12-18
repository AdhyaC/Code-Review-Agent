"""Agent 1 - Submission Agent: validates and prepares the submitted code."""
import ast

MAX_CHARS = 15000  # keeps requests small enough for Groq's free tier


def read_uploaded_file(uploaded_file):
    """Read a Streamlit UploadedFile and return (code_text, filename)."""
    raw = uploaded_file.getvalue()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("latin-1")
    return text, uploaded_file.name


def prepare_submission(code, filename="pasted_code.py"):
    """Validate the code and return a dict describing the submission.

    Raises ValueError with a friendly message when the input is not usable.
    """
    if code is None or not code.strip():
        raise ValueError("No code was submitted. Paste code, upload a .py file or load the sample.")

    filename = (filename or "pasted_code.py").strip()
    if not filename.lower().endswith(".py"):
        raise ValueError(f"'{filename}' is not a Python file. Please submit a .py file.")

    # Normalise line endings so line numbers are consistent everywhere.
    code = code.replace("\r\n", "\n").replace("\r", "\n").rstrip() + "\n"

    if len(code) > MAX_CHARS:
        raise ValueError(
            f"The code is {len(code):,} characters long. The limit is {MAX_CHARS:,}. "
            "Please submit a smaller file."
        )

    # Python's own parser tells us whether the code is syntactically valid.
    try:
        ast.parse(code)
        syntax_ok = True
    except SyntaxError:
        syntax_ok = False

    return {
        "code": code,
        "filename": filename,
        "language": "Python",
        "line_count": len(code.split("\n")) - 1,
        "char_count": len(code),
        "syntax_ok": syntax_ok,
    }