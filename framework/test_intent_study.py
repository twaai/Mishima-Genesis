import json,sqlite3,tempfile,unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
import capabilities,intent_model,intent_study,registry

ROOT=Path(__file__).resolve().parent

def fixture_connection():
    c=sqlite3.connect(":memory:")
    registry.ensure(c)
    capabilities.ensure(c)
    for fields in intent_study.SAVED_FIELD_SETS:
        a,b,d=fields
        tree=["+",["*",a,b],d]
        rows=[]
        for x,y,z in ((2,3,5),(4,1,2),(3,5,7),(6,2,1)):
            row={a:x,b:y,d:z}
            row["target"]=x*y+z
            rows.append(row)
        registry.validate(tree,rows)
        c.execute("INSERT INTO skills VALUES(?,?,?)",
                  ("saved_"+"_".join(fields),json.dumps(tree),json.dumps(rows)))
    c.commit()
    return c

def live_branch(workspace,connection,row):
    text=row["text"]
    lines=text.splitlines()
    header=next((i for i,x in enumerate(lines) if "," in x and "target" in x.split(",")),None)
    context={"selected":{"name":"saved_tool"}} if row.get("selected") else {}
    def stub_plan(available,goal):
        return []
    def stub_export(selected,ctx,connection=None):
        return dict(answer="STUB_EXPORT",steps=["STUB_EXPORT"]),ctx
    with patch.object(workspace,"plan",stub_plan),patch.object(workspace,"export_selected",stub_export):
        reply,new_context=workspace.respond(text,context,None,connection)
    if header is not None:
        assert "csv" in new_context and reply["answer"]==""
        return "fit_formula"
    if reply.get("answer")=="STUB_EXPORT":
        return "export_code"
    if reply.get("proposal"):
        return "tool_proposal"
    steps=reply.get("steps",[])
    if steps and steps[0].startswith("Saved skill:") and reply.get("answer","").startswith("Used saved formula"):
        return "saved_calc"
    if steps==["Local assistant"]:
        # v1.13 replies to greetings/help/small talk directly; those were help-intent rows.
        return "help"
    if new_context.get("event"):
        return "events_project"
    if new_context.get("connector"):
        return "connector_project"
    if new_context.get("notes"):
        return "notes_project"
    if "csv" in new_context:
        if new_context["csv"]==(workspace.ROOT/"energy.csv").read_text():
            return "energy_project"
        if new_context["csv"]==(workspace.ROOT/"factory.csv").read_text():
            return "factory_project"
    if reply.get("steps")==[] and reply.get("answer","").startswith("In offline mode"):
        return "help"
    raise AssertionError("Unexpected live response: "+repr(reply))

class IntentModelTests(unittest.TestCase):
    def test_naive_bayes_digit_features_smoothing_and_validation(self):
        self.assertEqual(intent_model.tokens("Alpha 12 beta_3"),["alpha","<num>","beta","<num>"])
        rows=[dict(text="alpha 12",intent="one"),dict(text="alpha 99",intent="one"),
              dict(text="beta 7",intent="two"),dict(text="beta 8",intent="two")]
        model=intent_model.train(rows,0.5)
        label,confidence=model.predict("beta 12345")
        self.assertEqual(label,"two")
        self.assertGreater(confidence,0.5)
        self.assertAlmostEqual(sum(model.predict_proba("alpha 5").values()),1.0)
        for bad in (0,-1,float("nan"),float("inf"),True,"0.5"):
            with self.subTest(alpha=bad):
                with self.assertRaisesRegex(ValueError,"positive finite"):
                    intent_model.NaiveBayes(bad)
        with self.assertRaisesRegex(ValueError,"Fit the model"):
            intent_model.NaiveBayes().predict("alpha 1")
        with self.assertRaisesRegex(ValueError,"Training rows"):
            intent_model.train([])
        with self.assertRaisesRegex(ValueError,"needs an intent"):
            intent_model.train([dict(text="x")])
        with self.assertRaisesRegex(ValueError,"needs text"):
            intent_model.train([dict(intent="x")])
        with self.assertRaisesRegex(ValueError,"Unknown split"):
            intent_model.load_split("trial")

    def test_locked_dataset_hashes_invariants_and_protocol(self):
        hashes,combined=intent_study.verify_dataset_hashes()
        self.assertEqual(hashes,intent_study.EXPECTED_HASHES)
        self.assertEqual(combined,intent_study.EXPECTED_COMBINED)
        with self.assertRaisesRegex(ValueError,"hashes"):
            intent_study.verify_dataset_hashes({**hashes,"test":"0"*64},combined)
        splits=intent_study.load_splits()
        self.assertEqual({k:len(v) for k,v in splits.items()},{"train":300,"dev":100,"test":300})
        self.assertEqual({k:len({r["template"] for r in v}) for k,v in splits.items()},
                         {"train":120,"dev":100,"test":120})
        tampered=intent_study.load_splits()
        tampered["dev"][0]=dict(tampered["dev"][0],text=tampered["train"][0]["text"])
        with self.assertRaisesRegex(ValueError,"Normalized texts overlap"):
            intent_study.validate_splits(tampered)
        protocol=(ROOT/"INTENT-STUDY.txt").read_text(encoding="utf8")
        self.assertIn(hashes["test"],protocol)
        self.assertIn("not formal preregistration",protocol)

    def test_deterministic_mirror_matches_live_routing_on_all_700_rows(self):
        import workspace
        splits=intent_study.load_splits()
        mismatches=[]
        with closing(fixture_connection()) as connection:
            for split in intent_study.SPLITS:
                for row in splits[split]:
                    expected=intent_study.deterministic_intent(row["text"],bool(row["selected"]))
                    actual=live_branch(workspace,connection,row)
                    connection.rollback()
                    if expected!=actual:
                        mismatches.append((split,row["template"],row["intent"],expected,actual))
        self.assertEqual(mismatches,[])

    def test_study_results_are_reproducible_and_model_was_not_adopted(self):
        result=intent_study.run_study()
        self.assertEqual(result["report"],(ROOT/"intent-results.txt").read_text(encoding="utf8"))
        self.assertEqual(intent_study.paired_csv_text(result),
                         (ROOT/"intent-paired.csv").read_text(encoding="utf8"))
        decision=result["decision"]
        self.assertFalse(decision["adopt"])
        self.assertTrue(decision["checks"]["gain_at_least_min"])
        self.assertTrue(decision["checks"]["cluster_lower_above_zero"])
        self.assertFalse(decision["checks"]["harmful_not_increased"])
        self.assertAlmostEqual(result["test"]["baseline"]["accuracy"],168/300)
        self.assertAlmostEqual(result["test"]["model"]["accuracy"],289/300)
        self.assertAlmostEqual(result["test"]["hybrid"]["accuracy"],260/300)
        self.assertEqual(result["test"]["baseline"]["harmful"],6)
        self.assertEqual(result["test"]["hybrid"]["harmful"],10)
        self.assertIn("DECISION: DO NOT ADOPT",result["report"])

    def test_workspace_keeps_deterministic_refusal_without_model_fallback(self):
        import workspace
        prompts=("Create an electricity bill calculator.",
                 "Build a message bus service.")
        with tempfile.TemporaryDirectory() as folder:
            db=Path(folder)/"study.sqlite"
            for prompt in prompts:
                with self.subTest(prompt=prompt):
                    reply=workspace.session(db,dict(action="send",prompt=prompt))["history"][-1]
                    self.assertIn("In offline mode",reply["answer"])
                    self.assertEqual(reply["steps"],[])
