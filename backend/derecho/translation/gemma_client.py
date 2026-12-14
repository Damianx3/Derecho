import json
import socket
from derecho.request_control import service_call
import urllib.request
import urllib.error


GEMMA_URL = "http://127.0.0.1:9379/v1/chat/completions"
MODEL_NAME = "gemma4-e2b"


class GemmaError(RuntimeError):
    def __init__(self, code, message, status_code=None):
        super().__init__(message)
        self.code = code
        self.status_code = status_code


def translate_text(
    text: str,
    source_language: str,
    target_language: str,
) -> str:
    """Translate text using the local Gemma LiteRT-LM server."""

    system_prompt = (
        f"Translate {source_language} to {target_language}. "
        "Preserve the meaning, names, numbers, and negation. "
        "Translate the supplied text rather than answering it. "
        "Return only the translation, with no explanation or added information."
    )

    return complete_chat([
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": text},
    ])


def complete_chat(messages, timeout=60, max_tokens=None):
    return service_call('gemma', lambda: _complete_chat(messages, timeout, max_tokens))


def _complete_chat(messages, timeout=60, max_tokens=None):
    """Request text from the existing local Gemma server."""
    payload = {"model": MODEL_NAME, "messages": messages}
    if max_tokens is not None:
        payload["max_tokens"] = max_tokens
    request = urllib.request.Request(
        GEMMA_URL, data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"}, method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            result = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        raise GemmaError("http_error", f"Gemma returned HTTP {error.code}", error.code) from error
    except (TimeoutError, socket.timeout) as error:
        raise GemmaError("timeout", "The local Gemma service took too long to respond") from error
    except urllib.error.URLError as error:
        if isinstance(error.reason, (TimeoutError, socket.timeout)):
            raise GemmaError("timeout", "The local Gemma service took too long to respond") from error
        raise GemmaError("connection_error", "Could not connect to the local Gemma service") from error
    except ValueError as error:
        raise GemmaError("invalid_json", "Gemma returned invalid JSON") from error

    try:
        choice = result["choices"][0]
        content = choice["message"]["content"]
        if choice.get("finish_reason") == "length":
            raise GemmaError("truncated_response", "Gemma response was cut short")
        if not isinstance(content, str) or not content.strip():
            raise GemmaError("empty_response", "Gemma returned an empty response")
    except (KeyError, IndexError, TypeError) as error:
        raise GemmaError("invalid_response", "Gemma returned an invalid response") from error
    return content.strip()


if __name__ == "__main__":
    translation = translate_text(
        "¿Dónde está el hospital más cercano?",
        "Spanish",
        "English",
    )

    print("Translation:", translation)
