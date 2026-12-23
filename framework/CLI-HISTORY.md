# Mishima Genesis 0.9.0 | Feedback-based support routing
Extract and double-click Test feedback.cmd (Windows, Python 3.12) or run python -B verify_feedback.py. The offline command line experiment is separate from the unchanged document app.
    python mishima.py improve feedback.jsonl --validation validation.jsonl --model candidate.json
    python mishima.py evaluate holdout.jsonl --model candidate.json
    python mishima.py classify "I cannot sign in" --model candidate.json
    python mishima.py learn-text support.jsonl --rules rules.json
    python mishima.py apply-text challenge.jsonl --rules rules.json --model candidate.json --out trial.jsonl

All model and output filenames must be new. Omit --model from apply-text to retain original keyword routing. Existing selections are not overwritten. Use only with the support queue scheme. Review decisions before acting; this does not send tickets.
27 labeled messages supply words/phrases occurring in 3+ examples of just one class. A second method adds handwritten clause filters. On 15 validation messages a candidate must improve correct decisions without increasing errors, ranked by correct minus twice errors. The 30-message synthetic holdout is not used to select the method. All examples were authored for this project, not independently sourced. See feedback-results.txt for errors. selected.json is the initial experimental snapshot; approved-example.json is the revised example after phrase pruning. The eight phrase checks target that change, not a blind evaluation. No LLM or source rewriting.
Run python -B -m unittest and python -B -m unittest discover -s app for regression tests. To revert, return to the untouched 0.8 folder.

# Mishima Genesis 0.8.0 | Text rules from examples
Extract and double-click Test text.cmd (Windows, Python 3.12). Alternatively run:
    python -B verify_text.py
    python -B challenge.py
This is a CLI feature. The browser app is unchanged. No external model or download needed.

Try your own data (new output filenames required):
    python mishima.py learn-text support.jsonl --rules learned.json
    python mishima.py apply-text challenge.jsonl --rules learned.json --out predictions.jsonl
Use stock.jsonl for the second training example. Provide 4-100 JSON lines with text and target fields. Target must be a flat object with consistent string fields. For application only text is needed. The output contains a line number and either a record or review reasons.

Built-in candidates include email, hyphenated reference and date patterns, labeled key/value segments separated by newline, semicolon or |, whitespace normalization and case changes. Classification looks for one distinctive shared word per label. The program selects a unique fit; it does not infer arbitrary regexes or understand semantics. Inspect predictions before using them: synonyms and negation can result in missed or wrong classifications. See challenge-results.txt. Synthetic benchmark inputs reuse templates; review cases repeat four forms. To revert, reopen the previous version.

# Mishima Genesis 0.7.0 | Missing calculation experiment

Extract this folder and double-click Test discovery.cmd (Windows, Python 3.12) or run python -B verify_discovery.py here. No network or AI service is needed. This is a CLI feature, not a change to the browser interface. The benchmark uses temporary files. STOP lines are intentional negative controls. See discovery-results.txt.

Manual replay in PowerShell from this directory with a fresh trial folder:
    Copy-Item -Recurse partial_library trial
    python mishima.py learn result composition.csv --discover --library trial
    python mishima.py learn result composition.csv --discover --library trial --check independent.csv --save
    python mishima.py learn quote quote_examples.csv --auto --library trial
    python mishima.py tools --library trial

The seven-rule library omits f03 and f05. Composition examples label only the final output. On failure of the two-operation search, --discover searches for an input or saved value plus or minus a two-operation helper (or helper minus anchor). Equivalent decompositions are ranked by preference for a saved anchor, fewer helper subtractions, then text order. This is a search bias, not proof of a unique intermediate. Multiple distinct matching final polynomials halt discovery. The check file labels both intermediate and target on separate rows. A helper requires successful checks and --save for persistence. The second task uses only the standard automatic selector. Results concern synthetic integer formulas, not arbitrary programming.
To revert, use the unchanged 0.6 folder. The trial directory can be discarded.

# Mishima Genesis 0.6.0
Extract the ZIP. Double-click Test automatic selection.cmd (Windows, Python 3.12) or run python -B verify_auto.py. This CLI experiment starts with empty temporary storage. The browser app is unchanged.
Quick preview with the nine learned formulas (the answer is outside the library):
    python mishima.py learn result composition.csv --auto --library demo_library
To save separately, copy demo_library to a new folder and use that folder with --save. Leave demo_library unchanged for regression tests.
    python -B -m unittest
    python -B -m unittest discover -s app

The verifier constructs labeled synthetic examples and evaluates the result against a reference calculation. The learner only receives CSV examples and saved rules. f07 = sales after refunds, f02 = f07 less item costs, f03 = shipping including fee. Units are integers and amounts are cents. See auto-results.txt. To reverse the update return to the unmodified 0.5 folder.

--auto activates arithmetic search over eligible formulas plus raw inputs (24 combined maximum; up to 8 raw fields). Rewards fewer new operations, not fewer total dependencies. At most two new operations. Checks ambiguity among shortest matches by polynomial expansion. Incorrect, incomplete or unrepresentative examples may give misleading results. No model, internet access or self-modification.
# Mishima Genesis 0.5.0
For the new capability experiment, start with LEARNING.md or Test learning.cmd.

## Document app
Extract to a writable folder. Requires Python 3.12, standard library only.
Double-click Start Mishima Genesis.cmd or run python "Mishima Genesis.pyz".
Keep the terminal open. If the browser does not open, use the printed local URL. Stop with Ctrl+C.
Choose Use example, Save, Ask. Switch to Engineering to check separation. Add .txt or .md documents. One fact per line works best.
Evidence and Checklist use keyword overlap. History is saved, not passed to the model. This is single-user software. Workspaces separate data logically, not by authentication. The database local.sqlite beside the launcher is unencrypted. Removing a document does not clear history.
Model mode only: configure AI_MODEL and AI_PROVIDER (ollama or openai) in your environment. Supply AI_API_KEY for OpenAI. Leave AI_ORIGIN unset for default servers. If overriding it, only use a trusted origin; openai mode sends credentials there. The question and matching excerpts are sent after confirmation.

## Rebuild
Edit brief.txt to name 1-8 workspaces in double quotes. Only quoted names are interpreted; other prose does not generate new features.
    python mishima.py inspect brief.txt
    python mishima.py build brief.txt --out new_app
    python new_app/app.py
Each source build keeps its own database. The .pyz is the prebuilt version. For a new source plugin, register a function in the PLUGINS dictionary of the generated engine.py and run that source build. No dynamic code loading.
    python -B -m unittest
    python -B -m unittest discover -s app
    python -B verify_build.py
Routing example: python mishima.py build tickets.json --out new_rules
Then run python new_rules/run.py sample.csv decisions.csv
To remove, close the server and remove the extracted folder after backing up any desired database. Earlier releases are unchanged.
