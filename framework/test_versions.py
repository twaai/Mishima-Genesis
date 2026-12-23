import json,sqlite3,subprocess,sys,tempfile,unittest
from contextlib import closing
from pathlib import Path

AREA="width,height,target\n2,3,6\n4,5,20\n6,7,42\n3,8,24"
AREA_TESTS="width,height,target\n7,8,56\n9,4,36\n5,5,25\n10,3,30"
AREA_REPAIR="width,height,target\n11,2,22\n12,3,36\n13,4,52\n14,5,70"
WRONG_FIELDS="a,b,target\n1,1,2\n2,3,5\n4,2,6\n5,4,9"
FACTOR_TRAIN="x,y,target\n1,1,2\n1,2,3\n1,3,4\n1,4,5"
FACTOR_TESTS="x,y,target\n2,5,14\n2,6,16\n2,7,18\n2,8,20"
FACTOR_REPAIR="x,y,target\n2,1,6\n2,2,8\n2,3,10\n2,4,12"
FACTOR_BAD="x,y,target\n2,1,3\n2,2,4\n2,3,5\n2,4,6"
FACTOR_WEAK_TESTS="x,y,target\n1,5,6\n1,6,7\n1,7,8\n1,8,9"
CHANGED_TESTS="x,y,target\n2,5,10\n3,6,18\n4,7,28\n5,8,40"
DEPTH_RADIUS="depth,radius,target\n2,3,6\n4,5,20\n6,7,42\n3,8,24"


def send(db,prompt,sid=""):
    import workspace
    return workspace.session(db,dict(action="send",prompt=prompt,id=sid))


class VersionTests(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db=Path(folder.name)/"test.sqlite"

    def answer(self,prompt,sid=""):
        return send(self.db,prompt,sid)["history"][-1]["answer"]

    def save(self,prompt,name,sid=""):
        chat=send(self.db,prompt,sid)
        return self.answer("/save "+name,chat["id"]),chat

    def add_tests(self,prompt,name,sid=""):
        chat=send(self.db,prompt,sid)
        return self.answer("/tests add "+name,chat["id"]),chat

    def fresh(self,prompt,db=None):
        code=("import json,sys,workspace;"
              "r=workspace.session(sys.argv[1],dict(action='send',prompt=sys.argv[2]));"
              "print(r['history'][-1]['answer'])")
        return subprocess.check_output([sys.executable,"-B","-c",code,str(db or self.db),prompt],
                                       text=True,timeout=30).strip()

    def test_history_legacy_import_and_restart(self):
        saved,_=self.save(AREA,"area")
        self.assertIn("Saved area = (height * width)",saved)
        listed=self.answer("/history area")
        self.assertIn("History for area (active version 1):",listed)
        self.assertIn("v1 [active]: (height * width)",listed)
        self.assertIn("initial save via /save",listed)
        self.assertIn("training 4 rows",listed)
        self.assertIn("no independent tests at creation",listed)
        self.assertIn("tree digest",listed)
        self.assertEqual(self.fresh("/history area"),listed)
        codes=self.fresh("/history area")
        self.assertIn("tree digest",codes)

        legacy=self.db.parent/"legacy.sqlite"
        rows=[{"width":2,"height":3,"target":6},{"width":4,"height":5,"target":20},
              {"width":6,"height":7,"target":42},{"width":3,"height":8,"target":24}]
        with closing(sqlite3.connect(legacy)) as c,c:
            c.execute("CREATE TABLE skills(name TEXT PRIMARY KEY,tree TEXT,training TEXT)")
            c.execute("INSERT INTO skills VALUES(?,?,?)",
                      ("old_area",json.dumps(["*","width","height"]),json.dumps(rows)))
        imported=self.fresh("/history old_area",legacy)
        self.assertIn("History for old_area (active version 1):",imported)
        self.assertIn("legacy-import from a v1.9 saved row",imported)
        self.assertIn("v1 [active]: (width * height)",imported)
        self.assertEqual(self.fresh("/run old_area width=4 height=5",legacy),"old_area = 20")
        verified=self.fresh("/verify old_area",legacy)
        self.assertIn("Verification passed for old_area (active version: 1).",verified)
        self.assertIn("Training rows replayed: 4.",verified)
        self.assertIn("Independent tests: none stored",verified)

    def test_independent_tests_lifecycle_and_validation(self):
        self.save(AREA,"area")
        self.assertIn("No independent tests stored for area.",self.answer("/tests show area"))
        with self.assertRaisesRegex(ValueError,"No independent tests stored"):
            self.answer("/tests clear area")
        added,_=self.add_tests(AREA_TESTS,"area")
        self.assertIn("Added 4 independent test rows to area (now 4).",added)
        self.assertIn("They were not used for fitting.",added)
        shown=self.answer("/tests show area")
        self.assertIn("Independent tests for area: 4 rows (held out from training)",shown)
        self.assertIn("height,width,target",shown)
        self.assertIn("8,7,56",shown)
        self.assertIn("4,9,36",shown)
        self.assertIn("4 rows (held out from training)",self.fresh("/tests show area"))
        verified=self.answer("/verify area")
        self.assertIn("Verification passed for area (active version: 1).",verified)
        self.assertIn("Training rows replayed: 4.",verified)
        self.assertIn("Independent tests: 4 passed, 0 failed.",verified)

        chat=send(self.db,AREA)
        with self.assertRaisesRegex(ValueError,"must not overlap saved training rows"):
            self.answer("/tests add area",chat["id"])
        chat=send(self.db,AREA_TESTS)
        with self.assertRaisesRegex(ValueError,"already stored"):
            self.answer("/tests add area",chat["id"])
        chat=send(self.db,WRONG_FIELDS)
        with self.assertRaisesRegex(ValueError,"must match saved tool inputs"):
            self.answer("/tests add area",chat["id"])
        import versions
        with closing(sqlite3.connect(self.db)) as c,c:
            with self.assertRaisesRegex(ValueError,"4-100"):
                versions.add_tests(c,"area","x,y,target\n1,1,2\n2,3,5\n3,4,7")
        self.assertIn("4 rows",self.answer("/tests show area"))

        cleared=self.answer("/tests clear area")
        self.assertIn("Cleared 4 independent test rows for area.",cleared)
        self.assertIn("Saved versions and training rows are unchanged.",cleared)
        self.assertIn("No independent tests stored for area.",self.answer("/tests show area"))
        self.assertIn("Independent tests: none stored",self.answer("/verify area"))

    def test_verify_detects_failing_tests_and_damaged_live_tool(self):
        self.save(FACTOR_TRAIN,"factor")
        self.add_tests(FACTOR_TESTS,"factor")
        failed=self.answer("/verify factor")
        self.assertIn("Verification FAILED for factor (active version: 1).",failed)
        self.assertIn("Problems:",failed)
        self.assertIn("4 of 4 independent tests failed.",failed)
        self.assertIn("Training rows replayed: 4.",failed)
        self.assertIn("Independent tests: 0 passed, 4 failed.",failed)
        self.assertIn("- x=2, y=5: expected 14, got 7.",failed)
        self.assertIn("- x=2, y=8: expected 20, got 10.",failed)
        with closing(sqlite3.connect(self.db)) as c,c:
            c.execute("UPDATE skills SET tree=? WHERE name='factor'",("{broken",))
        broken=self.answer("/verify factor")
        self.assertIn("Verification FAILED for factor (active version: 1).",broken)
        self.assertIn("Stored saved tool failed its checks:",broken)
        self.assertIn("Active version 1 snapshot validated: (x + y) (4 training rows).",broken)
        with self.assertRaisesRegex(ValueError,"Stored formula failed its checks"):
            self.answer("/run factor x=2 y=5")

    def test_corrupted_version_and_independent_tests_are_rejected(self):
        self.save(FACTOR_TRAIN,"factor")
        self.add_tests(FACTOR_TESTS,"factor")
        with closing(sqlite3.connect(self.db)) as c,c:
            c.execute("UPDATE skill_versions SET tree=? WHERE name='factor' AND version=1",
                      (json.dumps(["+","y","x"]),))
        history=self.answer("/history factor")
        self.assertIn("v1 [active]: [invalid stored version: tree digest does not match]",history)
        verified=self.answer("/verify factor")
        self.assertIn("Verification FAILED for factor (active version: 1).",verified)
        self.assertIn("Active version 1 failed its checks: tree digest does not match",verified)
        with self.assertRaisesRegex(ValueError,"failed its checks"):
            self.answer("/rollback factor 1")

        db2=self.db.parent/"corrupt_tests.sqlite"
        chat=send(db2,FACTOR_TRAIN);send(db2,"/save factor",chat["id"])
        chat=send(db2,FACTOR_TESTS);send(db2,"/tests add factor",chat["id"])
        with closing(sqlite3.connect(db2)) as c,c:
            c.execute("UPDATE skill_tests SET tests=? WHERE name='factor'",("{broken",))
        broken=send(db2,"/verify factor")["history"][-1]["answer"]
        self.assertIn("Verification FAILED for factor (active version: 1).",broken)
        self.assertIn("Stored independent tests failed their checks.",broken)
        with self.assertRaisesRegex(ValueError,"Stored independent tests failed their checks"):
            send(db2,"/tests show factor")
        cleared=send(db2,"/tests clear factor")["history"][-1]["answer"]
        self.assertIn("Cleared unreadable stored independent tests for factor.",cleared)
        after=send(db2,"/verify factor")["history"][-1]["answer"]
        self.assertIn("Verification passed for factor (active version: 1).",after)
        self.assertIn("Independent tests: none stored",after)

    def test_repair_staging_approval_and_restart(self):
        self.save(FACTOR_TRAIN,"factor")
        self.add_tests(FACTOR_TESTS,"factor")
        chat=send(self.db,FACTOR_BAD)
        with self.assertRaisesRegex(ValueError,"regressed on 4 of 4 independent test"):
            self.answer("/repair factor",chat["id"])
        self.assertNotIn("v2",self.answer("/history factor"))
        self.assertEqual(self.answer("/run factor x=2 y=5"),"factor = 7")
        chat=send(self.db,FACTOR_TESTS)
        with self.assertRaisesRegex(ValueError,"must not overlap stored independent tests"):
            self.answer("/repair factor",chat["id"])
        chat=send(self.db,FACTOR_TRAIN)
        with self.assertRaisesRegex(ValueError,"must be new rows"):
            self.answer("/repair factor",chat["id"])

        chat=send(self.db,FACTOR_REPAIR)
        staged=self.answer("/repair factor",chat["id"])
        self.assertIn("Staged repair for factor as version 2 (not active yet).",staged)
        self.assertIn("Active version 1 is unchanged.",staged)
        self.assertIn("Candidate formula: (x * (x + y))",staged)
        self.assertIn("Repair examples: 4; combined training rows: 8.",staged)
        self.assertIn("Regression checks: 4 saved training rows replayed; 4 independent tests passed.",staged)
        self.assertIn("Active version 1 currently fails 4 of 4 independent test(s); candidate passes all 4.",staged)
        self.assertIn("Approve with /approve factor or discard with /repair discard factor.",staged)
        self.assertEqual(self.answer("/run factor x=2 y=5"),"factor = 7")
        self.assertIn("Verification FAILED for factor (active version: 1).",self.answer("/verify factor"))
        self.assertIn("v2 [staged]: (x * (x + y))",self.fresh("/history factor"))
        with self.assertRaisesRegex(ValueError,r"already exists for factor \(version 2\)"):
            self.answer("/repair factor",chat["id"])
        with self.assertRaisesRegex(ValueError,"staged repair exists for factor"):
            self.answer("/rollback factor 1")

        approved=self.answer("/approve factor")
        self.assertIn("Approved repair: factor is now version 2 = (x * (x + y)).",approved)
        self.assertIn("Version 1 is kept in history.",approved)
        self.assertIn("Regression checks passed: 4 saved training rows and 4 independent tests.",approved)
        self.assertIn("Roll back with /rollback factor 1.",approved)
        self.assertEqual(self.answer("/run factor x=2 y=5"),"factor = 14")
        verified=self.answer("/verify factor")
        self.assertIn("Verification passed for factor (active version: 2).",verified)
        self.assertIn("Training rows replayed: 8.",verified)
        self.assertIn("Independent tests: 4 passed, 0 failed.",verified)
        history=self.fresh("/history factor")
        self.assertIn("History for factor (active version 2):",history)
        self.assertIn("v1 [superseded]: (x + y)",history)
        self.assertIn("initial save via /save",history)
        self.assertIn("v2 [active]: (x * (x + y))",history)
        self.assertIn("repair from v1 via /repair (4 new examples)",history)
        self.assertIn("training 8 rows",history)
        self.assertIn("independent tests 4 rows",history)
        with self.assertRaisesRegex(ValueError,"No staged repair for factor"):
            self.answer("/approve factor")

    def test_approval_rechecks_changed_tests_and_discard(self):
        self.save(FACTOR_TRAIN,"factor")
        self.add_tests(FACTOR_TESTS,"factor")
        chat=send(self.db,FACTOR_REPAIR)
        self.answer("/repair factor",chat["id"])
        self.answer("/tests clear factor")
        _,chat=self.add_tests(CHANGED_TESTS,"factor")
        with self.assertRaisesRegex(ValueError,r"Staged repair failed 4 of 4 independent test\(s\); approval rejected and version 1 remains active"):
            self.answer("/approve factor")
        self.assertIn("Verification FAILED for factor (active version: 1).",self.answer("/verify factor"))
        self.assertEqual(self.answer("/run factor x=2 y=5"),"factor = 7")
        self.assertIn("v2 [staged]: (x * (x + y))",self.answer("/history factor"))
        discarded=self.answer("/repair discard factor")
        self.assertIn("Discarded staged repair version 2 for factor.",discarded)
        self.assertIn("Active version 1 is unchanged.",discarded)
        self.assertNotIn("v2",self.answer("/history factor"))
        with self.assertRaisesRegex(ValueError,"No staged repair for factor"):
            self.answer("/approve factor")
        with self.assertRaisesRegex(ValueError,"No staged repair for factor"):
            self.answer("/repair discard factor")

    def test_rollback_rejects_failing_target_and_appends_verified_version(self):
        self.save(FACTOR_TRAIN,"factor")
        self.add_tests(FACTOR_TESTS,"factor")
        chat=send(self.db,FACTOR_REPAIR)
        self.answer("/repair factor",chat["id"])
        self.answer("/approve factor")
        with self.assertRaisesRegex(ValueError,r"Version 1 fails 4 of 4 independent test\(s\); rollback rejected and version 2 remains active"):
            self.answer("/rollback factor 1")
        self.assertIn("v2 [active]",self.answer("/history factor"))
        self.assertNotIn("v3",self.answer("/history factor"))
        self.assertEqual(self.answer("/run factor x=2 y=5"),"factor = 14")
        self.answer("/tests clear factor")
        rolled=self.answer("/rollback factor 1")
        self.assertIn("Rolled back factor to version 1 as new version 3 = (x + y).",rolled)
        self.assertIn("Version 2 is kept in history.",rolled)
        self.assertIn("Verified: 4 training rows passed (no independent tests stored).",rolled)
        self.assertEqual(self.answer("/run factor x=2 y=5"),"factor = 7")
        verified=self.answer("/verify factor")
        self.assertIn("Verification passed for factor (active version: 3).",verified)
        self.assertIn("Training rows replayed: 4.",verified)
        history=self.answer("/history factor")
        self.assertIn("History for factor (active version 3):",history)
        self.assertIn("v1 [superseded]: (x + y)",history)
        self.assertIn("v2 [superseded]: (x * (x + y))",history)
        self.assertIn("v3 [active]: (x + y)",history)
        self.assertIn("rollback to v1 from v2 via /rollback",history)
        with self.assertRaisesRegex(ValueError,"Version 3 is already active for factor"):
            self.answer("/rollback factor 3")
        with self.assertRaisesRegex(ValueError,"Unknown version 99 for factor"):
            self.answer("/rollback factor 99")

    def test_rollback_succeeds_when_target_passes_independent_tests(self):
        self.save(FACTOR_TRAIN,"shift")
        self.add_tests(FACTOR_WEAK_TESTS,"shift")
        chat=send(self.db,FACTOR_REPAIR)
        self.answer("/repair shift",chat["id"])
        self.answer("/approve shift")
        verified=self.answer("/verify shift")
        self.assertIn("Verification passed for shift (active version: 2).",verified)
        self.assertIn("Independent tests: 4 passed, 0 failed.",verified)
        self.assertEqual(self.answer("/run shift x=2 y=5"),"shift = 14")
        rolled=self.answer("/rollback shift 1")
        self.assertIn("Rolled back shift to version 1 as new version 3 = (x + y).",rolled)
        self.assertIn("Verified: 4 training rows and 4 independent tests passed.",rolled)
        self.assertEqual(self.answer("/run shift x=2 y=5"),"shift = 7")
        after=self.answer("/verify shift")
        self.assertIn("Verification passed for shift (active version: 3).",after)
        self.assertIn("Independent tests: 4 passed, 0 failed.",after)
        self.assertIn("rollback to v1 from v2 via /rollback",self.answer("/history shift"))

    def test_damaged_live_tool_is_repaired_on_approval(self):
        self.save(AREA,"area")
        self.add_tests(AREA_TESTS,"area")
        self.assertIn("Verification passed for area",self.answer("/verify area"))
        with closing(sqlite3.connect(self.db)) as c,c:
            c.execute("UPDATE skills SET tree=? WHERE name='area'",("{broken",))
        broken=self.answer("/verify area")
        self.assertIn("Verification FAILED for area (active version: 1).",broken)
        self.assertIn("Stored saved tool failed its checks:",broken)
        self.assertIn("Independent tests: 4 passed, 0 failed.",broken)
        with self.assertRaisesRegex(ValueError,"Stored formula failed its checks"):
            self.answer("/run area width=5 height=6")
        chat=send(self.db,AREA_REPAIR)
        staged=self.answer("/repair area",chat["id"])
        self.assertIn("Staged repair for area as version 2 (not active yet).",staged)
        self.assertIn("Candidate formula: (height * width)",staged)
        self.assertIn("The live saved row currently fails its checks; it remains unchanged until approval.",staged)
        with self.assertRaisesRegex(ValueError,"Stored formula failed its checks"):
            self.answer("/run area width=5 height=6")
        approved=self.answer("/approve area")
        self.assertIn("Approved repair: area is now version 2 = (height * width).",approved)
        self.assertIn("The live saved row differed from version 1 (it failed its checks) and was repaired.",approved)
        self.assertIn("Regression checks passed: 4 saved training rows and 4 independent tests.",approved)
        self.assertEqual(self.answer("/run area width=5 height=6"),"area = 30")
        verified=self.answer("/verify area")
        self.assertIn("Verification passed for area (active version: 2).",verified)
        self.assertIn("Training rows replayed: 8.",verified)

    def test_proposal_save_creates_version_and_command_validation(self):
        chat=send(self.db,DEPTH_RADIUS)
        self.answer("/propose depth_radius depth radius")
        saved=self.answer("/save depth_radius",chat["id"])
        self.assertIn("Saved depth_radius = (depth * radius)",saved)
        self.assertIn("Proposal depth_radius retired because the tool is now saved.",saved)
        self.assertIn("No tool proposals.",self.answer("/proposals list"))
        history=self.answer("/versions depth_radius")
        self.assertIn("History for depth_radius (active version 1):",history)
        self.assertIn("initial save via /save",history)
        self.assertIn("training 4 rows",history)
        self.assertIn("depth_radius = (depth * radius)",self.answer("/tools"))
        cases=[
            ("/history","Use /history name"),
            ("/history missing","Unknown tool"),
            ("/tests","Use /tests"),
            ("/tests bogus depth_radius","Use /tests"),
            ("/tests show","Use /tests show name"),
            ("/tests show missing","Unknown tool"),
            ("/tests add depth_radius","Send a CSV of held-out test rows"),
            ("/verify","Use /verify name"),
            ("/verify missing","Unknown tool"),
            ("/repair","Use /repair name"),
            ("/repair discard","Use /repair discard name"),
            ("/repair discard missing","Unknown tool"),
            ("/repair missing","Unknown tool"),
            ("/approve","Use /approve name"),
            ("/approve missing","Unknown tool"),
            ("/rollback","Use /rollback name version"),
            ("/rollback depth_radius abc","Use /rollback name version"),
            ("/rollback depth_radius 0","Use /rollback name version"),
            ("/rollback missing 1","Unknown tool"),
            ("/verify target","target is reserved"),
            ("/history target","target is reserved"),
        ]
        for bad,msg in cases:
            with self.subTest(cmd=bad):
                with self.assertRaisesRegex(ValueError,msg):
                    self.answer(bad)