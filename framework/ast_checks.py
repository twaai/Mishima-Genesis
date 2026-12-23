import ast, json

def _issue(code, message, severity='error', line=None):
    return {'code':code,'message':message,'severity':severity,'line':line}

def _python_call_issues(tree: ast.AST) -> list[dict]:
    """Python: exact AST call-arity check against file-local definitions.
    *args/**kwargs defs and *-unpacked calls are skipped as uncountable."""
    defs: dict[str, list[tuple[int, int]] | None] = {}
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if node.name in defs and defs[node.name] is None:
                continue  # already poisoned for this name
            a = node.args
            if a.vararg or a.kwarg:
                defs[node.name] = None
                continue
            pos = len(a.posonlyargs) + len(a.args)
            required_kwonly = sum(1 for d in a.kw_defaults if d is None)
            ceiling = pos + len(a.kwonlyargs)
            floor = max(0, pos - len(a.defaults)) + required_kwonly
            defs.setdefault(node.name, []).append((floor, ceiling))
    issues = []
    flagged = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Name):
            continue
        name = node.func.id
        spec = defs.get(name)
        if not spec or name in flagged:
            continue
        if any(isinstance(arg, ast.Starred) for arg in node.args):
            continue
        count = len(node.args) + len(node.keywords)
        if not any(lo <= count <= hi for lo, hi in spec):
            wanted = ' or '.join(str(hi) for hi in sorted({hi for _lo, hi in spec}))
            issues.append(_issue(
                'call_arity',
                'Call to '+name+' passes '+str(count)+' argument'+
                ('s' if count != 1 else '')+'; its definition takes '+wanted+'.',
                line=getattr(node, 'lineno', None)))
            flagged.add(name)
    return issues
