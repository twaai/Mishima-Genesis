import http.client
import json
import os
from urllib.parse import urlsplit

class ProviderError(Exception):
    """Provider failed or returned no usable text."""

def ask(prompt, *, timeout=30):
    kind = os.getenv("AI_PROVIDER", "ollama")
    model = os.environ.get("AI_MODEL")
    if not model or not prompt.strip():
        raise ValueError("Set AI_MODEL and supply a question")
    messages = [{"role":"user", "content":prompt}]
    headers = {"Content-Type":"application/json"}
    if kind == "ollama":
        endpoint = "/api/chat"
        default = "http://127.0.0.1:11434"
    elif kind == "openai":
        endpoint = "/v1/chat/completions"
        default = "https://api.openai.com"
        key = os.getenv("AI_API_KEY")
        if key:
            headers["Authorization"] = "Bearer " + key
    else:
        raise ValueError("Unknown provider")
    url = urlsplit(os.getenv("AI_ORIGIN") or default)
    if not url.hostname or url.username or url.password or url.path not in ("","/") or url.query or url.fragment:
        raise ValueError("AI_ORIGIN must be a bare server origin")
    if url.scheme == "https":
        transport = http.client.HTTPSConnection
    elif url.scheme == "http" and url.hostname in ("127.0.0.1","::1","localhost"):
        transport = http.client.HTTPConnection
    else:
        raise ValueError("Use HTTPS outside localhost")
    conn = transport(url.hostname, url.port, timeout=timeout)
    body = json.dumps(dict(model=model, messages=messages, stream=False))
    try:
        conn.request("POST",endpoint,body,headers)
        response = conn.getresponse()
        if response.status != 200:
            raise ProviderError(f"{kind}: HTTP {response.status}")
        data = json.loads(response.read(4000000))
        msg = data["message"] if kind == "ollama" else data["choices"][0]["message"]
        text = msg["content"]
        if not isinstance(text,str) or not text.strip():
            raise ProviderError("No answer text")
        return text.strip()
    except (OSError, http.client.HTTPException) as exc:
        raise ProviderError(f"{kind}: connection failed") from exc
    except (KeyError, TypeError, IndexError, ValueError) as exc:
        raise ProviderError(f"{kind}: invalid response") from exc
    finally:
        conn.close()
