"""Saved-tool versions, held-out tests, provenance, staged repairs and rollback."""
import hashlib,json,re
import synthesis as syn
import transfer
import registry

VERSIONS_TABLE=("CREATE TABLE IF NOT EXISTS skill_versions("
                "name TEXT,version INTEGER,tree TEXT,training TEXT,provenance TEXT,state TEXT,"
                "PRIMARY KEY(name,version))")
TESTS_TABLE=("CREATE TABLE IF NOT EXISTS skill_tests("
             "name TEXT PRIMARY KEY,tests TEXT,digest TEXT)")
KINDS={"initial","repair","rollback","legacy-import"}
STATES={"active","staged","superseded"}


def ensure(c):
    c.execute(VERSIONS_TABLE)
    c.execute(TESTS_TABLE)


def digest(obj):
    raw=json.dumps(obj,sort_keys=True,separators=(",",":"),ensure_ascii=True)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def rows_digest(rows):
    canonical=sorted(rows,key=lambda r:json.dumps(r,sort_keys=True,separators=(",",":")))
    return digest(canonical)


def keys_for(tree):
    return set(registry.NAME_RE.findall(syn.show(tree)))


def input_key(row,keys):
    return tuple((k,row[k]) for k in sorted(keys))


def has_skill(c,name):
    return c.execute("SELECT 1 FROM skills WHERE name=?",(name,)).fetchone() is not None


def require_skill(c,name):
    if not has_skill(c,name):
        raise ValueError("Unknown tool. Try /tools")


def make_provenance(kind,source,tree,training,tests=None,**extra):
    tests=tests or []
    prov=dict(kind=kind,source=source,tree_digest=digest(tree),
              training_examples=len(training),training_digest=rows_digest(training),
              test_examples=len(tests),test_digest=rows_digest(tests) if tests else None,
              test_result="passed" if tests else "none")
    prov.update(extra)
    return prov


def check_provenance(prov,tree,training):
    if not isinstance(prov,dict):raise ValueError("provenance is not an object")
    if prov.get("kind") not in KINDS:raise ValueError("invalid provenance kind")
    if not isinstance(prov.get("source"),str) or not prov["source"]:raise ValueError("invalid provenance source")
    if type(prov.get("training_examples")) is not int or prov["training_examples"]!=len(training):
        raise ValueError("training example count does not match")
    if prov.get("tree_digest")!=digest(tree):raise ValueError("tree digest does not match")
    if prov.get("training_digest")!=rows_digest(training):raise ValueError("training digest does not match")
    if type(prov.get("test_examples")) is not int or not 0<=prov["test_examples"]<=100:
        raise ValueError("invalid test example count")
    if prov["test_examples"]==0 and prov.get("test_digest") is not None:
        raise ValueError("test digest without tests")
    if prov["test_examples"] and not isinstance(prov.get("test_digest"),str):
        raise ValueError("missing test digest")
    if prov["kind"]=="repair" and type(prov.get("base_version")) is not int:
        raise ValueError("repair provenance lacks base version")
    if prov["kind"]=="rollback" and type(prov.get("rolled_back_to")) is not int:
        raise ValueError("rollback provenance lacks target version")
    return prov


def ensure_history(c):
    """Make additive version/test tables and import pre-v1.10 skills as legacy version 1."""
    ensure(c)
    rows=c.execute("SELECT s.name,s.tree,s.training FROM skills s "
                   "WHERE NOT EXISTS (SELECT 1 FROM skill_versions v WHERE v.name=s.name) "
                   "ORDER BY s.name").fetchall()
    for name,raw_tree,raw_training in rows:
        try:
            name=syn.check(name)
            tree=json.loads(raw_tree);training=json.loads(raw_training)
            tree,training=registry.validate(tree,training)
            prov=make_provenance("legacy-import","v1.9 skills row",tree,training,
                                 note="Backfilled from a saved tool that predates version history.")
            c.execute("INSERT INTO skill_versions VALUES(?,?,?,?,?,?)",
                      (name,1,json.dumps(tree),json.dumps(training),json.dumps(prov),"active"))
        except Exception:
            # A damaged legacy row is left unversioned; /verify reports it instead of blessing it.
            pass


def load_versions(c,name):
    ensure_history(c)
    result=[]
    for version,raw_tree,raw_training,raw_prov,state in c.execute(
            "SELECT version,tree,training,provenance,state FROM skill_versions WHERE name=? ORDER BY version",(name,)):
        try:
            if type(version) is not int or version<1:raise ValueError("invalid version number")
            if state not in STATES:raise ValueError("invalid version state")
            tree=json.loads(raw_tree);training=json.loads(raw_training)
            tree,training=registry.validate(tree,training)
            prov=check_provenance(json.loads(raw_prov),tree,training)
            result.append(dict(version=version,tree=tree,training=training,provenance=prov,state=state,error=None))
        except Exception as exc:
            result.append(dict(version=version if type(version) is int else 0,tree=None,training=None,
                               provenance=None,state=str(state),error=str(exc) or "invalid stored version"))
    return result


def active_version(versions,name):
    active=[v for v in versions if v["state"]=="active"]
    if len(active)!=1:
        raise ValueError("Stored version history for "+name+" does not have exactly one active version.")
    if active[0]["error"]:
        raise ValueError("Active version "+str(active[0]["version"])+" for "+name+" failed its checks: "+active[0]["error"])
    return active[0]


def validate_tests(tests,keys):
    if not isinstance(tests,list) or not 1<=len(tests)<=100:
        raise ValueError("Independent tests need 1-100 rows.")
    fields=set(keys)|{"target"};seen=set();clean=[]
    for row in tests:
        if not isinstance(row,dict) or set(row)!=fields:
            raise ValueError("Independent test fields must match saved tool inputs.")
        if any(type(v) is not int or abs(v)>=10**15 for v in row.values()):
            raise ValueError("Independent tests must use bounded integer values.")
        k=input_key(row,keys)
        if k in seen:raise ValueError("Independent test inputs must be distinct.")
        seen.add(k);clean.append(dict(row))
    return clean


def load_tests(c,name,keys):
    found=c.execute("SELECT tests,digest FROM skill_tests WHERE name=?",(name,)).fetchone()
    if not found:return []
    try:
        tests=validate_tests(json.loads(found[0]),keys)
        if not isinstance(found[1],str) or found[1]!=rows_digest(tests):
            raise ValueError("digest mismatch")
        return tests
    except Exception as exc:
        raise ValueError("Stored independent tests failed their checks.") from exc


def training_overlap(tests,versions,keys):
    trained=set()
    for v in versions:
        if v["error"]:continue
        for row in v["training"]:
            if keys<=set(row):trained.add(input_key(row,keys))
    return sorted({input_key(row,keys) for row in tests}&trained)


def evaluate(tree,rows):
    failures=[]
    for row in rows:
        inputs={k:v for k,v in row.items() if k!="target"}
        try:
            got=syn.value(tree,inputs)
            if got.bit_length()>4096:raise ValueError("Result too large.")
        except Exception as exc:
            failures.append(dict(input=inputs,expected=row["target"],got=None,error=str(exc) or "evaluation failed"))
        else:
            if got!=row["target"]:
                failures.append(dict(input=inputs,expected=row["target"],got=got,error=None))
    return failures


def failure_details(failures,limit=5):
    lines=[]
    for f in failures[:limit]:
        fields=", ".join(f"{k}={f['input'][k]}" for k in sorted(f["input"]))
        if f["error"]:lines.append(f"- {fields}: evaluation error ({f['error']}); expected {f['expected']}.")
        else:lines.append(f"- {fields}: expected {f['expected']}, got {f['got']}.")
    if len(failures)>limit:lines.append(f"- ... and {len(failures)-limit} more.")
    return "\n".join(lines)


def record_initial(c,name,tree,training):
    ensure(c)
    prov=make_provenance("initial","/save",tree,training,note="No independent tests at save time.")
    c.execute("INSERT INTO skill_versions VALUES(?,?,?,?,?,?)",
              (name,1,json.dumps(tree),json.dumps(training),json.dumps(prov),"active"))


def history_line(v):
    if v["error"]:return f"v{v['version']} [{v['state']}]: [invalid stored version: {v['error']}]"
    p=v["provenance"];bits=[]
    kind=p["kind"]
    if kind=="initial":
        bits.append("initial save via /save")
    elif kind=="legacy-import":
        bits.append("legacy-import from a v1.9 saved row")
    elif kind=="repair":
        extra=f" ({p['repair_examples']} new examples)" if type(p.get("repair_examples")) is int else ""
        bits.append(f"repair from v{p.get('base_version')} via /repair{extra}")
    elif kind=="rollback":
        bits.append(f"rollback to v{p.get('rolled_back_to')} from v{p.get('from_version')} via /rollback")
    bits.append(f"training {len(v['training'])} rows, digest {p['training_digest'][:12]}")
    if p.get("test_examples"):
        bits.append(f"independent tests {p['test_examples']} rows, digest {str(p.get('test_digest'))[:12]}")
    else:
        bits.append("no independent tests at creation")
    bits.append(f"tree digest {p['tree_digest'][:12]}")
    return f"v{v['version']} [{v['state']}]: {syn.show(v['tree'])} | "+" | ".join(bits)


def history(c,name):
    versions=load_versions(c,name)
    if not versions:
        raise ValueError("Saved tool "+name+" has no readable version history; it may predate v1.10 and fail its checks. Try /verify "+name+".")
    active=[v for v in versions if v["state"]=="active"]
    label=f"active version {active[0]['version']}" if len(active)==1 else "no unique active version"
    return f"History for {name} ({label}):\n"+"\n".join(history_line(v) for v in versions)


def add_tests(c,name,csv_text):
    versions=load_versions(c,name)
    if not versions:raise ValueError("Saved tool "+name+" has no readable version history. Try /verify "+name+".")
    active=active_version(versions,name);keys=keys_for(active["tree"])
    rows=transfer.read(csv_text)
    inputs=set(rows[0])-{"target"}
    if inputs!=keys:
        raise ValueError("Independent test inputs must match saved tool inputs: "+", ".join(sorted(keys))+".")
    try:existing=load_tests(c,name,keys)
    except ValueError as exc:
        raise ValueError(str(exc)+" Clear them with /tests clear "+name+" first.") from exc
    if len(existing)+len(rows)>100:raise ValueError("Independent tests are limited to 100 rows.")
    existing_keys={input_key(r,keys) for r in existing}
    if any(input_key(r,keys) in existing_keys for r in rows):
        raise ValueError("A supplied test input is already stored. Independent test inputs must be distinct.")
    if training_overlap(rows,versions,keys):
        raise ValueError("Independent tests must not overlap saved training rows.")
    combined=validate_tests(existing+[dict(r) for r in rows],keys)
    c.execute("INSERT OR REPLACE INTO skill_tests VALUES(?,?,?)",(name,json.dumps(combined),rows_digest(combined)))
    return (f"Added {len(rows)} independent test rows to {name} (now {len(combined)}). "
            f"They were not used for fitting. Check with /verify {name}.")


def show_tests(c,name):
    versions=load_versions(c,name)
    if not versions:raise ValueError("Saved tool "+name+" has no readable version history. Try /verify "+name+".")
    active=active_version(versions,name);keys=keys_for(active["tree"])
    tests=load_tests(c,name,keys)
    if not tests:return f"No independent tests stored for {name}."
    fields=sorted(keys)+["target"]
    lines=[f"Independent tests for {name}: {len(tests)} rows (held out from training)",",".join(fields)]
    for row in tests[:10]:lines.append(",".join(str(row[k]) for k in fields))
    if len(tests)>10:lines.append(f"... and {len(tests)-10} more")
    return "\n".join(lines)


def clear_tests(c,name):
    found=c.execute("SELECT tests FROM skill_tests WHERE name=?",(name,)).fetchone()
    if not found:raise ValueError("No independent tests stored for "+name+".")
    try:count=len(json.loads(found[0]))
    except Exception:count=None
    c.execute("DELETE FROM skill_tests WHERE name=?",(name,))
    if count is None:
        return f"Cleared unreadable stored independent tests for {name}. Saved versions and training rows are unchanged."
    return f"Cleared {count} independent test rows for {name}. Saved versions and training rows are unchanged."


def verify_skill(c,name):
    if not has_skill(c,name):raise ValueError("Unknown tool. Try /tools")
    versions=load_versions(c,name);problems=[]
    active=None;keys=None;tests=[];tests_ok=False
    if not versions:
        problems.append("No readable version history (the tool may predate v1.10 and fail its checks).")
    else:
        actives=[v for v in versions if v["state"]=="active"]
        if len(actives)!=1:problems.append("Version history does not have exactly one active version.")
        else:
            active=actives[0]
            if active["error"]:
                problems.append(f"Active version {active['version']} failed its checks: {active['error']}")
            else:keys=keys_for(active["tree"])
    live_tree=None;live_rows=None;live_error=None
    try:live_tree,live_rows=registry.load_skill(c,name)
    except Exception as exc:live_error=str(exc) or "stored formula failed its checks"
    if live_error:problems.append("Stored saved tool failed its checks: "+live_error)
    if active and not active["error"] and not live_error:
        if live_tree!=active["tree"] or live_rows!=active["training"]:
            problems.append(f"Stored saved tool differs from active version {active['version']} snapshot.")
    if keys is None and live_tree is not None:keys=keys_for(live_tree)
    if keys is not None:
        try:
            tests=load_tests(c,name,keys);tests_ok=True
            overlap=training_overlap(tests,versions,keys) if versions else []
            if overlap:problems.append(f"Stored independent tests overlap {len(overlap)} saved training input(s).")
        except ValueError as exc:
            problems.append(str(exc));tests=[];tests_ok=False
    eval_tree=live_tree if live_tree is not None else (active["tree"] if active and not active["error"] else None)
    test_fail=[]
    if tests_ok and tests and eval_tree is not None:
        test_fail=evaluate(eval_tree,tests)
        if test_fail:problems.append(f"{len(test_fail)} of {len(tests)} independent tests failed.")
    version_label=f"active version: {active['version']}" if active else "no readable active version"
    lines=[f"Verification {'FAILED' if problems else 'passed'} for {name} ({version_label})."]
    if problems:
        lines.append("Problems:")
        lines+=["- "+p for p in problems]
    if live_tree is not None:
        lines.append(f"Training rows replayed: {len(live_rows)}.")
    elif active and not active["error"]:
        lines.append(f"Active version {active['version']} snapshot validated: {syn.show(active['tree'])} ({len(active['training'])} training rows).")
    if tests_ok:
        if tests:
            passed=len(tests)-len(test_fail)
            lines.append(f"Independent tests: {passed} passed, {len(test_fail)} failed.")
            if test_fail:
                lines.append("Failed independent tests:")
                lines.append(failure_details(test_fail))
        else:
            lines.append(f"Independent tests: none stored (training replay only; add held-out rows with a CSV message, then /tests add {name}).")
    elif keys is not None:
        lines.append("Independent tests: could not be checked.")
    return "\n".join(lines)


def stage_repair(c,name,repair_rows,infer):
    versions=load_versions(c,name)
    if not versions:raise ValueError("Saved tool "+name+" has no readable version history. Try /verify "+name+".")
    active=active_version(versions,name);keys=keys_for(active["tree"])
    staged=[v for v in versions if v["state"]=="staged"]
    if staged:
        raise ValueError(f"A staged repair already exists for {name} (version {staged[0]['version']}). "
                         f"Use /approve {name} or /repair discard {name}.")
    repair_fields=set(repair_rows[0])-{"target"}
    if repair_fields!=keys:
        raise ValueError("Repair examples must match saved tool inputs: "+", ".join(sorted(keys))+".")
    tests=load_tests(c,name,keys)
    repair_keys=[input_key(r,keys) for r in repair_rows]
    tests_keys={input_key(r,keys) for r in tests}
    if any(k in tests_keys for k in repair_keys):
        raise ValueError("Repair examples must not overlap stored independent tests. Keep tests held out.")
    active_keys={input_key(r,keys) for r in active["training"]}
    if any(k in active_keys for k in repair_keys):
        raise ValueError("Repair examples must be new rows, not already in saved training data.")
    new_training=[dict(r) for r in active["training"]]+[dict(r) for r in repair_rows]
    if len(new_training)>100:raise ValueError("Combined training data would exceed 100 rows.")
    fit_rows=[{**{k:r[k] for k in sorted(keys)},"target":r["target"]} for r in active["training"]]+[dict(r) for r in repair_rows]
    try:tree=infer(fit_rows)
    except ValueError as exc:raise ValueError("Could not fit a repair candidate: "+str(exc)) from exc
    try:tree,checked=registry.validate(tree,new_training)
    except ValueError as exc:raise ValueError("Repair candidate failed validation: "+str(exc)) from exc
    if keys_for(tree)!=keys:
        raise ValueError("Repair candidate changes the tool inputs from "+", ".join(sorted(keys))+
                         " to "+", ".join(sorted(keys_for(tree)))+". Nothing was staged.")
    old_fail=evaluate(tree,active["training"])
    if old_fail:
        raise ValueError("Repair candidate regressed on saved training rows; nothing was staged.\n"+failure_details(old_fail,3))
    test_fail=evaluate(tree,tests)
    if test_fail:
        raise ValueError(f"Repair candidate regressed on {len(test_fail)} of {len(tests)} independent test(s); nothing was staged.\n"+
                         failure_details(test_fail,3))
    next_version=max(v["version"] for v in versions)+1
    prov=make_provenance("repair","/repair",tree,new_training,tests=tests,base_version=active["version"],
                         repair_examples=len(repair_rows),saved_training_replayed=len(active["training"]),
                         note="Staged repair; active version unchanged until /approve.")
    c.execute("INSERT INTO skill_versions VALUES(?,?,?,?,?,?)",
              (name,next_version,json.dumps(tree),json.dumps(checked),json.dumps(prov),"staged"))
    current_fail=evaluate(active["tree"],tests) if tests else []
    live_note=""
    try:
        live_tree,live_rows=registry.load_skill(c,name)
        if live_tree!=active["tree"] or live_rows!=active["training"]:
            live_note=f"The live saved row differs from active version {active['version']}; it remains unchanged until approval."
    except ValueError:
        live_note=f"The live saved row currently fails its checks; it remains unchanged until approval."
    lines=[f"Staged repair for {name} as version {next_version} (not active yet). Active version {active['version']} is unchanged.",
           "Candidate formula: "+syn.show(tree),
           f"Repair examples: {len(repair_rows)}; combined training rows: {len(checked)}."]
    if live_note:lines.append(live_note)
    checks=f"Regression checks: {len(active['training'])} saved training rows replayed; "
    checks+=f"{len(tests)} independent tests passed." if tests else "no independent tests stored."
    lines.append(checks)
    if current_fail:
        lines.append(f"Active version {active['version']} currently fails {len(current_fail)} of {len(tests)} independent test(s); candidate passes all {len(tests)}.")
    lines.append(f"Approve with /approve {name} or discard with /repair discard {name}.")
    return "\n".join(lines)


def approve(c,name):
    versions=load_versions(c,name)
    staged=[v for v in versions if v["state"]=="staged"]
    if not staged:raise ValueError("No staged repair for "+name+".")
    staged=staged[0]
    if staged["error"]:raise ValueError(f"Staged repair version {staged['version']} failed its checks: {staged['error']}")
    active=active_version(versions,name)
    prov=staged["provenance"]
    if prov.get("kind")!="repair":raise ValueError("Staged version is not a repair.")
    if prov.get("base_version")!=active["version"]:
        raise ValueError(f"Staged repair is stale: it was based on version {prov.get('base_version')} but active version is {active['version']}. "
                         f"Discard with /repair discard {name} and stage again.")
    if not has_skill(c,name):raise ValueError("Saved tool "+name+" is missing; restore the saved row before approval.")
    keys=keys_for(active["tree"])
    if keys_for(staged["tree"])!=keys:
        raise ValueError("Staged repair changes saved tool inputs; approval rejected.")
    tests=load_tests(c,name,keys)
    if training_overlap(tests,versions,keys):
        raise ValueError("Stored independent tests overlap training data; approval rejected and active version unchanged.")
    old_fail=evaluate(staged["tree"],active["training"])
    if old_fail:
        raise ValueError("Staged repair failed saved training rows; approval rejected and active version unchanged.\n"+
                         failure_details(old_fail,3))
    test_fail=evaluate(staged["tree"],tests)
    if test_fail:
        raise ValueError(f"Staged repair failed {len(test_fail)} of {len(tests)} independent test(s); approval rejected and version {active['version']} remains active.\n"+
                         failure_details(test_fail,3))
    live_note=""
    try:
        live_tree,live_rows=registry.load_skill(c,name)
        if live_tree!=active["tree"] or live_rows!=active["training"]:
            live_note=f" The live saved row differed from version {active['version']} and was repaired."
    except ValueError:
        live_note=f" The live saved row differed from version {active['version']} (it failed its checks) and was repaired."
    c.execute("UPDATE skill_versions SET state='superseded' WHERE name=? AND version=?",(name,active["version"]))
    c.execute("UPDATE skill_versions SET state='active' WHERE name=? AND version=?",(name,staged["version"]))
    updated=c.execute("UPDATE skills SET tree=?,training=? WHERE name=?",
                      (json.dumps(staged["tree"]),json.dumps(staged["training"]),name)).rowcount
    if updated!=1:raise ValueError("Saved tool "+name+" could not be updated.")
    registry.load_skill(c,name)
    answer=(f"Approved repair: {name} is now version {staged['version']} = {syn.show(staged['tree'])}. "
            f"Version {active['version']} is kept in history."+live_note)
    checks=f"{len(active['training'])} saved training rows"
    checks+=f" and {len(tests)} independent tests" if tests else " (no independent tests stored)"
    answer+=f" Regression checks passed: {checks}. Roll back with /rollback {name} {active['version']}."
    return answer


def discard_repair(c,name):
    versions=load_versions(c,name)
    staged=[v for v in versions if v["state"]=="staged"]
    if not staged:raise ValueError("No staged repair for "+name+".")
    c.execute("DELETE FROM skill_versions WHERE name=? AND state='staged'",(name,))
    active=[v for v in versions if v["state"]=="active"]
    label=f"version {active[0]['version']}" if active else "the saved version"
    versions_text=", ".join(str(v["version"]) for v in staged)
    return f"Discarded staged repair version {versions_text} for {name}. Active {label} is unchanged."


def rollback(c,name,target):
    versions=load_versions(c,name)
    if not versions:raise ValueError("Saved tool "+name+" has no readable version history. Try /verify "+name+".")
    staged=[v for v in versions if v["state"]=="staged"]
    if staged:
        raise ValueError(f"A staged repair exists for {name} (version {staged[0]['version']}). "
                         f"Use /approve {name} or /repair discard {name} first.")
    active=active_version(versions,name)
    target_row=next((v for v in versions if v["version"]==target),None)
    if not target_row:raise ValueError(f"Unknown version {target} for {name}. Try /history {name}.")
    if target_row["error"]:raise ValueError(f"Version {target} failed its checks and cannot be restored: {target_row['error']}")
    if target==active["version"]:raise ValueError(f"Version {target} is already active for {name}.")
    if target_row["state"]=="staged":raise ValueError(f"Version {target} is staged and has not been approved.")
    keys=keys_for(active["tree"])
    if keys_for(target_row["tree"])!=keys:
        raise ValueError(f"Version {target} uses different inputs; rollback rejected.")
    tests=load_tests(c,name,keys)
    if training_overlap(tests,versions,keys):
        raise ValueError("Stored independent tests overlap training data; rollback rejected and active version unchanged.")
    test_fail=evaluate(target_row["tree"],tests)
    if test_fail:
        raise ValueError(f"Version {target} fails {len(test_fail)} of {len(tests)} independent test(s); rollback rejected and version {active['version']} remains active.\n"+
                         failure_details(test_fail,3))
    training_fail=evaluate(target_row["tree"],target_row["training"])
    if training_fail:
        raise ValueError(f"Version {target} failed saved training rows; rollback rejected.\n"+failure_details(training_fail,3))
    next_version=max(v["version"] for v in versions)+1
    prov=make_provenance("rollback","/rollback",target_row["tree"],target_row["training"],tests=tests,
                         rolled_back_to=target,from_version=active["version"],
                         note="Verified rollback appended as a new active version.")
    c.execute("UPDATE skill_versions SET state='superseded' WHERE name=? AND version=?",(name,active["version"]))
    c.execute("INSERT INTO skill_versions VALUES(?,?,?,?,?,?)",
              (name,next_version,json.dumps(target_row["tree"]),json.dumps(target_row["training"]),json.dumps(prov),"active"))
    updated=c.execute("UPDATE skills SET tree=?,training=? WHERE name=?",
                      (json.dumps(target_row["tree"]),json.dumps(target_row["training"]),name)).rowcount
    if updated!=1:raise ValueError("Saved tool "+name+" could not be updated.")
    registry.load_skill(c,name)
    answer=(f"Rolled back {name} to version {target} as new version {next_version} = {syn.show(target_row['tree'])}. "
            f"Version {active['version']} is kept in history.")
    if tests:
        answer+=f" Verified: {len(target_row['training'])} training rows and {len(tests)} independent tests passed."
    else:
        answer+=f" Verified: {len(target_row['training'])} training rows passed (no independent tests stored)."
    return answer


def independent_test_source(tests,keys):
    fields=sorted(keys)
    cases=[({k:row[k] for k in fields},row["target"])
           for row in sorted(tests,key=lambda r:input_key(r,keys))]
    return ("import unittest\n"
            "from calculator import calculate\n\n"
            "INDEPENDENT_CASES = "+repr(cases)+"\n\n"
            "class TestStoredIndependentExamples(unittest.TestCase):\n"
            "    def test_stored_independent_examples(self):\n"
            "        for row, expected in INDEPENDENT_CASES:\n"
            "            with self.subTest(row=row):\n"
            "                self.assertEqual(calculate(row), expected)\n")

def export_provenance(name,versions,active,tree,rows,tests,fresh):
    history=[]
    for v in versions:
        if v["error"]:
            history.append(dict(version=v["version"],state=v["state"],error=v["error"]))
        else:
            history.append(dict(version=v["version"],state=v["state"],formula=syn.show(v["tree"]),
                                tree_digest=digest(v["tree"]),training_examples=len(v["training"]),
                                training_digest=rows_digest(v["training"]),provenance=v["provenance"]))
    return {
        "format":"mishima-saved-tool-export",
        "format_version":1,
        "name":name,
        "active_version":active["version"],
        "formula":syn.show(tree),
        "tree_digest":digest(tree),
        "training_examples":len(rows),
        "training_digest":rows_digest(rows),
        "independent_test_examples":len(tests),
        "independent_test_digest":rows_digest(tests) if tests else None,
        "independent_test_results":{"passed":len(tests),"failed":0},
        "fresh_query_included":bool(fresh),
        "provenance":active["provenance"],
        "version_history":history,
    }

def export_bundle(c,name,tree,rows,fresh=False):
    versions=load_versions(c,name)
    if not versions:
        raise ValueError("Saved tool "+name+" has no readable version history. Try /verify "+name+".")
    active=active_version(versions,name)
    if active["tree"]!=tree or active["training"]!=rows:
        raise ValueError(f"Live saved row differs from active version {active['version']} snapshot. "
                         f"Run /verify {name}; repair and /approve it, or /rollback, before exporting.")
    keys=keys_for(tree)
    try:
        tests=load_tests(c,name,keys)
    except ValueError as exc:
        raise ValueError(str(exc)+" Clear them with /tests clear "+name+" and add held-out rows again before exporting.") from exc
    if tests and training_overlap(tests,versions,keys):
        raise ValueError("Stored independent tests overlap saved training rows. Clear or replace them with /tests clear "+name+" before exporting.")
    failures=evaluate(tree,tests) if tests else []
    if failures:
        raise ValueError(f"Stored independent tests failed: {len(failures)} of {len(tests)} rows did not match the saved formula. "
                         f"Run /verify {name}; repair it with /repair {name} or clear tests with /tests clear {name} before exporting.\n"+
                         failure_details(failures,3))
    doc=export_provenance(name,versions,active,tree,rows,tests,fresh)
    return dict(active_version=active["version"],tests=tests,
                test_source=independent_test_source(tests,keys) if tests else None,
                provenance=doc,provenance_json=json.dumps(doc,indent=2,sort_keys=True,ensure_ascii=True)+"\n")

def command(c,words,context,infer):
    registry.ensure(c)
    ensure_history(c)
    op=words[0]
    if op in ("/history","/versions"):
        if len(words)!=2:raise ValueError("Use /history name")
        name=syn.check(words[1]);require_skill(c,name)
        return history(c,name)
    if op=="/tests":
        if len(words)<2:raise ValueError("Use /tests show name, /tests add name or /tests clear name")
        action=words[1]
        if action not in ("show","add","clear") or len(words)!=3:
            raise ValueError("Use /tests show name, /tests add name or /tests clear name")
        name=syn.check(words[2]);require_skill(c,name)
        if action=="add":
            if "csv" not in context:
                raise ValueError("Send a CSV of held-out test rows in this chat first, then use /tests add "+name+".")
            return add_tests(c,name,context["csv"])
        if action=="show":return show_tests(c,name)
        return clear_tests(c,name)
    if op=="/verify":
        if len(words)!=2:raise ValueError("Use /verify name")
        return verify_skill(c,syn.check(words[1]))
    if op=="/repair":
        if len(words)>=2 and words[1]=="discard":
            if len(words)!=3:raise ValueError("Use /repair discard name")
            name=syn.check(words[2]);require_skill(c,name)
            return discard_repair(c,name)
        if len(words)!=2:raise ValueError("Use /repair name (with repair CSV examples in this chat) or /repair discard name")
        name=syn.check(words[1]);require_skill(c,name)
        if "csv" not in context:
            raise ValueError("Send a CSV of repair examples in this chat first, then use /repair "+name+".")
        return stage_repair(c,name,transfer.read(context["csv"]),infer)
    if op=="/approve":
        if len(words)!=2:raise ValueError("Use /approve name")
        name=syn.check(words[1]);require_skill(c,name)
        return approve(c,name)
    if op=="/rollback":
        if len(words)!=3 or not re.fullmatch(r"[1-9][0-9]*",words[2]):
            raise ValueError("Use /rollback name version")
        name=syn.check(words[1]);require_skill(c,name)
        return rollback(c,name,int(words[2]))
    raise ValueError("Use /history, /tests, /verify, /repair, /approve or /rollback")
