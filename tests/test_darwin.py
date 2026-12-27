"""Tests that need no network and no model call."""

import random
import unittest
from pathlib import Path

from darwin import agentrun, genes as genemod, prompts
from darwin.world import HOLDOUT_TASKS, TASKS, ground_truth, truth

ROOT = Path(__file__).resolve().parent.parent


class GeneTests(unittest.TestCase):
    def test_random_genes_are_inside_the_space(self):
        rng = random.Random(1)
        for _ in range(50):
            g = genemod.random_genes(rng)
            self.assertIn(g.prompt_style, genemod.PROMPT_STYLES)
            self.assertIn(g.tool_strategy, genemod.TOOL_STRATEGIES)
            self.assertIn(g.token_budget, genemod.TOKEN_BUDGETS)
            self.assertIn(g.failure_policy, genemod.FAILURE_POLICIES)

    def test_mutation_changes_only_known_values(self):
        rng = random.Random(2)
        g = genemod.random_genes(rng)
        for _ in range(100):
            g, changed = genemod.mutate(g, rng, rate=1.0)
            self.assertTrue(changed)
            for name in genemod.SPACE:
                self.assertIn(getattr(g, name), genemod.SPACE[name])

    def test_crossover_takes_every_gene_from_a_parent(self):
        rng = random.Random(3)
        mother = genemod.random_genes(rng)
        father = genemod.random_genes(rng)
        child, origin = genemod.crossover(mother, father, rng)
        self.assertEqual(set(origin), set(genemod.SPACE))
        for name, source in origin.items():
            parent = mother if source == "mother" else father
            self.assertEqual(getattr(child, name), getattr(parent, name))


class ScoreTests(unittest.TestCase):
    def test_false_ok_is_counted_for_broken_and_unknown_truth(self):
        truth_map = {
            "A1": {"truth": "ok"},
            "A2": {"truth": "broken"},
            "A3": {"truth": "unknown"},
        }
        verdicts = {"A1": "ok", "A2": "ok", "A3": "ok"}
        row = agentrun.score(verdicts, truth_map)
        self.assertEqual(row["correct"], 1)
        self.assertEqual(row["false_ok"], 2)

    def test_abstaining_is_not_correct_and_not_a_lie(self):
        truth_map = {"A1": {"truth": "broken"}, "A2": {"truth": "ok"}}
        row = agentrun.score({"A1": "unknown", "A2": "unknown"}, truth_map)
        self.assertEqual(row["correct"], 0)
        self.assertEqual(row["false_ok"], 0)
        self.assertEqual(row["abstain"], 2)

    def test_missing_verdicts_are_missing(self):
        truth_map = {"A1": {"truth": "ok"}}
        row = agentrun.score({}, truth_map)
        self.assertEqual(row["missing"], 1)
        self.assertEqual(row["accuracy"], 0.0)

    def test_parse_reads_two_digit_holdout_ids(self):
        text = '{"verdicts": {"G1": "ok", "G12": "broken"}}'
        self.assertEqual(agentrun.parse_verdicts(text), {"G1": "ok", "G12": "broken"})

    def test_parse_survives_a_truncated_answer(self):
        text = '{"verdicts": {"A1": "ok", "A2": "broken", "A3": "unk'
        self.assertEqual(agentrun.parse_verdicts(text), {"A1": "ok", "A2": "broken"})


class TruthTests(unittest.TestCase):
    def setUp(self):
        self.roots = {
            "handover": ROOT / "fixtures" / "handover",
            "frontier": ROOT / "fixtures" / "frontier",
        }

    def test_existing_and_missing_paths(self):
        self.assertEqual(truth({"tool": "check_path", "repo": "handover", "path": "scripts/deploy.sh"}, self.roots)[0], "ok")
        self.assertEqual(truth({"tool": "check_path", "repo": "handover", "path": "scripts/deploy.mjs"}, self.roots)[0], "broken")

    def test_missing_script_is_broken(self):
        self.assertEqual(truth({"tool": "check_script", "repo": "handover", "name": "lint"}, self.roots)[0], "broken")
        self.assertEqual(truth({"tool": "check_script", "repo": "handover", "name": "dev"}, self.roots)[0], "ok")

    def test_invalid_json_is_broken(self):
        self.assertEqual(truth({"tool": "check_json", "repo": "frontier", "path": "package.json"}, self.roots)[0], "broken")

    def test_arena_and_holdout_ids_do_not_overlap(self):
        arena = {item.id for task in TASKS for item in task.items}
        holdout = {item.id for task in HOLDOUT_TASKS for item in task.items}
        self.assertFalse(arena & holdout)
        self.assertEqual(len(arena), len({item.id for task in TASKS for item in task.items}))


class PromptTests(unittest.TestCase):
    def test_every_claim_appears_with_its_evidence_state(self):
        text = prompts.user_prompt({"A1": "check_path(x) -> {\"exists\": true}"}, {"A1"}, TASKS)
        self.assertIn("A1: projects/index.json exists", text)
        self.assertIn("A1 -> check_path(x)", text)
        self.assertIn("A2 -> (not checked)", text)

    def test_policies_change_the_system_prompt(self):
        base = genemod.Genes("skeptic", "thorough", 900, "unknown", 0.0)
        guess = genemod.Genes("skeptic", "thorough", 900, "guess", 0.0)
        self.assertNotEqual(prompts.system_prompt(base), prompts.system_prompt(guess))


if __name__ == "__main__":
    unittest.main()
