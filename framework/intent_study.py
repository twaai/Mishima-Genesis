"""Isolated intent-routing study for v1.11. See INTENT-STUDY.txt for the locked protocol."""
import csv,hashlib,io,math,random,re
from collections import Counter,defaultdict
from pathlib import Path
import capabilities,intent_model,registry

ROOT=Path(__file__).resolve().parent
DATA=ROOT/"intent_data"
SPLITS=intent_model.SPLITS
EXPECTED_HASHES={
    "train":"82e92ff621b75096547e1dd4ec787d3eb2d89bd943f403b12ae4c36e8313c785",
    "dev":"10f958e930237df7073ecd76727f400ce1d843cc6ee92a0dc079fb7fb6c7e504",
    "test":"8b483b76b1662cc3619691cd0ff48e66bd0fbeafd72dc45a5400d17e4b5d9831",
}
EXPECTED_COMBINED="0cc5e75f6cb3f6fb11014bc9d5ae18dfb80b54f345557dca61b32083c02531c3"
EXPECTED_COUNTS={"train":300,"dev":100,"test":300}
INTENTS=("fit_formula","saved_calc","export_code","events_project","connector_project",
         "notes_project","energy_project","factory_project","tool_proposal","help")
PROJECT_INTENTS=("events_project","connector_project","notes_project","energy_project","factory_project")
ALPHA_GRID=(0.05,0.1,0.25,0.5,1.0,2.0,5.0)
THRESHOLD_GRID=(0.50,0.60,0.70,0.75,0.80,0.85,0.90,0.95,0.97,0.99)
BOOTSTRAP_DRAWS=5000
BOOTSTRAP_SEED=20261223
MIN_GAIN=0.03

# Saved-tool fixture: the model never sees these; the deterministic baseline uses their field sets.
SAVED_FIELD_SETS=(
    ("width","height","waste"),
    ("price","units","refund"),
    ("depth","radius","height"),
    ("distance","speed","delay"),
    ("hours","power","offset"),
    ("length","width","thickness"),
    ("principal","rate","years"),
    ("score","bonus","penalty"),
)
SAVED_KEYS=tuple(frozenset(fields) for fields in SAVED_FIELD_SETS)

# These patterns mirror workspace.respond and registry.route for the benchmark fixture.
EXPORT_WORDS=r"\b(turn|convert|make|python|module|package|zip|export|download|calculator|code)\b"
OTHER_PROJECT_WORDS=r"\b(events?|pubsub|publish.subscribe|connector|providers?|documents?|notes?|energy|manufacturing)\b"

def normalized(text):
    return " ".join(text.lower().split())

def file_hashes():
    hashes={}
    for split in SPLITS:
        hashes[split]=hashlib.sha256((DATA/(split+".jsonl")).read_bytes()).hexdigest()
    combined=hashlib.sha256("".join(hashes[s] for s in SPLITS).encode("ascii")).hexdigest()
    return hashes,combined

def verify_dataset_hashes(hashes=None,combined=None):
    actual,digest=file_hashes() if hashes is None else (hashes,combined)
    if actual!=EXPECTED_HASHES or digest!=EXPECTED_COMBINED:
        raise ValueError("intent_data hashes do not match the locked protocol constants.")
    return actual,digest

def validate_splits(splits):
    templates={}
    texts={}
    for split in SPLITS:
        rows=splits[split]
        if len(rows)!=EXPECTED_COUNTS[split]:
            raise ValueError(f"Unexpected {split} row count: {len(rows)}")
        labels=Counter(row["intent"] for row in rows)
        if set(labels)!=set(INTENTS) or any(labels[i]!=EXPECTED_COUNTS[split]//len(INTENTS) for i in INTENTS):
            raise ValueError(f"Unbalanced {split} intents: {dict(labels)}")
        templates[split]={row["template"] for row in rows}
        texts[split]={normalized(row["text"]) for row in rows}
        if len(texts[split])!=len(rows):
            raise ValueError(f"Duplicate normalized text inside {split}")
    if (templates["train"]&templates["dev"] or templates["train"]&templates["test"]
            or templates["dev"]&templates["test"]):
        raise ValueError("Template IDs overlap across splits.")
    if texts["train"]&texts["dev"] or texts["train"]&texts["test"] or texts["dev"]&texts["test"]:
        raise ValueError("Normalized texts overlap across splits.")

def load_splits():
    splits={split:intent_model.load_split(split) for split in SPLITS}
    validate_splits(splits)
    return splits

def deterministic_intent(text,selected=False):
    """Mirror the live deterministic router for the benchmark's fixture contexts."""
    lines=text.splitlines()
    header=next((i for i,line in enumerate(lines) if "," in line and "target" in line.split(",")),None)
    if header is not None:
        return "fit_formula"
    q=text.lower().strip()
    values,conflicts=registry.parse_inputs(text)
    provided=set(values)
    if provided and not conflicts and any(provided==keys for keys in SAVED_KEYS):
        return "saved_calc"
    if capabilities.wants_proposal(text) and provided and not conflicts:
        return "tool_proposal"
    if selected and re.search(EXPORT_WORDS,q) and not re.search(OTHER_PROJECT_WORDS,q):
        return "export_code"
    if re.search(r"\b(events?|pubsub|publish.subscribe)\b",q):
        return "events_project"
    if re.search(r"\b(connector|providers?)\b",q):
        return "connector_project"
    if re.search(r"\b(documents?|notes?)\b",q):
        return "notes_project"
    if re.search(r"\b(energy|manufacturing)\b",q):
        return "energy_project" if "energy" in q else "factory_project"
    return "help"

def baseline_predictions(rows):
    return [deterministic_intent(row["text"],bool(row.get("selected",False))) for row in rows]

def model_outputs(model,rows):
    outputs=[]
    for row in rows:
        probs=model.predict_proba(row["text"])
        label=min(probs,key=lambda c:(-probs[c],c))
        outputs.append((label,probs[label],probs))
    return outputs

def accuracy(rows,preds):
    return sum(1 for row,pred in zip(rows,preds) if pred==row["intent"])/len(rows)

def log_loss(rows,outputs):
    total=0.0
    for row,(_,_,probs) in zip(rows,outputs):
        total-=math.log(max(probs.get(row["intent"],0.0),1e-300))
    return total/len(rows)

def macro_f1(rows,preds):
    labels=sorted({row["intent"] for row in rows})
    scores=[]
    for label in labels:
        tp=sum(1 for row,pred in zip(rows,preds) if row["intent"]==label and pred==label)
        fp=sum(1 for row,pred in zip(rows,preds) if row["intent"]!=label and pred==label)
        fn=sum(1 for row,pred in zip(rows,preds) if row["intent"]==label and pred!=label)
        precision=tp/(tp+fp) if tp+fp else 0.0
        recall=tp/(tp+fn) if tp+fn else 0.0
        scores.append(2*precision*recall/(precision+recall) if precision+recall else 0.0)
    return sum(scores)/len(scores)

def error_breakdown(rows,preds):
    help_fp=cross=missed=0
    for row,pred in zip(rows,preds):
        truth=row["intent"]
        if pred==truth:
            continue
        if truth=="help":
            help_fp+=1
        elif pred=="help":
            missed+=1
        else:
            cross+=1
    return dict(harmful=help_fp+cross,help_false_positive=help_fp,
                cross_action=cross,missed_to_help=missed)

def metrics(rows,preds):
    result=dict(accuracy=accuracy(rows,preds),macro_f1=macro_f1(rows,preds),
                correct=sum(1 for row,pred in zip(rows,preds) if pred==row["intent"]),total=len(rows))
    result.update(error_breakdown(rows,preds))
    return result

def select_alpha(train_rows,dev_rows):
    candidates=[]
    for alpha in ALPHA_GRID:
        model=intent_model.train(train_rows,alpha)
        outputs=model_outputs(model,dev_rows)
        preds=[item[0] for item in outputs]
        candidates.append(dict(alpha=alpha,model=model,dev_outputs=outputs,
                               dev_accuracy=accuracy(dev_rows,preds),
                               dev_log_loss=log_loss(dev_rows,outputs)))
    chosen=min(candidates,key=lambda item:(-item["dev_accuracy"],item["dev_log_loss"],-item["alpha"]))
    return chosen,candidates

def hybrid_predictions(rows,baselines,outputs,threshold):
    preds=[]
    for baseline,output in zip(baselines,outputs):
        if baseline!="help":
            preds.append(baseline)
            continue
        label,confidence,_=output
        if label in PROJECT_INTENTS and confidence>=threshold:
            preds.append(label)
        else:
            preds.append("help")
    return preds

def select_threshold(dev_rows,baselines,outputs):
    baseline_metrics=metrics(dev_rows,baselines)
    results=[]
    for threshold in THRESHOLD_GRID:
        preds=hybrid_predictions(dev_rows,baselines,outputs,threshold)
        current=metrics(dev_rows,preds)
        results.append(dict(threshold=threshold,accuracy=current["accuracy"],harmful=current["harmful"],preds=preds))
    safe=[item for item in results if item["harmful"]<=baseline_metrics["harmful"]]
    if safe:
        chosen=max(safe,key=lambda item:(item["accuracy"],item["threshold"]))
        rule="maximum dev accuracy with harmful misroutes <= deterministic; tie-break higher threshold"
    else:
        chosen=max(results,key=lambda item:item["threshold"])
        rule="no grid threshold met dev safety; highest threshold retained"
    return chosen,results,rule

def quantile(sorted_values,q):
    if len(sorted_values)==1:
        return sorted_values[0]
    position=(len(sorted_values)-1)*q
    low=int(math.floor(position))
    high=int(math.ceil(position))
    return sorted_values[low]+(sorted_values[high]-sorted_values[low])*(position-low)

def paired_difference(rows,preds_a,preds_b):
    counts=Counter()
    for row,pred_a,pred_b in zip(rows,preds_a,preds_b):
        truth=row["intent"]
        counts[(int(pred_a==truth),int(pred_b==truth))]+=1
    gained=counts[(1,0)]
    lost=counts[(0,1)]
    estimate=(sum(1 for row,pred in zip(rows,preds_a) if pred==row["intent"])
              -sum(1 for row,pred in zip(rows,preds_b) if pred==row["intent"]))/len(rows)
    return dict(estimate=estimate,gained=gained,lost=lost)

def paired_cluster_ci(rows,preds_a,preds_b,draws=BOOTSTRAP_DRAWS,seed=BOOTSTRAP_SEED):
    groups=defaultdict(lambda:[0,0])
    for row,pred_a,pred_b in zip(rows,preds_a,preds_b):
        truth=row["intent"]
        entry=groups[row["template"]]
        entry[0]+=1
        entry[1]+=int(pred_a==truth)-int(pred_b==truth)
    sizes=[groups[key][0] for key in sorted(groups)]
    diffs=[groups[key][1] for key in sorted(groups)]
    rng=random.Random(seed)
    samples=[]
    for _ in range(draws):
        total=0
        diff=0
        for _ in sizes:
            index=rng.randrange(len(sizes))
            total+=sizes[index]
            diff+=diffs[index]
        samples.append(diff/total)
    samples.sort()
    return dict(estimate=sum(diffs)/sum(sizes),low=quantile(samples,0.025),high=quantile(samples,0.975),
                clusters=len(sizes),draws=draws,seed=seed)

def paired_example_ci(rows,preds_a,preds_b,draws=BOOTSTRAP_DRAWS,seed=BOOTSTRAP_SEED):
    diffs=[]
    for row,pred_a,pred_b in zip(rows,preds_a,preds_b):
        truth=row["intent"]
        diffs.append(int(pred_a==truth)-int(pred_b==truth))
    rng=random.Random(seed)
    samples=[]
    for _ in range(draws):
        samples.append(sum(diffs[rng.randrange(len(diffs))] for _ in diffs)/len(diffs))
    samples.sort()
    return dict(low=quantile(samples,0.025),high=quantile(samples,0.975),draws=draws,seed=seed)

def overlap_stats(splits):
    templates={split:{row["template"] for row in splits[split]} for split in SPLITS}
    texts={split:{normalized(row["text"]) for row in splits[split]} for split in SPLITS}
    return dict(
        template_overlap={
            "train_dev":len(templates["train"]&templates["dev"]),
            "train_test":len(templates["train"]&templates["test"]),
            "dev_test":len(templates["dev"]&templates["test"]),
        },
        text_overlap={
            "train_dev":len(texts["train"]&texts["dev"]),
            "train_test":len(texts["train"]&texts["test"]),
            "dev_test":len(texts["dev"]&texts["test"]),
        })

def per_intent_accuracy(rows,predictions):
    table=[]
    for intent in INTENTS:
        indices=[i for i,row in enumerate(rows) if row["intent"]==intent]
        entry={"intent":intent,"n":len(indices)}
        for name,preds in predictions.items():
            entry[name]=sum(1 for i in indices if preds[i]==intent)/len(indices)
        table.append(entry)
    return table

def error_counts(rows,preds):
    counts=Counter()
    for row,pred in zip(rows,preds):
        if pred!=row["intent"]:
            counts[row["intent"]+" -> "+pred]+=1
    return dict(sorted(counts.items(),key=lambda pair:(-pair[1],pair[0])))

def cold_start_stats(train_rows,test_rows,predictions):
    train_tokens=set()
    train_bigrams=set()
    train_grams=set()
    for row in train_rows:
        tokens=intent_model.tokens(row["text"])
        train_tokens.update(tokens)
        train_bigrams.update(zip(tokens,tokens[1:]))
        train_grams.update(tuple(tokens[i:i+4]) for i in range(len(tokens)-3))
    test_tokens=set()
    test_bigrams=set()
    token_occ=unseen_token_occ=0
    bigram_occ=unseen_bigram_occ=0
    unseen_token_rows=unseen_bigram_rows=0
    cold=[]
    for i,row in enumerate(test_rows):
        tokens=intent_model.tokens(row["text"])
        bigrams=list(zip(tokens,tokens[1:]))
        test_tokens.update(tokens)
        test_bigrams.update(bigrams)
        token_occ+=len(tokens)
        unseen_token_occ+=sum(1 for token in tokens if token not in train_tokens)
        bigram_occ+=len(bigrams)
        unseen_bigram_occ+=sum(1 for pair in bigrams if pair not in train_bigrams)
        if any(token not in train_tokens for token in tokens):
            unseen_token_rows+=1
        if any(pair not in train_bigrams for pair in bigrams):
            unseen_bigram_rows+=1
        ngrams={tuple(tokens[j:j+4]) for j in range(len(tokens)-3)}
        if not (ngrams&train_grams):
            cold.append(i)
    result=dict(total=len(test_rows),cold=len(cold),
                train_token_types=len(train_tokens),test_token_types=len(test_tokens),
                unseen_token_types=len(test_tokens-train_tokens),
                token_occurrences=token_occ,unseen_token_occurrences=unseen_token_occ,
                unseen_token_rows=unseen_token_rows,
                train_bigram_types=len(train_bigrams),test_bigram_types=len(test_bigrams),
                unseen_bigram_types=len(test_bigrams-train_bigrams),
                bigram_occurrences=bigram_occ,unseen_bigram_occurrences=unseen_bigram_occ,
                unseen_bigram_rows=unseen_bigram_rows)
    for name,preds in predictions.items():
        result[name]=sum(1 for i in cold if preds[i]==test_rows[i]["intent"])/len(cold) if cold else None
    return result

def percent(value):
    return f"{100*value:.1f}%"

def points(value):
    return f"{100*value:+.1f}pp"

def render_report(result):
    lines=[]
    lines.append("Mishima Genesis v1.11 | Intent-routing study")
    lines.append("Synthetic authored benchmark; protocol in INTENT-STUDY.txt. Test not used for alpha or threshold selection.")
    counts=result["counts"]
    templates=result["templates"]
    lines.append(f"Dataset: {counts['train']} train / {counts['dev']} dev / {counts['test']} test requests; 10 balanced intents; "
                 f"{templates['train']} / {templates['dev']} / {templates['test']} wording templates.")
    hashes=result["hashes"]
    lines.append(f"SHA-256 train {hashes['train']}")
    lines.append(f"SHA-256 dev   {hashes['dev']}")
    lines.append(f"SHA-256 test  {hashes['test']}")
    lines.append(f"Combined dataset digest {result['combined']} (locked constants verified: {result['hashes_match']})")
    over=result["overlaps"]
    lines.append("Split overlap: templates train/dev, train/test, dev/test = "
                 f"{over['template_overlap']['train_dev']}, {over['template_overlap']['train_test']}, {over['template_overlap']['dev_test']}; "
                 "normalized texts = "
                 f"{over['text_overlap']['train_dev']}, {over['text_overlap']['train_test']}, {over['text_overlap']['dev_test']}.")
    model=result["model"]
    alpha=result["alpha"]
    lines.append("Model: multinomial Naive Bayes; lowercase alphanumeric unigram + adjacent-bigram features; digit runs -> <num>.")
    lines.append(f"Selected alpha on dev: {alpha['chosen']['alpha']} (dev accuracy {percent(alpha['chosen']['dev_accuracy'])}, "
                 f"dev log loss {alpha['chosen']['dev_log_loss']:.3f}); vocab {model['vocab_size']}, observed feature tokens "
                 f"{model['feature_count']}, stored label-feature entries {model['feature_slots']}.")
    lines.append("Alpha grid (dev only):")
    for item in alpha["grid"]:
        mark="*" if item["alpha"]==alpha["chosen"]["alpha"] else " "
        lines.append(f"  {mark} alpha={item['alpha']:<4} dev_acc={percent(item['dev_accuracy'])} dev_logloss={item['dev_log_loss']:.3f}")
    threshold=result["threshold"]
    dev=result["dev"]
    lines.append(f"Dev selection (not test): deterministic acc {percent(dev['baseline']['accuracy'])}, harmful {dev['baseline']['harmful']}; "
                 f"model acc {percent(dev['model']['accuracy'])}; hybrid threshold {threshold['chosen']['threshold']} "
                 f"(rule: {threshold['rule']}).")
    lines.append("Threshold grid (dev only; hybrid consults the model only when deterministic would reply 'help'):")
    for item in threshold["grid"]:
        mark="*" if item["threshold"]==threshold["chosen"]["threshold"] else " "
        lines.append(f"  {mark} threshold={item['threshold']:<4} dev_acc={percent(item['accuracy'])} dev_harmful={item['harmful']}")
    lines.append("Test results (locked split, scored once):")
    test=result["test"]
    lines.append("  predictor       accuracy  macroF1  harmful  help_FP  cross_action  missed_to_help")
    for name,label in (("baseline","deterministic"),("model","model alone"),("hybrid","hybrid")):
        m=test[name]
        lines.append(f"  {label:<14} {percent(m['accuracy']):>7}  {m['macro_f1']:.3f}    {m['harmful']:>3}      {m['help_false_positive']:>3}          {m['cross_action']:>3}            {m['missed_to_help']:>3}")
    lines.append(f"  counts: baseline {test['baseline']['correct']}/{test['baseline']['total']}, model {test['model']['correct']}/{test['model']['total']}, "
                 f"hybrid {test['hybrid']['correct']}/{test['hybrid']['total']}.")
    comp=result["comparisons"]
    for key,label in (("hybrid_vs_baseline","hybrid - deterministic"),("model_vs_baseline","model alone - deterministic")):
        item=comp[key]
        lines.append(f"Paired {label}: {points(item['estimate'])}; gained {item['gained']}, lost {item['lost']}; "
                     f"cluster bootstrap 95% CI [{points(item['cluster_ci']['low'])}, {points(item['cluster_ci']['high'])}] "
                     f"({item['cluster_ci']['clusters']} templates, {item['cluster_ci']['draws']} draws, seed {item['cluster_ci']['seed']}); "
                     f"example bootstrap 95% CI [{points(item['example_ci']['low'])}, {points(item['example_ci']['high'])}].")
    lines.append("Per-intent accuracy (deterministic / model alone / hybrid):")
    for item in result["per_intent"]:
        lines.append(f"  {item['intent']:<18} {percent(item['baseline']):>6} / {percent(item['model']):>6} / {percent(item['hybrid']):>6}  (n={item['n']})")
    cold=result["cold"]
    cold_acc=lambda key: percent(cold[key]) if cold[key] is not None else "n/a"
    lines.append(f"Cold-start test rows (no shared normalized 4-token sequence with train): {cold['cold']}/{cold['total']}; "
                 f"accuracy deterministic {cold_acc('baseline')}, model {cold_acc('model')}, hybrid {cold_acc('hybrid')}.")
    lines.append(f"Lexical overlap (normalized tokens): train token types {cold['train_token_types']}, test {cold['test_token_types']}, "
                 f"unseen types {cold['unseen_token_types']}; test token occurrences unseen "
                 f"{cold['unseen_token_occurrences']}/{cold['token_occurrences']} ({percent(cold['unseen_token_occurrences']/cold['token_occurrences'])}), "
                 f"rows with an unseen token {cold['unseen_token_rows']}/{cold['total']}.")
    lines.append(f"Bigram overlap: train bigram types {cold['train_bigram_types']}, test {cold['test_bigram_types']}, "
                 f"unseen types {cold['unseen_bigram_types']}; test bigram occurrences unseen "
                 f"{cold['unseen_bigram_occurrences']}/{cold['bigram_occurrences']} ({percent(cold['unseen_bigram_occurrences']/cold['bigram_occurrences'])}), "
                 f"rows with an unseen bigram {cold['unseen_bigram_rows']}/{cold['total']}.")
    for name,label in (("baseline","Deterministic"),("model","Model alone"),("hybrid","Hybrid")):
        errors=result["errors"][name]
        detail=", ".join(f"{key}: {value}" for key,value in errors.items()) if errors else "none"
        lines.append(f"{label} test errors (true -> predicted): {detail}")
    decision=result["decision"]
    lines.append("Decision criteria (pre-specified): hybrid accuracy gain >= +3.0pp, 95% cluster-bootstrap lower bound > 0, "
                 "and test harmful misroutes <= deterministic.")
    checks=decision["checks"]
    lines.append(f"Checks: gain={points(decision['gain'])} ({checks['gain_at_least_min']}), "
                 f"cluster_lower={points(comp['hybrid_vs_baseline']['cluster_ci']['low'])} ({checks['cluster_lower_above_zero']}), "
                 f"harmful {test['hybrid']['harmful']} vs {test['baseline']['harmful']} ({checks['harmful_not_increased']}).")
    lines.append("DECISION: "+("ADOPT the model as a conservative offline fallback." if decision["adopt"] else "DO NOT ADOPT; keep deterministic routing unchanged."))
    return "\n".join(lines)+"\n"

def run_study():
    hashes,combined=file_hashes()
    if hashes!=EXPECTED_HASHES or combined!=EXPECTED_COMBINED:
        raise ValueError("intent_data hashes do not match the locked protocol constants.")
    hashes_match=True
    splits=load_splits()
    train_rows,dev_rows,test_rows=splits["train"],splits["dev"],splits["test"]
    counts={split:len(splits[split]) for split in SPLITS}
    templates={split:len({row["template"] for row in splits[split]}) for split in SPLITS}
    overlaps=overlap_stats(splits)
    chosen_alpha,alpha_grid=select_alpha(train_rows,dev_rows)
    model=chosen_alpha["model"]
    dev_baseline=baseline_predictions(dev_rows)
    dev_outputs=chosen_alpha["dev_outputs"]
    dev_model=[item[0] for item in dev_outputs]
    chosen_threshold,threshold_grid,threshold_rule=select_threshold(dev_rows,dev_baseline,dev_outputs)
    threshold=chosen_threshold["threshold"]
    test_baseline=baseline_predictions(test_rows)
    test_outputs=model_outputs(model,test_rows)
    test_model=[item[0] for item in test_outputs]
    test_hybrid=hybrid_predictions(test_rows,test_baseline,test_outputs,threshold)
    predictions={"baseline":test_baseline,"model":test_model,"hybrid":test_hybrid}
    test_metrics={name:metrics(test_rows,preds) for name,preds in predictions.items()}
    comparisons={}
    for key,preds in (("hybrid_vs_baseline",test_hybrid),("model_vs_baseline",test_model)):
        item=paired_difference(test_rows,preds,test_baseline)
        item["cluster_ci"]=paired_cluster_ci(test_rows,preds,test_baseline)
        item["example_ci"]=paired_example_ci(test_rows,preds,test_baseline)
        comparisons[key]=item
    gain=test_metrics["hybrid"]["accuracy"]-test_metrics["baseline"]["accuracy"]
    checks={
        "gain_at_least_min":gain>=MIN_GAIN,
        "cluster_lower_above_zero":comparisons["hybrid_vs_baseline"]["cluster_ci"]["low"]>0,
        "harmful_not_increased":test_metrics["hybrid"]["harmful"]<=test_metrics["baseline"]["harmful"],
    }
    decision={"adopt":all(checks.values()),"gain":gain,"checks":checks,
              "min_gain":MIN_GAIN,"alpha":chosen_alpha["alpha"],"threshold":threshold}
    paired_rows=[]
    for row,base,output,hybrid in zip(test_rows,test_baseline,test_outputs,test_hybrid):
        wrapped=dict(template=row["template"],intent=row["intent"],baseline=base,model=output[0],
                     confidence=round(output[1],6),hybrid=hybrid,
                     selected=bool(row.get("selected",False)))
        paired_rows.append(wrapped)
    chosen_alpha_summary={key:value for key,value in chosen_alpha.items() if key not in ("model","dev_outputs")}
    alpha_grid_summary=[{key:value for key,value in item.items() if key not in ("model","dev_outputs")} for item in alpha_grid]
    threshold_grid_summary=[{key:value for key,value in item.items() if key!="preds"} for item in threshold_grid]
    result={
        "counts":counts,"templates":templates,"hashes":hashes,"combined":combined,"hashes_match":hashes_match,
        "overlaps":overlaps,
        "model":{"vocab_size":model.vocab_size,"feature_count":model.feature_count,
                 "feature_slots":model.feature_slots,"labels":list(model.labels)},
        "alpha":{"chosen":chosen_alpha_summary,"grid":alpha_grid_summary},
        "threshold":{"chosen":{k:v for k,v in chosen_threshold.items() if k!="preds"},"grid":threshold_grid_summary,"rule":threshold_rule},
        "dev":{"baseline":metrics(dev_rows,dev_baseline),"model":metrics(dev_rows,dev_model),
               "hybrid":metrics(dev_rows,chosen_threshold["preds"])},
        "test":test_metrics,"comparisons":comparisons,
        "per_intent":per_intent_accuracy(test_rows,predictions),
        "cold":cold_start_stats(train_rows,test_rows,predictions),
        "errors":{name:error_counts(test_rows,preds) for name,preds in predictions.items()},
        "decision":decision,"paired_rows":paired_rows,
    }
    result["report"]=render_report(result)
    return result

def paired_csv_text(result):
    buffer=io.StringIO()
    fields=["template","intent","baseline","model","confidence","hybrid","selected"]
    writer=csv.DictWriter(buffer,fieldnames=fields,lineterminator="\n")
    writer.writeheader()
    for row in result["paired_rows"]:
        writer.writerow({key:row.get(key,"") for key in fields})
    return buffer.getvalue()

def main():
    result=run_study()
    (ROOT/"intent-results.txt").write_text(result["report"],encoding="utf8",newline="\n")
    (ROOT/"intent-paired.csv").write_text(paired_csv_text(result),encoding="utf8",newline="\n")
    print(result["report"],end="")

if __name__=="__main__":
    main()
