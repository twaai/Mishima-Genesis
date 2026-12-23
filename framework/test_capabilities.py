import json,sqlite3,subprocess,sys,tempfile,unittest
from contextlib import closing
from pathlib import Path

AREA="width,height,target\n2,3,6\n4,5,20\n6,7,42\n3,8,24"
USABLE="area,waste,target\n56,3,53\n20,1,19\n15,6,9\n48,2,46\n24,5,19"
DEPTH_RADIUS="depth,radius,target\n2,3,6\n4,5,20\n6,7,42\n3,8,24"
WRONG="alpha,beta,target\n2,3,6\n4,5,20\n6,7,42\n3,8,24"

def send(db,prompt,sid=""):
    import workspace
    return workspace.session(db,dict(action="send",prompt=prompt,id=sid))

class CapabilityTests(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db=Path(folder.name)/"test.sqlite"
        chat=send(self.db,AREA)
        send(self.db,"/save area",chat["id"])
        chat=send(self.db,USABLE)
        send(self.db,"/save usable_area",chat["id"])

    def answer(self,prompt,sid=""):
        return send(self.db,prompt,sid)["history"][-1]["answer"]

    def test_explicit_proposal_lifecycle_and_restart(self):
        self.assertIn("No tool proposals",self.answer("/proposals list"))
        out=self.answer("/propose calc depth radius -> volume")
        self.assertIn("Proposed tool calc (not executable)",out)
        self.assertIn("Contract: inputs depth, radius -> output volume",out)
        self.assertIn("Status: proposed; no formula or independent tests yet.",out)
        self.assertIn("/save calc",out)
        listed=self.answer("/proposals list")
        self.assertIn("calc: depth, radius -> volume [proposed, not executable]",listed)
        shown=self.answer("/proposals show calc")
        self.assertIn("Proposal calc",shown)
        self.assertIn("Inputs: depth, radius",shown)
        self.assertIn("Output: volume",shown)
        self.assertIn("Status: proposed (not executable)",shown)
        self.assertIn("Validation: No formula or independent tests yet.",shown)
        self.assertIn("Examples schema: depth,radius,target",shown)
        code=("import json,sys,workspace;"
              "print(json.dumps(workspace.session(sys.argv[1],dict(action='send',prompt='/proposals show calc'))['history'][-1]))")
        reply=json.loads(subprocess.check_output([sys.executable,"-B","-c",code,str(self.db)],text=True))
        self.assertIn("Proposal calc",reply["answer"])
        self.assertIn("Output: volume",reply["answer"])
        single=self.answer("/propose single depth")
        self.assertIn("Proposed tool single (not executable)",single)
        self.assertIn("Contract: inputs depth -> output result",single)
        self.assertIn("one-input contract cannot be fitted",single)
        self.assertIn("single: depth -> result [proposed, not executable]",self.answer("/proposals list"))
        dropped=self.answer("/proposals drop calc")
        self.assertIn("Dropped proposal calc",dropped)
        self.assertIn("Saved tools and workflows are unchanged",dropped)
        listed=self.answer("/proposals list")
        self.assertNotIn("calc:",listed)
        self.assertIn("single: depth -> result",listed)
        tools=self.answer("/tools")
        self.assertIn("area =",tools)
        self.assertIn("usable_area =",tools)
        cases=[
            ("/propose","Use /propose"),
            ("/propose calc","Use /propose"),
            ("/propose dup x x","distinct"),
            ("/propose out x -> x","must differ"),
            ("/propose out x ->","output name"),
            ("/propose out x -> a b","output name"),
            ("/propose out a b c d e f g h i","1-8"),
            ("/propose out target","target is reserved"),
            ("/propose area depth","already uses that name"),
            ("/propose single x","Proposal already exists"),
            ("/proposals show missing","Unknown proposal"),
            ("/proposals drop missing","Unknown proposal"),
            ("/proposals bogus","Use /proposals"),
        ]
        for bad,msg in cases:
            with self.subTest(cmd=bad):
                with self.assertRaisesRegex(ValueError,msg):
                    self.answer(bad)

    def test_proposal_names_workflows_and_corrupted_contracts(self):
        self.answer("/workflow save build_area area usable_area")
        with self.assertRaisesRegex(ValueError,"A saved workflow already uses that name"):
            self.answer("/propose build_area depth")
        self.answer("/propose reserved depth radius")
        with self.assertRaisesRegex(ValueError,"reserved by a proposal"):
            self.answer("/workflow save reserved area usable_area")
        self.answer("/proposals drop reserved")
        self.answer("/propose calc depth radius -> volume")
        with self.assertRaisesRegex(ValueError,"Learn a formula in this chat first"):
            self.answer("/save calc")
        self.assertIn("calc: depth, radius -> volume [proposed, not executable]",self.answer("/proposals list"))
        chat=send(self.db,WRONG)["id"]
        with self.assertRaisesRegex(ValueError,"expects inputs: depth, radius; supplied: alpha, beta"):
            self.answer("/save calc",chat)
        self.assertIn("calc: depth, radius -> volume [proposed, not executable]",self.answer("/proposals list"))
        self.assertNotIn("calc =",self.answer("/tools"))
        with closing(sqlite3.connect(self.db)) as c,c:
            c.execute("UPDATE proposals SET contract=? WHERE name='calc'",("{broken",))
        self.assertIn("calc = [invalid proposal:",self.answer("/proposals list"))
        with self.assertRaisesRegex(ValueError,"Stored proposal failed its checks"):
            self.answer("/proposals show calc")
        with self.assertRaisesRegex(ValueError,"Stored proposal calc failed its checks"):
            self.answer("/save calc",chat)
        dropped=self.answer("/proposals drop calc")
        self.assertIn("Dropped proposal calc",dropped)
        self.assertIn("No tool proposals.",self.answer("/proposals list"))
        self.answer("/propose calc depth radius")
        with closing(sqlite3.connect(self.db)) as c,c:
            raw=json.loads(c.execute("SELECT contract FROM proposals WHERE name='calc'").fetchone()[0])
            raw["executable"]=True
            c.execute("UPDATE proposals SET contract=? WHERE name='calc'",(json.dumps(raw),))
        self.assertIn("calc = [invalid proposal:",self.answer("/proposals list"))
        with self.assertRaisesRegex(ValueError,"Stored proposal failed its checks"):
            self.answer("/proposals show calc")
        self.answer("/proposals drop calc")
        self.answer("/propose calc depth radius")
        self.assertIn("calc: depth, radius -> result [proposed, not executable]",self.answer("/proposals list"))

    def test_diagnose_command_reports_gaps_exact_tools_and_proposals(self):
        gap=self.answer("/diagnose width=12 height=9 waste=7")
        self.assertIn("Capability gap: no saved formula or workflow accepts exactly: height, waste, width.",gap)
        self.assertIn("Closest saved capabilities:",gap)
        self.assertIn("formula area = (height * width)",gap)
        self.assertIn("formula usable_area = (area - waste)",gap)
        self.assertIn("missing area",gap)
        self.assertIn("unexpected waste",gap)
        self.assertIn("No result was computed.",gap)
        self.assertIn("Record a contract with /propose name height waste width -> result",gap)
        no_match=self.answer("/diagnose zebra=1")
        self.assertIn("Capability gap: no saved formula or workflow accepts exactly: zebra.",no_match)
        self.assertNotIn("Closest saved capabilities",no_match)
        self.assertIn("No result was computed.",no_match)
        exact=self.answer("/diagnose width=12 height=9")
        self.assertIn("Saved formula(s) accepting exactly these inputs:",exact)
        self.assertIn("- area = (height * width)",exact)
        self.assertIn("No capability gap for these inputs.",exact)
        self.assertNotIn("Capability gap:",exact)
        self.answer("/propose calc depth width -> area_x")
        with_prop=self.answer("/diagnose width=12 depth=4")
        self.assertIn("Existing proposal(s), not executable: calc: depth, width -> area_x.",with_prop)
        self.assertIn("formula area = (height * width)",with_prop)
        self.assertIn("missing height",with_prop)
        exact_prop=self.answer("/diagnose width=12 height=9")
        self.assertIn("No capability gap for these inputs.",exact_prop)
        self.assertIn("area = (height * width)",exact_prop)
        self.answer("/workflow save build_area area usable_area")
        wf=self.answer("/diagnose width=12 height=9 waste=7")
        self.assertIn("Saved workflow(s) accepting exactly these inputs:",wf)
        self.assertIn("- build_area: area -> usable_area",wf)
        self.assertIn("No capability gap for these inputs.",wf)
        self.assertNotIn("Capability gap:",wf)
        cases=[
            ("/diagnose","Use /diagnose"),
            ("/diagnose target=1","Use distinct name=integer inputs"),
            ("/diagnose width=abc","Use distinct name=integer inputs"),
            ("/diagnose width=1 width=2","Use distinct name=integer inputs"),
        ]
        for bad,msg in cases:
            with self.subTest(cmd=bad):
                with self.assertRaisesRegex(ValueError,msg):
                    self.answer(bad)

    def test_chat_gap_diagnosis_without_creating_proposal(self):
        answer=self.answer("width 12 depth 4")
        self.assertIn("Capability gap: no saved formula or workflow accepts exactly: depth, width.",answer)
        self.assertIn("Closest saved capabilities:",answer)
        self.assertIn("formula area = (height * width)",answer)
        self.assertIn("missing height",answer)
        self.assertIn("unexpected depth",answer)
        self.assertIn("No result was computed.",answer)
        self.assertIn("Record a contract with /propose name depth width -> result",answer)
        self.assertIn("No tool proposals.",self.answer("/proposals list"))
        self.answer("/propose calc depth width -> gap_area")
        answer2=self.answer("width 12 depth 4")
        self.assertIn("Existing proposal(s), not executable: calc: depth, width -> gap_area.",answer2)
        listed=self.answer("/proposals list")
        self.assertEqual(listed.strip().splitlines(),["calc: depth, width -> gap_area [proposed, not executable]"])
        exact_want=self.answer("I need a new tool for width 12 height 9")
        self.assertIn("Used saved formula area = (height * width)",exact_want)
        self.assertIn("Result: 108",exact_want)
        self.assertEqual(self.answer("/proposals list"),listed)

    def test_chat_proposal_creation_dedup_and_non_executable(self):
        first=self.answer("I need a new tool for depth 4 and radius 3")
        self.assertIn("Capability gap: no saved formula or workflow accepts exactly: depth, radius.",first)
        self.assertIn("Proposed tool depth_radius (not executable)",first)
        self.assertIn("Contract: inputs depth, radius -> output result",first)
        self.assertIn("Status: proposed; no formula or independent tests yet.",first)
        self.assertIn("/save depth_radius",first)
        self.assertIn("will not run on its own",first)
        self.assertIn("/proposals drop depth_radius",first)
        self.assertNotIn("Result:",first)
        with closing(sqlite3.connect(self.db)) as c,c:
            rows=c.execute("SELECT name,contract FROM proposals").fetchall()
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0][0],"depth_radius")
        self.assertEqual(json.loads(rows[0][1]),{
            "name":"depth_radius","inputs":["depth","radius"],"output":"result",
            "status":"proposed","executable":False,
            "validation":"No formula or independent tests yet."})
        second=self.answer("I need a new tool for depth 4 and radius 3")
        self.assertIn("Proposed tool depth_radius_2 (not executable)",second)
        self.assertIn("Matching existing proposal(s): depth_radius.",second)
        listed=self.answer("/proposals list")
        self.assertIn("depth_radius: depth, radius -> result [proposed, not executable]",listed)
        self.assertIn("depth_radius_2: depth, radius -> result [proposed, not executable]",listed)
        chat=self.answer("Use depth_radius with depth 4 and radius 3")
        self.assertNotIn("Result:",chat)
        self.assertNotIn("Used saved",chat)
        with self.assertRaisesRegex(ValueError,"Unknown tool"):
            self.answer("/run depth_radius depth=4 radius=3")
        with self.assertRaisesRegex(ValueError,"Unknown workflow dependency: depth_radius"):
            self.answer("/workflow save ghost depth_radius area")
        self.assertNotIn("depth_radius",self.answer("/tools"))
        nine="I need a new tool for "+" ".join(f"f{i}={i}" for i in range(1,10))
        reply=self.answer(nine)
        self.assertIn("Could not record a proposal: A tool contract needs 1-8 input names.",reply)
        self.assertNotIn("Proposed tool",reply)
        listed_after=self.answer("/proposals list")
        self.assertEqual(len(listed_after.strip().splitlines()),2)
        self.assertNotIn("f1",listed_after)

    def test_save_fulfills_proposal_and_damaged_skill_blocks(self):
        self.answer("/propose depth_radius depth radius")
        chat=send(self.db,DEPTH_RADIUS)["id"]
        saved=self.answer("/save depth_radius",chat)
        self.assertIn("Saved depth_radius = (depth * radius)",saved)
        self.assertIn("Proposal depth_radius retired because the tool is now saved.",saved)
        self.assertIn("No tool proposals.",self.answer("/proposals list"))
        self.assertIn("depth_radius = (depth * radius)",self.answer("/tools"))
        self.assertIn("Result: 36",self.answer("depth 9 radius 4"))
        self.answer("/propose calc depth radius")
        with self.assertRaisesRegex(ValueError,"Learn a formula in this chat first"):
            self.answer("/save calc")
        self.assertIn("calc: depth, radius -> result [proposed, not executable]",self.answer("/proposals list"))
        with closing(sqlite3.connect(self.db)) as c,c:
            c.execute("UPDATE skills SET tree=? WHERE name='area'",(json.dumps(["+","width","height"]),))
        reply=self.answer("I need a new tool for width 4 height 5")
        self.assertIn("Rejected damaged saved formula(s): area",reply)
        self.assertNotIn("Proposed tool",reply)
        self.assertNotIn("Result:",reply)
        self.assertNotIn("height_width",self.answer("/proposals list"))
        diagnosed=self.answer("/diagnose width=4 height=5")
        self.assertIn("Rejected damaged saved formula(s): area",diagnosed)
        self.assertIn("Capability gap",diagnosed)

    def test_chat_proposal_with_empty_library_and_plain_fallback(self):
        empty=self.db.parent/"empty.sqlite"
        plain=send(empty,"Tell me a story")["history"][-1]["answer"]
        self.assertIn("In offline mode",plain)
        # v1.13: greetings get the local assistant's greeting instead of the plain fallback.
        self.assertIn("local offline assistant",send(empty,"Hello there")["history"][-1]["answer"])
        created=send(empty,"I need a new tool for depth 4 and radius 3")["history"][-1]["answer"]
        self.assertIn("Proposed tool depth_radius (not executable)",created)
        self.assertNotIn("Closest saved capabilities",created)
        listed=send(empty,"/proposals list")["history"][-1]["answer"]
        self.assertIn("depth_radius: depth, radius -> result [proposed, not executable]",listed)
        diagnosed=send(empty,"/diagnose depth=4 radius=3")["history"][-1]["answer"]
        self.assertIn("Capability gap: no saved formula or workflow accepts exactly: depth, radius.",diagnosed)
        self.assertIn("Existing proposal(s), not executable: depth_radius: depth, radius -> result.",diagnosed)
        self.assertIn("No result was computed.",diagnosed)
