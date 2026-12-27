#!/usr/bin/env python3
"""Re-score a finished run against a corrected referee.

Why this exists: after the run I found that my referee called a 403 on
`https://api.github.com/` a broken claim. A 403 means the server answered, so
the claim "is reachable" was true, and every agent that said ok was right. The
referee is fixed in `world.py`; this script takes the verdicts the agents
already produced, re-derives the truth with the fixed referee, and writes a
rescored copy of the run.

What this is not: a re-run. The population was selected under the old referee,
so the rescored numbers describe the same agents measured more fairly, not a
different evolution.

    python rescore.py --run runs/actions-52046032074 --out runs/actions-52046032074-rescored
"""

from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path

from darwin.agentrun import cost_of, fitness_of, score
from darwin.world import TASKS, ground_truth, prepare


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--run", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--work-dir", default=".arena")
    args = parser.parse_args()

    source = Path(args.run)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    roots = prepare(args.work_dir)
    corrected = ground_truth(roots, TASKS)
    old = json.loads((source / "truth.json").read_text(encoding="utf-8"))

    changed = {k: (old[k]["truth"], corrected[k]["truth"]) for k in corrected if old[k]["truth"] != corrected[k]["truth"]}
    print("claims whose truth changed: %d" % len(changed))
    for item, (before, after) in changed.items():
        print("  %s: %s -> %s  (%s)" % (item, before, after, corrected[item]["claim"]))

    (out / "truth.json").write_text(json.dumps(corrected, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    for name in ("truth-holdout.json", "summary.json"):
        if (source / name).exists():
            shutil.copy(source / name, out / name)

    for path in sorted(source.glob("generation-*.json")):
        payload = json.loads(path.read_text(encoding="utf-8"))
        for row in payload["agents"]:
            row["score_original"] = {
                "accuracy": row["score"]["accuracy"],
                "correct": row["score"]["correct"],
                "false_ok": row["score"]["false_ok"],
                "false_alarm": row["score"]["false_alarm"],
                "abstain": row["score"]["abstain"],
                "missing": row["score"]["missing"],
            }
            row["fitness_original"] = row["fitness"]
            row["score"] = score(row["verdicts"], corrected)
            row["fitness"] = fitness_of(row["score"], cost_of(row["tokens"]))
        (out / path.name).write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    print("rescored -> %s" % out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
