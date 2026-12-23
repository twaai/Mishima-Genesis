# Mishima Genesis 0.5.0 | Learning from examples
Extract the archive, then double-click Test learning.cmd on Windows or run python -B verify_learning.py in this directory with Python 3.12. No downloads, API or model required. The document app remains separate: this experiment is in the CLI, not its browser interface.

## Reproduce the experiment
The benchmark uses fresh temporary storage, starts separate Python processes, compares every result with an independent calculation and removes only its temporary files. Do not run tests with -O. For a manual run use a new library directory:
    python mishima.py learn net sales.csv --library my_rules --save
    python mishima.py learn profit profit.csv --library my_rules --use net --save
    python mishima.py tools --library my_rules
    python mishima.py apply profit orders_demo.csv --library my_rules --out my_results.csv

Without --save learning only previews. Two working rules ship in library/. Only trusted local rule files should be used. Examples are synthetic; price and cost are per-unit cents, refund is total cents. The example profit excludes fees, taxes and overhead. Not a general accounting model.

## Try your own
Use 3-100 rows of varied signed integers up to 15 digits, with 1-8 lowercase named input columns and a target column. Use a small number of distinct variables first. Inference enumerates the shortest exact match up to two operations (+, -, multiplication) per step. Multiple shortest non-equivalent matches stop the build. A unique fit is not proof of intent. Check fresh labeled data before reuse. A saved tool and its prerequisites can be added as inputs using --use; the user chooses which to supply. Apply takes new rows without target. No generated Python is executed.
    python -B -m unittest
    python -B -m unittest discover -s app
To revert, return to the untouched previous release. Back up your own CSV files, tools and database before removing this directory.
