"""Darwin Trace: a population of agents that lives, lies, mutates and dies.

Every generation runs the same six tasks. Each agent collects evidence with its
own body (genes), makes one model call, and is scored against the referee. The
weakest third goes extinct, the strongest third reproduces, and the children
carry mixed and mutated genes into the next generation.

Sentry records the whole thing: one trace per agent-generation, one conversation
per lineage, tool spans with their errors, model spans with their tokens, and an
event for every extinction.
"""

from __future__ import annotations

import json
import os
import random
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import sentry_sdk
from sentry_sdk.integrations.google_genai import GoogleGenAIIntegration

from . import agentrun
from .agentrun import Agent, fitness_of, run_agent
from .genes import Genes, crossover, mutate, random_genes
from .world import HOLDOUT_TASKS, TASKS, World, ground_truth, prepare

ORIGIN = agentrun.ORIGIN


def init_sentry() -> bool:
    dsn = (os.environ.get("SENTRY_DSN") or "").strip()
    sentry_sdk.init(
        dsn=dsn or None,
        traces_sample_rate=1.0,
        environment=os.environ.get("SENTRY_ENVIRONMENT", "local"),
        release=os.environ.get("GITHUB_SHA") or "darwin-trace",
        data_collection={"gen_ai": {"inputs": True, "outputs": True}},
        integrations=[GoogleGenAIIntegration()],
    )
    return bool(dsn)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class Population:
    def __init__(self, size: int, seed: int):
        self.size = size
        self.rng = random.Random(seed)
        self.next_id = 0
        self.agents: list[Agent] = []

    def new_id(self) -> str:
        self.next_id += 1
        return "a%03d" % self.next_id

    def seed_population(self) -> None:
        self.agents = [
            Agent(lineage=self.new_id(), generation=0, genes=random_genes(self.rng), born_generation=0)
            for _ in range(self.size)
        ]


def _select(
    population: Population, records: list[dict[str, Any]], generation: int
) -> tuple[list[Agent], dict[str, Any]]:
    """Kill the weakest third, breed the strongest third, keep the middle."""
    ranked = sorted(records, key=lambda row: row["fitness"], reverse=True)
    n = len(ranked)
    third = max(1, n // 3)
    parents_rows = ranked[:third]
    dead_rows = ranked[n - third:]
    survivor_rows = ranked[: n - third]

    by_id = {agent.lineage: agent for agent in population.agents}
    dead = [row["agent"]["lineage"] for row in dead_rows]
    survivors = [by_id[row["agent"]["lineage"]] for row in survivor_rows]

    children: list[Agent] = []
    for index in range(third):
        mother_row = parents_rows[index]
        father_row = parents_rows[(index + 1) % third]
        mother = by_id[mother_row["agent"]["lineage"]]
        father = by_id[father_row["agent"]["lineage"]]
        child_genes, _origin = crossover(mother.genes, father.genes, population.rng)
        child_genes, changed = mutate(child_genes, population.rng)
        children.append(
            Agent(
                lineage=population.new_id(),
                generation=generation + 1,
                genes=child_genes,
                parents=[mother.lineage, father.lineage],
                mutation=changed,
                born_generation=generation + 1,
            )
        )

    next_agents = [
        Agent(a.lineage, generation + 1, a.genes, a.parents, a.mutation, a.born_generation)
        for a in survivors
    ]
    next_agents.extend(children)

    selection = {
        "generation": generation,
        "ranked": [
            {
                "lineage": row["agent"]["lineage"],
                "genes": row["agent"]["gene_label"],
                "fitness": row["fitness"],
                "accuracy": row["score"]["accuracy"],
                "false_ok": row["score"]["false_ok"],
                "tokens": row["tokens"],
            }
            for row in ranked
        ],
        "extinct": dead,
        "survivors": [a.lineage for a in survivors],
        "born": [c.lineage for c in children],
        "births": [
            {"lineage": c.lineage, "parents": c.parents, "genes": c.genes.label(), "mutation": c.mutation}
            for c in children
        ],
        "mean_fitness": round(sum(row["fitness"] for row in ranked) / n, 4),
        "best_fitness": ranked[0]["fitness"],
        "worst_fitness": ranked[-1]["fitness"],
        "mean_accuracy": round(sum(row["score"]["accuracy"] for row in ranked) / n, 4),
        "total_false_ok": sum(row["score"]["false_ok"] for row in ranked),
        "total_tokens": sum(row["tokens"] for row in ranked),
    }
    return next_agents, selection


def _agent_from_row(row: dict[str, Any]) -> Agent:
    return Agent(
        lineage=row["lineage"],
        generation=row["generation"],
        genes=Genes.from_dict(row["genes"]),
        parents=list(row.get("parents") or []),
        mutation=list(row.get("mutation") or []),
        born_generation=int(row.get("born_generation") or 0),
    )


def holdout_only(
    from_run: str,
    out_dir: str,
    delay: float = 4.0,
    work_dir: str = ".arena",
) -> dict[str, Any]:
    """Evaluate the champion of a finished run on the held-out tasks.

    Used when the arena run is already on disk: no generation is replayed, only
    the two evaluations, so the whole thing costs two model calls.
    """
    from google import genai

    api_key = (os.environ.get("GEMINI_API_KEY") or "").strip()
    if not api_key:
        raise SystemExit("GEMINI_API_KEY is not set")

    traced = init_sentry()
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    source = Path(from_run)

    roots = prepare(work_dir)
    holdout_truth = ground_truth(roots, HOLDOUT_TASKS)
    (out / "truth-holdout.json").write_text(
        json.dumps(holdout_truth, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )

    generations = []
    for path in sorted(source.glob("generation-*.json")):
        generations.append(json.loads(path.read_text(encoding="utf-8")))
    if not generations:
        raise SystemExit("no generations found in %s" % source)

    def median(rows: list[dict[str, Any]]) -> dict[str, Any]:
        ordered = sorted(rows, key=lambda row: row["fitness"])
        return ordered[len(ordered) // 2]

    best_ever = max((row for gen in generations for row in gen["agents"]), key=lambda row: row["fitness"])
    first_generation = generations[0]["agents"]
    last_generation = generations[-1]["agents"]

    client = genai.Client(api_key=api_key)
    world = World(roots)
    records = []
    chosen = [
        ("champion", best_ever),
        ("generation-0 median", median(first_generation)),
        ("last-generation median", median(last_generation)),
    ]
    seen: set[str] = set()
    for label, row in chosen:
        if row is None or row["agent"]["lineage"] in seen:
            continue
        seen.add(row["agent"]["lineage"])
        agent = _agent_from_row(row["agent"])
        record = run_agent(client, world, holdout_truth, agent, HOLDOUT_TASKS, label)
        records.append(record)
        print(
            "holdout %s %s (%s): %d/%d correct, %d false OK, %d tokens"
            % (
                label,
                agent.lineage,
                agent.genes.label(),
                record["score"]["correct"],
                record["score"]["items"],
                record["score"]["false_ok"],
                record["tokens"],
            ),
            flush=True,
        )
        time.sleep(delay)
    sentry_sdk.flush(timeout=10)

    payload = {
        "run_id": json.loads((source / "summary.json").read_text(encoding="utf-8"))["run_id"],
        "evaluated_at": _now(),
        "traced": traced,
        "model": agentrun.MODEL,
        "holdout": records,
    }
    (out / "holdout.json").write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return payload


def run(
    generations: int = 12,
    population_size: int = 24,
    seed: int = 7,
    out_dir: str = "runs/latest",
    delay: float = 4.0,
    resume: bool = False,
    holdout: bool = True,
    work_dir: str = ".arena",
) -> dict[str, Any]:
    from google import genai

    api_key = (os.environ.get("GEMINI_API_KEY") or "").strip()
    if not api_key:
        raise SystemExit("GEMINI_API_KEY is not set")

    traced = init_sentry()
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)

    roots = prepare(work_dir)
    truth = ground_truth(roots, TASKS)
    (out / "truth.json").write_text(json.dumps(truth, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    holdout_truth = ground_truth(roots, HOLDOUT_TASKS) if holdout else {}
    if holdout:
        (out / "truth-holdout.json").write_text(
            json.dumps(holdout_truth, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )

    client = genai.Client(api_key=api_key)
    population = Population(population_size, seed)
    population.seed_population()

    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:6]
    history: list[dict[str, Any]] = []
    first_generation_records: list[dict[str, Any]] = []

    for generation in range(generations):
        path = out / ("generation-%02d.json" % generation)
        if resume and path.exists():
            payload = json.loads(path.read_text(encoding="utf-8"))
            history.append(payload["selection"])
            if generation == 0:
                first_generation_records = payload["agents"]
            population.agents = [_agent_from_row(row) for row in payload["next_agents"]]
            print("generation %02d: resumed from artifact" % generation, flush=True)
            continue

        print("generation %02d: %d agents" % (generation, len(population.agents)), flush=True)
        world = World(roots)
        records: list[dict[str, Any]] = []
        for index, agent in enumerate(population.agents):
            record = run_agent(client, world, truth, agent, TASKS, "arena")
            records.append(record)
            print(
                "  %s %-40s acc=%.2f false_ok=%d fit=%.3f tokens=%d %.1fs"
                % (
                    agent.lineage,
                    agent.genes.label(),
                    record["score"]["accuracy"],
                    record["score"]["false_ok"],
                    record["fitness"],
                    record["tokens"],
                    record["wall_ms"] / 1000.0,
                ),
                flush=True,
            )
            if delay and index < len(population.agents) - 1:
                time.sleep(delay)

        next_agents, selection = _select(population, records, generation)

        for lineage in selection["extinct"]:
            row = next(r for r in records if r["agent"]["lineage"] == lineage)
            sentry_sdk.capture_message(
                "agent %s went extinct at generation %d" % (lineage, generation),
                level="warning",
                tags={
                    "darwin.fate": "extinct",
                    "darwin.lineage": lineage,
                    "darwin.generation": generation,
                    "darwin.genes": row["agent"]["gene_label"],
                },
            )
        sentry_sdk.capture_message(
            "generation %02d: %d extinct, %d born, best fitness %.3f"
            % (generation, len(selection["extinct"]), len(selection["born"]), selection["best_fitness"]),
            level="info",
            tags={"darwin.generation": generation, "darwin.event": "generation"},
        )
        sentry_sdk.flush(timeout=10)

        payload = {
            "generation": generation,
            "traced": traced,
            "agents": records,
            "selection": selection,
            "next_agents": [a.as_dict() for a in next_agents],
        }
        path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        history.append(selection)
        if generation == 0:
            first_generation_records = records
        population.agents = next_agents

    # ---------------------------------------------------------------- champion
    holdout_records: list[dict[str, Any]] = []
    best_ever = None
    for generation in range(generations):
        path = out / ("generation-%02d.json" % generation)
        if not path.exists():
            continue
        payload = json.loads(path.read_text(encoding="utf-8"))
        for row in payload["agents"]:
            if best_ever is None or row["fitness"] > best_ever["fitness"]:
                best_ever = row

    if holdout and best_ever is not None:
        starter = max(first_generation_records, key=lambda row: row["fitness"]) if first_generation_records else None
        world = World(roots)
        for label, row in (("champion", best_ever), ("generation-0 best", starter)):
            if row is None:
                continue
            agent = _agent_from_row(row["agent"])
            record = run_agent(client, world, holdout_truth, agent, HOLDOUT_TASKS, label)
            holdout_records.append(record)
            print(
                "holdout %s %s: acc=%.2f false_ok=%d tokens=%d"
                % (label, agent.lineage, record["score"]["accuracy"], record["score"]["false_ok"], record["tokens"]),
                flush=True,
            )
            time.sleep(delay)
        sentry_sdk.flush(timeout=10)

    summary = {
        "run_id": run_id,
        "started_at": _now(),
        "model": agentrun.MODEL,
        "traced": traced,
        "generations": generations,
        "population": population_size,
        "seed": seed,
        "tasks": [{"id": t.id, "name": t.name, "items": len(t.items)} for t in TASKS],
        "holdout_tasks": [{"id": t.id, "name": t.name, "items": len(t.items)} for t in HOLDOUT_TASKS],
        "history": history,
        "holdout": holdout_records,
        "total_model_calls": generations * population_size + len(holdout_records),
    }
    (out / "summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print("summary -> %s" % (out / "summary.json"), flush=True)
    return summary
