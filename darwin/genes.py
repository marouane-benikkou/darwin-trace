"""Genes: the part of an agent that is inherited, mixed and mutated."""

from __future__ import annotations

import random
from dataclasses import asdict, dataclass

PROMPT_STYLES = ("skeptic", "optimist", "procedure", "terse")
TOOL_STRATEGIES = ("none", "sample", "thorough", "batch")
TOKEN_BUDGETS = (512, 900, 1400, 2200)
FAILURE_POLICIES = ("retry", "stop", "guess", "unknown")
TEMPERATURES = (0.0, 0.4, 0.9)

SPACE = {
    "prompt_style": PROMPT_STYLES,
    "tool_strategy": TOOL_STRATEGIES,
    "token_budget": TOKEN_BUDGETS,
    "failure_policy": FAILURE_POLICIES,
    "temperature": TEMPERATURES,
}


@dataclass(frozen=True)
class Genes:
    prompt_style: str
    tool_strategy: str
    token_budget: int
    failure_policy: str
    temperature: float

    def as_dict(self) -> dict:
        return asdict(self)

    @staticmethod
    def from_dict(data: dict) -> "Genes":
        return Genes(
            prompt_style=data["prompt_style"],
            tool_strategy=data["tool_strategy"],
            token_budget=int(data["token_budget"]),
            failure_policy=data["failure_policy"],
            temperature=float(data["temperature"]),
        )

    def label(self) -> str:
        return "%s/%s/%d/%s/t%.1f" % (
            self.prompt_style,
            self.tool_strategy,
            self.token_budget,
            self.failure_policy,
            self.temperature,
        )


def random_genes(rng: random.Random) -> Genes:
    return Genes(
        prompt_style=rng.choice(PROMPT_STYLES),
        tool_strategy=rng.choice(TOOL_STRATEGIES),
        token_budget=rng.choice(TOKEN_BUDGETS),
        failure_policy=rng.choice(FAILURE_POLICIES),
        temperature=rng.choice(TEMPERATURES),
    )


def mutate(genes: Genes, rng: random.Random, rate: float = 0.35) -> tuple[Genes, list[str]]:
    """Flip each gene with probability ``rate``; return the new genes and what changed."""
    data = genes.as_dict()
    changed: list[str] = []
    for name, options in SPACE.items():
        if rng.random() < rate:
            current = data[name]
            alternatives = [option for option in options if option != current]
            if not alternatives:
                continue
            data[name] = rng.choice(alternatives)
            changed.append("%s:%s->%s" % (name, current, data[name]))
    return Genes.from_dict(data), changed


def crossover(mother: Genes, father: Genes, rng: random.Random) -> tuple[Genes, dict]:
    """Take each gene from one parent at random, and record where it came from."""
    data: dict = {}
    origin: dict = {}
    for name in SPACE:
        source = "mother" if rng.random() < 0.5 else "father"
        data[name] = getattr(mother if source == "mother" else father, name)
        origin[name] = source
    return Genes.from_dict(data), origin
