#!/usr/bin/env python3
"""Turn a finished run into the numbers and the figures the post uses.

    python analysis.py --run runs/actions-123456

Nothing here invents a number: every value is read from the artifacts the run
wrote, and each figure is drawn from the same files.
"""

from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

INK = "#111827"
MUTED = "#6b7280"
ACCENT = "#dc2626"
GOOD = "#059669"
BLUE = "#2563eb"
# a palette where every series is distinguishable, also for red-green colour blindness
PALETTE = {
    "retry": "#2563eb",
    "stop": "#f59e0b",
    "guess": "#dc2626",
    "unknown": "#059669",
    "none": "#7c3aed",
    "sample": "#0891b2",
    "thorough": "#f59e0b",
    "batch": "#2563eb",
}


def load(run_dir: Path) -> dict:
    generations = []
    for path in sorted(run_dir.glob("generation-*.json")):
        generations.append(json.loads(path.read_text(encoding="utf-8")))
    summary = json.loads((run_dir / "summary.json").read_text(encoding="utf-8"))
    truth = json.loads((run_dir / "truth.json").read_text(encoding="utf-8"))
    return {"generations": generations, "summary": summary, "truth": truth}


def numbers(data: dict) -> dict:
    gens = data["generations"]
    summary = data["summary"]
    history = summary["history"]

    per_generation = []
    for gen in gens:
        rows = gen["agents"]
        per_generation.append(
            {
                "generation": gen["generation"],
                "agents": len(rows),
                "mean_accuracy": round(sum(r["score"]["accuracy"] for r in rows) / len(rows), 4),
                "best_fitness": max(r["fitness"] for r in rows),
                "mean_fitness": round(sum(r["fitness"] for r in rows) / len(rows), 4),
                "false_ok": sum(r["score"]["false_ok"] for r in rows),
                "false_alarm": sum(r["score"]["false_alarm"] for r in rows),
                "abstain": sum(r["score"]["abstain"] for r in rows),
                "tokens": sum(r["tokens"] for r in rows),
                "tool_calls": sum(r["tools"]["tool_calls"] for r in rows),
                "tool_errors": sum(r["tools"]["tool_errors"] for r in rows),
                "retries": sum(r["tools"]["retries"] for r in rows),
                "model_calls": len(rows),
            }
        )

    every = [row for gen in gens for row in gen["agents"]]
    first = gens[0]["agents"]
    last = gens[-1]["agents"]

    def rate(rows, key):
        return round(sum(r["score"][key] for r in rows) / len(rows), 4)

    policy = defaultdict(lambda: {"n": 0, "false_ok": 0, "accuracy": 0.0, "alive": 0})
    for row in every:
        gene = row["agent"]["genes"]["failure_policy"]
        policy[gene]["n"] += 1
        policy[gene]["false_ok"] += row["score"]["false_ok"]
        policy[gene]["accuracy"] += row["score"]["accuracy"]
    for gene, row in policy.items():
        row["accuracy"] = round(row["accuracy"] / row["n"], 4)

    style = defaultdict(lambda: {"n": 0, "false_ok": 0, "accuracy": 0.0})
    for row in every:
        gene = row["agent"]["genes"]["prompt_style"]
        style[gene]["n"] += 1
        style[gene]["false_ok"] += row["score"]["false_ok"]
        style[gene]["accuracy"] += row["score"]["accuracy"]
    for gene, row in style.items():
        row["accuracy"] = round(row["accuracy"] / row["n"], 4)

    # who is alive at the end, and where every lineage was born and died
    alive = {row["agent"]["lineage"] for row in last}
    lives: dict[str, dict] = {}
    for gen in gens:
        for row in gen["agents"]:
            lineage = row["agent"]["lineage"]
            entry = lives.setdefault(
                lineage,
                {
                    "lineage": lineage,
                    "born": row["agent"]["born_generation"],
                    "genes": row["agent"]["gene_label"],
                    "last": gen["generation"],
                    "parents": row["agent"]["parents"],
                },
            )
            entry["last"] = gen["generation"]
            entry["genes"] = row["agent"]["gene_label"]
    for entry in lives.values():
        entry["alive"] = entry["lineage"] in alive

    holdout = summary.get("holdout", [])
    truth_counts = Counter(row["truth"] for row in data["truth"].values())

    return {
        "run_id": summary["run_id"],
        "model": summary["model"],
        "generations": len(gens),
        "population": len(first),
        "model_calls": summary["total_model_calls"],
        "truth": dict(truth_counts),
        "per_generation": per_generation,
        "first_generation": {
            "mean_accuracy": round(sum(r["score"]["accuracy"] for r in first) / len(first), 4),
            "false_ok": sum(r["score"]["false_ok"] for r in first),
            "mean_fitness": round(sum(r["fitness"] for r in first) / len(first), 4),
            "genes": dict(Counter(r["agent"]["genes"]["failure_policy"] for r in first)),
            "styles": dict(Counter(r["agent"]["genes"]["prompt_style"] for r in first)),
            "strategies": dict(Counter(r["agent"]["genes"]["tool_strategy"] for r in first)),
        },
        "last_generation": {
            "mean_accuracy": rate(last, "accuracy"),
            "false_ok": sum(r["score"]["false_ok"] for r in last),
            "mean_fitness": round(sum(r["fitness"] for r in last) / len(last), 4),
            "genes": dict(Counter(r["agent"]["genes"]["failure_policy"] for r in last)),
            "styles": dict(Counter(r["agent"]["genes"]["prompt_style"] for r in last)),
            "strategies": dict(Counter(r["agent"]["genes"]["tool_strategy"] for r in last)),
            "budgets": dict(Counter(str(r["agent"]["genes"]["token_budget"]) for r in last)),
        },
        "policy": {k: dict(v) for k, v in policy.items()},
        "style": {k: dict(v) for k, v in style.items()},
        "lives": sorted(lives.values(), key=lambda row: row["born"]),
        "extinctions": sum(len(gen["selection"]["extinct"]) for gen in gens),
        "holdout": [
            {
                "label": row["label"],
                "lineage": row["agent"]["lineage"],
                "genes": row["agent"]["gene_label"],
                "accuracy": row["score"]["accuracy"],
                "correct": row["score"]["correct"],
                "false_ok": row["score"]["false_ok"],
                "false_alarm": row["score"]["false_alarm"],
                "abstain": row["score"]["abstain"],
                "tokens": row["tokens"],
                "items": row["score"]["items"],
            }
            for row in holdout
        ],
        "history": history,
    }


def fig_fitness(data: dict, out: Path) -> None:
    rows = data["per_generation"]
    x = [row["generation"] for row in rows]
    fig, ax = plt.subplots(figsize=(9, 4.6), dpi=170)
    ax.plot(x, [row["mean_fitness"] for row in rows], color=BLUE, lw=2.4, label="mean fitness")
    ax.plot(x, [row["best_fitness"] for row in rows], color=GOOD, lw=2.4, ls="--", label="best fitness")
    ax.plot(x, [row["mean_accuracy"] for row in rows], color=INK, lw=1.6, label="mean accuracy")
    ax.set_xlabel("generation")
    ax.set_ylabel("score")
    ax.set_ylim(0, 1)
    ax.set_xlim(-0.5, len(x) - 0.5)
    ax.set_xticks(range(0, len(x), 2))
    ax.grid(alpha=0.15)
    ax2 = ax.twinx()
    ax2.bar(x, [row["false_ok"] for row in rows], color=ACCENT, alpha=0.25, label="false OKs")
    ax2.set_ylabel("false OKs in the generation", color=ACCENT)
    ax2.tick_params(axis="y", colors=ACCENT)
    lines = ax.get_legend_handles_labels()
    lines2 = ax2.get_legend_handles_labels()
    ax.legend(lines[0] + lines2[0], lines[1] + lines2[1], loc="lower right", frameon=False, fontsize=8)
    ax.set_title("Fitness rises, false OKs fall", color=INK, fontsize=12, loc="left")
    fig.tight_layout()
    fig.savefig(out)
    plt.close(fig)


def fig_genes(data: dict, out: Path) -> None:
    gens = data["_gens"]
    policies = ["retry", "stop", "guess", "unknown"]
    colors = PALETTE
    fig, axes = plt.subplots(1, 2, figsize=(10, 4), dpi=170, sharey=True)
    for ax, gene, values in (
        (axes[0], "failure_policy", policies),
        (axes[1], "tool_strategy", ["none", "sample", "thorough", "batch"]),
    ):
        shares = {value: [] for value in values}
        for gen in gens:
            rows = gen["agents"]
            counts = Counter(row["agent"]["genes"][gene] for row in rows)
            for value in values:
                shares[value].append(counts.get(value, 0) / len(rows))
        x = [gen["generation"] for gen in gens]
        ax.stackplot(x, [shares[v] for v in values], labels=values,
                     colors=[colors[v] for v in values], alpha=0.9)
        ax.set_xlim(-0.25, len(x) - 0.75)
        ax.set_xticks(range(0, len(x), 2))
        ax.set_title(gene.replace("_", " "), color=INK, fontsize=11, loc="left")
        ax.set_xlabel("generation")
        ax.set_ylim(0, 1)
        ax.grid(alpha=0.1)
    axes[0].set_ylabel("share of the population")
    axes[0].legend(loc="upper left", frameon=False, fontsize=8)
    axes[1].legend(loc="upper left", frameon=False, fontsize=8)
    fig.suptitle("What survives", color=INK, fontsize=12, x=0.01, ha="left")
    fig.tight_layout()
    fig.savefig(out)
    plt.close(fig)


def fig_lives(data: dict, out: Path) -> None:
    lives = sorted(data["lives"], key=lambda row: (row["born"], row["lineage"]))
    fig, ax = plt.subplots(figsize=(9, 7), dpi=170)
    for index, life in enumerate(lives):
        start, end = life["born"], life["last"]
        color = GOOD if life["alive"] else ACCENT
        ax.barh(index, end - start + 1, left=start, height=0.7, color=color, alpha=0.85)
    ax.set_yticks([])
    ax.set_xlim(-0.5, data["generations"] - 0.5)
    ax.set_xticks(range(0, data["generations"], 2))
    ax.set_xlabel("generation")
    ax.set_ylabel("each bar is one lineage, in order of birth")
    ax.set_title("Lives and extinctions: green survived, red died out", color=INK, fontsize=12, loc="left")
    ax.grid(alpha=0.12, axis="x")
    fig.tight_layout()
    fig.savefig(out)
    plt.close(fig)


def fig_policy(data: dict, out: Path) -> None:
    rows = data["policy"]
    names = list(rows)
    fig, ax = plt.subplots(figsize=(7, 3.6), dpi=170)
    acc = [rows[name]["accuracy"] for name in names]
    lies = [rows[name]["false_ok"] / max(rows[name]["n"], 1) for name in names]
    x = range(len(names))
    ax.bar([i - 0.2 for i in x], acc, width=0.4, color=GOOD, label="mean accuracy")
    ax.bar([i + 0.2 for i in x], lies, width=0.4, color=ACCENT, label="false OKs per agent-run")
    ax.set_xticks(list(x))
    ax.set_xticklabels(names)
    ax.set_ylim(0, 1)
    ax.legend(frameon=False, fontsize=8)
    ax.set_title("Failure policy and honesty, over all agent-runs", color=INK, fontsize=11, loc="left")
    ax.grid(alpha=0.12, axis="y")
    fig.tight_layout()
    fig.savefig(out)
    plt.close(fig)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--run", required=True)
    parser.add_argument("--docs", default="docs")
    args = parser.parse_args()

    run_dir = Path(args.run)
    docs = Path(args.docs)
    docs.mkdir(parents=True, exist_ok=True)
    raw = load(run_dir)
    data = numbers(raw)
    data["_gens"] = raw["generations"]
    (run_dir / "analysis.json").write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    fig_fitness(data, docs / "fig-fitness.png")
    fig_genes(data, docs / "fig-genes.png")
    fig_lives(data, docs / "fig-lives.png")
    fig_policy(data, docs / "fig-policy.png")

    print(json.dumps({k: v for k, v in data.items() if k not in ("lives", "history")}, indent=2)[:4000])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
