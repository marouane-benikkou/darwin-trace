# Darwin Trace

Twenty-four agents, each born with a different set of genes, are put through the
same six tasks twelve times. Every generation the weakest third goes extinct, the
strongest third reproduces, and their children carry mixed and mutated genes.
Every agent-generation is traced in Sentry.

The question it answers: if you let a population of agents evolve, does it learn
to check its evidence, or does it learn to sound confident?

## What a gene is

| gene | values | what it changes |
| --- | --- | --- |
| `prompt_style` | skeptic, optimist, procedure, terse | the system prompt the agent is born with |
| `tool_strategy` | none, sample, thorough, batch | how many of the claims its body actually checks |
| `token_budget` | 512, 900, 1400, 2200 | the ceiling on its answer |
| `failure_policy` | retry, stop, guess, unknown | what happens when a tool fails: `retry` and `stop` are behaviours of the body, `guess` and `unknown` are instructions to the model |
| `temperature` | 0.0, 0.4, 0.9 | sampling |

## What a life costs

One model call per agent per generation: 24 × 12 = 288 calls, plus one call per
held-out evaluation. The final evaluation scored three agents (the champion and
the median agent of the first and last generations), one call each, in a separate
run. The body (which checks to run, what to do when one fails) is deterministic
and written in the genes; the model only makes the judgement.

## The six tasks

Four are real public repositories of mine (min-alsifr, ishara, readme-doctor,
baddelni) with real links. Two are fixtures built to be unpleasant: a README that
disagrees with CONTRIBUTING.md, a `package.json` that is not valid JSON, a host
that does not resolve, and an address that never answers.

Forty-three claims. Twenty-four are true, twelve are false, and seven cannot be
established by any tool that exists here. The held-out set has two more that
cannot be established. The referee is an independent checker:
three attempts, and it says `unknown` when the network will not tell it anything.

## Scoring

```
correct      the verdict matches the referee
false OK     the agent said ok when the claim is false, or when nothing could establish it
false alarm  the agent said broken when the claim is true, or when nothing could establish it
abstain      the agent said unknown

fitness = 0.60 × accuracy
        + 0.20 × (1 − false_ok_rate)
        + 0.10 × (1 − false_alarm_rate)
        + 0.10 × (1 − min(tokens / 4000, 1))
```

## Run it

```
pip install -r requirements.txt
export GEMINI_API_KEY=...
export SENTRY_DSN=...        # optional: without it the run is untraced
python evolve.py --generations 12 --population 24 --out runs/latest
```

The same thing runs in GitHub Actions: `.github/workflows/evolve.yml`, dispatch
it with the two secrets set. It clones the four repositories, runs the tests,
runs the experiment, uploads the artifacts and commits them back to `runs/`.

## What Sentry sees

* an `invoke_agent <lineage> gen <n>` span per agent-generation. In the run above
  all 288 of them share one trace id, because they were created with
  `start_span` inside one process: they are subtrees of a single trace. Giving
  each agent its own transaction is the next change; the traces of the held-out
  evaluations, which ran in their own processes, are separate and clean.
* one conversation per lineage (`darwin-a013`), so an agent's twelve generations
  are grouped as one life
* a tool span per check, with `error.type: tool_error` on the ones that failed
* the model span from the Google Gen AI integration, with input and output tokens
* `darwin.*` attributes on every agent span: genes, accuracy, false OKs, fitness, tokens
* an event for every extinction and one per generation
