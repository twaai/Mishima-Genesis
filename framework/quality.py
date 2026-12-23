from __future__ import annotations
import ast,re,threading,time,sys,os,queue,json
from typing import Any
_STUB_PATTERNS = (
    (re.compile(r"(?i)\b(?:TODO|FIXME)\b\s*:?\s*(?:implement|add|fill|replace|complete)"), "placeholder TODO comment"),
    (re.compile(r"(?i)(?://|#|\*)\s*(?:implement|add)\s+(?:actual|real|core|logic|code|body)\s+here"), "stub implementation comment"),
    (re.compile(r"(?i)\bNotImplementedError\b"), "raises NotImplementedError"),
    (re.compile(r"(?i)\b(?:simulated|placeholder|dummy)\s+(?:output|result|implementation|response)\b"), "simulated placeholder"),
    (re.compile(r"(?i)left\s+as\s+an\s+exercise"), "deferred implementation"),
)

def _python_body_is_trivial(node: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    stmts = list(node.body)
    if stmts and isinstance(stmts[0], ast.Expr) and isinstance(getattr(stmts[0], "value", None), ast.Constant) and isinstance(stmts[0].value.value, str):
        stmts = stmts[1:]
    if not stmts:
        return True
    if len(stmts) == 1:
        only = stmts[0]
        if isinstance(only, ast.Pass):
            return True
        if isinstance(only, ast.Expr) and isinstance(getattr(only, "value", None), ast.Constant) and only.value.value is Ellipsis:
            return True
        if isinstance(only, ast.Raise):
            return True
        if isinstance(only, ast.Return) and (
            only.value is None
            or (isinstance(only.value, ast.Constant) and only.value.value in (None, "", 0, False))
            or (isinstance(only.value, (ast.Dict, ast.List)) and not getattr(only.value, "elts", None) and not getattr(only.value, "keys", None))
        ):
            return True
    return False

def check_slot_quality(code: str, language: str = "python", expected_name: str = "") -> dict[str, Any]:
    """Deterministic Anti-Stub / Anti-Dilution verification for a single slot."""
    src = (code or "").strip()
    issues: list[str] = []
    syntax_ok = True
    is_stub = False

    if len(src) < 20:
        return {
            "ok": False,
            "score": 0,
            "syntax_ok": False,
            "is_stub": True,
            "issues": ["slot output is empty or too short"],
        }

    for pat, label in _STUB_PATTERNS:
        if pat.search(src):
            issues.append(label)
            is_stub = True

    lang = (language or "python").strip().lower()
    if lang in ("python", "py"):
        try:
            tree = ast.parse(src)
            funcs = [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
            if expected_name and not any(f.name == expected_name for f in funcs):
                # Also check class definitions
                classes = [n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)]
                if not any(c.name == expected_name for c in classes):
                    issues.append(f"missing expected symbol '{expected_name}'")
            for fn in funcs:
                if _python_body_is_trivial(fn):
                    issues.append(f"function '{fn.name}' has a stub/trivial body")
                    is_stub = True
        except SyntaxError as exc:
            syntax_ok = False
            issues.append(f"syntax error at line {exc.lineno}: {exc.msg}")

    score = 100
    if not syntax_ok:
        score -= 55
    if is_stub:
        score -= 40
    score -= min(30, len(issues) * 10)
    score = max(0, score)

    ok = syntax_ok and not is_stub and not any(i.startswith("missing expected symbol") for i in issues)
    return {
        "ok": ok,
        "score": score,
        "syntax_ok": syntax_ok,
        "is_stub": is_stub,
        "issues": issues,
    }
