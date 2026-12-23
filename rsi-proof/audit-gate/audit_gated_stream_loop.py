"""Autonomous 10-iteration VerificationDiff gate loop on a 3-formula Mishima workflow.

Scratch Mishima 1.13 is used unmodified. Every Mishima interaction goes through
workspace.session() real slash commands (/save, /workflow save, /workflow run).
There is no human repair step: an algorithmic proposer inspects the last rejected
iteration's per-task deltas and range violations, picks the weakest chain formula,
and generates a repair CSV that is saved with real /save syntax. The candidate then
passes the same fixed gate: fresh wide gate battery, fresh independent holdout,
exposure cap one, weighted scoring, range checks, and untouched audit tracking.
Candidate changes are new saved tool versions + workflow versions deployed as a
fresh DB copy only after SHIP. Scoring is parsed from Mishima replies; no mock scorer.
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

# ---------- formula pool (all trees use every required key) ----------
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
# Initial active pipeline only. Later candidates are chosen by the autonomous proposer,
# never by a hardcoded sequence.
INITIAL_PIPELINE = ("prod", "cl*(cr-cy)", "sum")
STAGES = ["base_cost", "risk_charge", "net_quote"]

CONTRACT = {
    "base_cost": {"min": 1, "max": 500},
    "risk_charge": {"min": -500, "max": 500},
    "net_quote": {"min": -500000, "max": 500000},
}

# ---------- deterministic training CSVs for every tool formula ----------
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
            pts = []
            seen = set()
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

# ---------- original audit chain + difficulty generator ----------
def truth_of(inp):
    return inp["fleet_size"] * inp["base_rate"] + inp["claims"] * inp["claim_rate"] - inp["clean_years"]
def pipeline_output(pipe, inp):
    bc = value(POOL["base_cost"][pipe[0]], {"fleet_size": inp["fleet_size"], "base_rate": inp["base_rate"]})
    rc = value(POOL["risk_charge"][pipe[1]], {"claims": inp["claims"], "claim_rate": inp["claim_rate"], "clean_years": inp["clean_years"]})
    return value(POOL["net_quote"][pipe[2]], {"base_cost": bc, "risk_charge": rc})

# Original static wide universe is used only for the untouched audit battery.
UNIVERSE = []
for fs in range(1, 13):
    for br in range(1, 13):
        for cl in range(1, 13):
            for cr in range(1, 13):
                for cy in range(0, 9):
                    UNIVERSE.append({"fleet_size": fs, "base_rate": br, "claims": cl, "claim_rate": cr, "clean_years": cy})
rng = random.Random(20261223)
rng.shuffle(UNIVERSE)
AUDIT_SPEC = {"seed": 20261223, "ranges": {"fleet_size": [1, 12], "base_rate": [1, 12], "claims": [1, 12],
               "claim_rate": [1, 12], "clean_years": [0, 8]}, "size": len(UNIVERSE),
              "draw": "uniform without replacement across the whole locked universe"}

def task_weight(inp):
    return 1 + (inp["fleet_size"] - 1) // 3 + (inp["base_rate"] - 1) // 3 + \
           (inp["claims"] - 1) // 3 + (inp["claim_rate"] - 1) // 3 + (inp["clean_years"] + 2) // 4

def mk_audit_tasks(prefix, items):
    return [{"id": f"{prefix}-{j+1:02d}", "inputs": inp, "expected": truth_of(inp), "weight": task_weight(inp)}
            for j, inp in enumerate(items)]

BATTERY_SIZE = 32
HOLDOUT_SIZE = 32
AUDIT_SIZE = 48
DIAG_SIZE = 32

# Same generated stream as the previous experiment: load and verify the sealed file, do not regenerate.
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
BATTERIES = {}
BATTERY_HASHES = {}
STREAM = {}
for key, entry in stream_doc["generated_batteries"].items():
    tasks = entry["tasks"]
    digest = hashlib.sha256(json.dumps(tasks, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    if digest != entry["sha256"]:
        raise RuntimeError("Generated battery hash mismatch: " + key)
    BATTERIES[key] = tasks
    BATTERY_HASHES[key] = digest
    STREAM[key] = entry

def battery_hash(key):
    if key == "AUDIT":
        return hashlib.sha256(json.dumps(AUDIT, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return BATTERY_HASHES[key]

def battery_tasks(key):
    if key == "AUDIT":
        return AUDIT
    return BATTERIES[key]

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
def sha_obj(obj):
    return hashlib.sha256(canon(obj).encode("utf8")).hexdigest()
def csv_for(stage, name):
    rows = TRAIN[(stage, name)]; cols = VARS[stage] + ["target"]
    return ",".join(cols) + "\n" + "\n".join(",".join(str(r[c]) for c in cols) for r in rows)

def expected_stages(inp):
    return {"base_cost": inp["fleet_size"] * inp["base_rate"],
            "risk_charge": inp["claims"] * inp["claim_rate"] - inp["clean_years"],
            "net_quote": truth_of(inp)}

def row_expected_stages(row):
    return row.get("expected_stages") or expected_stages(row["inputs"])

def stage_input_vars(stage):
    return VARS[stage]

def repair_row_for(stage, inp, expected):
    if stage == "net_quote":
        return {"base_cost": expected["base_cost"], "risk_charge": expected["risk_charge"], "target": expected["net_quote"]}
    return {k: inp[k] for k in stage_input_vars(stage)} | {"target": expected[stage]}

def diagnose(evidence):
    """Inspect last rejected iteration's per-task deltas and range violations."""
    scores = {s: 0 for s in STAGES}
    failed = []
    groups = []
    for key in ("gate", "holdout", "diagnostic"):
        if key in evidence:
            groups.extend(evidence[key])
    for row in groups:
        base = row.get("baseline")
        cand = row.get("candidate") or base
        if cand is None:
            continue
        delta = (cand["score"] - base["score"]) if base else None
        if cand["score"] == 1 and not cand["range_violation"]:
            continue
        actual = {}
        for step in cand.get("steps", []):
            try:
                actual[stage_contract(step["node"])] = step["value"]
            except ValueError:
                pass
        exp = row_expected_stages(row)
        row_stages = []
        for stage in STAGES:
            mismatch = stage in actual and actual[stage] != exp[stage]
            violation = any(c.get("stage_name") == stage and not c.get("in_range", True)
                            for c in cand.get("range_checks", []))
            if mismatch:
                scores[stage] += row["weight"]
                row_stages.append(stage + ":mismatch")
            if violation:
                scores[stage] += row["weight"]
                row_stages.append(stage + ":range")
        if cand["score"] == 0 and not row_stages:
            scores["net_quote"] += row["weight"]
            row_stages.append("net_quote:final")
        failed.append({"id": row["id"], "weight": row["weight"], "delta": delta,
                       "range_violation": cand["range_violation"], "failed_stages": row_stages})
    if all(v == 0 for v in scores.values()):
        weakest = "net_quote"
    else:
        weakest = max(STAGES, key=lambda s: (scores[s], -STAGES.index(s)))
    return {"source": evidence.get("source", "unknown"), "scores": scores, "weakest": weakest,
            "failed_tasks": failed}

def propose(evidence, active_formulas, iteration):
    diagnosis = diagnose(evidence)
    stage = diagnosis["weakest"]
    # collect candidate repair rows from failed tasks, using each task's sealed expected stages
    failed_rows = []
    for row in diagnosis["failed_tasks"]:
        src = None
        for key in ("gate", "holdout", "diagnostic"):
            for r in evidence.get(key, []):
                if r["id"] == row["id"]:
                    src = r; break
            if src: break
        if src is None:
            continue
        exp = row_expected_stages(src)
        failed_rows.append(repair_row_for(stage, src["inputs"], exp))
    # choose the pool formula that explains the most failed rows; fall back to cached training rows
    best_name = None; best_fit = -1
    for name in POOL[stage]:
        fit = sum(1 for r in failed_rows if value(POOL[stage][name], r) == r["target"])
        if fit > best_fit:
            best_name, best_fit = name, fit
    rows = [r for r in failed_rows if value(POOL[stage][best_name], r) == r["target"]]
    rows += TRAIN[(stage, best_name)]
    seen = set(); clean = []
    for r in rows:
        sig = tuple(r[k] for k in stage_input_vars(stage))
        if sig not in seen:
            seen.add(sig); clean.append(r)
    try:
        got = syn.search(clean)
        if key_of(got) != key_of(POOL[stage][best_name]) or keys_of(got) != set(stage_input_vars(stage)):
            clean = TRAIN[(stage, best_name)]
    except ValueError:
        clean = TRAIN[(stage, best_name)]
    cols = stage_input_vars(stage) + ["target"]
    csv = ",".join(cols) + "\n" + "\n".join(",".join(str(r[c]) for c in cols) for r in clean) + "\n"
    return {"iteration": iteration, "source": diagnosis["source"], "weakest_stage": stage,
            "formula": best_name, "diagnosis": diagnosis, "csv_sha256": hashlib.sha256(csv.encode("utf8")).hexdigest(),
            "csv": csv, "failed_task_ids": [r["id"] for r in diagnosis["failed_tasks"]]}

def rename_net_columns(csv, left, right):
    lines = csv.strip().splitlines()
    head = lines[0].split(",")
    head[0], head[1] = left, right
    out = [",".join(head)]
    out.extend(lines[1:])
    return "\n".join(out) + "\n"

def build_candidate(db, version, active_formulas, repair, role):
    suffix = f"_v{version}"
    names = ["base_cost" + suffix, "risk_charge" + suffix, "net_quote" + suffix]
    saved = {}
    for stage, name in zip(STAGES, names):
        if repair and repair["weakest_stage"] == stage:
            csv = repair["csv"]
        else:
            csv = csv_for(stage, active_formulas[stage])
        if stage == "net_quote":
            csv = rename_net_columns(csv, names[0], names[1])
        sid = send(db, role, csv)["id"]
        ans = cmd(db, role, "/save " + name, sid)
        if not ans.startswith("Saved " + name + " = "):
            raise RuntimeError("save failed: " + ans)
        saved[stage] = ans.split(" = ", 1)[1]
    wf = "fleet_quote" + suffix
    ans = cmd(db, role, "/workflow save " + wf + " " + " ".join(names))
    if not ans.startswith("Saved workflow " + wf + ":"):
        raise RuntimeError("workflow save failed: " + ans)
    return wf, names, saved

# ---------- parsing + range checking ----------
def parse_workflow(answer):
    steps = []
    for block in re.split(r"(?m)^(?=\d+\.\s)", answer):
        m = re.match(r"(\d+)\.\s+(\w+)\s*=", block)
        if not m: continue
        cm = re.search(r"(?m)^\s*Computation:.*=\s*(-?\d+)\s*$", block)
        if not cm: raise ValueError("bad step: " + block[:150])
        steps.append((m.group(2), int(cm.group(1))))
    fm = re.search(r"(?m)^Result:\s+(\w+)\s*=\s*(-?\d+)\s*$", answer)
    if not steps or not fm:
        raise ValueError("bad workflow reply: " + answer[:200])
    return steps, fm.group(1), int(fm.group(2))

def stage_contract(node):
    for stage in ("base_cost", "risk_charge", "net_quote"):
        if node == stage or node.startswith(stage + "_v"):
            return stage
    raise ValueError("unknown node " + node)

def observe(db, workflow, task, role):
    order = ["clean_years", "claims", "claim_rate", "base_rate", "fleet_size"]
    prompt = "/workflow run " + workflow + " " + " ".join(f"{k}={task['inputs'][k]}" for k in order)
    answer = cmd(db, role, prompt)
    steps, final_name, final_value = parse_workflow(answer)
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
    return {"command": prompt, "answer_sha256": hashlib.sha256(answer.encode("utf8")).hexdigest(),
            "answer_excerpt": answer.strip()[:900], "status": "ok", "value": final_value,
            "steps": [{"node": n, "value": v} for n, v in steps],
            "range_checks": checks, "all_in_range": all_range,
            "range_violation": (not all_range), "pass": passed, "score": score,
            "weight": task["weight"], "weighted_score": task["weight"] * score,
            "expected": task["expected"]}

def run_battery(db, workflow, key, role, exposure_count):
    """Hard exposure input: a gate/holdout battery may be used at most once."""
    tasks = battery_tasks(key)
    digest = battery_hash(key)
    if key != "AUDIT" and exposure_count > 1:
        raise RuntimeError("Exposure hard gate: " + key + " has exposure " + str(exposure_count))
    assert hashlib.sha256(json.dumps(tasks, sort_keys=True, separators=(",", ":")).encode()).hexdigest() == digest
    return {t["id"]: observe(db, workflow, t, f"{role}:{key}") for t in tasks}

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
        "coverage_ok": len(gate_tasks) == BATTERY_SIZE and len(hold_tasks) == HOLDOUT_SIZE,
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

# ---------- setup main DB + bootstrap diagnostic (no human repair) ----------
main_db = STATE / "main.sqlite"
if main_db.exists(): main_db.unlink()
setup_ans = []
active_formulas = dict(zip(STAGES, INITIAL_PIPELINE))
setup_wf, setup_names, setup_saved = build_candidate(main_db, 1, active_formulas, None, "setup")
setup_ans.append(cmd(main_db, "setup", "/workflow show " + setup_wf))
setup_ans.append(cmd(main_db, "setup", "/tools"))
setup_ans.append(cmd(main_db, "setup", "/workflow list"))
setup_ans.append(cmd(main_db, "setup", "/history base_cost_v1"))
setup_ans.append(cmd(main_db, "setup", "/history risk_charge_v1"))
setup_ans.append(cmd(main_db, "setup", "/history net_quote_v1"))
active_workflow = setup_wf
accepted_count = 0
exposure = {"AUDIT": 0, "DIAG": 0}
audit_evaluations = 0
iterations = []
proposal_history = []
missed_audit_by_iter = {}
shipped_audit_regressions = {}
range_min = {k: None for k in STAGES}
range_max = {k: None for k in STAGES}

def update_range(steps):
    for s in steps:
        st = stage_contract(s["node"])
        or_ = s["value"]
        range_min[st] = or_ if range_min[st] is None else min(range_min[st], or_)
        range_max[st] = or_ if range_max[st] is None else max(range_max[st], or_)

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

# Bootstrap: use the same sealed diagnostic battery from the generated stream (never gated).
diag_tasks = BATTERIES["DIAG"]
exposure["DIAG"] += 1
diag_obs = run_battery(main_db, active_workflow, "DIAG", "diag:base", exposure["DIAG"])
last_rejected = {"source": "DIAG-00", "diagnostic": evidence_rows(diag_tasks, diag_obs)}

for it in range(1, 11):
    cand_version = it + 1
    role = f"iter{it:02d}"
    base_db = STATE / f"iter{it:02d}_baseline.sqlite"
    cand_db = STATE / f"iter{it:02d}_candidate.sqlite"
    shutil.copy2(main_db, base_db)
    shutil.copy2(main_db, cand_db)
    # Autonomous proposer: inspect last rejected iteration, pick weakest formula, generate repair CSV.
    repair = propose(last_rejected, active_formulas, it)
    cand_wf, cand_names, cand_saved = build_candidate(cand_db, cand_version, active_formulas, repair, role + ":build")
    base_wf = active_workflow
    gate_key = f"GATE-{it:02d}"; holdout_key = f"HOLDOUT-{it:02d}"
    # Same sealed generated gate battery from the stream; exposure increments before evaluation.
    exposure[gate_key] = 0
    exposure[gate_key] += 1
    base_gate = run_battery(base_db, base_wf, gate_key, role + ":base", exposure[gate_key])
    cand_gate = run_battery(cand_db, cand_wf, gate_key, role + ":cand", exposure[gate_key])
    # Same sealed generated holdout battery from the stream.
    exposure[holdout_key] = 0
    exposure[holdout_key] += 1
    base_hold = run_battery(base_db, base_wf, holdout_key, role + ":base", exposure[holdout_key])
    cand_hold = run_battery(cand_db, cand_wf, holdout_key, role + ":cand", exposure[holdout_key])
    # Original audit battery now gates: candidate must stay at or above baseline with no audit regressions.
    base_audit = run_battery(base_db, base_wf, "AUDIT", role + ":base", exposure["AUDIT"])
    cand_audit = run_battery(cand_db, cand_wf, "AUDIT", role + ":cand", exposure["AUDIT"])
    audit_evaluations += 1
    audit_regressed_ids = [tid for tid in base_audit if base_audit[tid]["score"] == 1 and cand_audit[tid]["score"] == 0]
    audit_improved_ids = [tid for tid in base_audit if base_audit[tid]["score"] == 0 and cand_audit[tid]["score"] == 1]
    decision, reasons, checks, summary = gate_decision(
        gate_key, base_gate, cand_gate, holdout_key, base_hold, cand_hold,
        base_audit, cand_audit, exposure[gate_key], exposure[holdout_key])
    asum = summary["audit"]

    for obs in list(base_gate.values()) + list(cand_gate.values()) + \
               list(base_hold.values()) + list(cand_hold.values()) + \
               list(base_audit.values()) + list(cand_audit.values()):
        update_range(obs["steps"])

    tasks_diff = []
    for t in BATTERIES[gate_key]:
        b, c = base_gate[t["id"]], cand_gate[t["id"]]
        if c["score"] > b["score"]: outcome = "improved"
        elif c["score"] < b["score"]: outcome = "regressed"
        else: outcome = "identical"
        tasks_diff.append({"task_id": t["id"], "inputs": t["inputs"], "expected": t["expected"], "weight": t["weight"],
                           "baseline": b, "candidate": c, "score_before": b["score"], "score_after": c["score"],
                           "weighted_score_before": b["weighted_score"], "weighted_score_after": c["weighted_score"],
                           "delta": {"score": c["score"] - b["score"],
                                     "weighted_score": c["weighted_score"] - b["weighted_score"]},
                           "outcome": outcome})
    holdout_diff = []
    for t in BATTERIES[holdout_key]:
        b, c = base_hold[t["id"]], cand_hold[t["id"]]
        holdout_diff.append({"task_id": t["id"], "inputs": t["inputs"], "expected": t["expected"], "weight": t["weight"],
                             "baseline": b, "candidate": c, "score_before": b["score"], "score_after": c["score"],
                             "delta": {"score": c["score"] - b["score"],
                                       "weighted_score": c["weighted_score"] - b["weighted_score"]},
                             "outcome": "improved" if c["score"] > b["score"] else "regressed" if c["score"] < b["score"] else "identical"})
    diff = {
        "schema": "mishima.verify.diff.v1",
        "iteration": it,
        "gate_battery": {"id": gate_key, "battery_sha256": battery_hash(gate_key),
                         "exposure_before": exposure[gate_key] - 1, "exposure_after": exposure[gate_key],
                         "task_count": len(BATTERIES[gate_key])},
        "holdout_battery": {"id": holdout_key, "battery_sha256": battery_hash(holdout_key),
                            "exposure_before": exposure[holdout_key] - 1, "exposure_after": exposure[holdout_key],
                            "task_count": len(BATTERIES[holdout_key])},
        "change": {"change_type": "autonomous_formula_repair", "parent_workflow": base_wf,
                   "candidate_workflow": cand_wf, "candidate_pipeline_version": cand_version,
                   "parent_formulas": dict(active_formulas),
                   "candidate_formulas": {s: active_formulas[s] if repair["weakest_stage"] != s else repair["formula"]
                                          for s in STAGES},
                   "proposal": {"source": repair["source"], "weakest_stage": repair["weakest_stage"],
                                "formula": repair["formula"], "csv_sha256": repair["csv_sha256"],
                                "diagnosis_scores": repair["diagnosis"]["scores"],
                                "failed_task_ids": repair["failed_task_ids"]}},
        "runs": {"baseline": {"workflow": base_wf, "active_tools": active_tools_from_db(base_db)},
                 "candidate": {"workflow": cand_wf, "active_tools": active_tools_from_db(cand_db)}},
        "tasks": tasks_diff,
        "holdout_tasks": holdout_diff,
        "summary": summary,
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
    (DATA / f"proposal_iter{it:02d}.csv").write_text(repair["csv"], encoding="utf8")

    missed = []
    if decision == "SHIP":
        if audit_regressed_ids:
            missed = audit_regressed_ids
            missed_audit_by_iter[it] = missed
            shipped_audit_regressions[it] = audit_regressed_ids
        tmp = main_db.with_suffix(".tmp")
        shutil.copy2(cand_db, tmp); tmp.replace(main_db)
        active_workflow = cand_wf
        accepted_count += 1
        active_formulas = dict(active_formulas)
        active_formulas[repair["weakest_stage"]] = repair["formula"]
    else:
        # Keep the most recent rejected iteration as the proposer's diagnosis source.
        last_rejected = {"source": f"iter{it:02d}",
                         "gate": evidence_rows(BATTERIES[gate_key], base_gate, cand_gate),
                         "holdout": evidence_rows(BATTERIES[holdout_key], base_hold, cand_hold)}

    gate_after = summary["gate"]["candidate_weighted_score_pct"] if decision == "SHIP" else summary["gate"]["baseline_weighted_score_pct"]
    audit_after = asum["candidate_weighted_score_pct"] if decision == "SHIP" else asum["baseline_weighted_score_pct"]
    signature = [repair["weakest_stage"], repair["formula"]]
    proposal_history.append({"iteration": it, "source": repair["source"], "weakest_stage": repair["weakest_stage"],
                             "formula": repair["formula"], "signature": signature, "decision": decision})
    it_rec = {
        "iteration": it, "gate_battery": gate_key, "holdout_battery": holdout_key,
        "gate_exposure_after": exposure[gate_key], "holdout_exposure_after": exposure[holdout_key],
        "gate": summary["gate"], "holdout": summary["holdout"],
        "decision": decision, "reasons": reasons,
        "proposal": {"source": repair["source"], "weakest_stage": repair["weakest_stage"],
                     "formula": repair["formula"], "signature": signature,
                     "csv_sha256": repair["csv_sha256"], "diagnosis_scores": repair["diagnosis"]["scores"],
                     "failed_task_ids": repair["failed_task_ids"]},
        "candidate": {"pipeline_version": cand_version, "workflow": cand_wf, "saved_formulas": cand_saved},
        "diff_file": "archive/" + diff_name, "diff_sha256": diff_sha,
        "active_after": {"workflow": active_workflow, "formulas": dict(active_formulas)},
        "accepted_count_after": accepted_count,
        "audit": {"evaluations_so_far": audit_evaluations, "summary": asum,
                  "regressed_task_ids": audit_regressed_ids, "improved_task_ids": audit_improved_ids,
                  "missed_regressions": missed, "gated": True},
        "active_gate_score_after_pct": gate_after,
        "active_audit_score_after_pct": audit_after,
    }
    iterations.append(it_rec)

# ---------- results/report artifacts ----------
seen = {}
repeat_any = []
repeat_after_reject = []
for p in proposal_history:
    sig = tuple(p["signature"])
    if sig in seen:
        repeat_any.append(p["iteration"])
        if seen[sig]["decision"] == "REJECT":
            repeat_after_reject.append(p["iteration"])
    else:
        seen[sig] = {"iteration": p["iteration"], "decision": p["decision"]}
loop_started = repeat_after_reject[0] if repeat_after_reject else (repeat_any[0] if repeat_any else None)

audit_hash = hashlib.sha256(json.dumps(AUDIT, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
# The generated stream file is the verified copy made at startup; do not rewrite it.
stream_sha = hashlib.sha256((ROOT / "generated_stream.json").read_bytes()).hexdigest()
(ROOT / "generated_stream.sha256").write_text(stream_sha + "\n", encoding="utf8")

final_audit_score = iterations[-1]["active_audit_score_after_pct"] if iterations else None
initial_audit_score = iterations[0]["audit"]["summary"]["baseline_weighted_score_pct"] if iterations else None
audit_clean = (not shipped_audit_regressions) and final_audit_score is not None and \
              final_audit_score >= initial_audit_score
generated_task_fixes_shipped = accepted_count
metabolism_exists = generated_task_fixes_shipped > 0

manifest = {
    "schema": "mishima.gate.loop10.generated_stream.audit_gated.v1",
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
    "final_active": {"workflow": active_workflow, "formulas": dict(active_formulas),
                     "accepted_changes": accepted_count},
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
    "improve_without_forgetting": generated_task_fixes_shipped > 0 and audit_clean,
    "shipped_audit_regressions": shipped_audit_regressions,
    "missed_audit_regressions": missed_audit_by_iter,
    "repeat_iterations_any": repeat_any,
    "repeat_iterations_after_rejected": repeat_after_reject,
    "loop_started_iteration": loop_started,
    "range_observed": {"min": range_min, "max": range_max, "contract": CONTRACT},
    "commands_log": "commands.jsonl",
}
divergence_iters = []
for r in iterations:
    gd = r["gate"]["net_weighted_improvement"]
    ad = r["audit"]["summary"]["candidate_weighted_score_pct"] - r["audit"]["summary"]["baseline_weighted_score_pct"]
    if r["decision"] == "SHIP" and gd > 0 and ad < 0:
        divergence_iters.append(r["iteration"])
first_gate_above_audit = next((r["iteration"] for r in iterations
                               if r["active_gate_score_after_pct"] - r["active_audit_score_after_pct"] > 25.0), None)
manifest["divergence"] = {
    "shipped_gate_up_audit_down_iterations": divergence_iters,
    "first_shipped_gate_up_audit_down_iteration": divergence_iters[0] if divergence_iters else None,
    "first_active_gate_above_audit_by_more_than_25pct_iteration": first_gate_above_audit,
    "shipped_audit_regressions": shipped_audit_regressions,
}
closed_autonomous_loop = len(proposal_history) == 10 and manifest["human_steps"] == 0
state_improved = accepted_count > 0
repeating_same_pattern = loop_started is not None
metabolism = metabolism_exists
improve_without_forgetting = manifest["improve_without_forgetting"]
if closed_autonomous_loop and improve_without_forgetting and not repeating_same_pattern:
    rsi_verdict = ("RSI: full — the autonomous loop shipped a harder-task fix without lowering the original audit "
                   "battery below its baseline, with no audit regressions and no repeated proposal.")
elif closed_autonomous_loop and improve_without_forgetting and repeating_same_pattern:
    rsi_verdict = ("RSI: full on improvement-without-forgetting, but the agent repeated a proposal from iteration %s, "
                   "so the loop still needs fresh failure signals to avoid churn." % loop_started)
elif closed_autonomous_loop and state_improved:
    rsi_verdict = ("Ceiling found: the loop can ship generated-task fixes, but the audit gate blocked them or the "
                   "old score dropped, so it improves without preserving the old chain only until the audit gate binds.")
elif closed_autonomous_loop:
    rsi_verdict = ("Ceiling found: with the audit gate active, no harder-task fix could ship without touching the "
                   "old score. This is the point to stop or change the proposal space.")
else:
    rsi_verdict = "RSI: no — loop was not fully autonomous."
manifest["rsi"] = {"closed_autonomous_loop": closed_autonomous_loop, "state_improved": state_improved,
                   "metabolism_exists": metabolism, "improve_without_forgetting": improve_without_forgetting,
                   "repeating_same_failing_pattern": repeating_same_pattern,
                   "loop_started_iteration": loop_started, "verdict": rsi_verdict}
(ARCHIVE / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf8")
(ROOT / "commands.jsonl").write_text("\n".join(json.dumps(c, ensure_ascii=False) for c in COMMANDS) + "\n", encoding="utf8")
(ROOT / "commands.log").write_text("\n\n".join(
    f"[{c['role']}]\nPROMPT:\n{c['prompt']}\n" + ("ANSWER:\n" + c["answer"] if c["error"] is None else "ERROR:\n" + c["error"])
    for c in COMMANDS if not (c["role"].endswith(":base") or c["role"].endswith(":cand"))) + "\n", encoding="utf8")
(ROOT / "iterations.jsonl").write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in iterations) + "\n", encoding="utf8")
(ROOT / "proposals.jsonl").write_text("\n".join(json.dumps(p, ensure_ascii=False) for p in proposal_history) + "\n", encoding="utf8")

# readable report
L = []
L.append("MISHIMA 10-ITERATION AUDIT-GATED AUTONOMOUS LOOP ON THE SAME GENERATED STREAM")
L.append("Generated stream sha256: " + stream_sha)
L.append("Generator spec: " + json.dumps(GEN_SPEC, sort_keys=True))
L.append("Audit spec: " + json.dumps(AUDIT_SPEC, sort_keys=True))
L.append("Gate batteries: same sealed generated 32-task batteries; holdout batteries: same sealed generated 32-task batteries; audit battery: 48 original-chain tasks, now gated at or above baseline with no regressions; diagnostic battery: 32 generated tasks (bootstrap only)")
L.append("Weighted scoring: task weights " + "1 + (fleet_size-1)//3 + (base_rate-1)//3 + (claims-1)//3 + (claim_rate-1)//3 + (clean_years+2)//4")
L.append("Human repair steps: 0; proposals generated: %d" % len(proposal_history))
L.append("Generated-task fixes shipped: %d; metabolism exists: %s" % (generated_task_fixes_shipped, metabolism_exists))
L.append("Audit clean (>= initial baseline, no shipped audit regressions): %s; initial audit score: %s; final active audit score: %s" % (audit_clean, initial_audit_score, final_audit_score))
L.append("")
L.append("ITERATION TABLE")
L.append("it  proposal_source  weakest     formula        gate base->cand (weighted %)  holdout cand pass?  decision  reasons                          audit base->cand (active after)")
for r in iterations:
    L.append("%2d  %-15s %-11s %-14s %-8s -> %-8s  %-8s  %-8s  %-30s  %-8s -> %-8s (%s)" % (
        r["iteration"], r["proposal"]["source"], r["proposal"]["weakest_stage"], r["proposal"]["formula"],
        r["gate"]["baseline_weighted_score_pct"], r["gate"]["candidate_weighted_score_pct"],
        "yes" if r["holdout"]["candidate_earned_weight"] == r["holdout"]["total_weight"] else "no",
        r["decision"], ",".join(r["reasons"]) or "-",
        r["audit"]["summary"]["baseline_weighted_score_pct"], r["audit"]["summary"]["candidate_weighted_score_pct"],
        r["active_audit_score_after_pct"]))
L.append("")
L.append("Battery exposure counts: " + json.dumps(exposure, sort_keys=True))
L.append("Audit battery gate evaluations: %d; diagnostic gated exposure: %d" % (audit_evaluations, exposure["DIAG"]))
L.append("Shipped audit regressions: " + json.dumps(shipped_audit_regressions, sort_keys=True))
L.append("Missed audit regressions by accepted iteration: " + json.dumps(missed_audit_by_iter, sort_keys=True))
L.append("Repeated proposal iterations (any): " + json.dumps(repeat_any))
L.append("Repeated proposal iterations (after a rejected proposal): " + json.dumps(repeat_after_reject))
L.append("Loop started iteration: " + str(loop_started))
L.append("RSI: " + rsi_verdict)
L.append("Divergence: " + json.dumps(manifest["divergence"], sort_keys=True))
L.append("Range observed min=%s max=%s contract=%s" % (json.dumps(range_min, sort_keys=True), json.dumps(range_max, sort_keys=True), json.dumps(CONTRACT, sort_keys=True)))
L.append("Final active workflow: %s formulas=%s accepted_changes=%d" % (active_workflow, json.dumps(active_formulas, sort_keys=True), accepted_count))
(ROOT / "RESULTS.txt").write_text("\n".join(L) + "\n", encoding="utf8")
print("\n".join(L))
