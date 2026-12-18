"""Shared Groq client used by every AI agent.

All agents call ask_groq() or ask_groq_json() from this file, so the API key,
model name and error handling live in exactly one place.
"""
import json
import os
import re
from pathlib import Path

import groq
from dotenv import load_dotenv

# Load the .env file that sits in the project root (one folder above utils/).
load_dotenv(Path(__file__).resolve().parent.parent / ".env", override=True)

DEFAULT_MODEL = "llama-3.3-70b-versatile"


class GroqError(Exception):
    """A friendly, beginner-readable error raised when Groq cannot answer."""


def get_api_key():
    """Return the API key from the environment, or '' if missing/placeholder."""
    key = os.getenv("GROQ_API_KEY", "").strip()
    if not key or key.startswith("your_") or key.startswith("PASTE_"):
        return ""
    return key


def is_configured():
    """True when a real-looking API key is available."""
    return bool(get_api_key())


def get_model():
    """Return the model name (can be changed in .env with GROQ_MODEL)."""
    return os.getenv("GROQ_MODEL", DEFAULT_MODEL).strip() or DEFAULT_MODEL


def ask_groq(system_prompt, user_prompt, temperature=0.2, max_tokens=2500):
    """Send one chat request to Groq and return the reply text."""
    api_key = get_api_key()
    if not api_key:
        raise GroqError(
            "GROQ_API_KEY is missing. Add your key to the .env file and restart the app."
        )
    try:
        client = groq.Groq(api_key=api_key, timeout=60.0)
        response = client.chat.completions.create(
            model=get_model(),
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            temperature=temperature,
            max_tokens=max_tokens,
        )
    except groq.AuthenticationError:
        raise GroqError("Groq rejected the API key. Check GROQ_API_KEY in your .env file.") from None
    except groq.RateLimitError:
        raise GroqError(
            "Groq rate limit reached. Wait a minute and try again, or submit a shorter program."
        ) from None
    except groq.APIConnectionError:
        raise GroqError("Could not reach Groq. Check your internet connection and try again.") from None
    except groq.APIError as exc:
        raise GroqError(
            f"Groq API error: {exc}. If it mentions the model, set GROQ_MODEL in .env to a current model."
        ) from None

    text = response.choices[0].message.content
    if not text or not text.strip():
        raise GroqError("Groq returned an empty response. Please try again.")
    return text.strip()


def parse_json_response(text):
    """Turn the model's reply into a Python dict (removes ``` fences if present)."""
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip())
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start == -1 or end == -1:
        raise GroqError("The AI reply was not valid JSON. Please run the review again.")
    try:
        return json.loads(cleaned[start:end + 1])
    except json.JSONDecodeError:
        raise GroqError("The AI reply was malformed JSON. Please run the review again.") from None


def ask_groq_json(system_prompt, user_prompt, temperature=0.2, max_tokens=2500):
    """Like ask_groq(), but the reply is parsed as JSON and returned as a dict."""
    system_prompt += " Reply with ONLY one valid JSON object. No markdown, no extra text."
    return parse_json_response(ask_groq(system_prompt, user_prompt, temperature, max_tokens))


def add_line_numbers(code):
    """Return the code with 'N: ' in front of every line so the AI can cite lines."""
    return "\n".join(f"{i}: {line}" for i, line in enumerate(code.split("\n"), start=1))