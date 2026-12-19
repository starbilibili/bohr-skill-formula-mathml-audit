# Synthetic rehearsal

From the package root run `python3 -B examples/run_minimal_demo.py` and repeat with `--stdlib-only`.
The default run prints a Branch A/B conclusion box and removes its temporary workspaces on exit.
Add `--keep-out /tmp/s25_demo` to keep both branches under `/tmp/s25_demo/A` and `/tmp/s25_demo/B`
(each holds the copied inputs, `audit work/` and `audit output/`); add `--json` for machine-readable output.
A checks an equal-share calculation with a deliberately inconsistent second row (1000x kJ/J alert).
B contains only reported accuracy and conditions; derivation and recalculation abstain with dual locks.
The replay object stores the plan, optional review, payload and draft for each. The two sample_outputs files illustrate the format only.
No official cases, platform outputs or benchmark scores are included.

Single-entry quickstart (same lifecycle as SKILL.md):

```bash
S="$PWD" I=/input W=/app/work O=/app/output
python3 -B "$S/scripts/skill_runner.py" bootstrap --work "$W" --input "$I" --output "$O"
python3 -B "$S/scripts/skill_runner.py" inventory --work "$W" --bootstrap
python3 -B "$S/scripts/skill_runner.py" plan --work "$W" --emit-skeleton
# author "$W/plan.json", "$W/payload.json", "$W/draft.md" from the skeletons
python3 -B "$S/scripts/skill_runner.py" run-auto --work "$W" --plan "$W/plan.json" --payload "$W/payload.json" --draft "$W/draft.md" --resume-from execute
```
