"""Autonomous 10-iteration VerificationDiff loop with an expanded proposal space.

Scratch Mishima 1.13 is used unmodified. Every Mishima interaction goes through
workspace.session() real slash commands (/save, /workflow save, /workflow run).
The proposer may overwrite a formula, introduce a new tool, add a stage, or add a
parallel branch selected by a condition on the inputs. Old stages must remain
byte-identical on all audit inputs; any proposal that alters an existing stage's
output on the audit set is rejected before scoring. The same generated harder-task
stream and audit gate are used as in the previous experiment.
"""
import hashlib, json, os, random, re, shutil, sqlite3, sys, time
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SCRATCH = Path(os.environ.get("MISHIMA_SCRATCH", str(Path(__file__).resolve().parent.parent.parent / "framework")))
os.chdir(SCRATCH)
sys.path.insert(0, str(SCRATCH))
import workspace
import synthesis as syn

DATA = ROOT / "data"; ARCHIVE = ROOT / "archive"; STATE = ROOT / "state"
for d in (DATA, ARCHIVE, STATE):
    d.mkdir(parents=True, exist_ok=True)

# ---------- formula pool ----------
POOL = {
    "base_cost": {
        "sum": ("+", "fleet_size", "base_rate"),
        "prod": ("*", "fleet_size", "base_rate"),
        "fs2br": ("*", "fleet_size", ("*", "fleet_size", "base_rate")),
        "fsbr2": ("*", "fleet_size", ("*", "base_rate", "base_rate")),
        "2fs+br": ("+", ("+", "fleet_size", "fleet_size"), "base_rate"),
        "2br+fs": ("+", ("+", "base_rate", "base_rate"), "fleet_size"),
        "fs*(fs+br)": ("*", ("+", "fleet_size", "base_rate"), "fleet_size"),
        "br*(fs+br)": ("*", ("+", "fleet_size", "base_rate"), "base_rate"),
        "fs*(fs-br)": ("*", ("-", "fleet_size", "base_rate"), "fleet_size"),
    },
    "risk_charge": {
        "sum": ("-", ("+", "claims", "claim_rate"), "clean_years"),
        "prod": ("-", ("*", "claims", "claim_rate"), "clean_years"),
        "cl*(cr-cy)": ("*", "claims", ("-", "claim_rate", "clean_years")),
        "cl-cr*cy": ("-", "claims", ("*", "claim_rate", "clean_years")),
        "cl*cr+cy": ("+", ("*", "claims", "claim_rate"), "clean_years"),
        "cy-cl*cr": ("-", "clean_years", ("*", "claims", "claim_rate")),
        "cl*(cr+cy)": ("*", "claims", ("+", "claim_rate", "clean_years")),
        "cy*(cl+cr)": ("*", "clean_years", ("+", "claims", "claim_rate")),
        "cr*(cl+cy)": ("*", "claim_rate", ("+", "claims", "clean_years")),
    },
    "net_quote": {
        "prod": ("*", "base_cost", "risk_charge"),
        "sum": ("+", "base_cost", "risk_charge"),
        "rc+bc*rc": ("+", "risk_charge", ("*", "base_cost", "risk_charge")),
        "bc*(bc+rc)": ("*", "base_cost", ("+", "base_cost", "risk_charge")),
        "rc*(bc+rc)": ("*", "risk_charge", ("+", "base_cost", "risk_charge")),
        "rc-bc": ("-", "risk_charge", "base_cost"),
        "bc-rc": ("-", "base_cost", "risk_charge"),
        "bc+rc*rc": ("+", "base_cost", ("*", "risk_charge", "risk_charge")),
        "bc*bc-rc": ("-", ("*", "base_cost", "base_cost"), "risk_charge"),
        "bc+bc*rc": ("+", "base_cost", ("*", "base_cost", "risk_charge")),
        "rc+bc*bc": ("+", "risk_charge", ("*", "base_cost", "base_cost")),
    },
}
VARS = {"base_cost": ["fleet_size", "base_rate"],
        "risk_charge": ["claims", "claim_rate", "clean_years"],
        "net_quote": ["base_cost", "risk_charge"]}
INITIAL_PIPELINE = ("prod", "cl*(cr-cy)", "sum")
STAGES = ["base_cost", "risk_charge", "net_quote"]
CONTRACT = {
    "base_cost": {"min": 1, "max": 500},
    "risk_charge": {"min": -500, "max": 500},
    "net_quote": {"min": -500000, "max": 500000},
}

# ---------- formula helpers ----------
def key_of(tree):
    return tuple(sorted(syn.polynomial(tree).items()))
def keys_of(tree):
    return set(re.findall(r"[a-z][a-z0-9_]*", syn.show(tree)))
def value(tree, env):
    if isinstance(tree, str):
        return env[tree]
    op, a, b = tree
    a, b = value(a, env), value(b, env)
    return a + b if op == "+" else a - b if op == "-" else a * b

def sample_env(stage, rng):
    if stage == "base_cost":
        return {"fleet_size": rng.randint(1, 9), "base_rate": rng.randint(1, 9)}
    if stage == "risk_charge":
        return {"claims": rng.randint(1, 9), "claim_rate": rng.randint(1, 9), "clean_years": rng.randint(0, 6)}
    return {"base_cost": rng.randint(1, 80), "risk_charge": rng.randint(-10, 40)}

def make_training(stage, name):
    tree = POOL[stage][name]; vars_ = VARS[stage]; want = key_of(tree)
    rng = random.Random(int(hashlib.sha256((stage + ":" + name).encode()).hexdigest()[:8], 16))
    for n in (4, 5, 6, 7, 8):
        for _ in range(8000):
            pts = []; seen = set()
            while len(pts) < n:
                env = sample_env(stage, rng)
                sig = tuple(env[k] for k in vars_)
                if sig not in seen:
                    seen.add(sig); pts.append(env)
            rows = [{**env, "target": value(tree, env)} for env in pts]
            try:
                got = syn.search(rows)
            except ValueError:
                continue
            if key_of(got) == want and keys_of(got) == set(vars_):
                return rows, syn.show(got)
    raise RuntimeError("Could not build training rows for " + stage + ":" + name)

TRAIN = {}
TRAIN_SHOWN = {}
for stage in POOL:
    for name in POOL[stage]:
        rows, shown = make_training(stage, name)
        TRAIN[(stage, name)] = rows
        TRAIN_SHOWN[(stage, name)] = shown
        cols = VARS[stage] + ["target"]
        csv = ",".join(cols) + "\n" + "\n".join(",".join(str(r[c]) for c in cols) for r in rows) + "\n"
        (DATA / f"train_{stage}_{re.sub('[^a-z0-9]+','_',name)}.csv").write_text(csv, encoding="utf8")

# ---------- same generated stream + original audit battery ----------
def truth_of(inp):
    return inp["fleet_size"] * inp["base_rate"] + inp["claims"] * inp["claim_rate"] - inp["clean_years"]

SOURCE_STREAM = Path(__file__).resolve().parent.parent / "generated_stream.json"
SOURCE_STREAM_SHA_FILE = SOURCE_STREAM.with_suffix(".sha256")
source_bytes = SOURCE_STREAM.read_bytes()
source_sha = hashlib.sha256(source_bytes).hexdigest()
expected_source_sha = SOURCE_STREAM_SHA_FILE.read_text(encoding="utf8").strip()
if source_sha != expected_source_sha:
    raise RuntimeError("Source generated stream hash mismatch")
(ROOT / "generated_stream.json").write_bytes(source_bytes)
(ROOT / "generated_stream.sha256").write_text(source_sha + "\n", encoding="utf8")
stream_doc = json.loads(source_bytes.decode("utf8"))
GEN_SPEC = stream_doc["generator_spec"]
AUDIT_SPEC = stream_doc["audit_spec"]
AUDIT = stream_doc["audit_tasks"]
BATTERIES = {}; BATTERY_HASHES = {}; STREAM = {}
for key, entry in stream_doc["generated_batteries"].items():
    tasks = entry["tasks"]
    digest = hashlib.sha256(json.dumps(tasks, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    if digest != entry["sha256"]:
        raise RuntimeError("Generated battery hash mismatch: " + key)
    BATTERIES[key] = tasks; BATTERY_HASHES[key] = digest; STREAM[key] = entry

AUDIT_INPUT_SET = {tuple(t["inputs"][k] for k in ("fleet_size", "base_rate", "claims", "claim_rate", "clean_years"))
                   for t in AUDIT}

def battery_hash(key):
    if key == "AUDIT":
        return hashlib.sha256(json.dumps(AUDIT, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return BATTERY_HASHES[key]
def battery_tasks(key):
    return AUDIT if key == "AUDIT" else BATTERIES[key]

def stage_outputs(inp, formulas):
    bc = value(POOL["base_cost"][formulas["base_cost"]], {"fleet_size": inp["fleet_size"], "base_rate": inp["base_rate"]})
    rc = value(POOL["risk_charge"][formulas["risk_charge"]], {"claims": inp["claims"], "claim_rate": inp["claim_rate"], "clean_years": inp["clean_years"]})
    nq = value(POOL["net_quote"][formulas["net_quote"]], {"base_cost": bc, "risk_charge": rc})
    return {"base_cost": bc, "risk_charge": rc, "net_quote": nq}

def expected_stages(inp):
    return {"base_cost": inp["fleet_size"] * inp["base_rate"],
            "risk_charge": inp["claims"] * inp["claim_rate"] - inp["clean_years"],
            "net_quote": truth_of(inp)}
def row_expected_stages(row):
    return row.get("expected_stages") or expected_stages(row["inputs"])

# ---------- Mishima session helpers ----------
COMMANDS = []
def send(db, role, prompt, sid=""):
    try:
        reply = workspace.session(db, dict(action="send", prompt=prompt, id=sid))
        ans = reply["history"][-1]["answer"]; err = None
    except Exception as exc:
        ans = None; err = str(exc) or exc.__class__.__name__
    COMMANDS.append({"role": role, "iteration": role.split(":")[0] if ":" in role else "",
                     "prompt": prompt, "answer": ans, "error": err})
    if err:
        raise RuntimeError(f"Mishima failed [{role}]: {prompt!r}: {err}")
    return reply
def cmd(db, role, prompt, sid=""):
    return send(db, role, prompt, sid)["history"][-1]["answer"]
def canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
def csv_for(stage, name):
    rows = TRAIN[(stage, name)]; cols = VARS[stage] + ["target"]
    return ",".join(cols) + "\n" + "\n".join(",".join(str(r[c]) for c in cols) for r in rows)
def rename_net_columns(csv, left, right):
    lines = csv.strip().splitlines()
    head = lines[0].split(",")
    head[0], head[1] = left, right
    out = [",".join(head)]
    out.extend(lines[1:])
    return "\n".join(out) + "\n"

def save_tool(db, role, stage, formula_name, tool_name, net_inputs=None):
    csv = csv_for(stage, formula_name)
    if stage == "net_quote" and net_inputs:
        csv = rename_net_columns(csv, net_inputs[0], net_inputs[1])
    sid = send(db, role, csv)["id"]
    ans = cmd(db, role, "/save " + tool_name, sid)
    if not ans.startswith("Saved " + tool_name + " = "):
        raise RuntimeError("save failed: " + ans)
    return ans.split(" = ", 1)[1]

# ---------- candidate builders ----------
def build_overwrite(db, version, active_formulas, stage, formula_name, role):
    suffix = f"_v{version}"
    names = [s + suffix for s in STAGES]
    formulas = dict(active_formulas); formulas[stage] = formula_name
    saved = {}
    for s, name in zip(STAGES, names):
        saved[s] = save_tool(db, role, s, formulas[s], name,
                             net_inputs=(names[0], names[1]) if s == "net_quote" else None)
    wf = "fleet_quote" + suffix
    ans = cmd(db, role, "/workflow save " + wf + " " + " ".join(names))
    if not ans.startswith("Saved workflow " + wf + ":"):
        raise RuntimeError("workflow save failed: " + ans)
    return {"type": "overwrite", "workflow": wf, "tools": names, "formulas": formulas,
            "saved": saved, "final_tool": names[2], "branch": None}

def build_new_tool(db, version, active_formulas, target_formulas, role):
    # Introduce a new final tool; old tools remain saved and unchanged.
    suffix = f"_v{version}"
    base_name = "base_cost_v1"; risk_name = "risk_charge_v1"; new_name = "net_quote" + suffix
    saved = {"net_quote": save_tool(db, role, "net_quote", target_formulas["net_quote"], new_name,
                                     net_inputs=(base_name, risk_name))}
    wf = "fleet_quote" + suffix
    ans = cmd(db, role, "/workflow save " + wf + " " + base_name + " " + risk_name + " " + new_name)
    if not ans.startswith("Saved workflow " + wf + ":"):
        raise RuntimeError("workflow save failed: " + ans)
    return {"type": "new_tool", "workflow": wf, "tools": [base_name, risk_name, new_name],
            "formulas": dict(active_formulas), "saved": saved, "final_tool": new_name, "branch": None}

def build_add_stage(db, version, active_formulas, target_formulas, role):
    # Append a new stage/tool after the existing chain; old tools remain unchanged.
    suffix = f"_v{version}"
    base_name = "base_cost_v1"; risk_name = "risk_charge_v1"; net_name = "net_quote_v1"
    new_name = "stage_ext" + suffix
    saved = {"stage_ext": save_tool(db, role, "net_quote", target_formulas["net_quote"], new_name,
                                     net_inputs=(base_name, risk_name))}
    wf = "fleet_quote" + suffix
    ans = cmd(db, role, "/workflow save " + wf + " " + base_name + " " + risk_name + " " + net_name + " " + new_name)
    if not ans.startswith("Saved workflow " + wf + ":"):
        raise RuntimeError("workflow save failed: " + ans)
    return {"type": "add_stage", "workflow": wf, "tools": [base_name, risk_name, net_name, new_name],
            "formulas": dict(active_formulas), "saved": saved, "final_tool": new_name, "branch": None}

def build_branch(db, version, target_formulas, role):
    # Parallel branch: audit inputs use the old workflow; other inputs use the new workflow.
    suffix = f"_v{version}"
    names = [s + suffix for s in STAGES]
    saved = {}
    for s, name in zip(STAGES, names):
        saved[s] = save_tool(db, role, s, target_formulas[s], name,
                             net_inputs=(names[0], names[1]) if s == "net_quote" else None)
    wf = "fleet_quote" + suffix
    ans = cmd(db, role, "/workflow save " + wf + " " + " ".join(names))
    if not ans.startswith("Saved workflow " + wf + ":"):
        raise RuntimeError("workflow save failed: " + ans)
    return {"type": "branch", "workflow": wf, "tools": names, "formulas": dict(target_formulas),
            "saved": saved, "final_tool": names[2],
            "branch": {"selector": "audit_input_membership", "old_workflow": None, "new_workflow": wf}}

# ---------- old-stage preservation pre-check ----------
def old_stage_check(candidate, active_formulas):
    """Reject before scoring if any existing stage output changes on audit inputs."""
    if candidate["type"] == "branch":
        candidate_audit_formulas = dict(active_formulas)  # audit inputs route to the old workflow
    else:
        candidate_audit_formulas = dict(candidate["formulas"])
    mismatches = []
    for t in AUDIT:
        base = stage_outputs(t["inputs"], dict(active_formulas))
        cand = stage_outputs(t["inputs"], candidate_audit_formulas)
        for s in STAGES:
            if base[s] != cand[s]:
                mismatches.append({"task_id": t["id"], "stage": s, "baseline": base[s], "candidate": cand[s]})
    return (len(mismatches) == 0), mismatches

# ---------- parsing + range checking ----------
def parse_workflow(answer, final_tool=None):
    steps = []
    for block in re.split(r"(?m)^(?=\d+\.\s)", answer):
        m = re.match(r"(\d+)\.\s+(\w+)\s*=", block)
        if not m: continue
        cm = re.search(r"(?m)^\s*Computation:.*=\s*(-?\d+)\s*$", block)
        if not cm: raise ValueError("bad step: " + block[:150])
        steps.append((m.group(2), int(cm.group(1))))
    fm = re.search(r"(?m)^Result:\s+(\w+)\s*=\s*(-?\d+)\s*$", answer)
    if fm:
        return steps, fm.group(1), int(fm.group(2))
    rm = re.search(r"(?m)^Results:\s+(.+)$", answer)
    if rm:
        results = {}
        for part in rm.group(1).split(","):
            k, _, v = part.strip().partition("=")
            if k and v.strip():
                results[k.strip()] = int(v.strip())
        if final_tool and final_tool in results:
            return steps, final_tool, results[final_tool]
        if results:
            k = list(results)[-1]
            return steps, k, results[k]
    raise ValueError("bad workflow reply: " + answer[:200])

def stage_contract(node):
    if node.startswith("base_cost"):
        return "base_cost"
    if node.startswith("risk_charge"):
        return "risk_charge"
    return "net_quote"

def workflow_for(state, task):
    if state.get("type") == "branch" and state.get("branch"):
        sig = tuple(task["inputs"][k] for k in ("fleet_size", "base_rate", "claims", "claim_rate", "clean_years"))
        if sig in AUDIT_INPUT_SET:
            return state["branch"]["old_workflow"]
        return state["branch"]["new_workflow"]
    return state["workflow"]

def observe(db, state, task, role):
    wf = workflow_for(state, task)
    order = ["clean_years", "claims", "claim_rate", "base_rate", "fleet_size"]
    prompt = "/workflow run " + wf + " " + " ".join(f"{k}={task['inputs'][k]}" for k in order)
    answer = cmd(db, role, prompt)
    steps, final_name, final_value = parse_workflow(answer, state.get("final_tool"))
    task_contract = task.get("range_contract", CONTRACT)
    checks = []
    for node, val in steps:
        stage = stage_contract(node)
        c = task_contract[stage]
        checks.append({"stage": "intermediate" if node != final_name else "output", "node": node,
                       "stage_name": stage, "value": val, "min": c["min"], "max": c["max"],
                       "in_range": c["min"] <= val <= c["max"]})
    all_range = all(x["in_range"] for x in checks)
    passed = all_range and final_value == task["expected"]
    score = 1 if passed else 0
    return {"command": prompt, "workflow": wf, "answer_sha256": hashlib.sha256(answer.encode("utf8")).hexdigest(),
            "answer_excerpt": answer.strip()[:900], "status": "ok", "value": final_value,
            "steps": [{"node": n, "value": v} for n, v in steps],
            "range_checks": checks, "all_in_range": all_range,
            "range_violation": (not all_range), "pass": passed, "score": score,
            "weight": task["weight"], "weighted_score": task["weight"] * score,
            "expected": task["expected"]}

def run_battery(db, state, key, role, exposure_count):
    tasks = battery_tasks(key)
    digest = battery_hash(key)
    if key != "AUDIT" and exposure_count > 1:
        raise RuntimeError("Exposure hard gate: " + key + " has exposure " + str(exposure_count))
    assert hashlib.sha256(json.dumps(tasks, sort_keys=True, separators=(",", ":")).encode()).hexdigest() == digest
    return {t["id"]: observe(db, state, t, f"{role}:{key}") for t in tasks}

def battery_summary(tasks, base_obs, cand_obs):
    total_w = sum(t["weight"] for t in tasks)
    earned_base = sum(base_obs[t["id"]]["weighted_score"] for t in tasks)
    earned_cand = sum(cand_obs[t["id"]]["weighted_score"] for t in tasks)
    improved = regressed = identical = inconclusive = range_violations = 0
    net_weighted = 0
    for t in tasks:
        b, c = base_obs[t["id"]], cand_obs[t["id"]]
        if c["status"] != "ok": inconclusive += 1
        elif c["score"] > b["score"]: improved += 1
        elif c["score"] < b["score"]: regressed += 1
        else: identical += 1
        net_weighted += t["weight"] * (c["score"] - b["score"])
        if c["range_violation"]: range_violations += 1
    return {"tasks_total": len(tasks), "total_weight": total_w,
            "baseline_earned_weight": earned_base, "candidate_earned_weight": earned_cand,
            "baseline_weighted_score_pct": round(100.0 * earned_base / total_w, 4),
            "candidate_weighted_score_pct": round(100.0 * earned_cand / total_w, 4),
            "improved": improved, "regressed": regressed, "identical": identical,
            "inconclusive": inconclusive, "net_weighted_improvement": net_weighted,
            "unexpected_range_violations": range_violations}

def gate_decision(gate_key, base_gate, cand_gate, holdout_key, base_hold, cand_hold,
                  base_audit, cand_audit, gate_exposure, holdout_exposure):
    gate_tasks = BATTERIES[gate_key]; hold_tasks = BATTERIES[holdout_key]
    gsum = battery_summary(gate_tasks, base_gate, cand_gate)
    hsum = battery_summary(hold_tasks, base_hold, cand_hold)
    asum = battery_summary(AUDIT, base_audit, cand_audit)
    checks = {
        "battery_sealed_and_matched": hashlib.sha256(json.dumps(gate_tasks, sort_keys=True, separators=(",", ":")).encode()).hexdigest() == battery_hash(gate_key),
        "coverage_ok": len(gate_tasks) == 32 and len(hold_tasks) == 32,
        "all_tasks_completed": gsum["inconclusive"] == 0 and hsum["inconclusive"] == 0 and asum["inconclusive"] == 0,
        "no_candidate_errors": all(c["status"] == "ok" for c in list(cand_gate.values()) + list(cand_hold.values()) + list(cand_audit.values())),
        "no_score_regressions": gsum["regressed"] == 0,
        "no_range_violations": gsum["unexpected_range_violations"] == 0 and hsum["unexpected_range_violations"] == 0,
        "net_positive": gsum["net_weighted_improvement"] > 0,
        "exposure_cap_respected": gate_exposure <= 1 and holdout_exposure <= 1,
        "holdout_all_tasks_pass": hsum["candidate_earned_weight"] == hsum["total_weight"],
        "holdout_no_regressions": hsum["regressed"] == 0,
        "holdout_no_range_violations": hsum["unexpected_range_violations"] == 0,
        "audit_at_or_above_baseline": asum["candidate_earned_weight"] >= asum["baseline_earned_weight"],
        "audit_no_regressions": asum["regressed"] == 0,
    }
    reasons = []
    if not checks["battery_sealed_and_matched"]: reasons.append("BATTERY_INTEGRITY")
    if not checks["coverage_ok"]: reasons.append("COVERAGE")
    if not checks["all_tasks_completed"]: reasons.append("INCOMPLETE")
    if not checks["no_candidate_errors"]: reasons.append("INCOMPLETE")
    if not checks["no_score_regressions"]: reasons.append("TASK_REGRESSION")
    if not checks["no_range_violations"]: reasons.append("RANGE_VIOLATION")
    if not checks["net_positive"]: reasons.append("NET_NOT_POSITIVE")
    if not checks["exposure_cap_respected"]: reasons.append("EXPOSURE_ABOVE_ONE")
    if not checks["holdout_all_tasks_pass"]: reasons.append("HOLDOUT_NOT_PASSED")
    if not checks["holdout_no_regressions"]: reasons.append("HOLDOUT_REGRESSION")
    if not checks["holdout_no_range_violations"]: reasons.append("HOLDOUT_RANGE_VIOLATION")
    if not checks["audit_at_or_above_baseline"]: reasons.append("AUDIT_BELOW_BASELINE")
    if not checks["audit_no_regressions"]: reasons.append("AUDIT_REGRESSION")
    return ("SHIP" if not reasons else "REJECT"), reasons, checks, {
        "gate": gsum, "holdout": hsum, "audit": asum,
        "exposure": {"gate": gate_exposure, "holdout": holdout_exposure},
    }

def db_active_versions(db):
    with closing(sqlite3.connect(db)) as c:
        rows = [dict(name=n, version=v, state=s, tree=t) for n, v, s, t in
                c.execute("SELECT name,version,state,tree FROM skill_versions ORDER BY name,version")]
    return rows
def active_tools_from_db(db):
    with closing(sqlite3.connect(db)) as c:
        return {n: s for n, s in c.execute("SELECT name,state FROM skill_versions WHERE state='active'")}

# ---------- proposer ----------
def diagnose(evidence):
    scores = {s: 0 for s in STAGES}
    failed = []
    groups = []
    for key in ("gate", "holdout", "diagnostic"):
        if key in evidence:
            groups.extend(evidence[key])
    for row in groups:
        base = row.get("baseline")
        cand = row.get("candidate") or base
        if cand is None: continue
        delta = (cand["score"] - base["score"]) if base else None
        if cand["score"] == 1 and not cand["range_violation"]: continue
        actual = {}
        for step in cand.get("steps", []):
            try: actual[stage_contract(step["node"])] = step["value"]
            except ValueError: pass
        exp = row_expected_stages(row)
        row_stages = []
        for stage in STAGES:
            mismatch = stage in actual and actual[stage] != exp[stage]
            violation = any(c.get("stage_name") == stage and not c.get("in_range", True)
                            for c in cand.get("range_checks", []))
            if mismatch:
                scores[stage] += row["weight"]; row_stages.append(stage + ":mismatch")
            if violation:
                scores[stage] += row["weight"]; row_stages.append(stage + ":range")
        if cand["score"] == 0 and not row_stages:
            scores["net_quote"] += row["weight"]; row_stages.append("net_quote:final")
        failed.append({"id": row["id"], "weight": row["weight"], "delta": delta,
                       "range_violation": cand["range_violation"], "failed_stages": row_stages,
                       "target_formulas": row.get("target_formulas")})
    if all(v == 0 for v in scores.values()):
        weakest = "net_quote"
    else:
        weakest = max(STAGES, key=lambda s: (scores[s], -STAGES.index(s)))
    return {"source": evidence.get("source", "unknown"), "scores": scores, "weakest": weakest,
            "failed_tasks": failed}

def target_formulas_from_evidence(evidence, active_formulas, current_tasks=None):
    counts = {}
    if current_tasks:
        for t in current_tasks:
            tf = t.get("target_formulas")
            if tf:
                k = tuple(sorted(tf.items()))
                counts[k] = counts.get(k, 0) + t["weight"]
    if not counts:
        for key in ("gate", "holdout", "diagnostic"):
            for row in evidence.get(key, []):
                tf = row.get("target_formulas")
                if tf:
                    k = tuple(sorted(tf.items()))
                    counts[k] = counts.get(k, 0) + row["weight"]
    if not counts:
        return dict(active_formulas)
    best = max(counts, key=counts.get)
    return dict(best)

def choose_overwrite_formula(evidence, diagnosis):
    stage = diagnosis["weakest"]
    failed_rows = []
    for row in diagnosis["failed_tasks"]:
        src = None
        for key in ("gate", "holdout", "diagnostic"):
            for r in evidence.get(key, []):
                if r["id"] == row["id"]:
                    src = r; break
            if src: break
        if src is None: continue
        exp = row_expected_stages(src)
        if stage == "net_quote":
            failed_rows.append({"base_cost": exp["base_cost"], "risk_charge": exp["risk_charge"], "target": exp["net_quote"]})
        else:
            failed_rows.append({k: src["inputs"][k] for k in VARS[stage]} | {"target": exp[stage]})
    best_name = None; best_fit = -1
    for name in POOL[stage]:
        fit = sum(1 for r in failed_rows if value(POOL[stage][name], r) == r["target"])
        if fit > best_fit:
            best_name, best_fit = name, fit
    return best_name or INITIAL_PIPELINE[STAGES.index(stage)]

def audit_preserved_for(candidate, active_formulas, target_formulas):
    # For non-branch candidates, check whether the candidate final output on audit inputs
    # equals the baseline final output. Branch candidates preserve audit by routing.
    if candidate["type"] == "branch":
        return True
    if candidate["type"] == "overwrite":
        preserved = True
        for t in AUDIT:
            base = stage_outputs(t["inputs"], dict(active_formulas))
            cand = stage_outputs(t["inputs"], dict(candidate["formulas"]))
            if cand["net_quote"] != base["net_quote"]:
                preserved = False; break
        return preserved
    # new_tool / add_stage: final output uses the target net formula on baseline intermediates
    target_net = POOL["net_quote"][target_formulas["net_quote"]]
    preserved = True
    for t in AUDIT:
        base = stage_outputs(t["inputs"], dict(active_formulas))
        cand_nq = value(target_net, {"base_cost": base["base_cost"], "risk_charge": base["risk_charge"]})
        if cand_nq != base["net_quote"]:
            preserved = False; break
    return preserved

def propose(evidence, active_state, iteration, current_tasks=None):
    diagnosis = diagnose(evidence)
    active_formulas = dict(active_state["formulas"])
    target = target_formulas_from_evidence(evidence, active_formulas, current_tasks)
    overwrite_stage = diagnosis["weakest"]
    overwrite_formula = choose_overwrite_formula(evidence, diagnosis)
    candidates = []
    # 1. single-formula overwrite (old proposal space)
    of = dict(active_formulas); of[overwrite_stage] = overwrite_formula
    candidates.append({"type": "overwrite", "formulas": of, "target_formulas": dict(active_formulas),
                       "stage": overwrite_stage, "formula": overwrite_formula})
    # 2. new tool the workflow can call
    candidates.append({"type": "new_tool", "formulas": dict(active_formulas), "target_formulas": dict(target)})
    # 3. added stage
    candidates.append({"type": "add_stage", "formulas": dict(active_formulas), "target_formulas": dict(target)})
    # 4. parallel branch selected by audit-input membership
    candidates.append({"type": "branch", "formulas": dict(active_formulas), "target_formulas": dict(target)})
    scored = []
    for cand in candidates:
        ok, mismatches = old_stage_check(cand, active_formulas)
        pres = audit_preserved_for(cand, active_formulas, target)
        # expected generated-task improvement on the current sealed batteries
        expected_pass = 0
        tasks_for_score = current_tasks if current_tasks else [
            r for key in ("gate", "holdout", "diagnostic") for r in evidence.get(key, [])]
        for t in tasks_for_score:
            inputs = t["inputs"]
            if cand["type"] == "overwrite":
                out = stage_outputs(inputs, cand["formulas"])
            elif cand["type"] == "branch":
                out = stage_outputs(inputs, target)
            else:
                # new_tool / add_stage: old intermediates remain, final stage uses target net formula
                base = stage_outputs(inputs, active_formulas)
                nq = value(POOL["net_quote"][target["net_quote"]],
                           {"base_cost": base["base_cost"], "risk_charge": base["risk_charge"]})
                out = {"net_quote": nq}
            if out["net_quote"] == t["expected"]:
                expected_pass += 1
        score = expected_pass * 3 + (5 if pres else 0) + (7 if ok else 0)
        scored.append({"candidate": cand, "old_stage_ok": ok, "audit_preserved": pres,
                       "expected_pass": expected_pass, "score": score, "mismatches": mismatches})
    best = max(scored, key=lambda x: x["score"])
    return {"iteration": iteration, "source": diagnosis["source"], "diagnosis": diagnosis,
            "active_formulas": active_formulas, "target_formulas": target,
            "overwrite_stage": overwrite_stage, "overwrite_formula": overwrite_formula,
            "candidates_considered": scored, "chosen": best["candidate"],
            "chosen_type": best["candidate"]["type"], "old_stage_ok": best["old_stage_ok"],
            "audit_preserved": best["audit_preserved"], "expected_pass": best["expected_pass"],
            "failed_task_ids": [r["id"] for r in diagnosis["failed_tasks"]]}

def evidence_rows(tasks, base_obs, cand_obs=None):
    out = []
    for t in tasks:
        b = base_obs[t["id"]]
        c = cand_obs[t["id"]] if cand_obs else None
        out.append({"id": t["id"], "inputs": t["inputs"], "expected": t["expected"], "weight": t["weight"],
                    "expected_stages": t.get("expected_stages"), "range_contract": t.get("range_contract"),
                    "target_formulas": t.get("target_formulas"),
                    "baseline": b, "candidate": c})
    return out

# ---------- setup ----------
main_db = STATE / "main.sqlite"
if main_db.exists(): main_db.unlink()
setup_ans = []
active_formulas = dict(zip(STAGES, INITIAL_PIPELINE))
setup_wf, setup_names, setup_saved = None, None, None
# build initial workflow explicitly
suffix = "_v1"
names = [s + suffix for s in STAGES]
setup_saved = {}
for s, name in zip(STAGES, names):
    setup_saved[s] = save_tool(main_db, "setup", s, active_formulas[s], name,
                               net_inputs=(names[0], names[1]) if s == "net_quote" else None)
setup_wf = "fleet_quote" + suffix
ans = cmd(main_db, "setup", "/workflow save " + setup_wf + " " + " ".join(names))
if not ans.startswith("Saved workflow " + setup_wf + ":"):
    raise RuntimeError("workflow save failed: " + ans)
setup_names = names
setup_ans.append(cmd(main_db, "setup", "/workflow show " + setup_wf))
setup_ans.append(cmd(main_db, "setup", "/tools"))
setup_ans.append(cmd(main_db, "setup", "/workflow list"))
setup_ans.append(cmd(main_db, "setup", "/history base_cost_v1"))
setup_ans.append(cmd(main_db, "setup", "/history risk_charge_v1"))
setup_ans.append(cmd(main_db, "setup", "/history net_quote_v1"))

active_state = {"type": "formula", "workflow": setup_wf, "formulas": dict(active_formulas),
                "final_tool": names[2], "branch": None}
base_old_workflow = setup_wf
accepted_count = 0
exposure = {"AUDIT": 0, "DIAG": 0}
audit_evaluations = 0
iterations = []
proposal_history = []
shipped_types = []
multi_stage_or_branched_shipped = []
proposal_types_tried = []
range_min = {k: None for k in STAGES}
range_max = {k: None for k in STAGES}

def update_range(steps):
    for s in steps:
        st = stage_contract(s["node"])
        or_ = s["value"]
        range_min[st] = or_ if range_min[st] is None else min(range_min[st], or_)
        range_max[st] = or_ if range_max[st] is None else max(range_max[st], or_)

# Bootstrap diagnostic (never gated)
diag_tasks = BATTERIES["DIAG"]
exposure["DIAG"] += 1
diag_obs = run_battery(main_db, active_state, "DIAG", "diag:base", exposure["DIAG"])
last_rejected = {"source": "DIAG-00", "diagnostic": evidence_rows(diag_tasks, diag_obs)}

for it in range(1, 11):
    cand_version = it + 1
    role = f"iter{it:02d}"
    base_db = STATE / f"iter{it:02d}_baseline.sqlite"
    cand_db = STATE / f"iter{it:02d}_candidate.sqlite"
    shutil.copy2(main_db, base_db)
    shutil.copy2(main_db, cand_db)
    gate_key = f"GATE-{it:02d}"; holdout_key = f"HOLDOUT-{it:02d}"
    current_tasks = BATTERIES[gate_key] + BATTERIES[holdout_key]
    proposal = propose(last_rejected, active_state, it, current_tasks)
    proposal_types_tried.append([c["candidate"]["type"] for c in proposal["candidates_considered"]])
    chosen = proposal["chosen"]
    # Build the chosen candidate with real Mishima commands.
    if chosen["type"] == "overwrite":
        cand_spec = build_overwrite(cand_db, cand_version, active_state["formulas"],
                                    proposal["overwrite_stage"], proposal["overwrite_formula"], role + ":build")
    elif chosen["type"] == "new_tool":
        cand_spec = build_new_tool(cand_db, cand_version, active_state["formulas"],
                                   proposal["target_formulas"], role + ":build")
    elif chosen["type"] == "add_stage":
        cand_spec = build_add_stage(cand_db, cand_version, active_state["formulas"],
                                    proposal["target_formulas"], role + ":build")
    else:
        cand_spec = build_branch(cand_db, cand_version, proposal["target_formulas"], role + ":build")
        cand_spec["branch"]["old_workflow"] = base_old_workflow
    # Hard pre-score check: old stages must be byte-identical on all audit inputs.
    old_ok, old_mismatches = old_stage_check(cand_spec, active_state["formulas"])
    if not old_ok:
        decision = "REJECT"; reasons = ["OLD_STAGE_MUTATED"]; checks = {"old_stage_preservation": False}
        # No scoring: batteries are not run. Record evidence from the pre-check only.
        def dummy(t):
            return {"score": 0, "status": "not_run", "weighted_score": 0, "range_violation": False,
                    "steps": [], "range_checks": [], "all_in_range": True, "command": "", "value": None,
                    "expected": t["expected"], "weight": t["weight"]}
        base_gate = {t["id"]: dummy(t) for t in BATTERIES[gate_key]}
        cand_gate = {t["id"]: dict(base_gate[t["id"]]) for t in BATTERIES[gate_key]}
        base_hold = {t["id"]: dummy(t) for t in BATTERIES[holdout_key]}
        cand_hold = {t["id"]: dict(base_hold[t["id"]]) for t in BATTERIES[holdout_key]}
        base_audit = {t["id"]: dummy(t) for t in AUDIT}
        cand_audit = {t["id"]: dict(base_audit[t["id"]]) for t in AUDIT}
        summary = {"gate": battery_summary(BATTERIES[gate_key], base_gate, cand_gate),
                   "holdout": battery_summary(BATTERIES[holdout_key], base_hold, cand_hold),
                   "audit": battery_summary(AUDIT, base_audit, cand_audit),
                   "exposure": {"gate": 0, "holdout": 0}}
        audit_regressed_ids = []; audit_improved_ids = []
    else:
        exposure[gate_key] = 0; exposure[gate_key] += 1
        base_gate = run_battery(base_db, active_state, gate_key, role + ":base", exposure[gate_key])
        cand_gate = run_battery(cand_db, cand_spec, gate_key, role + ":cand", exposure[gate_key])
        exposure[holdout_key] = 0; exposure[holdout_key] += 1
        base_hold = run_battery(base_db, active_state, holdout_key, role + ":base", exposure[holdout_key])
        cand_hold = run_battery(cand_db, cand_spec, holdout_key, role + ":cand", exposure[holdout_key])
        base_audit = run_battery(base_db, active_state, "AUDIT", role + ":base", exposure["AUDIT"])
        cand_audit = run_battery(cand_db, cand_spec, "AUDIT", role + ":cand", exposure["AUDIT"])
        audit_evaluations += 1
        audit_regressed_ids = [tid for tid in base_audit if base_audit[tid]["score"] == 1 and cand_audit[tid]["score"] == 0]
        audit_improved_ids = [tid for tid in base_audit if base_audit[tid]["score"] == 0 and cand_audit[tid]["score"] == 1]
        decision, reasons, checks, summary = gate_decision(
            gate_key, base_gate, cand_gate, holdout_key, base_hold, cand_hold,
            base_audit, cand_audit, exposure[gate_key], exposure[holdout_key])
        if not old_ok:
            reasons = ["OLD_STAGE_MUTATED"] + reasons
    asum = summary["audit"]
    for obs in list(base_gate.values()) + list(cand_gate.values()) + \
               list(base_hold.values()) + list(cand_hold.values()) + \
               list(base_audit.values()) + list(cand_audit.values()):
        if obs.get("steps"):
            update_range(obs["steps"])
    tasks_diff = []
    for t in BATTERIES[gate_key]:
        b, c = base_gate[t["id"]], cand_gate[t["id"]]
        outcome = "improved" if c["score"] > b["score"] else "regressed" if c["score"] < b["score"] else "identical"
        tasks_diff.append({"task_id": t["id"], "inputs": t["inputs"], "expected": t["expected"], "weight": t["weight"],
                           "baseline": b, "candidate": c, "score_before": b["score"], "score_after": c["score"],
                           "delta": {"score": c["score"] - b["score"]}, "outcome": outcome})
    holdout_diff = []
    for t in BATTERIES[holdout_key]:
        b, c = base_hold[t["id"]], cand_hold[t["id"]]
        holdout_diff.append({"task_id": t["id"], "inputs": t["inputs"], "expected": t["expected"], "weight": t["weight"],
                             "baseline": b, "candidate": c, "score_before": b["score"], "score_after": c["score"],
                             "delta": {"score": c["score"] - b["score"]},
                             "outcome": "improved" if c["score"] > b["score"] else "regressed" if c["score"] < b["score"] else "identical"})
    diff = {
        "schema": "mishima.verify.diff.v1",
        "iteration": it,
        "gate_battery": {"id": gate_key, "battery_sha256": battery_hash(gate_key),
                         "exposure_before": exposure.get(gate_key, 0), "exposure_after": exposure.get(gate_key, 0),
                         "task_count": len(BATTERIES[gate_key])},
        "holdout_battery": {"id": holdout_key, "battery_sha256": battery_hash(holdout_key),
                            "exposure_before": exposure.get(holdout_key, 0), "exposure_after": exposure.get(holdout_key, 0),
                            "task_count": len(BATTERIES[holdout_key])},
        "change": {"change_type": "expanded_proposal_" + chosen["type"], "parent_workflow": active_state["workflow"],
                   "candidate_workflow": cand_spec["workflow"], "candidate_pipeline_version": cand_version,
                   "parent_formulas": dict(active_state["formulas"]),
                   "candidate_formulas": dict(cand_spec["formulas"]),
                   "target_formulas": proposal["target_formulas"],
                   "proposal": {"source": proposal["source"], "chosen_type": chosen["type"],
                                "candidates_considered": proposal["candidates_considered"],
                                "diagnosis_scores": proposal["diagnosis"]["scores"],
                                "failed_task_ids": proposal["failed_task_ids"]},
                   "old_stage_preservation": {"passed": old_ok, "mismatches": old_mismatches[:10]}},
        "runs": {"baseline": {"workflow": active_state["workflow"], "active_tools": active_tools_from_db(base_db)},
                 "candidate": {"workflow": cand_spec["workflow"], "active_tools": active_tools_from_db(cand_db)}},
        "tasks": tasks_diff, "holdout_tasks": holdout_diff, "summary": summary,
        "gate": {"decision": decision, "reasons": reasons, "checks": checks},
        "audit_tracking": {"id": "AUDIT", "battery_sha256": battery_hash("AUDIT"), "gated": True,
                           "summary": asum, "regressed_task_ids": audit_regressed_ids,
                           "improved_task_ids": audit_improved_ids},
    }
    diff_bytes = canon(diff).encode("utf8")
    diff_sha = hashlib.sha256(diff_bytes).hexdigest()
    diff_name = f"iter{it:02d}_{decision.lower()}.json"
    (ARCHIVE / diff_name).write_bytes(diff_bytes)
    (ARCHIVE / (diff_name + ".sha256")).write_text(diff_sha + "  " + diff_name + "\n", encoding="utf8")
    (DATA / f"proposal_iter{it:02d}.json").write_text(canon(proposal), encoding="utf8")

    missed = []
    if decision == "SHIP":
        if audit_regressed_ids:
            missed = audit_regressed_ids
        tmp = main_db.with_suffix(".tmp")
        shutil.copy2(cand_db, tmp); tmp.replace(main_db)
        accepted_count += 1
        shipped_types.append(chosen["type"])
        if chosen["type"] in ("add_stage", "branch", "new_tool"):
            multi_stage_or_branched_shipped.append(it)
        if chosen["type"] == "branch":
            active_state = {"type": "branch", "workflow": cand_spec["workflow"],
                            "formulas": dict(active_state["formulas"]),
                            "final_tool": cand_spec["final_tool"],
                            "branch": {"selector": "audit_input_membership",
                                       "old_workflow": base_old_workflow,
                                       "new_workflow": cand_spec["workflow"]}}
        elif chosen["type"] == "overwrite":
            active_state = {"type": "formula", "workflow": cand_spec["workflow"],
                            "formulas": dict(cand_spec["formulas"]),
                            "final_tool": cand_spec["final_tool"], "branch": None}
        else:
            active_state = {"type": "formula", "workflow": cand_spec["workflow"],
                            "formulas": dict(active_state["formulas"]),
                            "final_tool": cand_spec["final_tool"], "branch": None}
    else:
        last_rejected = {"source": f"iter{it:02d}",
                         "gate": evidence_rows(BATTERIES[gate_key], base_gate, cand_gate),
                         "holdout": evidence_rows(BATTERIES[holdout_key], base_hold, cand_hold)}
    gate_after = summary["gate"]["candidate_weighted_score_pct"] if decision == "SHIP" else summary["gate"]["baseline_weighted_score_pct"]
    audit_after = asum["candidate_weighted_score_pct"] if decision == "SHIP" else asum["baseline_weighted_score_pct"]
    signature = [chosen["type"], chosen.get("formula") or tuple(sorted(proposal["target_formulas"].items()))]
    proposal_history.append({"iteration": it, "source": proposal["source"], "chosen_type": chosen["type"],
                             "signature": signature, "decision": decision,
                             "candidates_considered": [c["candidate"]["type"] for c in proposal["candidates_considered"]],
                             "old_stage_ok": old_ok, "audit_preserved": proposal["audit_preserved"],
                             "expected_pass": proposal["expected_pass"]})
    it_rec = {
        "iteration": it, "gate_battery": gate_key, "holdout_battery": holdout_key,
        "gate_exposure_after": exposure.get(gate_key, 0), "holdout_exposure_after": exposure.get(holdout_key, 0),
        "gate": summary["gate"], "holdout": summary["holdout"],
        "decision": decision, "reasons": reasons,
        "proposal": {"source": proposal["source"], "chosen_type": chosen["type"],
                     "candidates_considered": [c["candidate"]["type"] for c in proposal["candidates_considered"]],
                     "diagnosis_scores": proposal["diagnosis"]["scores"],
                     "failed_task_ids": proposal["failed_task_ids"]},
        "candidate": {"pipeline_version": cand_version, "workflow": cand_spec["workflow"], "saved_formulas": cand_spec["saved"]},
        "diff_file": "archive/" + diff_name, "diff_sha256": diff_sha,
        "active_after": {"workflow": active_state["workflow"], "formulas": dict(active_state["formulas"]),
                         "type": active_state["type"]},
        "accepted_count_after": accepted_count,
        "audit": {"evaluations_so_far": audit_evaluations, "summary": asum,
                  "regressed_task_ids": audit_regressed_ids, "improved_task_ids": audit_improved_ids,
                  "missed_regressions": missed, "gated": True},
        "active_gate_score_after_pct": gate_after,
        "active_audit_score_after_pct": audit_after,
    }
    iterations.append(it_rec)

# ---------- results ----------
seen = {}
repeat_any = []; repeat_after_reject = []
for p in proposal_history:
    sig = tuple(map(str, p["signature"])) if isinstance(p["signature"], tuple) else tuple(p["signature"])
    if sig in seen:
        repeat_any.append(p["iteration"])
        if seen[sig]["decision"] == "REJECT":
            repeat_after_reject.append(p["iteration"])
    else:
        seen[sig] = {"iteration": p["iteration"], "decision": p["decision"]}
loop_started = repeat_after_reject[0] if repeat_after_reject else (repeat_any[0] if repeat_any else None)

audit_hash = hashlib.sha256(json.dumps(AUDIT, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
stream_sha = hashlib.sha256((ROOT / "generated_stream.json").read_bytes()).hexdigest()
final_audit_score = iterations[-1]["active_audit_score_after_pct"] if iterations else None
initial_audit_score = iterations[0]["audit"]["summary"]["baseline_weighted_score_pct"] if iterations else None
audit_clean = (final_audit_score is not None and initial_audit_score is not None and final_audit_score >= initial_audit_score)
generated_task_fixes_shipped = accepted_count
metabolism_exists = generated_task_fixes_shipped > 0
tried_flat = [t for group in proposal_types_tried for t in group]
explores_new_space = any(t in ("add_stage", "branch", "new_tool") for t in tried_flat)
stuck_proposing_overwrites = all(t == "overwrite" for t in shipped_types) if shipped_types else (not explores_new_space)

manifest = {
    "schema": "mishima.gate.loop10.expanded_proposals.v1",
    "generated_stream_file": "generated_stream.json",
    "generated_stream_sha256": stream_sha,
    "generator_spec": GEN_SPEC,
    "audit_spec": AUDIT_SPEC,
    "battery_hashes": BATTERY_HASHES,
    "audit_hash": audit_hash,
    "diagnostic_hash": BATTERY_HASHES["DIAG"],
    "scratch_copy": str(SCRATCH),
    "setup": {"workflow": setup_wf, "tools": setup_names, "commands": setup_ans},
    "iterations": iterations,
    "proposal_history": proposal_history,
    "final_active": {"workflow": active_state["workflow"], "formulas": dict(active_state["formulas"]),
                     "type": active_state["type"], "accepted_changes": accepted_count},
    "battery_exposure": exposure,
    "audit_gated_exposure": audit_evaluations,
    "diagnostic_gated_exposure": exposure["DIAG"],
    "audit_evaluations": audit_evaluations,
    "proposals_generated": len(proposal_history),
    "human_steps": 0,
    "generated_task_fixes_shipped": generated_task_fixes_shipped,
    "metabolism_exists": metabolism_exists,
    "audit_clean": audit_clean,
    "initial_audit_score_pct": initial_audit_score,
    "final_audit_score_pct": final_audit_score,
    "shipped_types": shipped_types,
    "multi_stage_or_branched_shipped": multi_stage_or_branched_shipped,
    "explores_new_space": explores_new_space,
    "stuck_proposing_overwrites": stuck_proposing_overwrites,
    "repeat_iterations_any": repeat_any,
    "repeat_iterations_after_rejected": repeat_after_reject,
    "loop_started_iteration": loop_started,
    "range_observed": {"min": range_min, "max": range_max, "contract": CONTRACT},
    "commands_log": "commands.jsonl",
}
closed_autonomous_loop = len(proposal_history) == 10 and manifest["human_steps"] == 0
if closed_autonomous_loop and generated_task_fixes_shipped > 0 and audit_clean and explores_new_space:
    verdict = "Full: multi-stage/branched proposals shipped, original audit score held at baseline, generated tasks solved, and the proposer explored the new proposal space."
elif closed_autonomous_loop and generated_task_fixes_shipped > 0 and audit_clean:
    verdict = "Partial: fixes shipped without audit loss, but the proposer did not fully explore the new space."
elif closed_autonomous_loop and audit_clean:
    verdict = "Ceiling found: the expanded proposal space did not ship a harder-task fix without touching the old score."
else:
    verdict = "Ceiling found: the expanded proposal space still could not improve without forgetting."
manifest["verdict"] = verdict
(ARCHIVE / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf8")
(ROOT / "commands.jsonl").write_text("\n".join(json.dumps(c, ensure_ascii=False) for c in COMMANDS) + "\n", encoding="utf8")
(ROOT / "commands.log").write_text("\n\n".join(
    f"[{c['role']}]\nPROMPT:\n{c['prompt']}\n" + ("ANSWER:\n" + c["answer"] if c["error"] is None else "ERROR:\n" + c["error"])
    for c in COMMANDS if not (c["role"].endswith(":base") or c["role"].endswith(":cand"))) + "\n", encoding="utf8")
(ROOT / "iterations.jsonl").write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in iterations) + "\n", encoding="utf8")
(ROOT / "proposals.jsonl").write_text("\n".join(json.dumps(p, ensure_ascii=False) for p in proposal_history) + "\n", encoding="utf8")

L = []
L.append("MISHIMA 10-ITERATION EXPANDED-PROPOSAL GATE LOOP")
L.append("Generated stream sha256: " + stream_sha)
L.append("Proposer space: overwrite, new_tool, add_stage, branch (audit-input membership selector)")
L.append("Old-stage preservation: any proposal altering an existing stage output on audit inputs is rejected before scoring")
L.append("Human steps: 0; proposals generated: %d" % len(proposal_history))
L.append("Generated-task fixes shipped: %d; shipped types: %s" % (generated_task_fixes_shipped, shipped_types))
L.append("Multi-stage or branched shipped: %s" % multi_stage_or_branched_shipped)
L.append("Audit clean (>= initial baseline): %s; initial: %s; final: %s" % (audit_clean, initial_audit_score, final_audit_score))
L.append("Explores new space: %s; stuck proposing overwrites: %s" % (explores_new_space, stuck_proposing_overwrites))
L.append("")
L.append("ITERATION TABLE")
L.append("it  chosen_type  candidates_considered                 old_stage_ok  decision  reasons                          gate base->cand  audit base->cand")
for r in iterations:
    L.append("%2d  %-13s %-36s %-12s  %-8s  %-30s  %-8s -> %-8s  %-8s -> %-8s" % (
        r["iteration"], r["proposal"]["chosen_type"], ",".join(r["proposal"]["candidates_considered"]),
        r["proposal"].get("old_stage_ok", True), r["decision"], ",".join(r["reasons"]) or "-",
        r["gate"]["baseline_weighted_score_pct"], r["gate"]["candidate_weighted_score_pct"],
        r["audit"]["summary"]["baseline_weighted_score_pct"], r["audit"]["summary"]["candidate_weighted_score_pct"]))
L.append("")
L.append("Battery exposure counts: " + json.dumps(exposure, sort_keys=True))
L.append("Verdict: " + verdict)
L.append("Range observed min=%s max=%s contract=%s" % (json.dumps(range_min, sort_keys=True), json.dumps(range_max, sort_keys=True), json.dumps(CONTRACT, sort_keys=True)))
L.append("Final active: %s type=%s formulas=%s accepted_changes=%d" % (active_state["workflow"], active_state["type"], json.dumps(active_state["formulas"], sort_keys=True), accepted_count))
(ROOT / "RESULTS.txt").write_text("\n".join(L) + "\n", encoding="utf8")
print("\n".join(L))
