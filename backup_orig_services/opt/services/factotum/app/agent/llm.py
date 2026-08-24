import json
import os
import urllib.error
import urllib.request

BASE_URL = os.environ.get("FACTOTUM_LLM_BASE_URL", "").rstrip("/")
MODEL = os.environ.get("FACTOTUM_LLM_MODEL", "qwen3-coder")
API_KEY = os.environ.get("FACTOTUM_LLM_API_KEY", "")
TIMEOUT = float(os.environ.get("FACTOTUM_LLM_TIMEOUT", "8"))
MAX_TOKENS = int(os.environ.get("FACTOTUM_LLM_MAX_TOKENS", "256"))

def enabled():
    return bool(BASE_URL and API_KEY)

def chat(messages, temperature=0.2, max_tokens=None, timeout=None):
    if not enabled():
        return None
    payload = {
        "model": MODEL,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens or MAX_TOKENS,
        "stream": False,
    }
    req = urllib.request.Request(
        BASE_URL + "/chat/completions",
        data=json.dumps(payload).encode(),
        method="POST",
    )
    req.add_header("Content-Type", "application/json")
    req.add_header("Authorization", "Bearer " + API_KEY)
    try:
        with urllib.request.urlopen(req, timeout=(timeout or TIMEOUT)) as r:
            d = json.loads(r.read().decode())
        return d["choices"][0]["message"]["content"]
    except (urllib.error.URLError, OSError, ValueError, KeyError, IndexError):
        return None
