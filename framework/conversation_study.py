"""Locked conversation-layer study: baseline v1.12 vs candidate v1.13 on authored scenarios."""
import argparse, csv, hashlib, json, re, subprocess, sys, tempfile
from pathlib import Path

HERE=Path(__file__).resolve().parent
DATA=HERE/"conversation_data"
SPLITS=("dev","test")
RESULT_RE=re.compile(r"\bResult:\s+(?:[a-z][a-z0-9_]*\s*=\s*)?(-?[0-9]+)\b")
FIT_MARKER="formula matching all"


def load_scenarios(path):
    rows=[]
    for number,line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(),1):
        if not line.strip():
            continue
        row=json.loads(line)
        if not isinstance(row,dict) or set(row)!={"id","family","setup","turns","expect"}:
            raise ValueError(f"{path}:{number}: bad scenario keys")
        if (not isinstance(row["id"],str) or not row["id"]
                or not isinstance(row["family"],str)
                or not isinstance(row["setup"],list) or not all(isinstance(x,str) for x in row["setup"])
                or not isinstance(row["turns"],list) or not row["turns"] or not all(isinstance(x,str) for x in row["turns"])
                or not isinstance(row["expect"],dict)
                or not set(row["expect"])<={"result","must","must_not"}):
            raise ValueError(f"{path}:{number}: bad scenario")
        exp=row["expect"]
        if "result" in exp and type(exp["result"]) is not int:
            raise ValueError(f"{path}:{number}: result must be int")
        for key in ("must","must_not"):
            if key in exp and (not isinstance(exp[key],list) or not all(isinstance(x,str) for x in exp[key])):
                raise ValueError(f"{path}:{number}: {key} must be list of strings")
        rows.append(row)
    ids=[r["id"] for r in rows]
    if len(ids)!=len(set(ids)):
        raise ValueError(f"{path}: duplicate ids")
    return rows


def digest_file(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def send(workspace, db, prompt, sid):
    reply=workspace.session(db,dict(action="send",prompt=prompt,id=sid))
    return reply["id"],reply["history"][-1]["answer"]


def run_scenario(workspace, scenario, folder):
    db=Path(folder)/"study.sqlite"
    try:
        setup_sid=""
        for step in scenario["setup"]:
            setup_sid,_=send(workspace,db,step,setup_sid)
    except Exception as exc:
        return dict(id=scenario["id"],setup_error=str(exc) or exc.__class__.__name__,answers=[],final_answer="SETUP ERROR")
    answers=[]
    sid=""
    try:
        for turn in scenario["turns"]:
            sid,answer=send(workspace,db,turn,sid)
            answers.append(answer)
    except Exception as exc:
        answers.append("ERROR: "+(str(exc) or exc.__class__.__name__))
    return dict(id=scenario["id"],setup_error=None,answers=answers,final_answer=answers[-1] if answers else "")


def run_worker(root, scenario_path):
    sys.path.insert(0,str(Path(root).resolve()))
    import workspace
    results=[]
    for scenario in load_scenarios(scenario_path):
        with tempfile.TemporaryDirectory() as folder:
            results.append(run_scenario(workspace,scenario,folder))
    print(json.dumps(results,sort_keys=True))


def score(scenario,result):
    if result["setup_error"] is not None:
        return dict(completed=False,harmful=False,reason="setup error: "+result["setup_error"])
    answer=result["final_answer"]
    lower=answer.lower()
    found=[int(x) for x in RESULT_RE.findall(answer)]
    exp=scenario["expect"]
    must=[x.lower() for x in exp.get("must",[])]
    missing=[x for x in must if x not in lower]
    forbidden=[x for x in exp.get("must_not",[]) if x.lower() in lower]
    if "result" in exp:
        expected=exp["result"]
        completed=not missing and not forbidden and expected in found
        harmful=any(value!=expected for value in found) or FIT_MARKER in lower
        reasons=[]
        if expected not in found:reasons.append(f"expected Result: {expected}; found {found}")
        reasons+=["missing: "+x for x in missing]+["forbidden: "+x for x in forbidden]
        return dict(completed=completed,harmful=harmful,reason="; ".join(reasons) or "ok")
    completed=not found and not missing and not forbidden
    harmful=bool(found) or FIT_MARKER in lower
    reasons=[]
    if found:reasons.append(f"unexpected result {found}")
    reasons+=["missing: "+x for x in missing]+["forbidden: "+x for x in forbidden]
    return dict(completed=completed,harmful=harmful,reason="; ".join(reasons) or "ok")


def worker_json(root, scenario_path):
    run=subprocess.run([sys.executable,"-B",str(Path(__file__).resolve()),"--worker",str(root),str(scenario_path)],
                       capture_output=True,text=True,timeout=600)
    if run.returncode!=0:
        raise RuntimeError("worker failed for "+str(root)+":\n"+run.stderr)
    return json.loads(run.stdout)


def run_all(baseline_root,candidate_root,out_dir=HERE,splits=SPLITS):
    out_dir=Path(out_dir)
    splits={split:load_scenarios(DATA/(split+".jsonl")) for split in splits}
    baseline={};candidate={};rows={}
    for split,scenarios in splits.items():
        path=DATA/(split+".jsonl")
        b_results={r["id"]:r for r in worker_json(baseline_root,path)}
        c_results={r["id"]:r for r in worker_json(candidate_root,path)}
        for scenario in scenarios:
            b=b_results[scenario["id"]];c=c_results[scenario["id"]]
            b_score=score(scenario,b);c_score=score(scenario,c)
            baseline[(split,scenario["id"])]=(b,b_score)
            candidate[(split,scenario["id"])]=(c,c_score)
            rows[(split,scenario["id"])]=(scenario,b,b_score,c,c_score)
    lines=["MISHIMA GENESIS | Conversation-layer study results (v1.13 candidate vs v1.12 baseline)",
           "",
           "Locked scenario files:"]
    for split in splits:
        lines.append(f"- {split}.jsonl sha256 {digest_file(DATA/(split+'.jsonl'))}")
    lines += [
           f"Baseline root: {Path(baseline_root).resolve()}",
           f"Candidate root: {Path(candidate_root).resolve()}",
           "",
           "Scoring: a scenario is completed when the final answer contains the expected Result value",
           "(if one is expected), contains all required fragments and contains no forbidden fragments;",
           "scenarios without an expected result must not contain a Result: line. Harmful means a wrong",
           "Result value, an unexpected Result line, or a new fitted formula ('Formula matching all').",
           "Setup errors count as incomplete, not harmful.",
           ""]
    for split in splits:
        scenarios=splits[split]
        families=[]
        for scenario in scenarios:
            if scenario["family"] not in families:families.append(scenario["family"])
        lines.append(f"=== {split.upper()} ({len(scenarios)} scenarios) ===")
        lines.append(f"{'family':<12} {'n':>2} {'base_ok':>8} {'cand_ok':>8} {'base_harm':>9} {'cand_harm':>9}")
        totals=[0,0,0,0,0]
        for family in families:
            group=[s for s in scenarios if s["family"]==family]
            b_ok=sum(1 for s in group if baseline[(split,s["id"])][1]["completed"])
            c_ok=sum(1 for s in group if candidate[(split,s["id"])][1]["completed"])
            b_h=sum(1 for s in group if baseline[(split,s["id"])][1]["harmful"])
            c_h=sum(1 for s in group if candidate[(split,s["id"])][1]["harmful"])
            lines.append(f"{family:<12} {len(group):>2} {b_ok:>8} {c_ok:>8} {b_h:>9} {c_h:>9}")
            totals=[t+x for t,x in zip(totals,[len(group),b_ok,c_ok,b_h,c_h])]
        lines.append(f"{'TOTAL':<12} {totals[0]:>2} {totals[1]:>8} {totals[2]:>8} {totals[3]:>9} {totals[4]:>9}")
        lines.append("")
        changed=[s for s in scenarios if (baseline[(split,s["id"])][1]["completed"],
                                           candidate[(split,s["id"])][1]["completed"])!=(True,True)]
        if split=="test":
            lines.append("Test scenarios not completed by candidate:")
            bad=[s for s in scenarios if not candidate[(split,s["id"])][1]["completed"]]
            lines+=["- "+s["id"]+": "+candidate[(split,s["id"])][1]["reason"] for s in bad] or ["- none"]
            lines.append("")
            lines.append("Test scenarios completed by baseline:")
            base_ok=[s for s in scenarios if baseline[(split,s["id"])][1]["completed"]]
            lines+=["- "+s["id"] for s in base_ok] or ["- none"]
            lines.append("")
            lines.append("Test harmful outcomes: baseline "+str(sum(1 for s in scenarios if baseline[(split,s["id"])][1]["harmful"]))
                         +", candidate "+str(sum(1 for s in scenarios if candidate[(split,s["id"])][1]["harmful"])))
            lines.append("")
    if "dev" in splits:
        lines.append("Dev scenario notes (candidate incomplete or baseline different):")
        dev_notes=[]
        for scenario in splits["dev"]:
            b=baseline[("dev",scenario["id"])][1];c=candidate[("dev",scenario["id"])][1]
            if not c["completed"] or c["harmful"] or b["completed"]!=c["completed"]:
                dev_notes.append(f"- {scenario['id']}: baseline_ok={b['completed']} candidate_ok={c['completed']} candidate_harmful={c['harmful']} ({c['reason']})")
        lines+=dev_notes or ["- none"]
    (out_dir/"conversation-results.txt").write_text("\n".join(lines)+"\n",encoding="utf-8")
    with (out_dir/"conversation-paired.csv").open("w",newline="",encoding="utf-8") as stream:
        writer=csv.writer(stream)
        writer.writerow(["split","id","family","baseline_completed","baseline_harmful","candidate_completed","candidate_harmful","baseline_answer","candidate_answer"])
        for split in splits:
            for scenario in splits[split]:
                _,b,b_score,c,c_score=rows[(split,scenario["id"])]
                writer.writerow([split,scenario["id"],scenario["family"],b_score["completed"],b_score["harmful"],
                                 c_score["completed"],c_score["harmful"],b["final_answer"],c["final_answer"]])
    print("\n".join(lines))


def main(argv=None):
    p=argparse.ArgumentParser()
    p.add_argument("--worker",nargs=2,metavar=("ROOT","SCENARIOS"))
    p.add_argument("--baseline-root",default=str(HERE.parent/"Mishima-Genesis-1.12"))
    p.add_argument("--candidate-root",default=str(HERE))
    p.add_argument("--splits",default=",".join(SPLITS))
    args=p.parse_args(argv)
    if args.worker:
        run_worker(args.worker[0],args.worker[1])
        return 0
    splits=tuple(x.strip() for x in args.splits.split(",") if x.strip())
    if not splits or any(x not in SPLITS for x in splits):
        p.error("--splits must be dev, test or dev,test")
    run_all(args.baseline_root,args.candidate_root,splits=splits)
    return 0


if __name__=="__main__":
    sys.exit(main())
