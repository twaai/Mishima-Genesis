import base64,io,json,sqlite3,subprocess,sys,tempfile,unittest,zipfile
from contextlib import closing
from pathlib import Path
import versions

AREA="width,height,target\n2,3,6\n4,5,20\n6,7,42\n3,8,24"
AREA_ROWS=[{"width":2,"height":3,"target":6},{"width":4,"height":5,"target":20},
           {"width":6,"height":7,"target":42},{"width":3,"height":8,"target":24}]
AREA_TESTS="width,height,target\n7,8,56\n9,4,36\n5,5,25\n10,3,30"
AREA_TEST_ROWS=[{"width":7,"height":8,"target":56},{"width":9,"height":4,"target":36},
                {"width":5,"height":5,"target":25},{"width":10,"height":3,"target":30}]
FACTOR_TRAIN="x,y,target\n1,1,2\n1,2,3\n1,3,4\n1,4,5"
FACTOR_TESTS="x,y,target\n2,5,14\n2,6,16\n2,7,18\n2,8,20"
FACTOR_REPAIR="x,y,target\n2,1,6\n2,2,8\n2,3,10\n2,4,12"


def send(db,prompt,sid=""):
    import workspace
    return workspace.session(db,dict(action="send",prompt=prompt,id=sid))


class ExportTests(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db=Path(folder.name)/"export.sqlite"

    def answer(self,prompt,sid=""):
        return send(self.db,prompt,sid)["history"][-1]["answer"]

    def save(self,prompt,name,sid=""):
        chat=send(self.db,prompt,sid)
        return self.answer("/save "+name,chat["id"]),chat

    def add_tests(self,prompt,name,sid=""):
        chat=send(self.db,prompt,sid)
        return self.answer("/tests add "+name,chat["id"]),chat

    def use(self,prompt):
        reply=send(self.db,prompt)
        self.assertIn("Result:",reply["history"][-1]["answer"])
        return reply["id"]

    def export(self,sid):
        return send(self.db,"Turn that into a Python module.",sid)["history"][-1]

    def files(self,msg):
        self.assertTrue(msg.get("archive"))
        with zipfile.ZipFile(io.BytesIO(base64.b64decode(msg["archive"]))) as z:
            self.assertIsNone(z.testzip())
            return z.namelist(),{name:z.read(name) for name in z.namelist()}

    def run_export(self,msg,expected_tests):
        with tempfile.TemporaryDirectory() as folder:
            with zipfile.ZipFile(io.BytesIO(base64.b64decode(msg["archive"]))) as z:
                z.extractall(folder)
            run=subprocess.run([sys.executable,"-B","-m","unittest","-v"],cwd=folder,
                               timeout=20,capture_output=True,text=True)
            self.assertEqual(run.returncode,0,run.stderr)
            self.assertIn(f"Ran {expected_tests} tests",run.stderr)
            return Path(folder)

    def test_export_embeds_stored_independent_tests_and_provenance(self):
        self.save(AREA,"area")
        self.add_tests(AREA_TESTS,"area")
        chat=self.use("width 12, height 9")
        msg=self.export(chat)
        self.assertTrue(msg["archive"])
        self.assertIn("Exported saved formula area = (height * width) as a Python module.",msg["answer"])
        self.assertIn("Stored independent tests: 4 included and passing.",msg["answer"])
        self.assertIn("Provenance is in PROVENANCE.json.",msg["answer"])
        self.assertIn("Check version and independent tests",msg["steps"])
        names,raw=self.files(msg)
        self.assertEqual(sorted(names),["PROVENANCE.json","README.txt","calculator.py","test_calculator.py","test_independent.py"])
        contents={name:data.decode("utf8") for name,data in raw.items()}
        doc=json.loads(contents["PROVENANCE.json"])
        self.assertEqual(doc["format"],"mishima-saved-tool-export")
        self.assertEqual(doc["format_version"],1)
        self.assertEqual(doc["name"],"area")
        self.assertEqual(doc["active_version"],1)
        self.assertEqual(doc["formula"],"(height * width)")
        self.assertEqual(doc["tree_digest"],versions.digest(["*","height","width"]))
        self.assertEqual(doc["training_examples"],4)
        self.assertEqual(doc["training_digest"],versions.rows_digest(AREA_ROWS))
        self.assertEqual(doc["independent_test_examples"],4)
        self.assertEqual(doc["independent_test_digest"],versions.rows_digest(AREA_TEST_ROWS))
        self.assertEqual(doc["independent_test_results"],{"passed":4,"failed":0})
        self.assertTrue(doc["fresh_query_included"])
        self.assertEqual(doc["provenance"]["kind"],"initial")
        self.assertEqual(doc["provenance"]["source"],"/save")
        self.assertEqual(doc["provenance"]["training_examples"],4)
        self.assertEqual(doc["provenance"]["training_digest"],doc["training_digest"])
        self.assertEqual(doc["provenance"]["test_examples"],0)
        self.assertEqual(len(doc["version_history"]),1)
        self.assertEqual(doc["version_history"][0]["version"],1)
        self.assertEqual(doc["version_history"][0]["state"],"active")
        self.assertEqual(doc["version_history"][0]["formula"],"(height * width)")
        self.assertEqual(doc["version_history"][0]["provenance"],doc["provenance"])
        self.assertIn("INDEPENDENT_CASES",contents["test_independent.py"])
        self.assertIn("{'height': 8, 'width': 7}, 56",contents["test_independent.py"])
        self.assertNotIn("{'height': 8, 'width': 7}, 56",contents["test_calculator.py"])
        self.assertIn("Exported saved tool: area = (height * width) (active version 1).",contents["README.txt"])
        self.assertIn("test_calculator.py replays 4 saved training examples and the fresh query input.",contents["README.txt"])
        self.assertIn("Stored independent tests: 4 rows in test_independent.py (held out from training; all passed at export).",contents["README.txt"])
        self.assertNotIn(str(self.db),contents["PROVENANCE.json"])
        self.assertNotIn("sqlite",contents["PROVENANCE.json"].lower())
        self.run_export(msg,3)
        again=self._extract_files(self.export(chat))
        self.assertEqual(again["PROVENANCE.json"],raw["PROVENANCE.json"])
        self.assertEqual(again["test_independent.py"],raw["test_independent.py"])

    def _extract_files(self,msg):
        with zipfile.ZipFile(io.BytesIO(base64.b64decode(msg["archive"]))) as z:
            return {name:z.read(name) for name in z.namelist()}

    def test_export_without_independent_tests_omits_extra_test_file(self):
        self.save(FACTOR_TRAIN,"factor")
        msg=self.export(self.use("x 2, y 5"))
        self.assertIn("Exported saved formula factor = (x + y) as a Python module.",msg["answer"])
        self.assertIn("No stored independent tests.",msg["answer"])
        names,raw=self.files(msg)
        self.assertEqual(sorted(names),["PROVENANCE.json","README.txt","calculator.py","test_calculator.py"])
        contents={name:data.decode("utf8") for name,data in raw.items()}
        doc=json.loads(contents["PROVENANCE.json"])
        self.assertEqual(doc["independent_test_examples"],0)
        self.assertIsNone(doc["independent_test_digest"])
        self.assertEqual(doc["independent_test_results"],{"passed":0,"failed":0})
        self.assertIn("Stored independent tests: none stored for this tool.",contents["README.txt"])
        self.run_export(msg,2)

    def test_export_refuses_failing_tests_with_diagnostics_then_allows_after_clear(self):
        self.save(FACTOR_TRAIN,"factor")
        self.add_tests(FACTOR_TESTS,"factor")
        chat=self.use("x 2, y 5")
        failed=self.export(chat)
        self.assertIsNone(failed.get("archive"))
        self.assertEqual(failed["steps"],["Saved skill: factor","Validate stored formula"])
        self.assertIn("Could not export factor: Stored independent tests failed: 4 of 4 rows did not match the saved formula.",failed["answer"])
        self.assertIn("/repair factor",failed["answer"])
        self.assertIn("/tests clear factor",failed["answer"])
        self.assertIn("- x=2, y=5: expected 14, got 7.",failed["answer"])
        self.assertIn("Cleared 4 independent test rows for factor.",self.answer("/tests clear factor",chat))
        retry=self.export(chat)
        self.assertTrue(retry["archive"])
        self.assertIn("No stored independent tests.",retry["answer"])
        names,_=self.files(retry)
        self.assertNotIn("test_independent.py",names)
        self.run_export(retry,2)

    def test_export_refuses_live_row_mismatch_and_damaged_version_history(self):
        self.save(AREA,"area")
        self.add_tests(AREA_TESTS,"area")
        chat=self.use("width 12, height 9")
        commuted=json.dumps(["*","width","height"])
        with closing(sqlite3.connect(self.db)) as c,c:
            c.execute("UPDATE skills SET tree=? WHERE name='area'",(commuted,))
        mismatch=self.export(chat)
        self.assertIsNone(mismatch.get("archive"))
        self.assertIn("Could not export area: Live saved row differs from active version 1 snapshot.",mismatch["answer"])
        self.assertIn("Run /verify area; repair and /approve it, or /rollback, before exporting.",mismatch["answer"])
        with closing(sqlite3.connect(self.db)) as c,c:
            c.execute("UPDATE skills SET tree=? WHERE name='area'",(json.dumps(["*","height","width"]),))
            c.execute("UPDATE skill_versions SET state='superseded' WHERE name='area'")
        no_active=self.export(chat)
        self.assertIsNone(no_active.get("archive"))
        self.assertIn("Could not export area: Stored version history for area does not have exactly one active version.",no_active["answer"])
        with closing(sqlite3.connect(self.db)) as c,c:
            c.execute("UPDATE skill_versions SET state='active',tree=? WHERE name='area'",(commuted,))
        bad_digest=self.export(chat)
        self.assertIsNone(bad_digest.get("archive"))
        self.assertIn("Could not export area: Active version 1 for area failed its checks: tree digest does not match",bad_digest["answer"])

    def test_export_refuses_corrupt_or_overlapping_stored_tests(self):
        self.save(FACTOR_TRAIN,"factor")
        self.add_tests(FACTOR_TESTS,"factor")
        chat=self.use("x 2, y 5")
        with closing(sqlite3.connect(self.db)) as c,c:
            c.execute("UPDATE skill_tests SET tests=? WHERE name='factor'",("{broken",))
        corrupt=self.export(chat)
        self.assertIsNone(corrupt.get("archive"))
        self.assertIn("Could not export factor: Stored independent tests failed their checks.",corrupt["answer"])
        self.assertIn("Clear them with /tests clear factor",corrupt["answer"])
        overlapping=[{"x":1,"y":1,"target":2}]
        with closing(sqlite3.connect(self.db)) as c,c:
            c.execute("UPDATE skill_tests SET tests=?,digest=? WHERE name='factor'",
                      (json.dumps(overlapping),versions.rows_digest(overlapping)))
        overlap=self.export(chat)
        self.assertIsNone(overlap.get("archive"))
        self.assertIn("Could not export factor: Stored independent tests overlap saved training rows.",overlap["answer"])
        self.assertIn("/tests clear factor",overlap["answer"])
        self.assertIn("Cleared 1 independent test rows for factor.",self.answer("/tests clear factor",chat))
        self.assertTrue(self.export(chat)["archive"])

    def test_legacy_saved_tool_imports_version_and_exports_provenance(self):
        legacy_rows=[{"width":2,"height":3,"target":6},{"width":4,"height":5,"target":20},
                     {"width":6,"height":7,"target":42},{"width":3,"height":8,"target":24}]
        with closing(sqlite3.connect(self.db)) as c,c:
            c.execute("CREATE TABLE skills(name TEXT PRIMARY KEY,tree TEXT,training TEXT)")
            c.execute("INSERT INTO skills VALUES(?,?,?)",
                      ("old_area",json.dumps(["*","width","height"]),json.dumps(legacy_rows)))
        msg=self.export(self.use("width 12, height 9"))
        self.assertIn("Exported saved formula old_area = (width * height) as a Python module.",msg["answer"])
        self.assertIn("No stored independent tests.",msg["answer"])
        names,raw=self.files(msg)
        self.assertEqual(sorted(names),["PROVENANCE.json","README.txt","calculator.py","test_calculator.py"])
        doc=json.loads(raw["PROVENANCE.json"].decode("utf8"))
        self.assertEqual(doc["active_version"],1)
        self.assertEqual(doc["provenance"]["kind"],"legacy-import")
        self.assertEqual(doc["provenance"]["source"],"v1.9 skills row")
        self.assertEqual(doc["training_examples"],4)
        self.assertEqual(doc["version_history"][0]["state"],"active")
        self.run_export(msg,2)

    def test_export_after_approved_repair_carries_active_version_and_history(self):
        self.save(FACTOR_TRAIN,"factor")
        self.add_tests(FACTOR_TESTS,"factor")
        chat=send(self.db,FACTOR_REPAIR)
        self.assertIn("Staged repair for factor as version 2",self.answer("/repair factor",chat["id"]))
        self.assertIn("Approved repair: factor is now version 2",self.answer("/approve factor"))
        msg=self.export(self.use("x 2, y 5"))
        self.assertIn("Exported saved formula factor = (x * (x + y)) as a Python module.",msg["answer"])
        self.assertIn("Stored independent tests: 4 included and passing.",msg["answer"])
        names,raw=self.files(msg)
        self.assertIn("test_independent.py",names)
        doc=json.loads(raw["PROVENANCE.json"].decode("utf8"))
        self.assertEqual(doc["active_version"],2)
        self.assertEqual(doc["formula"],"(x * (x + y))")
        self.assertEqual(doc["training_examples"],8)
        self.assertEqual(doc["independent_test_examples"],4)
        self.assertEqual(doc["provenance"]["kind"],"repair")
        self.assertEqual(doc["provenance"]["base_version"],1)
        self.assertEqual(doc["provenance"]["repair_examples"],4)
        self.assertEqual(doc["provenance"]["saved_training_replayed"],4)
        self.assertEqual([(item["version"],item["state"]) for item in doc["version_history"]],
                         [(1,"superseded"),(2,"active")])
        self.assertEqual(doc["version_history"][0]["formula"],"(x + y)")
        self.assertEqual(doc["version_history"][0]["provenance"]["kind"],"initial")
        self.assertEqual(doc["version_history"][1]["provenance"]["kind"],"repair")
        self.assertEqual(doc["version_history"][1]["tree_digest"],doc["tree_digest"])
        self.assertIn("Exported saved tool: factor = (x * (x + y)) (active version 2).",raw["README.txt"].decode("utf8"))
        self.run_export(msg,3)

    def test_package_extras_validation_and_plain_project_readme_unchanged(self):
        import workspace
        files={"calculator.py":"def calculate(row):\n    return row['x']\n"}
        stages=[("calculator.py",)]
        plain=workspace.package(files,stages)
        with zipfile.ZipFile(io.BytesIO(base64.b64decode(plain))) as z:
            self.assertEqual(z.namelist(),["calculator.py","README.txt"])
            self.assertEqual(z.read("README.txt").decode("utf8"),
                             "Mishima Genesis | Python 3.12\nReview sources, then run python -m unittest -v in this directory.\n")
        extra=workspace.package(files,stages,{"PROVENANCE.json":"{}\n"},"Read me\n")
        with zipfile.ZipFile(io.BytesIO(base64.b64decode(extra))) as z:
            self.assertEqual(z.namelist(),["calculator.py","PROVENANCE.json","README.txt"])
            self.assertEqual(z.read("README.txt").decode("utf8"),"Read me\n")
        for bad in ({"README.txt":"x"},{"calculator.py":"x"},{"../evil.txt":"x"},{"sub/evil.txt":"x"},{".hidden":"x"}):
            with self.subTest(extra=bad):
                with self.assertRaisesRegex(ValueError,"Invalid extra package file"):
                    workspace.package(files,stages,bad)
        with self.assertRaisesRegex(ValueError,"Package README must be text"):
            workspace.package(files,stages,None,123)
