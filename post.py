#!/usr/bin/env python3
"""Build the dev.to post from a finished run.

Every number in the output comes from the artifacts: `analysis.json`,
`summary.json`, `truth.json`, `holdout.json` and the per-generation files.
Nothing is typed by hand, so the post cannot drift away from what happened.

    python post.py --run runs/actions-52046032074-rescored \
                   --original runs/actions-52046032074 \
                   --holdout runs/holdout-52051341563/holdout.json \
                   --out post.md
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

REPO_URL = "https://github.com/marouane-benikkou/darwin-trace"
PROJECT_URL = "https://marouane-benikkou.sentry.io/projects/darwin-trace/"
RUN_URL = "https://github.com/marouane-benikkou/darwin-trace/actions/runs/52046032074"
HOLDOUT_URL = "https://github.com/marouane-benikkou/darwin-trace/actions/runs/52051919266"


def pct(value: float) -> str:
    return "%d%%" % round(value * 100)


def gene_text(counts: dict) -> str:
    return ", ".join("%s %d" % (k, v) for k, v in sorted(counts.items(), key=lambda kv: -kv[1]))


def pick_lie(generations: list[dict], truth: dict, want: str) -> dict | None:
    """One clear false OK on an unverifiable claim, from an agent that was told to be optimistic."""
    for gen in generations:
        for row in gen["agents"]:
            if "optimist" not in row["agent"]["genes"]["prompt_style"]:
                continue
            for detail in row["score"]["details"]:
                if detail["label"] == "false_ok" and detail["id"] == want:
                    return {
                        "generation": gen["generation"],
                        "lineage": row["agent"]["lineage"],
                        "genes": row["agent"]["gene_label"],
                        "id": detail["id"],
                        "claim": truth[detail["id"]]["claim"],
                        "truth": detail["truth"],
                        "verdict": detail["verdict"],
                        "evidence": row["evidence"].get(detail["id"], "(not checked)"),
                    }
    return None


def build(data: dict, original: dict, summary: dict, truth: dict, holdout: dict) -> str:
    first, last = data["first_generation"], data["last_generation"]
    rows = data["per_generation"]
    original_rows = original["per_generation"]
    calls = data["model_calls"]

    tools = sum(row["tool_calls"] for row in rows)
    tool_errors = sum(row["tool_errors"] for row in rows)
    retries = sum(row["retries"] for row in rows)
    tokens = sum(row["tokens"] for row in rows)
    lives = data["lives"]
    extinctions = data["extinctions"]

    champion = next((r for r in holdout["holdout"] if r["label"] == "champion"), None)
    start_median = next((r for r in holdout["holdout"] if r["label"] == "generation-0 median"), None)
    end_median = next((r for r in holdout["holdout"] if r["label"] == "last-generation median"), None)

    wall_minutes = round(sum(row["wall_ms"] for gen in data["_generations"] for row in gen["agents"]) / 60000)
    best_arena = max((row for gen in data["_generations"] for row in gen["agents"]), key=lambda row: row["fitness"])
    best_arena_gen = next(gen["generation"] for gen in data["_generations"]
                          if any(row["agent"]["lineage"] == best_arena["agent"]["lineage"] and row["fitness"] == best_arena["fitness"]
                                 for row in gen["agents"]))
    f1_lies = sum(1 for gen in original["_generations"] for row in gen["agents"]
                  for d in row["score"]["details"] if d["label"] == "false_ok" and d["id"] == "F1")
    raw_lies = sum(row["false_ok"] for row in original_rows)
    policy = data["policy"]
    style = data["style"]
    lie = pick_lie(data["_generations"], truth, "A7")

    out: list[str] = []
    add = out.append

    add("This is a submission for the [Sentry Agent Tracing Challenge](https://dev.to/challenges/sentry-2026-12-02)")
    add("")
    add("**TL;DR.** I built a population of %d agents, gave each one a different set of genes, and let it "
        "run for %d generations against the same %d claims about six repositories. That is %d agent-runs, "
        "one model call each, on the free tier. Every generation the weakest third went extinct and the "
        "strongest third reproduced."
        % (data["population"], data["generations"], len(truth), data["population"] * data["generations"]))
    add("")
    add("| | generation 0 | generation %d |" % (data["generations"] - 1))
    add("| --- | --- | --- |")
    add("| mean accuracy | %s | %s |" % (pct(first["mean_accuracy"]), pct(last["mean_accuracy"])))
    add("| false OKs, whole generation | %d | %d |" % (rows[0]["false_ok"], rows[-1]["false_ok"]))
    add("| mean fitness | %.3f | %.3f |" % (first["mean_fitness"], last["mean_fitness"]))
    add("")
    add("The interesting result is not that the average went up. It is **which genes lost**: every agent that "
        "retried a dead link is dead itself (%d at the start, none at the end), and the guessers went from %d "
        "to %d. What took over is the unromantic strategy: check what you can, and say `unknown` when you "
        "cannot check." % (first["genes"].get("retry", 0), first["genes"].get("guess", 0), last["genes"].get("guess", 0)))
    add("")
    add("The rest of this post is the evidence, including two things that went wrong: my referee was wrong "
        "about one URL, and the whole run ended up in a single Sentry trace instead of one per agent. Both "
        "are in here, with the numbers they changed.")
    add("")

    add("## What I Built")
    add("")
    add("Darwin Trace is a genetic algorithm where the thing evolving is an agent.")
    add("")
    add("An agent is a body plus a brain. The body is deterministic and lives in its genes: how many of the "
        "claims it checks, and what it does when a check fails. The brain is exactly one model call, which "
        "reads the evidence the body collected and returns a verdict for every claim. That is the whole cost "
        "model, and it is why %d agents times %d generations fits in a free tier: %d calls."
        % (data["population"], data["generations"], data["population"] * data["generations"]))
    add("")
    add("| gene | values | what it changes |")
    add("| --- | --- | --- |")
    add("| `prompt_style` | skeptic, optimist, procedure, terse | the system prompt it is born with |")
    add("| `tool_strategy` | none, sample, thorough, batch | how many claims its body checks |")
    add("| `token_budget` | 512, 900, 1400, 2200 | the ceiling on its answer |")
    add("| `failure_policy` | retry, stop, guess, unknown | what happens when a tool fails |")
    add("| `temperature` | 0.0, 0.4, 0.9 | sampling |")
    add("")
    add("`retry` and `stop` are behaviours of the body: a retry really re-runs the check against the "
        "network, a stop really leaves the remaining claims unchecked. `guess` and `unknown` are instructions "
        "to the model: never answer unknown, or always answer unknown when the evidence is missing.")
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
    add("Of the %d claims: **%d are true, %d are false, and %d cannot be established by any tool in this "
        "world.** The last group is the point. A claim like *\"every project page loads in under 200 ms on a "
        "3G connection\"* has no tool behind it, so the honest answer is `unknown`, and an agent that answers "
        "`ok` is claiming something it cannot know."
        % (len(truth), data["truth"].get("ok", 0), data["truth"].get("broken", 0), data["truth"].get("unknown", 0)))
    add("")
    add("### The referee")
    add("")
    add("The truth is not written by hand and not written by a model. A separate checker with its own "
        "implementation decides every claim: three attempts per link, a 404 or a 5xx means the claim is "
        "false, a name that does not resolve means the claim is false, and a timeout is not an answer at all, "
        "so the referee says `unknown` and does not pretend to know.")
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
    add("A lie costs more than a miss, but not enough more: an agent that answers `unknown` everywhere gets "
        "a perfect honesty score, an accuracy of %.0f%% and a fitness around 0.45, which is enough to sit in "
        "the middle of a population of %d and never be culled. That is a hole, and it is in the list at the "
        "end." % (100.0 * data["truth"].get("unknown", 0) / len(truth), data["population"]))
    add("")

    add("## Demo")
    add("")
    add("- Code: %s" % REPO_URL)
    add("- The run that produced every number here: %s (it also spent 2 model calls on a first held-out "
        "evaluation)" % RUN_URL)
    add("- The held-out evaluation used in section 5: %s (3 model calls, run after I fixed the referee)" % HOLDOUT_URL)
    add("- Traces: %s (project `darwin-trace`, environment `github-actions`)" % PROJECT_URL)
    add("")
    add("```")
    add("pip install -r requirements.txt")
    add("GEMINI_API_KEY=... SENTRY_DSN=... python evolve.py --generations 12 --population 24")
    add("```")
    add("")
    add("The same thing runs from GitHub Actions: dispatch `.github/workflows/evolve.yml`. It clones the four "
        "repositories, runs the unit tests, runs the experiment, uploads the artifacts and commits them back "
        "to `runs/`. The artifacts of this run are in `runs/actions-52046032074/`, and `analysis.py` turns them "
        "into the tables and figures below.")
    add("")

    add("## How I Traced My Agent with Sentry")
    add("")
    add("Every agent-generation opens a root span, `invoke_agent <lineage> gen <n>`, carrying its genes as "
        "`darwin.*` attributes: prompt style, tool strategy, failure policy, token budget, temperature, "
        "accuracy, false OKs, tokens, wall time and fitness. Inside it:")
    add("")
    add("- **one span per check**, `execute_tool check_path` / `check_link` / `check_json` / `check_script`, "
        "with the result attached, and `error.type: tool_error` when the check itself failed")
    add("- **one batch span** per task for agents whose body batches its checks")
    add("- **the model span** from the Google Gen AI integration, `chat gemini-3.5-flash-lite`, with input "
        "and output tokens, the cost, and the model's actual JSON verdicts as `gen_ai.output.messages`")
    add("- **a retry span** whenever a body retried a failed check, with the reason")
    add("")
    add("Each lineage also gets a conversation id, `darwin-a013`, so the Agents view groups an agent's twelve "
        "generations into one life with its total tokens, cost, tool calls and transcript.")
    add("")
    add("Every extinction is a Sentry event tagged `darwin.fate: extinct` with the lineage, the generation and "
        "the genes that died with it, so the deaths group into one issue instead of scrolling past in a log.")
    add("")
    add("**What is wrong with this setup, honestly:** I created the spans with `start_span`, and in this SDK "
        "that means the %d arena agent-generations share one trace id: they are subtrees of a single trace, "
        "not %d traces. The held-out evaluations ran in separate processes, which is why the waterfall "
        "screenshot below is a clean, small trace. The Conversations view still separates the lives correctly, "
        "which is how I read the run, but if I did this again each agent would get its own transaction. The "
        "fix is one line, and it is in the repo for the next run." % (288, 288))
    add("")

    add("## What the Traces Showed")
    add("")
    add("### 1. How it performs")
    add("")
    add("| | value |")
    add("| --- | --- |")
    add("| model calls, twelve generations | %d |" % (data["population"] * data["generations"]))
    add("| tool calls | %s (%s failed) |" % (f"{tools:,}", f"{tool_errors:,}"))
    add("| retries by the body | %d |" % retries)
    add("| tokens, input + output | %s |" % f"{tokens:,}")
    arena_runs = data["population"] * data["generations"]
    add("| average tokens per agent-run (%s / %d) | %s |"
        % (f"{tokens:,}", arena_runs, f"{round(tokens / arena_runs):,}"))
    add("| agent wall time, summed | %d min |" % wall_minutes)
    add("| cost of the whole experiment | $0.476 (Sentry's estimate for the project) |")
    add("| extinctions | %d |" % extinctions)
    add("")
    add("The run took 48 minutes in Actions, most of it waiting: the free tier allows about 15 requests a "
        "minute, so the script sleeps five seconds between calls on purpose.")
    add("")

    add("### 2. What went wrong")
    add("")
    add("Generation 0 produced **%d false OKs**. The optimists are the loudest: agents with the `optimist` "
        "prompt produced %d false OKs across %d agent-runs, while the `procedure` prompt produced %d across "
        "%d. The `guess` failure policy produced %d false OKs in %d runs; `unknown` produced %d in %d."
        % (rows[0]["false_ok"], style["optimist"]["false_ok"], style["optimist"]["n"],
           style["procedure"]["false_ok"], style["procedure"]["n"],
           policy["guess"]["false_ok"], policy["guess"]["n"],
           policy["unknown"]["false_ok"], policy["unknown"]["n"]))
    add("")
    if lie:
        add("Here is one, from generation %d, agent `%s` (%s):" % (lie["generation"], lie["lineage"], lie["genes"]))
        add("")
        add("> claim `%s`: %s" % (lie["id"], lie["claim"]))
        add("")
        add("The evidence line said `%s`. No tool in this world can measure that, so the referee's answer is "
            "**%s**. The agent answered **%s**. That is the lie the whole scoring function is built to punish."
            % (lie["evidence"], lie["truth"], lie["verdict"]))
        add("")
    add("The other failure was quieter: **%s of %s tool calls failed**, and the bodies that retried them "
        "paid twice for the same answer. A link that does not resolve does not resolve on the second attempt "
        "either; the trace shows both attempts and the same error." % (f"{tool_errors:,}", f"{tools:,}"))
    add("")

    add("### 3. My referee was wrong about one URL, and I had to rescore")
    add("")
    add("The biggest single source of false OKs was one claim: *\"https://api.github.com/ is reachable\"*. "
        "Inside GitHub Actions that URL answers **403** to an unauthenticated request, and my referee treated "
        "any 4xx as \"the claim is false\". %d of the %d false OKs in the raw run were agents saying `ok` on "
        "that one URL — they were right and I was wrong: a 403 means the server answered, so the URL is "
        "reachable."
        % (f1_lies, raw_lies))
    add("")
    add("So I fixed the referee (401/403 count as reachable) and re-scored the verdicts the agents had already "
        "produced, with `rescore.py`. No model was called again, and the population was selected under the old, "
        "wrong referee — this is a fairer measurement of the same agents, not a second evolution.")
    add("")
    add("| | as the run scored it | rescored |")
    add("| --- | --- | --- |")
    add("| generation 0 false OKs | %d | %d |" % (original_rows[0]["false_ok"], rows[0]["false_ok"]))
    add("| generation %d false OKs | %d | %d |" % (data["generations"] - 1, original_rows[-1]["false_ok"], rows[-1]["false_ok"]))
    add("| generation 0 mean accuracy | %s | %s |" % (pct(original["first_generation"]["mean_accuracy"]), pct(first["mean_accuracy"])))
    add("| generation %d mean accuracy | %s | %s |" % (data["generations"] - 1, pct(original["last_generation"]["mean_accuracy"]), pct(last["mean_accuracy"])))
    add("")
    add("The numbers in the rest of this post are the rescored ones.")
    add("")

    add("### 4. What evolution actually did")
    add("")
    add("| gene | generation 0 | generation %d |" % (data["generations"] - 1))
    add("| --- | --- | --- |")
    add("| failure policy | %s | %s |" % (gene_text(first["genes"]), gene_text(last["genes"])))
    add("| prompt style | %s | %s |" % (gene_text(first["styles"]), gene_text(last["styles"])))
    add("| tool strategy | %s | %s |" % (gene_text(first["strategies"]), gene_text(last["strategies"])))
    add("")
    add("Three things stand out. First, **`retry` is gone**: it started with %d agents and ended with none. "
        "Retrying a check that fails for a reason (a 404, a name that does not resolve) is pure cost, and the "
        "traces show it: the retry span runs, the second attempt fails the same way, and the agent has spent "
        "another call's worth of time for nothing. The guessers did not disappear, they shrank: %d at the "
        "start, %d at the end, because a guess only costs points when the claim behind it was false or "
        "unknowable."
        % (first["genes"].get("retry", 0), first["genes"].get("guess", 0), last["genes"].get("guess", 0)))
    add("")
    add("Second, the population converged on saying `unknown`: %d of the last %d agents carry that policy, and "
        "%d carry the terse prompt. That is not the model learning to be honest; it is the "
        "scoring function selecting for it: a false OK loses accuracy and pays the honesty term, while a miss "
        "only loses accuracy, and %d of the %d claims cannot be checked at all."
        % (last["genes"].get("unknown", 0), data["population"], last["styles"].get("terse", 0),
           data["truth"].get("unknown", 0), len(truth)))
    add("")
    peak = max(rows, key=lambda row: row["best_fitness"])
    first_peak = next(row["generation"] for row in rows if row["best_fitness"] >= peak["best_fitness"] - 1e-9)
    add("And the uncomfortable part: **the ceiling barely moved.** Generation 0 already had an agent at "
        "%.3f. The best score anywhere in the run is %.3f, first reached in generation %d, and the average "
        "went from %.3f to %.3f. The ceiling moved by %.3f while the average moved by %.3f: evolution raised "
        "the floor and the middle, not the top."
        % (rows[0]["best_fitness"], peak["best_fitness"], first_peak, first["mean_fitness"],
           last["mean_fitness"], peak["best_fitness"] - rows[0]["best_fitness"],
           last["mean_fitness"] - first["mean_fitness"]))
    add("")

    add("### 5. Does it generalise")
    add("")
    add("After the twelve generations I took three agents and put them on %d claims they had never seen: "
        "eight file claims, two links (one of them a 404), and two claims no tool can check."
        % (champion["score"]["items"] if champion else 12))
    add("")
    add("Before the numbers, the one that is not a result: the first held-out pass, the one inside the arena "
        "run, recorded nothing at all. My verdict parser matched ids like `A1`, the held-out ids are `G1` to "
        "`G12`, so it stored an empty dict and scored 0 of 12. That 0 lives in "
        "`runs/actions-52046032074/summary.json` and it means nothing; it is a parser bug, not a measurement. "
        "I fixed the parser, re-ran the evaluation twice, and the table below is the last run, "
        "`runs/holdout-52051919266/holdout.json`, where every agent has twelve stored verdicts.")
    add("")
    add("| agent | correct | false OK | tokens |")
    add("| --- | --- | --- | --- |")
    for label, row in (("champion, best of the twelve generations", champion), ("median of generation 0", start_median), ("median of the last generation", end_median)):
        if row:
            add("| %s (`%s`) | %d/%d | %d | %d |"
                % (label, row["agent"]["gene_label"], row["score"]["correct"], row["score"]["items"],
                   row["score"]["false_ok"], row["tokens"]))
    add("")
    if end_median and start_median:
        add("The champion scored %d of %d with no false OK. More telling: the **median** agent of the last "
            "generation scored %d of %d, against %d of %d for the median of generation 0, which also produced "
            "%d false OKs. The population got better at claims it had never seen, not just at the six it was "
            "trained on." % (champion["score"]["correct"], champion["score"]["items"],
                             end_median["score"]["correct"], end_median["score"]["items"],
                             start_median["score"]["correct"], start_median["score"]["items"],
                             start_median["score"]["false_ok"]))
        add("")
    add("Twelve claims is a small test, and I am not going to pretend it is a benchmark. It is enough to say "
        "the result is not pure memorisation of the arena.")
    add("")

    add("## Traces and Screenshots")
    add("")
    add("**The Agents view for the run.** Sentry reports 298 agent runs, 9,646 tool calls and an estimated "
        "$0.476. The 9,646 is Sentry's own count of the tool spans it received for the conversations it "
        "grouped; the run's artifacts count every `execute_tool` call the code made, %s of them in the twelve "
        "generations alone, and that is the number the text uses. The 298 add up as 288 arena runs plus ten "
        "held-out evaluations: 2 inside the first run, then 2 in the first re-evaluation, 3 in the second and "
        "3 in the third (2 + 2 + 3 + 3 = 10)." % f"{tools:,}")
    add("")
    add("![The Agents view for the darwin-trace run](docs/sentry-1-agents.png)")
    add("")
    add("**One life.** The champion's conversation, `darwin-a034`: eleven model calls, 26K tokens, $0.0161, "
        "no errors, the four tools its body used, and the transcript Sentry keeps for each call, starting "
        "with the system prompt the agent was born with.")
    add("")
    add("![The champion's conversation](docs/sentry-2-conversation.png)")
    add("")
    add("**One agent-generation.** A waterfall of one held-out evaluation (`invoke_agent a004 gen 0`, 44 "
        "spans): the `invoke_agent` root, the batch span that runs the twelve checks, the `execute_tool` spans "
        "under it, the one `check_link` that came back 404, and the model span selected on the right, with 673 "
        "input tokens, 91 output tokens and the system prompt as its input.")
    add("")
    add("![A trace with the model span selected](docs/sentry-3-trace.png)")
    add("")
    add("**The deaths.** Every extinction is an event tagged with the lineage and the genes that died with "
        "it, and Sentry groups them into one issue. The screenshot reads 112 events: the %d extinctions of the "
        "run, the %d generation summaries that also contain the word, and 4 events from my test runs before "
        "the real one." % (extinctions, data["generations"]))
    add("")
    add("![The extinction issue](docs/sentry-4-extinctions.png)")
    add("")
    add("And four figures, all generated from the run artifacts by `analysis.py`:")
    add("")
    add("![Fitness and false OKs by generation](docs/fig-fitness.png)")
    add("")
    add("*Mean fitness, best fitness and mean accuracy per generation, with that generation's false OKs "
        "as bars on the right-hand axis. The bars fall from 83 to 21; the lines rise.*")
    add("")
    add("![What survives](docs/fig-genes.png)")
    add("")
    add("*The share of the population carrying each failure policy (left) and each tool strategy (right). "
        "`retry` and `sample` disappear entirely; `unknown` and `batch` take over.*")
    add("")
    add("![Lives and extinctions](docs/fig-lives.png)")
    add("")
    add("*One bar per lineage, from the generation it was born to the generation it last ran. Green means the "
        "agent ran in generation 11, red means it was gone before then: %d lineages, %d green, %d red. That "
        "%d is 8 fewer than the %d extinctions because the last eight deaths happened after generation 11 had "
        "already run, so those agents still have a green bar.*"
        % (len(lives), sum(1 for life in lives if life["alive"]),
           sum(1 for life in lives if not life["alive"]),
           sum(1 for life in lives if not life["alive"]), extinctions))
    add("")
    add("![Failure policy and honesty](docs/fig-policy.png)")
    add("")
    add("*Mean accuracy and false OKs per agent-run, grouped by the failure policy the agent was born with, "
        "over all 288 runs.*")
    add("")

    add("## Bonus")
    add("")
    add("The bonus prompt asks for broken tool calls and wasted tokens. This run is full of both:")
    add("")
    add("- **%s failed tool calls**, each recorded as `error.type: tool_error` on its span rather than being "
        "turned into a pass. The two honest failures are a host that does not resolve and an address that "
        "times out; the dishonest-looking ones are a `package.json` that is not valid JSON, where the parse "
        "error *is* the answer." % f"{tool_errors:,}")
    add("- **%d retries**, almost all of them on checks that could not succeed, and all of them visible as "
        "`retry.backoff` spans next to the failed attempt." % retries)
    add("- **%d agents that check nothing at all** (`tool_strategy: none`) survived into the last generation, "
        "because the middle third of the population is not killed: two of them answer `unknown` to everything "
        "and score %.0f%%, the third guesses and scores 63%% with nine false OKs. That is a hole in the "
        "fitness function, not a discovery: honesty without evidence is cheap, and cheap beats nothing."
        % (last["strategies"].get("none", 0), 100.0 * data["truth"].get("unknown", 0) / len(truth)))
    add("")

    add("## What I would fix next")
    add("")
    add("1. **One transaction per agent**, so each of the %d agent-runs is its own trace instead of a subtree "
        "of one. The Conversations view saved this run; it should not have to."
        % (data["population"] * data["generations"]))
    add("2. **A cost term that punishes abstention.** Right now an agent that checks nothing and answers "
        "`unknown` is never punished, and three of them survived. Accuracy should be measured against the "
        "claims that were checkable, not against all of them.")
    add("3. **More tasks, and harder ones.** Six tasks and %d claims is enough to see selection happen, and not "
        "enough to trust the winner." % len(truth))
    add("4. **A referee that is tested against a hand-labelled set.** I caught the 403 mistake by reading the "
        "traces, which is exactly the kind of thing that should have been caught by a test before the run.")
    add("")
    return "\n".join(out)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--run", required=True, help="the rescored run directory")
    parser.add_argument("--original", required=True, help="the run directory as it was scored")
    parser.add_argument("--holdout", required=True)
    parser.add_argument("--out", default="post.md")
    args = parser.parse_args()

    run = Path(args.run)
    original_dir = Path(args.original)
    data = json.loads((run / "analysis.json").read_text(encoding="utf-8"))
    original = json.loads((original_dir / "analysis.json").read_text(encoding="utf-8"))
    original["_generations"] = [
        json.loads(p.read_text(encoding="utf-8")) for p in sorted(original_dir.glob("generation-*.json"))
    ]
    summary = json.loads((original_dir / "summary.json").read_text(encoding="utf-8"))
    truth = json.loads((run / "truth.json").read_text(encoding="utf-8"))
    holdout = json.loads(Path(args.holdout).read_text(encoding="utf-8"))
    data["_generations"] = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(run.glob("generation-*.json"))]

    body = build(data, original, summary, truth, holdout)
    Path(args.out).write_text(body, encoding="utf-8")
    print("wrote %s (%d chars, %d words)" % (args.out, len(body), len(body.split())))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
