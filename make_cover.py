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
calls = data["generations"] * data["population"]

fig = plt.figure(figsize=(10, 4.2), dpi=160, facecolor="#0b1120")
fig.text(0.055, 0.87, "DARWIN TRACE", color="#38bdf8", fontsize=13, fontweight="bold", family="monospace")
fig.text(0.055, 0.68, "24 agents. 12 generations.", color="white", fontsize=29, fontweight="bold")
fig.text(0.055, 0.50, "Sentry recorded every lie, mutation and extinction.", color="#cbd5e1", fontsize=15)
fig.text(0.055, 0.30,
         "%d -> %d false OKs   |   %d%% -> %d%% accuracy   |   %d extinctions   |   %d model calls"
         % (rows[0]["false_ok"], rows[-1]["false_ok"], round(first["mean_accuracy"] * 100),
            round(last["mean_accuracy"] * 100), data["extinctions"], calls),
         color="#f87171", fontsize=12, family="monospace")
ax = fig.add_axes([0.055, 0.07, 0.89, 0.13])
ax.set_facecolor("#0b1120")
xs = [r["generation"] for r in rows]
ax.plot(xs, [r["false_ok"] for r in rows], color="#f87171", lw=2)
ax.fill_between(xs, [r["false_ok"] for r in rows], color="#f87171", alpha=0.25)
ax.axis("off")
fig.savefig("docs/cover.png", facecolor="#0b1120")
print("docs/cover.png", rows[0]["false_ok"], rows[-1]["false_ok"], calls)
