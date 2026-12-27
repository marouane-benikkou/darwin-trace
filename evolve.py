#!/usr/bin/env python3
"""Run the Darwin Trace experiment.

    python evolve.py --generations 12 --population 24 --out runs/latest

Needs GEMINI_API_KEY. With SENTRY_DSN set, every agent-generation is traced.
"""

from __future__ import annotations

import argparse

from darwin.evolve import holdout_only, run


def main() -> int:
    parser = argparse.ArgumentParser(description="Evolve 24 agents for 12 generations.")
    parser.add_argument("--generations", type=int, default=12)
    parser.add_argument("--population", type=int, default=24)
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--out", default="runs/latest")
    parser.add_argument("--delay", type=float, default=4.0, help="seconds between model calls")
    parser.add_argument("--resume", action="store_true", help="skip generations already on disk")
    parser.add_argument("--no-holdout", action="store_true", help="skip the held-out tasks")
    parser.add_argument("--work-dir", default=".arena", help="where the repositories are cloned")
    parser.add_argument("--holdout-only", action="store_true", help="score an existing run's champion on the held-out tasks")
    parser.add_argument("--from-run", default="", help="the finished run directory to take the champion from")
    args = parser.parse_args()

    if args.holdout_only:
        if not args.from_run:
            raise SystemExit("--holdout-only needs --from-run")
        holdout_only(args.from_run, args.out, delay=args.delay, work_dir=args.work_dir)
        return 0

    run(
        generations=args.generations,
        population_size=args.population,
        seed=args.seed,
        out_dir=args.out,
        delay=args.delay,
        resume=args.resume,
        holdout=not args.no_holdout,
        work_dir=args.work_dir,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
