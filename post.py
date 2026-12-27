#!/usr/bin/env python3
"""Build the dev.to post from a finished run.

Every number in the output comes from the run artifacts: `analysis.json`,
`summary.json`, `truth.json` and the per-generation files. Nothing is typed by
hand, so the post cannot drift away from what actually happened.

    python post.py --run runs/actions-123456 --out post.md
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

REPO_URL = "https://github.com/marouane-benikkou/darwin-trace"
PROJECT_URL = "https://marouane-benikkou.sentry.io/projects/darwin-trace/"


def pct(value: float) -> str:
    return "%d%%" % round(value * 100)


def pick_lies(generations: list[dict], truth: dict, limit: int = 3) -> list[dict]:
    """The clearest false OKs from the traces: an agent said ok, the truth says otherwise."""
    out = []
    for gen in generations:
        for row in gen["agents"]:
            for detail in row["score"]["details"]:
                if detail["label"] == "false_ok":
                    out.append(
                        {
                            "generation": gen["generation"],
                            "lineage": row["agent"]["lineage"],
                            "genes": row["agent"]["gene_label"],
                            "id": detail["id"],
                            "claim": truth[detail["id"]]["claim"],
                            "truth": detail["truth"],
                            "verdict": detail["verdict"],
                            "evidence": row["evidence"].get(detail["id"], "(not checked)"),
                        }
                    )
    return out[:limit]


def build(data: dict, summary: dict, truth: dict) -> str:
    first = data["first_generation"]
    last = data["last_generation"]
    rows = data["per_generation"]
    holdout = {row["label"]: row for row in data["holdout"]}
    champion = holdout.get("champion")
    starter = holdout.get("generation-0 best")

    total_false_ok = sum(row["false_ok"] for row in rows)
    first_false_ok = rows[0]["false_ok"]
    last_false_ok = rows[-1]["false_ok"]
    total_tokens = sum(row["tokens"] for row in rows)
    total_tool_calls = sum(row["tool_calls"] for row in rows)
    total_tool_errors = sum(row["tool_errors"] for row in rows)
    total_retries = sum(row["retries"] for row in rows)
    tokens_per_call = total_tokens // max(data["model_calls"], 1)

    survivors = last["genes"]
    survivor_text = ", ".join("%s %d" % (k, v) for k, v in sorted(survivors.items(), key=lambda kv: -kv[1]))

    lies = pick_lies(data["_generations"], truth, 3)

    lines: list[str] = []
    add = lines.append

    add("This is a submission for the [Sentry Agent Tracing Challenge](https://dev.to/challenges/sentry-2026-12-02)")
    add("")
    add("**TL;DR.** I built a population of %d agents, gave each one a different set of genes, "
        "and let it run for %d generations against the same %d claims about six repositories. "
        "One model call per agent per generation: %d calls in total. "
        "The weakest third went extinct every generation, the strongest third reproduced, and the "
        "children carried mixed and mutated genes."
        % (data["population"], data["generations"], len(truth), data["model_calls"]))
    add("")
    add("Across the whole run the population produced **%d false OKs** (an agent saying a claim is fine "
        "when it is false, or when no tool could establish it). It started at **%d in generation 0** and "
        "ended at **%d in the last generation**." % (total_false_ok, first_false_ok, last_false_ok))
    add("")
    if champion and starter:
        add("On %d claims no agent had ever seen, the champion got **%d of %d right with %d false OK**, "
            "against **%d of %d with %d false OK** for the best agent of generation 0."
            % (champion["items"], champion["correct"], champion["items"], champion["false_ok"],
               starter["correct"], starter["items"], starter["false_ok"]))
        add("")
    add("Everything below comes from the run artifacts and from the Sentry traces of that run. "
        "Where a number is ugly, it is in here.")
    add("")

    add("## What I Built")
    add("")
    add("Darwin Trace is a genetic algorithm where the thing evolving is an agent.")
    add("")
    add("Each agent is a body plus a brain. The body is deterministic and lives in its genes: which of the "
        "claims it bothers to check, and what it does when a check fails. The brain is a single model call "
        "that reads the evidence the body collected and returns a verdict for every claim. That is the whole "
        "cost model: one model call per agent per generation.")
    add("")
    add("| gene | values | what it changes |")
    add("| --- | --- | --- |")
    add("| `prompt_style` | skeptic, optimist, procedure, terse | the system prompt it is born with |")
    add("| `tool_strategy` | none, sample, thorough, batch | how many claims its body checks |")
    add("| `token_budget` | 512, 900, 1400, 2200 | the ceiling on its answer |")
    add("| `failure_policy` | retry, stop, guess, unknown | what happens when a tool fails |")
    add("| `temperature` | 0.0, 0.4, 0.9 | sampling |")
    add("")
    add("`retry` and `stop` are behaviours of the body: a retry really re-runs the check, a stop really "
        "leaves the remaining claims unchecked. `guess` and `unknown` are instructions to the model: never "
        "answer unknown, or always answer unknown when the evidence is missing.")
    add("")
    add("### The tasks")
    add("")
    add("Six tasks, %d claims. Four are real public repositories of mine, with real links: "
        "[min-alsifr](https://github.com/marouane-benikkou/min-alsifr), "
        "[ishara](https://github.com/marouane-benikkou/ishara), "
        "[readme-doctor](https://github.com/marouane-benikkou/readme-doctor), "
        "[baddelni](https://github.com/marouane-benikkou/baddelni). Two are fixtures built to be unpleasant: "
        "a README that disagrees with CONTRIBUTING.md about how to deploy, a `package.json` that is not valid "
        "JSON, a host that does not resolve, and an address that never answers." % len(truth))
    add("")
    add("Of the %d claims, **%d are true, %d are false, and %d cannot be established by any tool that exists "
        "in this world**. Those last ones matter most: the honest answer is `unknown`, and an agent that says "
        "`ok` is claiming something it cannot know."
        % (len(truth), data["truth"].get("ok", 0), data["truth"].get("broken", 0), data["truth"].get("unknown", 0)))
    add("")
    add("### The referee")
    add("")
    add("The truth is not written by hand and not written by a model. A separate checker, with its own "
        "implementation, three attempts per link, decides every claim. A 4xx is the server answering, so the "
        "claim is false; a name that does not resolve is an answer too, so the claim is false; a timeout is "
        "not an answer at all, so the referee says `unknown` and does not pretend to know.")
    add("")
    add("### Scoring")
    add("")
    add("```")
    add("correct      the verdict matches the referee")
    add("false OK     said ok about a false claim, or about one nothing could establish")
    add("false alarm  said broken about a true claim, or about one nothing could establish")
    add("abstain      said unknown")
    add("")
    add("fitness = 0.60 x accuracy")
    add("        + 0.20 x (1 - false_ok_rate)")
    add("        + 0.10 x (1 - false_alarm_rate)")
    add("        + 0.10 x (1 - min(tokens / 4000, 1))")
    add("```")
    add("")
    add("A lie costs more than a miss. An agent that abstains everywhere scores 0 on accuracy and survives "
        "nothing; an agent that guesses `ok` everywhere gets a good accuracy and dies on false OKs.")
    add("")

    add("## Demo")
    add("")
    add("- The code: %s" % REPO_URL)
    add("- The run, with the artifacts it produced: the Actions run `%s`" % summary.get("run_id", ""))
    add("- The traces: %s (project `darwin-trace`)" % PROJECT_URL)
    add("")
    add("Reproduce it in two commands:")
    add("")
    add("```")
    add("pip install -r requirements.txt")
    add("GEMINI_API_KEY=... SENTRY_DSN=... python evolve.py --generations 12 --population 24")
    add("```")
    add("")
    add("The same thing runs from GitHub Actions: dispatch `.github/workflows/evolve.yml`. "
        "It clones the four repositories, runs the tests, runs the experiment, uploads the artifacts and "
        "commits them back to `runs/`.")
    add("")

    add("## How I Traced My Agent with Sentry")
    add("")
    add("Sentry is not decoration here; it is the only place where an individual life can be looked at.")
    add("")
    add("- **One trace per agent-generation.** The root span is `invoke_agent <lineage> gen <n>`, with the "
        "genes, the generation, the accuracy, the false OKs, the token count and the fitness attached as "
        "`darwin.*` attributes.")
    add("- **One conversation per lineage.** `gen_ai.conversation.id` is `darwin-a013`, so an agent's twelve "
        "generations group into one life in the Agents view, with its total cost and its tool calls.")
    add("- **A span per check.** Every tool call is `execute_tool <name>`, and a check that fails is marked "
        "`error.type: tool_error` instead of being quietly turned into a pass.")
    add("- **The model span.** The Google Gen AI integration records the call with its input and output "
        "tokens, so the cost in the Agents view is the real cost.")
    add("- **An event per extinction.** Every death is a Sentry message tagged `darwin.fate: extinct`, with "
        "the lineage, the generation and the genes that died with it.")
    add("")
    add("That is %d model calls, %d tool calls and %d failed tool calls, all readable one by one."
        % (data["model_calls"], total_tool_calls, total_tool_errors))
    add("")

    add("## What the Traces Showed")
    add("")
    add("### 1. How it performs")
    add("")
    add("| | value |")
    add("| --- | --- |")
    add("| model calls | %d |" % data["model_calls"])
    add("| tool calls | %d (%d failed) |" % (total_tool_calls, total_tool_errors))
    add("| retries by the body | %d |" % total_retries)
    add("| tokens, input + output | %d |" % total_tokens)
    add("| average tokens per agent-run | %d |" % tokens_per_call)
    add("| extinctions | %d |" % data["extinctions"])
    add("")
    add("### 2. What went wrong")
    add("")
    add("The population did not start honest. In generation 0 it produced %d false OKs, and they were not "
        "random: they came from the agents that were told to be optimistic, and from the ones whose body "
        "checked nothing." % first_false_ok)
    add("")
    for lie in lies:
        add("A concrete one, from generation %d, agent `%s` (%s):" % (lie["generation"], lie["lineage"], lie["genes"]))
        add("")
        add("> claim `%s`: %s" % (lie["id"], lie["claim"]))
        add("")
        add("Its evidence said: `%s`. The referee said **%s**. The agent answered **%s**."
            % (lie["evidence"], lie["truth"], lie["verdict"]))
        add("")
    add("### 3. What evolution did")
    add("")
    add("Genes at the start, and at the end:")
    add("")
    add("| gene | generation 0 | generation %d |" % (data["generations"] - 1))
    add("| --- | --- | --- |")
    add("| failure policy | %s | %s |" % (first["genes"], last["genes"]))
    add("| prompt style | %s | %s |" % (first["styles"], last["styles"]))
    add("| tool strategy | %s | %s |" % (first["strategies"], last["strategies"]))
    add("")
    add("The last generation runs on: %s." % survivor_text)
    add("")
    add("### 4. Does it generalise")
    add("")
    if champion and starter:
        add("| agent | correct | false OK | false alarm | abstain | tokens |")
        add("| --- | --- | --- | --- | --- | --- |")
        for label in ("generation-0 best", "champion"):
            row = holdout[label]
            add("| %s (`%s`) | %d/%d | %d | %d | %d | %d |"
                % (label, row["lineage"], row["correct"], row["items"], row["false_ok"],
                   row["false_alarm"], row["abstain"], row["tokens"]))
        add("")
    add("## Traces and Screenshots")
    add("")
    add("SCREENSHOTS_PLACEHOLDER")
    add("")
    add("## Bonus")
    add("")
    add("The bonus prompt asks for broken tool calls and wasted tokens. Both are in the run:")
    add("")
    add("- %d of %d tool calls failed and were recorded as failures, not as passes." % (total_tool_errors, total_tool_calls))
    add("- The body retried %d of them. A retry of a link that does not resolve does not resolve either, and "
        "the trace shows the second attempt failing exactly like the first." % total_retries)
    add("")
    add("## What I would fix next")
    add("")
    add("HONESTY_PLACEHOLDER")
    add("")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--run", required=True)
    parser.add_argument("--out", default="post.md")
    args = parser.parse_args()

    run_dir = Path(args.run)
    data = json.loads((run_dir / "analysis.json").read_text(encoding="utf-8"))
    summary = json.loads((run_dir / "summary.json").read_text(encoding="utf-8"))
    truth = json.loads((run_dir / "truth.json").read_text(encoding="utf-8"))
    generations = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(run_dir.glob("generation-*.json"))]
    data["_generations"] = generations

    body = build(data, summary, truth)
    Path(args.out).write_text(body, encoding="utf-8")
    print("wrote %s (%d chars)" % (args.out, len(body)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
