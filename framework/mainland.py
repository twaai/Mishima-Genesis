from typing import Any
import ast, json

def _safe_prompt_slug(name: str) -> str:
    cleaned = "".join(ch if (ch.isalnum() or ch in "-_ ") else "-" for ch in name).strip()
    cleaned = "-".join(cleaned.split())
    return cleaned[:64] or "custom-prompt"

def _estimate_tokens(text: str) -> int:
    """Rough token estimate for display only (≈4 chars/token). Not billing-accurate."""
    return max(1, len(text) // 4) if text else 0

def _extract_json_block(text: str) -> dict[str, Any] | None:
    import re

    raw = (text or "").strip()
    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", raw, re.S)
    cand = m.group(1) if m else raw
    start = cand.find("{")
    end = cand.rfind("}")
    if start == -1 or end == -1 or end <= start:
        return None
    try:
        obj = json.loads(cand[start : end + 1])
        return obj if isinstance(obj, dict) else None
    except Exception:
        return None
