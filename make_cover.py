#!/usr/bin/env python3
"""The cover image: the problem and the result, nothing else."""
import json
import pathlib

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

data = json.loads(pathlib.Path("runs/actions-52046032074-rescored/analysis.json").read_text())
first, last = data["first_generation"], data["last_generation"]
rows = data["per_generation"]

fig = plt.figure(figsize=(10, 4.2), dpi=160, facecolor="#0b1120")
ax = fig.add_axes([0, 0, 1, 1])
ax.set_facecolor("#0b1120")
ax.axis("off")

ax.text(0.055, 0.86, "DARWIN TRACE", color="#38bdf8", fontsize=13, fontweight="bold", family="monospace")
ax.text(0.055, 0.66, "24 agents. 12 generations.", color="white", fontsize=30, fontweight="bold")
ax.text(0.055, 0.48, "Sentry recorded every lie, mutation and extinction.", color="#cbd5e1", fontsize=15)
ax.text(
    0.055, 0.24,
    "%d -> %d false OKs   ·   %d%% -> %d%% accuracy   ·   %d extinctions   ·   %d model calls"
    % (rows[0]["false_ok"], rows[-1]["false_ok"], round(first["mean_accuracy"] * 100),
       round(last["mean_accuracy"] * 100), data["extinctions"], data["model_calls"]),
    color="#f87171", fontsize=12, family="monospace",
)
ax.plot([0.055, 0.945], [0.17, 0.17], color="#1e293b", lw=2)
xs = [r["generation"] for r in rows]
ax2 = fig.add_axes([0.055, 0.04, 0.89, 0.10])
ax2.set_facecolor("#0b1120")
ax2.plot(xs, [r["false_ok"] for r in rows], color="#f87171", lw=2)
ax2.fill_between(xs, [r["false_ok"] for r in rows], color="#f87171", alpha=0.25)
ax2.axis("off")
fig.savefig("docs/cover.png", facecolor="#0b1120")
print("docs/cover.png")
