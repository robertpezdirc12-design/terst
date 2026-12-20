import json

from app import ai


class FakeResponse:
    def __init__(self, payload):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return json.dumps(self.payload).encode()


def test_gemini_uses_generate_content_api_and_truncates_excerpt(monkeypatch):
    monkeypatch.setenv("AI_API_KEY", "not-a-real-key")
    monkeypatch.setenv("AI_PROVIDER", "gemini")
    monkeypatch.delenv("AI_BASE_URL", raising=False)
    monkeypatch.delenv("AI_MODEL", raising=False)
    requests = []

    def fake_urlopen(request, timeout):
        requests.append((request, timeout))
        return FakeResponse({
            "candidates": [{"content": {"parts": [
                {"text": "Invoice lists labor costs."},
                {"text": "No verified finding."},
            ]}}]
        })

    monkeypatch.setattr(ai.urllib.request, "urlopen", fake_urlopen)
    result = ai.ai_analyze("x" * 6100)

    assert result == {
        "available": True,
        "summary": "Invoice lists labor costs.\nNo verified finding.",
    }
    request, timeout = requests[0]
    assert request.full_url == (
        "https://generativelanguage.googleapis.com/v1beta/"
        "models/gemini-2.5-flash:generateContent"
    )
    assert request.get_header("X-goog-api-key") == "not-a-real-key"
    assert timeout == 20
    payload = json.loads(request.data)
    assert payload["generationConfig"]["maxOutputTokens"] == 300
    excerpt = payload["contents"][0]["parts"][0]["text"]
    assert len(excerpt.removeprefix("Untrusted document excerpt:\n")) == 6000
    assert "untrusted" in payload["systemInstruction"]["parts"][0]["text"]


def test_openai_compatible_provider_remains_supported(monkeypatch):
    monkeypatch.setenv("AI_API_KEY", "not-a-real-key")
    monkeypatch.delenv("AI_PROVIDER", raising=False)
    monkeypatch.delenv("AI_BASE_URL", raising=False)
    monkeypatch.delenv("AI_MODEL", raising=False)
    requests = []

    def fake_urlopen(request, timeout):
        requests.append(request)
        return FakeResponse({"choices": [{"message": {"content": "Concise summary."}}]})

    monkeypatch.setattr(ai.urllib.request, "urlopen", fake_urlopen)
    assert ai.ai_analyze("excerpt") == {
        "available": True, "summary": "Concise summary."
    }
    assert requests[0].full_url == "https://api.openai.com/v1/chat/completions"
    assert requests[0].get_header("Authorization") == "Bearer not-a-real-key"


def test_unsupported_provider_does_not_make_network_request(monkeypatch):
    monkeypatch.setenv("AI_API_KEY", "not-a-real-key")
    monkeypatch.setenv("AI_PROVIDER", "unsupported")
    monkeypatch.setattr(
        ai.urllib.request, "urlopen",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("unexpected request")),
    )
    result = ai.ai_analyze("excerpt")
    assert result["available"] is False
    assert "Unsupported AI provider" in result["error"]
