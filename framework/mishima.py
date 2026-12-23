import argparse, ast, json, re, sys
from pathlib import Path
from mainland import _safe_prompt_slug
from ast_checks import _python_call_issues
from quality import check_slot_quality

from graphlib import TopologicalSorter, CycleError
from importlib.util import resolve_name

def stages_for(files):
    modules = {}
    for path in files:
        key = path[:-3].replace('/', '.').removesuffix('.__init__')
        if key in modules:
            raise ValueError('Ambiguous module: '+key)
        modules[key] = path
    graph = {path:set() for path in files}
    for path, source in files.items():
        package = path.rpartition('/')[0].replace('/', '.')
        for node in ast.parse(source).body:
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                try:
                    base = resolve_name('.'*node.level+(node.module or ''),package)
                except ImportError as exc:
                    raise ValueError(path+': invalid relative import') from exc
                names = [base] if node.module else []
                for alias in node.names:
                    child = base+'.'+alias.name
                    if child in modules or not node.module:
                        names.append(child)
            else:
                continue
            for name in names:
                if name in modules:
                    graph[path].add(modules[name])
                elif getattr(node,'level',0) or any(m.startswith(name.split('.')[0]+'.') for m in modules) and '.' in name:
                    raise ValueError(path+' requires missing module: '+name)
    sorter = TopologicalSorter(graph)
    try:
        sorter.prepare()
    except CycleError as exc:
        raise ValueError('Circular dependency: ' + ' -> '.join(exc.args[1])) from exc
    stages = []
    while sorter.is_active():
        group = tuple(sorted(sorter.get_ready()))
        stages.append(group)
        sorter.done(*group)
    return stages

def validate(plan):
    if not isinstance(plan,dict): raise ValueError("Expected manifest object")
    files=plan["files"]
    if not isinstance(files,dict) or not files or not isinstance(plan["name"],str):
        raise ValueError("Expected name and nonempty files map")
    seen=set()
    for path,src in files.items():
        if not re.fullmatch(r"(?:[A-Za-z_]\w*/)*[A-Za-z_]\w*\.py",path,re.ASCII) or not isinstance(src,str):
            raise ValueError("Invalid Python path or source: "+path)
        for part in path[:-3].split("/"):
            if re.fullmatch(r"con|prn|aux|nul|com[1-9]|lpt[1-9]",part,re.I):
                raise ValueError("Reserved path: "+path)
        if path.lower() in seen:
            raise ValueError("Duplicate path: "+path)
        seen.add(path.lower())
        compile(src,path,"exec")
        errors=[x["message"] for x in _python_call_issues(ast.parse(src))]
        if not path.endswith("__init__.py"):
            errors.extend(check_slot_quality(src)["issues"])
        if errors:
            raise ValueError(path+": "+"; ".join(errors))
    return files

def main():
    if sys.argv[1:2] in (["improve"],["evaluate"],["classify"]):
        import improvement
        return improvement.main(sys.argv[1:])
    if sys.argv[1:2] in (["learn-text"],["apply-text"]):
        import text_rules
        return text_rules.main(sys.argv[1:])
    if sys.argv[1:2] in (["learn"],["apply"],["tools"]):
        import synthesis
        return synthesis.main(sys.argv[1:])
    cli=argparse.ArgumentParser(prog="mishima")
    cli.add_argument("action",choices=["inspect","build"])
    cli.add_argument("manifest",type=Path)
    cli.add_argument("--out",type=Path)
    a=cli.parse_args()
    print("MISHIMA  /  GENESIS    v1.13.0")
    raw=a.manifest.read_text(encoding="utf-8-sig")
    if a.manifest.suffix==".txt":
        names=re.findall(r'"([^"\n]{1,48})"',raw)
        if not 1<=len(names)<=8 or len(set(names))!=len(names) or not all(n.strip() for n in names):
            raise ValueError("Provide 1-8 distinct workspace names in double quotes")
        plan=json.loads(Path(__file__).with_name("app_template.json").read_text())
        plan["files"]["settings.py"]="WORKSPACES = "+repr(names)+"\n"
    else:
        plan=json.loads(raw)
    if isinstance(plan,dict) and "template" in plan:
        from compiler_rules import compile_policy
        plan=compile_policy(plan)
    files=validate(plan)
    print("PROJECT   "+_safe_prompt_slug(plan["name"]))
    stages = stages_for(files)
    for i,group in enumerate(stages,1):
        print(f"  {i:02}  "+ " + ".join(group))
    if a.action=="build":
        if not a.out: cli.error("build needs --out NEW_FOLDER")
        a.out.mkdir()
        for name in (path for group in stages for path in group):
            body=files[name]
            path=a.out/name
            path.parent.mkdir(parents=True,exist_ok=True)
            with path.open("x",encoding="utf8") as f: f.write(body)
        print(f"BUILT     {len(files)} files -> {a.out}")
    else: print("READY     Static checks passed. No files written.")

if __name__=="__main__":
    try: main()
    except (SyntaxError,ValueError,OSError,KeyError,TypeError) as e:
        sys.exit("STOP      "+str(e))
