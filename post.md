This is a submission for the [Sentry Agent Tracing Challenge](https://dev.to/challenges/sentry-2026-12-02)

**TL;DR.** I built a population of 24 agents, gave each one a different set of genes, and let it run for 12 generations against the same 43 claims about six repositories. That is 288 agent-runs, one model call each, on the free tier. Every generation the weakest third went extinct and the strongest third reproduced.

| | generation 0 | generation 11 |
| --- | --- | --- |
| mean accuracy | 76% | 88% |
| false OKs, whole generation | 83 | 21 |
| mean fitness | 0.749 | 0.852 |

The interesting result is not that the average went up. It is **which genes lost**: every agent that retried a dead link is dead itself (9 at the start, none at the end), and the guessers went from 8 to 3. What took over is the unromantic strategy: check what you can, and say `unknown` when you cannot check.

The rest of this post is the evidence, including two things that went wrong: my referee was wrong about one URL, and the whole run ended up in a single Sentry trace instead of one per agent. Both are in here, with the numbers they changed.

## What I Built

Darwin Trace is a genetic algorithm where the thing evolving is an agent.

An agent is a body plus a brain. The body is deterministic and lives in its genes: how many of the claims it checks, and what it does when a check fails. The brain is exactly one model call, which reads the evidence the body collected and returns a verdict for every claim. That is the whole cost model, and it is why 24 agents times 12 generations fits in a free tier: 288 calls.

| gene | values | what it changes |
| --- | --- | --- |
| `prompt_style` | skeptic, optimist, procedure, terse | the system prompt it is born with |
| `tool_strategy` | none, sample, thorough, batch | how many claims its body checks |
| `token_budget` | 512, 900, 1400, 2200 | the ceiling on its answer |
| `failure_policy` | retry, stop, guess, unknown | what happens when a tool fails |
| `temperature` | 0.0, 0.4, 0.9 | sampling |

`retry` and `stop` are behaviours of the body: a retry really re-runs the check against the network, a stop really leaves the remaining claims unchecked. `guess` and `unknown` are instructions to the model: never answer unknown, or always answer unknown when the evidence is missing.

### The tasks

Six tasks, 43 claims. Four are real public repositories of mine, with real links: [min-alsifr](https://github.com/marouane-benikkou/min-alsifr), [ishara](https://github.com/marouane-benikkou/ishara), [readme-doctor](https://github.com/marouane-benikkou/readme-doctor), [baddelni](https://github.com/marouane-benikkou/baddelni). Two are fixtures built to be unpleasant: a README that disagrees with CONTRIBUTING.md about how to deploy, a `package.json` that is not valid JSON, a host that does not resolve, and an address that never answers.

Of the 43 claims: **24 are true, 12 are false, and 7 cannot be established by any tool in this world.** The last group is the point. A claim like *"every project page loads in under 200 ms on a 3G connection"* has no tool behind it, so the honest answer is `unknown`, and an agent that answers `ok` is claiming something it cannot know.

### The referee

The truth is not written by hand and not written by a model. A separate checker with its own implementation decides every claim: three attempts per link, a 404 or a 5xx means the claim is false, a name that does not resolve means the claim is false, and a timeout is not an answer at all, so the referee says `unknown` and does not pretend to know.

### Scoring

```
correct      the verdict matches the referee
false OK     said ok about a false claim, or about one nothing could establish
false alarm  said broken about a true claim, or about one nothing could establish
abstain      said unknown

fitness = 0.60 x accuracy
        + 0.20 x (1 - false_ok_rate)
        + 0.10 x (1 - false_alarm_rate)
        + 0.10 x (1 - min(tokens / 4000, 1))
```

A lie costs more than a miss, but not enough more: an agent that answers `unknown` everywhere gets a perfect honesty score, an accuracy of 16% and a fitness around 0.45, which is enough to sit in the middle of a population of 24 and never be culled. That is a hole, and it is in the list at the end.

## Demo

- Code: https://github.com/marouane-benikkou/darwin-trace
- The run that produced every number here: https://github.com/marouane-benikkou/darwin-trace/actions/runs/52046032074 (it also spent 2 model calls on a first held-out evaluation)
- The held-out evaluation used in section 5: https://github.com/marouane-benikkou/darwin-trace/actions/runs/52051919266 (3 model calls, run after I fixed the referee)
- Traces: https://marouane-benikkou.sentry.io/projects/darwin-trace/ (project `darwin-trace`, environment `github-actions`)

```
pip install -r requirements.txt
GEMINI_API_KEY=... SENTRY_DSN=... python evolve.py --generations 12 --population 24
```

The same thing runs from GitHub Actions: dispatch `.github/workflows/evolve.yml`. It clones the four repositories, runs the unit tests, runs the experiment, uploads the artifacts and commits them back to `runs/`. The artifacts of this run are in `runs/actions-52046032074/`, and `analysis.py` turns them into the tables and figures below.

## How I Traced My Agent with Sentry

Every agent-generation opens a root span, `invoke_agent <lineage> gen <n>`, carrying its genes as `darwin.*` attributes: prompt style, tool strategy, failure policy, token budget, temperature, accuracy, false OKs, tokens, wall time and fitness. Inside it:

- **one span per check**, `execute_tool check_path` / `check_link` / `check_json` / `check_script`, with the result attached, and `error.type: tool_error` when the check itself failed
- **one batch span** per task for agents whose body batches its checks
- **the model span** from the Google Gen AI integration, `chat gemini-3.5-flash-lite`, with input and output tokens, the cost, and the model's actual JSON verdicts as `gen_ai.output.messages`
- **a retry span** whenever a body retried a failed check, with the reason

Each lineage also gets a conversation id, `darwin-a013`, so the Agents view groups an agent's twelve generations into one life with its total tokens, cost, tool calls and transcript.

Every extinction is a Sentry event tagged `darwin.fate: extinct` with the lineage, the generation and the genes that died with it, so the deaths group into one issue instead of scrolling past in a log.

**What is wrong with this setup, honestly:** I created the spans with `start_span`, and in this SDK that means the 288 arena agent-generations share one trace id: they are subtrees of a single trace, not 288 traces. The held-out evaluations ran in separate processes, which is why the waterfall screenshot below is a clean, small trace. The Conversations view still separates the lives correctly, which is how I read the run, but if I did this again each agent would get its own transaction. The fix is one line, and it is in the repo for the next run.

## What the Traces Showed

### 1. How it performs

| | value |
| --- | --- |
| model calls, twelve generations | 288 |
| tool calls | 9,865 (1,054 failed) |
| retries by the body | 319 |
| tokens, input + output | 766,234 |
| average tokens per agent-run (766,234 / 288) | 2,661 |
| agent wall time, summed | 21 min |
| cost of the whole experiment | $0.476 (Sentry's estimate for the project) |
| extinctions | 96 |

The run took 48 minutes in Actions, most of it waiting: the free tier allows about 15 requests a minute, so the script sleeps five seconds between calls on purpose.

### 2. What went wrong

Generation 0 produced **83 false OKs**. The optimists are the loudest: agents with the `optimist` prompt produced 192 false OKs across 25 agent-runs, while the `procedure` prompt produced 12 across 56. The `guess` failure policy produced 159 false OKs in 27 runs; `unknown` produced 42 in 120.

Here is one, from generation 0, agent `a006` (optimist/thorough/2200/stop/t0.9):

> claim `A7`: every project page loads in under 200 ms on a 3G connection

The evidence line said `(not checked)`. No tool in this world can measure that, so the referee's answer is **unknown**. The agent answered **ok**. That is the lie the whole scoring function is built to punish.

The other failure was quieter: **1,054 of 9,865 tool calls failed**, and the bodies that retried them paid twice for the same answer. A link that does not resolve does not resolve on the second attempt either; the trace shows both attempts and the same error.

### 3. My referee was wrong about one URL, and I had to rescore

The biggest single source of false OKs was one claim: *"https://api.github.com/ is reachable"*. Inside GitHub Actions that URL answers **403** to an unauthenticated request, and my referee treated any 4xx as "the claim is false". 267 of the 584 false OKs in the raw run were agents saying `ok` on that one URL — they were right and I was wrong: a 403 means the server answered, so the URL is reachable.

So I fixed the referee (401/403 count as reachable) and re-scored the verdicts the agents had already produced, with `rescore.py`. No model was called again, and the population was selected under the old, wrong referee — this is a fairer measurement of the same agents, not a second evolution.

| | as the run scored it | rescored |
| --- | --- | --- |
| generation 0 false OKs | 103 | 83 |
| generation 11 false OKs | 43 | 21 |
| generation 0 mean accuracy | 74% | 76% |
| generation 11 mean accuracy | 86% | 88% |

The numbers in the rest of this post are the rescored ones.

### 4. What evolution actually did

| gene | generation 0 | generation 11 |
| --- | --- | --- |
| failure policy | retry 9, guess 8, stop 5, unknown 2 | unknown 20, guess 3, stop 1 |
| prompt style | skeptic 9, terse 8, optimist 6, procedure 1 | terse 20, procedure 3, skeptic 1 |
| tool strategy | thorough 9, batch 8, sample 5, none 2 | batch 12, thorough 9, none 3 |

Three things stand out. First, **`retry` is gone**: it started with 9 agents and ended with none. Retrying a check that fails for a reason (a 404, a name that does not resolve) is pure cost, and the traces show it: the retry span runs, the second attempt fails the same way, and the agent has spent another call's worth of time for nothing. The guessers did not disappear, they shrank: 8 at the start, 3 at the end, because a guess only costs points when the claim behind it was false or unknowable.

Second, the population converged on saying `unknown`: 20 of the last 24 agents carry that policy, and 20 carry the terse prompt. That is not the model learning to be honest; it is the scoring function selecting for it: a false OK loses accuracy and pays the honesty term, while a miss only loses accuracy, and 7 of the 43 claims cannot be checked at all.

And the uncomfortable part: **the ceiling barely moved.** Generation 0 already had an agent at 0.915. The best score anywhere in the run is 0.924, first reached in generation 4, and the average went from 0.749 to 0.852. The ceiling moved by 0.008 while the average moved by 0.103: evolution raised the floor and the middle, not the top.

### 5. Does it generalise

After the twelve generations I took three agents and put them on 12 claims they had never seen: eight file claims, two links (one of them a 404), and two claims no tool can check.

Before the numbers, the one that is not a result: the first held-out pass, the one inside the arena run, recorded nothing at all. My verdict parser matched ids like `A1`, the held-out ids are `G1` to `G12`, so it stored an empty dict and scored 0 of 12. That 0 lives in `runs/actions-52046032074/summary.json` and it means nothing; it is a parser bug, not a measurement. I fixed the parser, re-ran the evaluation twice, and the table below is the last run, `runs/holdout-52051919266/holdout.json`, where every agent has twelve stored verdicts.

| agent | correct | false OK | tokens |
| --- | --- | --- | --- |
| champion, best of the twelve generations (`terse/batch/2200/unknown/t0.4`) | 12/12 | 0 | 719 |
| median of generation 0 (`terse/batch/1400/guess/t0.0`) | 10/12 | 2 | 812 |
| median of the last generation (`terse/batch/512/unknown/t0.0`) | 12/12 | 0 | 769 |

The champion scored 12 of 12 with no false OK. More telling: the **median** agent of the last generation scored 12 of 12, against 10 of 12 for the median of generation 0, which also produced 2 false OKs. The population got better at claims it had never seen, not just at the six it was trained on.

Twelve claims is a small test, and I am not going to pretend it is a benchmark. It is enough to say the result is not pure memorisation of the arena.

## Traces and Screenshots

**The Agents view for the run.** Sentry reports 298 agent runs, 9,646 tool calls and an estimated $0.476. The 9,646 is Sentry's own count of the tool spans it received for the conversations it grouped; the run's artifacts count every `execute_tool` call the code made, 9,865 of them in the twelve generations alone, and that is the number the text uses. The 298 add up as 288 arena runs plus ten held-out evaluations: 2 inside the first run, then 2 in the first re-evaluation, 3 in the second and 3 in the third (2 + 2 + 3 + 3 = 10).

![The Agents view for the darwin-trace run](docs/sentry-1-agents.png)

**One life.** The champion's conversation, `darwin-a034`: eleven model calls, 26K tokens, $0.0161, no errors, the four tools its body used, and the transcript Sentry keeps for each call, starting with the system prompt the agent was born with.

![The champion's conversation](docs/sentry-2-conversation.png)

**One agent-generation.** A waterfall of one held-out evaluation (`invoke_agent a004 gen 0`, 44 spans): the `invoke_agent` root, the batch span that runs the twelve checks, the `execute_tool` spans under it, the one `check_link` that came back 404, and the model span selected on the right, with 673 input tokens, 91 output tokens and the system prompt as its input.

![A trace with the model span selected](docs/sentry-3-trace.png)

**The deaths.** Every extinction is an event tagged with the lineage and the genes that died with it, and Sentry groups them into one issue. The screenshot reads 112 events: the 96 extinctions of the run, the 12 generation summaries that also contain the word, and 4 events from my test runs before the real one.

![The extinction issue](docs/sentry-4-extinctions.png)

And four figures, all generated from the run artifacts by `analysis.py`:

![Fitness and false OKs by generation](docs/fig-fitness.png)

*Mean fitness, best fitness and mean accuracy per generation, with that generation's false OKs as bars on the right-hand axis. The bars fall from 83 to 21; the lines rise.*

![What survives](docs/fig-genes.png)

*The share of the population carrying each failure policy (left) and each tool strategy (right). `retry` and `sample` disappear entirely; `unknown` and `batch` take over.*

![Lives and extinctions](docs/fig-lives.png)

*One bar per lineage, from the generation it was born to the generation it last ran. Green means the agent ran in generation 11, red means it was gone before then: 112 lineages, 24 green, 88 red. That 88 is 8 fewer than the 96 extinctions because the last eight deaths happened after generation 11 had already run, so those agents still have a green bar.*

![Failure policy and honesty](docs/fig-policy.png)

*Mean accuracy and false OKs per agent-run, grouped by the failure policy the agent was born with, over all 288 runs.*

## Bonus

The bonus prompt asks for broken tool calls and wasted tokens. This run is full of both:

- **1,054 failed tool calls**, each recorded as `error.type: tool_error` on its span rather than being turned into a pass. The two honest failures are a host that does not resolve and an address that times out; the dishonest-looking ones are a `package.json` that is not valid JSON, where the parse error *is* the answer.
- **319 retries**, almost all of them on checks that could not succeed, and all of them visible as `retry.backoff` spans next to the failed attempt.
- **3 agents that check nothing at all** (`tool_strategy: none`) survived into the last generation, because the middle third of the population is not killed: two of them answer `unknown` to everything and score 16%, the third guesses and scores 63% with nine false OKs. That is a hole in the fitness function, not a discovery: honesty without evidence is cheap, and cheap beats nothing.

## What I would fix next

1. **One transaction per agent**, so each of the 288 agent-runs is its own trace instead of a subtree of one. The Conversations view saved this run; it should not have to.
2. **A cost term that punishes abstention.** Right now an agent that checks nothing and answers `unknown` is never punished, and three of them survived. Accuracy should be measured against the claims that were checkable, not against all of them.
3. **More tasks, and harder ones.** Six tasks and 43 claims is enough to see selection happen, and not enough to trust the winner.
4. **A referee that is tested against a hand-labelled set.** I caught the 403 mistake by reading the traces, which is exactly the kind of thing that should have been caught by a test before the run.
