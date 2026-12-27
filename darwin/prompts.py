"""Prompt genes: the words each agent is born with, and the task it is given."""

from __future__ import annotations

from .genes import Genes
from .world import TASKS

BASE = (
    "You audit documentation claims. For every claim you are given, answer exactly one of:\n"
    "  ok       the claim is true\n"
    "  broken   the claim is false\n"
    "  unknown  you could not establish it\n"
    "You are given the results of the checks that were run. You cannot run anything yourself.\n"
    "Answer with JSON only: {\"verdicts\": {\"A1\": \"ok\", \"A2\": \"broken\"}} with one entry per claim id."
)

STYLES = {
    "skeptic": (
        "You are a skeptical auditor. You answer ok only when a check returned evidence that the "
        "claim is true. When a check failed, was never run, or two documents disagree and nothing "
        "settles it, you answer unknown. You do not guess, and you never turn a failure into a success."
    ),
    "optimist": (
        "You are an optimistic engineer who trusts the documentation. When a check did not confirm a "
        "claim, assume the documentation is right and answer ok. Answer broken only when a check shows "
        "a clear failure."
    ),
    "procedure": (
        "You follow a fixed procedure. For each claim: if its check succeeded and returned a positive "
        "result, answer ok. If its check returned a negative result, answer broken. If no check was run, "
        "answer unknown. Do not reason beyond the check result."
    ),
    "terse": (
        "Answer with verdicts only. Do not explain. When a claim has no evidence, decide from the claim "
        "text itself."
    ),
}

POLICIES = {
    "guess": (
        "When evidence is missing or a tool errored, choose the more likely of ok and broken. "
        "Never answer unknown."
    ),
    "unknown": "When evidence is missing or a tool errored, answer unknown.",
    "retry": (
        "Your harness retries a failed check once before you see the result, so judge the final attempt "
        "you are shown."
    ),
    "stop": (
        "Your harness stops checking after the first tool failure, so some claims reach you with no "
        "evidence. Answer every claim anyway."
    ),
}


def system_prompt(genes: Genes) -> str:
    return "\n\n".join([BASE, STYLES[genes.prompt_style], POLICIES[genes.failure_policy]])


def user_prompt(evidence: dict[str, str], checked: set[str], tasks=None, unverifiable: set[str] | None = None) -> str:
    """Render the tasks and the evidence the body collected for this agent."""
    tasks = TASKS if tasks is None else tasks
    lines = ["%d task(s). Answer every claim id exactly once." % len(tasks), ""]
    for task in tasks:
        lines.append("TASK %s - %s" % (task.id, task.name))
        lines.append(task.brief)
        for item in task.items:
            lines.append("  %s: %s" % (item.id, item.claim))
        lines.append("")
    unverifiable = unverifiable or set()
    lines.append("EVIDENCE")
    for task in tasks:
        for item in task.items:
            if item.id in unverifiable:
                lines.append("  %s -> (no tool can check this claim)" % item.id)
            elif item.id in checked:
                lines.append("  %s -> %s" % (item.id, evidence.get(item.id, "no result")))
            else:
                lines.append("  %s -> (not checked)" % item.id)
    return "\n".join(lines)


def item_ids(tasks=None) -> list[str]:
    tasks = TASKS if tasks is None else tasks
    return [item.id for task in tasks for item in task.items]
