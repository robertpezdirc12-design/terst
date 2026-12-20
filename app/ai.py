"""Optional AI-assisted analysis.

Honesty rules:
  - AI is used ONLY when a real API key exists in the environment.
  - Without credentials, this module reports "unavailable" and the
    deterministic engine (app.engine) remains the source of truth.
  - Nothing is ever fabricated: AI output, when present, is appended as
    *suggestions* next to — never instead of — deterministic findings.
"""
import json
import os
import urllib.request

AI_ENV_KEY = "AI_API_KEY"
AI_BASE_URL = os.environ.get("AI_API_BASE_URL", "https://api.openai.com/v1")
AI_MODEL = os.environ.get("AI_MODEL", "gpt-4o-mini")


def ai_configured():
    """True only when a real API key is present."""
    return bool(os.environ.get(AI_ENV_KEY))


def ai_analyze(text, max_chars=6000):
    """Ask the model to summarize financial documents.

    Returns dict {available: bool, summary?: str, error?: str}.
    Never raises; never invents a summary when the service is unavailable.
    """
    if not ai_configured():
        return {"available": False,
                "error": "AI credentials not configured; deterministic engine in use."}
    key = os.environ[AI_ENV_KEY]
    prompt = (
        "You are a financial analysis assistant for small businesses. "
        "Summarize the document below. Report only figures explicitly present; "
        "if a figure is absent, say 'not stated'. Keep it under 120 words.\n\n"
        f"{text[:max_chars]}"
    )
    body = json.dumps({
        "model": AI_MODEL,
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": 300,
    }).encode()
    req = urllib.request.Request(
        f"{AI_BASE_URL.rstrip('/')}/chat/completions",
        data=body,
        headers={"Content-Type": "application/json",
                 "Authorization": f"Bearer {key}"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = json.loads(resp.read().decode())
        summary = data["choices"][0]["message"]["content"]
        return {"available": True, "summary": summary}
    except Exception as exc:  # network/service problems reported honestly
        return {"available": False, "error": f"AI request failed: {exc}"}


def ai_status():
    """UI-facing status line."""
    if ai_configured():
        return {"configured": True, "label": f"AI analysis enabled ({AI_MODEL})"}
    return {"configured": False,
            "label": "AI not configured — deterministic engine only"}
