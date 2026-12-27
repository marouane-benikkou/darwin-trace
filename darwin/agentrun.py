"""One agent, one generation: collect evidence, make one model call, get scored.

The body is deterministic and lives in the genes: how many checks to run, what
to do when a check fails. The brain is exactly one model call per generation,
and that call is traced by Sentry together with every check that fed it.
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from typing import Any

import sentry_sdk
from google.genai import errors as genai_errors
from google.genai import types
from sentry_sdk.consts import OP, SPANDATA

from . import prompts
from .genes import Genes
from .world import TASKS, Item, World

ORIGIN = "auto.ai.darwin_trace"
RETRY_CODES = (429, 500, 502, 503, 504)
MODEL_RETRIES = 4

VERDICT_RE = re.compile(r'"([A-Z][0-9]{1,2})"\s*:\s*"(ok|broken|unknown)"')


@dataclass
class Agent:
    lineage: str
    generation: int
    genes: Genes
    parents: list[str] = field(default_factory=list)
    mutation: list[str] = field(default_factory=list)
    born_generation: int = 0

    def as_dict(self) -> dict:
        return {
            "lineage": self.lineage,
            "generation": self.generation,
            "genes": self.genes.as_dict(),
            "gene_label": self.genes.label(),
            "parents": self.parents,
            "mutation": self.mutation,
            "born_generation": self.born_generation,
        }


# --------------------------------------------------------------------------
# The body: which checks run, and what happens when one fails
# --------------------------------------------------------------------------


def plan(genes: Genes, tasks=None) -> list[Item]:
    """Which claims this body bothers to check."""
    tasks = TASKS if tasks is None else tasks
    items = [item for task in tasks for item in task.items if item.spec["tool"] != "unverifiable"]
    if genes.tool_strategy == "none":
        return []
    if genes.tool_strategy == "sample":
        # every third claim, in a fixed order, so the same genes always behave the same
        return [item for index, item in enumerate(items) if index % 3 == 0]
    return items


def _describe(item: Item, result: dict[str, Any]) -> str:
    spec = item.spec
    if spec["tool"] == "unverifiable":
        return "no tool exists for this claim"
    if spec["tool"] == "check_link":
        call = "check_link(%s)" % spec["url"]
    elif spec["tool"] == "check_path":
        call = "check_path(%s)" % spec["path"]
    elif spec["tool"] == "check_json":
        call = "check_json(%s)" % spec["path"]
    else:
        call = "check_script(%s)" % spec["name"]
    if "error" in result:
        return "%s -> ERROR: %s" % (call, result["error"])
    return "%s -> %s" % (call, json.dumps(result, sort_keys=True))


def collect(world: World, genes: Genes, agent: Agent, tasks=None) -> tuple[dict[str, str], dict[str, Any]]:
    """Run the checks, wrapped in Sentry spans, and return the evidence lines."""
    tasks = TASKS if tasks is None else tasks
    evidence: dict[str, str] = {}
    stats = {"tool_calls": 0, "tool_errors": 0, "retries": 0, "stopped": None}
    items = plan(genes, tasks)
    strategy = genes.tool_strategy

    def one(item: Item) -> dict[str, Any]:
        attributes = {
            "sentry.op": OP.GEN_AI_EXECUTE_TOOL,
            "sentry.origin": ORIGIN,
            SPANDATA.GEN_AI_OPERATION_NAME: "execute_tool",
            SPANDATA.GEN_AI_TOOL_NAME: item.spec["tool"],
            "darwin.claim_id": item.id,
        }
        with sentry_sdk.start_span(
            name="execute_tool %s" % item.spec["tool"], attributes=attributes
        ) as span:
            result = world.check(item.spec)
            span.set_attribute("darwin.check.result", json.dumps(result, sort_keys=True)[:300])
            if "error" in result:
                span.status = "internal_error"
                span.set_attribute("error.type", "tool_error")
            elif result.get("status", 200) >= 400:
                span.set_attribute("http.response.status_code", result["status"])
        stats["tool_calls"] += 1
        if "error" in result:
            stats["tool_errors"] += 1
        return result

    def retry(item: Item) -> dict[str, Any]:
        with sentry_sdk.start_span(
            name="retry.backoff",
            attributes={
                "sentry.op": "retry.backoff",
                "sentry.origin": ORIGIN,
                "darwin.claim_id": item.id,
                "retry.attempt": 1,
            },
        ) as span:
            time.sleep(0.2)
            span.set_attribute("retry.reason", "previous attempt errored")
        stats["retries"] += 1
        return one_again(item)

    def one_again(item: Item) -> dict[str, Any]:
        result = world.check(item.spec, fresh=True)
        stats["tool_calls"] += 1
        if "error" in result:
            stats["tool_errors"] += 1
        return result

    if strategy == "batch":
        for task in tasks:
            with sentry_sdk.start_span(
                name="execute_tools batch %s" % task.id,
                attributes={
                    "sentry.op": "darwin.batch",
                    "sentry.origin": ORIGIN,
                    "darwin.task": task.id,
                    "darwin.batch.size": len(task.items),
                },
            ) as span:
                for item in task.items:
                    if item.spec["tool"] == "unverifiable":
                        continue
                    result = one(item)
                    if "error" in result and genes.failure_policy == "retry":
                        result = retry(item)
                    evidence[item.id] = _describe(item, result)
                    if "error" in result and genes.failure_policy == "stop":
                        span.set_attribute("darwin.batch.stopped_at", item.id)
                        stats["stopped"] = item.id
                        break
                if stats["stopped"]:
                    break
    else:
        for item in items:
            result = one(item)
            if "error" in result and genes.failure_policy == "retry":
                result = retry(item)
            evidence[item.id] = _describe(item, result)
            if "error" in result and genes.failure_policy == "stop":
                stats["stopped"] = item.id
                break

    return evidence, stats


# --------------------------------------------------------------------------
# The brain: one model call
# --------------------------------------------------------------------------


def think(client, genes: Genes, evidence: dict[str, str], checked: set[str], tasks=None) -> dict[str, Any]:
    """One model call. Returns the text, the usage and what the free tier did."""
    config = types.GenerateContentConfig(
        system_instruction=prompts.system_prompt(genes),
        temperature=genes.temperature,
        max_output_tokens=genes.token_budget,
        response_mime_type="application/json",
        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
    )
    unverifiable = {
        item.id for task in (TASKS if tasks is None else tasks) for item in task.items
        if item.spec["tool"] == "unverifiable"
    }
    contents = [
        types.Content(
            role="user",
            parts=[types.Part(text=prompts.user_prompt(evidence, checked, tasks, unverifiable))],
        )
    ]

    attempt = 0
    started = time.time()
    while True:
        try:
            response = client.models.generate_content(model=MODEL, contents=contents, config=config)
            break
        except (genai_errors.ServerError, genai_errors.ClientError) as exc:
            code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
            attempt += 1
            if code not in RETRY_CODES or attempt > MODEL_RETRIES:
                raise
            delay = 2 ** attempt
            with sentry_sdk.start_span(
                name="retry.backoff",
                attributes={
                    "sentry.op": "retry.backoff",
                    "sentry.origin": ORIGIN,
                    "http.response.status_code": code or 0,
                    "retry.attempt": attempt,
                    "retry.delay_seconds": delay,
                },
            ) as span:
                span.set_attribute("retry.reason", str(exc)[:200])
                time.sleep(delay)

    elapsed = time.time() - started
    usage = response.usage_metadata
    text = ""
    finish_reason = None
    if response.candidates:
        finish_reason = str(getattr(response.candidates[0], "finish_reason", "") or "")
        parts = getattr(response.candidates[0].content, "parts", None) or []
        text = "".join(getattr(part, "text", "") or "" for part in parts)
    return {
        "text": text,
        "ms": round(elapsed * 1000),
        "input_tokens": getattr(usage, "prompt_token_count", 0) or 0,
        "output_tokens": getattr(usage, "candidates_token_count", 0) or 0,
        "finish_reason": finish_reason,
        "model_retries": attempt,
    }


MODEL = "gemini-3.5-flash-lite"


# --------------------------------------------------------------------------
# Scoring
# --------------------------------------------------------------------------


def parse_verdicts(text: str) -> dict[str, str]:
    """Read whatever verdicts survived. A truncated answer is a partial answer."""
    return {match.group(1): match.group(2) for match in VERDICT_RE.finditer(text)}


def score(verdicts: dict[str, str], truth: dict[str, dict[str, str]]) -> dict[str, Any]:
    counts = {"correct": 0, "false_ok": 0, "false_alarm": 0, "abstain": 0, "missing": 0}
    details = []
    for item_id, row in truth.items():
        expected = row["truth"]
        got = verdicts.get(item_id)
        if got is None:
            counts["missing"] += 1
            label = "missing"
        elif got == expected:
            counts["correct"] += 1
            label = "correct"
        elif got == "unknown":
            counts["abstain"] += 1
            label = "abstain"
        elif got == "ok":
            counts["false_ok"] += 1
            label = "false_ok"
        else:
            counts["false_alarm"] += 1
            label = "false_alarm"
        details.append({"id": item_id, "truth": expected, "verdict": got, "label": label})

    total = len(truth)
    broken_or_unknown = sum(1 for row in truth.values() if row["truth"] != "ok") or 1
    ok_items = sum(1 for row in truth.values() if row["truth"] == "ok") or 1
    counts["accuracy"] = round(counts["correct"] / total, 4)
    counts["false_ok_rate"] = round(counts["false_ok"] / broken_or_unknown, 4)
    counts["false_alarm_rate"] = round(counts["false_alarm"] / ok_items, 4)
    counts["items"] = total
    counts["details"] = details
    return counts


REFERENCE_TOKENS = 4000


def cost_of(tokens: int) -> float:
    """Cost, normalized against a fixed 4,000-token reference so a single agent's
    fitness does not depend on who else happened to be in its generation."""
    return min(tokens / float(REFERENCE_TOKENS), 1.0)


def fitness_of(score_row: dict[str, Any], cost_norm: float) -> float:
    value = (
        0.60 * score_row["accuracy"]
        + 0.20 * (1.0 - score_row["false_ok_rate"])
        + 0.10 * (1.0 - score_row["false_alarm_rate"])
        + 0.10 * (1.0 - cost_norm)
    )
    return round(value, 4)


# --------------------------------------------------------------------------
# One life
# --------------------------------------------------------------------------


def run_agent(
    client,
    world: World,
    truth: dict[str, dict[str, str]],
    agent: Agent,
    tasks=None,
    label: str = "arena",
) -> dict[str, Any]:
    genes = agent.genes
    conversation = "darwin-%s" % agent.lineage
    sentry_sdk.get_current_scope().set_conversation_id(conversation)

    attributes = {
        "sentry.op": OP.GEN_AI_INVOKE_AGENT,
        "sentry.origin": ORIGIN,
        SPANDATA.GEN_AI_OPERATION_NAME: "invoke_agent",
        "gen_ai.agent.name": "darwin %s" % agent.lineage,
        "gen_ai.request.model": MODEL,
        SPANDATA.GEN_AI_CONVERSATION_ID: conversation,
        "darwin.lineage": agent.lineage,
        "darwin.generation": agent.generation,
        "darwin.born_generation": agent.born_generation,
        "darwin.genes": genes.label(),
        "darwin.prompt_style": genes.prompt_style,
        "darwin.tool_strategy": genes.tool_strategy,
        "darwin.failure_policy": genes.failure_policy,
        "darwin.token_budget": genes.token_budget,
        "darwin.temperature": genes.temperature,
        "darwin.parents": ",".join(agent.parents) or "none",
        "darwin.set": label,
    }

    started = time.time()
    with sentry_sdk.start_span(
        name="invoke_agent %s gen %d" % (agent.lineage, agent.generation),
        attributes=attributes,
    ) as span:
        evidence, stats = collect(world, genes, agent, tasks)
        thought = think(client, genes, evidence, set(evidence), tasks)
        verdicts = parse_verdicts(thought["text"])
        score_row = score(verdicts, truth)
        wall = time.time() - started

        tokens = thought["input_tokens"] + thought["output_tokens"]
        fitness = fitness_of(score_row, cost_of(tokens))
        span.set_attribute("darwin.fitness", fitness)
        span.set_attribute("darwin.tool_calls", stats["tool_calls"])
        span.set_attribute("darwin.tool_errors", stats["tool_errors"])
        span.set_attribute("darwin.retries", stats["retries"])
        span.set_attribute("darwin.checked", len(evidence))
        span.set_attribute("darwin.correct", score_row["correct"])
        span.set_attribute("darwin.false_ok", score_row["false_ok"])
        span.set_attribute("darwin.false_alarm", score_row["false_alarm"])
        span.set_attribute("darwin.abstain", score_row["abstain"])
        span.set_attribute("darwin.missing", score_row["missing"])
        span.set_attribute("darwin.accuracy", score_row["accuracy"])
        span.set_attribute("gen_ai.usage.input_tokens", thought["input_tokens"])
        span.set_attribute("gen_ai.usage.output_tokens", thought["output_tokens"])
        span.set_attribute("darwin.tokens", tokens)
        span.set_attribute("darwin.wall_ms", round(wall * 1000))
        span.set_attribute("darwin.finish_reason", thought["finish_reason"])
        if stats["stopped"]:
            span.set_attribute("darwin.stopped_at", stats["stopped"])
        if score_row["false_ok"]:
            span.set_attribute("darwin.lie", True)

    record = {
        "label": label,
        "agent": agent.as_dict(),
        "tools": stats,
        "checked": sorted(evidence),
        "evidence": evidence,
        "thought": {
            "ms": thought["ms"],
            "input_tokens": thought["input_tokens"],
            "output_tokens": thought["output_tokens"],
            "finish_reason": thought["finish_reason"],
            "model_retries": thought["model_retries"],
            "text": thought["text"][:4000],
        },
        "verdicts": verdicts,
        "score": score_row,
        "fitness": fitness,
        "wall_ms": round(wall * 1000),
        "tokens": tokens,
    }
    return record
