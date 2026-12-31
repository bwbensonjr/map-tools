"""Trigger eval against the real plugin: does a fresh session call the skill?

Usage: python3 tests/trigger/run_trigger_eval.py tests/trigger/<skill>.json RUNS EMPTY_DIR
The skill checked is the eval file's name (atlas-stitch.json checks map-tools:atlas-stitch).
Runs `claude -p` once per query per run (costs model calls); not part of pytest.
"""
import json, subprocess, sys
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
PLUGIN = str(Path(__file__).resolve().parents[2] / "plugins" / "map-tools")
evals, runs, cwd = json.load(open(sys.argv[1])), int(sys.argv[2]), sys.argv[3]
SKILL = Path(sys.argv[1]).stem

def once(q):
    p = subprocess.run(["claude", "-p", q, "--plugin-dir", PLUGIN, 
                        "--output-format", "stream-json", "--verbose", "--max-turns", "2",
                        "--disallowedTools", "Write", "Edit", "NotebookEdit"],
                       capture_output=True, text=True, cwd=cwd, timeout=240)
    for line in p.stdout.splitlines():
        try: e = json.loads(line)
        except ValueError: continue
        if e.get("type") == "assistant":
            for c in e["message"]["content"]:
                if c["type"] == "tool_use" and c["name"] == "Skill" and SKILL in json.dumps(c["input"]):
                    return True
    return False

jobs = [(i, q) for i, item in enumerate(evals) for q in [item["query"]] * runs]
with ThreadPoolExecutor(6) as ex:
    hits = list(ex.map(lambda j: (j[0], once(j[1])), jobs))
ok = 0
for i, item in enumerate(evals):
    rate = sum(h for k, h in hits if k == i) / runs
    good = (rate >= 0.5) == item["should_trigger"]
    ok += good
    print(f"{'PASS' if good else 'FAIL'} expect={item['should_trigger']!s:5} rate={rate:.2f}  {item['query'][:80]}")
print(f"{ok}/{len(evals)} passed")
