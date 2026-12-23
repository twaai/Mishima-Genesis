"""Local task planner and conversation store. Only trusted built-in tools can run."""
import io,json,os,re,sqlite3,zipfile,uuid,base64
from pathlib import Path
from contextlib import closing
from collections import deque
import mishima,synthesis as syn,transfer
try:
    from app.provider import ask,ProviderError
except ModuleNotFoundError:
    from provider import ask,ProviderError

ROOT=Path(__file__).resolve().parent

def formula(rows):
    try:
        return syn.search(rows)
    except ValueError as e:
        if "No exact match" not in str(e):raise
    return transfer.transfer(rows,syn.load(ROOT/"library"))["tree"]

def code(t):
    if isinstance(t,str):return f"row[{t!r}]"
    op,a,b=t
    return f"({code(a)} {op} {code(b)})"

def emit(rows,tree,fresh=None):
    cases=[({k:v for k,v in row.items() if k!="target"},row["target"]) for row in rows]
    extra=""
    if fresh is not None:
        fresh_row={k:v for k,v in fresh.items() if k!="target"}
        extra=f"""
    FRESH = ({fresh_row!r}, {fresh['target']!r})

    def test_fresh_query(self):
        row, expected = self.FRESH
        self.assertEqual(calculate(row), expected)
"""
    return {"calculator.py":"def calculate(row):\n    return "+code(tree)+"\n",
            "test_calculator.py":f"""import unittest
from calculator import calculate

CASES = {cases!r}

class TestCalculation(unittest.TestCase):
    def test_training_examples(self):
        for row, expected in CASES:
            with self.subTest(row=row):
                self.assertEqual(calculate(row), expected)
"""+extra}

def events():
    original=json.loads((ROOT/"pulse.json").read_text())["files"]
    return {k.replace("pulse","events_api"):v.replace("from pulse import","from events_api import") for k,v in original.items()}

def connector():
    return json.loads((ROOT/"connector.json").read_text())["files"]

def notes():
    files=json.loads((ROOT/"app_template.json").read_text())["files"]
    files["settings.py"]="WORKSPACES = ['Personal', 'Projects']\n"
    return files

def package(files,stages,extras=None,readme=None):
    extra=dict(extras or {})
    reserved={name.lower() for name in files}|{"readme.txt"}
    for path,text in extra.items():
        if (not isinstance(path,str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*",path)
                or path.lower() in reserved or not isinstance(text,str)):
            raise ValueError("Invalid extra package file: "+str(path))
    if readme is None:
        readme="Mishima Genesis | Python 3.12\nReview sources, then run python -m unittest -v in this directory.\n"
    if not isinstance(readme,str):
        raise ValueError("Package README must be text.")
    buffer=io.BytesIO()
    with zipfile.ZipFile(buffer,"w",zipfile.ZIP_DEFLATED) as z:
        for group in stages:
            for name in group:z.writestr(name,files[name])
        for name in sorted(extra):z.writestr(name,extra[name])
        z.writestr("README.txt",readme)
    return base64.b64encode(buffer.getvalue()).decode("ascii")

# Each entry declares its prerequisites and one output. The planner searches
# for the shortest route to the requested output using currently available facts.
TOOLS=[
("Read examples",("csv",),"rows",transfer.read),
("Infer formula",("rows",),"tree",formula),
("Generate calculator",("rows","tree"),"source",emit),
("Load event template",("event",),"source",lambda _:events()),
("Load connector template",("connector",),"source",lambda _:connector()),
("Load notes template",("notes",),"source",lambda _:notes()),
("Check Python",("source",),"files",lambda files:mishima.validate({"name":"Mishima Genesis","files":files})),
("Order dependencies",("files",),"stages",mishima.stages_for),
("Package ZIP",("files","stages"),"zip",package)]

def plan(available,goal):
    start=frozenset(available)
    queue=deque([(start,[])])
    seen={start}
    while queue:
        have,path=queue.popleft()
        if goal in have:return path
        for task in TOOLS:
            _,needs,out,_=task
            nxt=have|{out}
            if nxt not in seen and have.issuperset(needs):
                seen.add(nxt)
                queue.append((nxt,path+[task]))
    raise ValueError("I need an event, connector or notes project, or labeled numeric examples.")

def export_selected(selected,context,connection=None):
    import registry
    name=selected.get("name","saved_tool")
    try:
        stored=connection is not None and name!="saved_tool"
        if stored:
            tree,rows=registry.load_skill(connection,name)
        else:
            tree,rows=registry.validate(selected.get("tree"),selected.get("rows"))
        fresh=None
        inputs=selected.get("inputs") or {}
        if inputs and selected.get("result") is not None:
            seen={tuple(sorted((k,v) for k,v in r.items() if k!="target")) for r in rows}
            if tuple(sorted(inputs.items())) not in seen:
                fresh=dict(inputs,target=selected["result"])
        bundle=None
        if stored:
            import versions
            bundle=versions.export_bundle(connection,name,tree,rows,fresh=fresh is not None)
    except ValueError as exc:
        return dict(answer="Could not export "+name+": "+str(exc),steps=["Saved skill: "+name,"Validate stored formula"]),context
    source=emit(rows,tree,fresh)
    extras={}
    if bundle is not None:
        if bundle["test_source"]:
            source["test_independent.py"]=bundle["test_source"]
        extras["PROVENANCE.json"]=bundle["provenance_json"]
    files=mishima.validate({"name":"Mishima Genesis","files":source})
    stages=mishima.stages_for(files)
    readme=None
    if bundle is not None:
        count=len(bundle["tests"])
        tests_note=(f"Stored independent tests: {count} rows in test_independent.py (held out from training; all passed at export)."
                    if count else "Stored independent tests: none stored for this tool.")
        readme=("Mishima Genesis | Python 3.12\n"
                f"Exported saved tool: {name} = {syn.show(tree)} (active version {bundle['active_version']}).\n"
                "Review calculator.py, test_calculator.py"+(", test_independent.py" if count else "")+
                " and PROVENANCE.json, then run python -m unittest -v in this directory.\n"
                f"test_calculator.py replays {len(rows)} saved training examples"+(" and the fresh query input" if fresh else "")+".\n"+
                tests_note+"\n"
                "PROVENANCE.json records the active version, provenance, digests and version history as data; it is not executed.\n")
    archive=package(files,stages,extras,readme)
    parts=[f"Exported saved formula {name} = {syn.show(tree)} as a Python module.",
           "Build order:\n"+"\n".join(f"{i}. "+", ".join(g) for i,g in enumerate(stages,1))]
    summary="Static checks passed. The ZIP includes tests for the saved examples"+(" and the fresh query input" if fresh else "")+"."
    if bundle is not None:
        count=len(bundle["tests"])
        summary+=(" Stored independent tests: "+str(count)+" included and passing.") if count else " No stored independent tests."
        summary+=" Provenance is in PROVENANCE.json. Extract it and run python -m unittest -v."
    else:
        summary+=" Extract it and run python -m unittest -v."
    parts.append(summary)
    steps=["Saved skill: "+name,"Validate stored formula"]
    if bundle is not None:
        steps.append("Check version and independent tests")
    steps+=["Generate calculator","Check Python","Order dependencies","Package ZIP"]
    return dict(answer="\n\n".join(parts),steps=steps,archive=archive),context

def respond(prompt,context,learning=None,connection=None):
    lines=prompt.splitlines()
    header=next((i for i,x in enumerate(lines) if "," in x and "target" in x.split(",")),None)
    q=(" ".join(lines[:header]) if header is not None else prompt).lower().strip()
    selected=context.get("selected") if isinstance(context,dict) else None
    export_words=r"\b(turn|convert|make|python|module|package|zip|export|download|calculator|code)\b"
    other_project=r"\b(events?|pubsub|publish.subscribe|connector|providers?|documents?|notes?|energy|manufacturing)\b"
    if header is not None:
        context={"csv":"\n".join(lines[header:])}
    else:
        if not learning and connection is not None:
            import registry
            routed=registry.route(connection,prompt,context)
            if routed:
                return routed
        if selected and re.search(export_words,q) and not re.search(other_project,q):
            return export_selected(selected,context,connection)
        import assistant
        chat=assistant.smalltalk(q,context,connection)
        if chat:
            return chat,context
        if re.search(r"\b(events?|pubsub|publish.subscribe)\b",q):context={"event":True}
        elif re.search(r"\b(connector|providers?)\b",q):context={"connector":True}
        elif re.search(r"\b(documents?|notes?)\b",q):context={"notes":True}
        elif re.search(r"\b(energy|manufacturing)\b",q):
            context={"csv":(ROOT/("energy.csv" if "energy" in q else "factory.csv")).read_text()}
        elif not (isinstance(context,dict) and any(k in context for k in ("csv","event","connector","notes","selected"))) or not re.search(r"\b(it|that|this|plan|dependencies|zip|package|export|stages|formula|build|files|download)\b",q):
            return dict(answer="In offline mode I can build a Python event framework, model connector or notes app, infer a formula from integer CSV examples, or reuse a saved formula when you give named integer inputs. Try “Plan an event framework” or attach a CSV with a target column. For open-ended questions, choose Model chat.",steps=[]),context
    goal="stages" if re.search(r"\b(plan|stages|dependencies|inspect|preview)\b",q) and not re.search(r"\b(zip|export|download)\b",q) else "zip"
    if "csv" in context and not re.search(r"\b(build|package|zip|export|download|module|python|generate)\b",q):goal="tree"
    values=context.copy()
    tasks=plan(values,goal)
    trace=None
    for title,needs,out,fn in tasks:
        if out=="tree" and learning is not None:
            import experience
            try:
                values[out],trace=experience.learn(learning,values["rows"])
            except ValueError as exc:
                if "No exact match" not in str(exc):raise
                values[out]=transfer.transfer(values["rows"],syn.load(ROOT/"library"))["tree"]
        else:
            values[out]=fn(*(values[k] for k in needs))
    parts=[]
    if "tree" in values:parts.append("Formula matching all "+str(len(values["rows"]))+" examples:\n"+syn.show(values["tree"])+"\nThis is a fit, not proof that it works for new inputs.")
    if trace:
        status="Learned from this fit." if trace["added"] else "Already learned; no repeat update."
        parts.append(f"First guess: {trace['first']}\nMatching formula ranked {trace['position']} of {trace['size']} three-input candidates before this update. {status}")
    elif learning is not None and "tree" in values:
        parts.append("No update: only direct, distinct three-input formulas are used for learning.")
    if "stages" in values:
        parts.append("Build order:\n"+"\n".join(f"{i}. "+", ".join(g) for i,g in enumerate(values["stages"],1)))
        parts.append("Static checks passed. The ZIP includes tests. Extract it and run python -m unittest -v." if "zip" in values else "Static checks passed. Say “Package it” to download the project.")
    return dict(answer="\n\n".join(parts),steps=[t[0] for t in tasks],archive=values.get("zip")),context

def session(db,body):
    sid=body.get("id","")
    with closing(sqlite3.connect(db,timeout=10)) as c,c:
        c.execute("CREATE TABLE IF NOT EXISTS threads(id TEXT PRIMARY KEY,title TEXT,context TEXT)")
        c.execute("CREATE TABLE IF NOT EXISTS turns(id TEXT,q TEXT,reply TEXT)")
        c.execute("CREATE TABLE IF NOT EXISTS experience(id TEXT PRIMARY KEY, weights TEXT, first_guess TEXT, winner TEXT, position INT, size INT)")
        if body.get("action")=="undo":
            c.execute("BEGIN IMMEDIATE")
            current=c.execute("SELECT id FROM experience ORDER BY rowid DESC LIMIT 1").fetchone()
            if not current or current[0]!=body.get("last"):
                raise ValueError("Learning history changed. Refresh first.")
            c.execute("DELETE FROM experience WHERE id=?",current)
        provider=os.getenv("AI_PROVIDER","ollama")
        endpoint=os.getenv("AI_ORIGIN") or ("http://127.0.0.1:11434" if provider=="ollama" else "https://api.openai.com")
        context={}
        if sid:
            row=c.execute("SELECT context FROM threads WHERE id=?",(sid,)).fetchone()
            if not row:raise ValueError("Unknown chat")
            context=json.loads(row[0])
        history=[dict(prompt=q,**json.loads(r)) for q,r in c.execute("SELECT q,reply FROM turns WHERE id=? ORDER BY rowid DESC LIMIT 25",(sid,))][::-1]
        if body.get("action")=="send":
            q=body["prompt"].strip()
            if not 1<=len(q)<=12000:raise ValueError("Enter 1–12,000 characters.")
            if q.startswith("/"):
                from registry import command
                res=dict(answer=command(c,q,context,formula),steps=["Local capability library"])
            elif body.get("mode")=="model":
                if not os.getenv("AI_MODEL"):raise ValueError("Set AI_MODEL before starting the server to enable model chat.")
                text="\n".join("User: "+h["prompt"][:1500]+"\nAssistant: "+h["answer"][:1500] for h in history[-4:])
                try:res=dict(answer=ask(text+"\nUser: "+q),steps=["Model chat · "+provider])
                except ProviderError as e:raise ValueError(str(e)) from e
            else:res,context=respond(q,context,c if body.get("mode")=="learn" else None,c)
            if not sid:
                sid=uuid.uuid4().hex
                c.execute("INSERT INTO threads VALUES(?,?,?)",(sid,q.splitlines()[0][:50],"{}"))
            c.execute("UPDATE threads SET context=? WHERE id=?",(json.dumps(context),sid))
            c.execute("INSERT INTO turns VALUES(?,?,?)",(sid,q,json.dumps(res)))
            history.append(dict(prompt=q,**res))
        threads=c.execute("SELECT t.id,t.title FROM threads t JOIN turns m ON t.id=m.id GROUP BY t.id ORDER BY MAX(m.rowid) DESC LIMIT 50").fetchall()
        last=c.execute("SELECT id,winner FROM experience ORDER BY rowid DESC LIMIT 1").fetchone()
        count=c.execute("SELECT count(*) FROM experience").fetchone()[0]
        return dict(last=last,count=count,id=sid,history=history,threads=threads,model=os.getenv("AI_MODEL",""),endpoint=endpoint)

