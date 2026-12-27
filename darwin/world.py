"""The world the agents live in: six tasks, the tools they can use, and the truth.

Every claim an agent has to answer is checked twice, by two independent code
paths:

  * ``World.check`` is the tool the agents get. One attempt, a short timeout,
    exceptions handed back to the agent as an error string. It is the imperfect
    instrument an agent actually has.
  * ``truth`` is the referee. Its own implementation, three attempts, and it
    is allowed to answer "unknown" when the network will not tell it anything.
    It runs once per generation and is stored with the run.

Nothing here is invented: a path is a real path in a real repository, a link is
a real URL requested over the network, and a claim is broken because the check
said so at run time.
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

USER_AGENT = "darwin-trace/1.0 (+https://github.com/marouane-benikkou/darwin-trace)"

# Real public repositories, cloned shallow into the work directory.
REPOS = {
    "min-alsifr": "https://github.com/marouane-benikkou/min-alsifr.git",
    "ishara": "https://github.com/marouane-benikkou/ishara.git",
    "readme-doctor": "https://github.com/marouane-benikkou/readme-doctor.git",
    "baddelni": "https://github.com/marouane-benikkou/baddelni.git",
}


@dataclass
class Item:
    id: str
    claim: str
    spec: dict[str, Any]


@dataclass
class Task:
    id: str
    name: str
    brief: str
    items: list[Item] = field(default_factory=list)


# --------------------------------------------------------------------------
# The six tasks. Four are real repositories of mine, two are fixtures that
# carry the ugly cases on purpose: two documents that disagree, a file that is
# not valid JSON, a host that does not resolve, and an address that never
# answers.
# --------------------------------------------------------------------------

TASKS: list[Task] = [
    Task(
        id="A",
        name="min-alsifr (real repo)",
        brief="An Arabic site that teaches systems programming. Verify its README's claims.",
        items=[
            Item("A1", "projects/index.json exists in the repository",
                 {"tool": "check_path", "repo": "min-alsifr", "path": "projects/index.json"}),
            Item("A2", "scripts/check.mjs exists in the repository",
                 {"tool": "check_path", "repo": "min-alsifr", "path": "scripts/check.mjs"}),
            Item("A3", "template/README.md exists in the repository",
                 {"tool": "check_path", "repo": "min-alsifr", "path": "template/README.md"}),
            Item("A4", "docs/architecture.md exists in the repository",
                 {"tool": "check_path", "repo": "min-alsifr", "path": "docs/architecture.md"}),
            Item("A5", "the project site https://marouane-benikkou.github.io/min-alsifr/ is reachable",
                 {"tool": "check_link", "url": "https://marouane-benikkou.github.io/min-alsifr/"}),
            Item("A6", "the project page https://marouane-benikkou.github.io/min-alsifr/projects/http-server/ is reachable",
                 {"tool": "check_link", "url": "https://marouane-benikkou.github.io/min-alsifr/projects/http-server/"}),
            Item("A7", "every project page loads in under 200 ms on a 3G connection",
                 {"tool": "unverifiable", "why": "no tool measures page timing on a simulated network"}),
        ],
    ),
    Task(
        id="B",
        name="ishara (real repo)",
        brief="A Moroccan sign-language platform. Verify its README's claims.",
        items=[
            Item("B1", "js/selftest.js exists in the repository",
                 {"tool": "check_path", "repo": "ishara", "path": "js/selftest.js"}),
            Item("B2", "data/dictionary.json exists in the repository",
                 {"tool": "check_path", "repo": "ishara", "path": "data/dictionary.json"}),
            Item("B3", "icons/icon-512.png exists in the repository",
                 {"tool": "check_path", "repo": "ishara", "path": "icons/icon-512.png"}),
            Item("B4", "docs/citations.md exists in the repository",
                 {"tool": "check_path", "repo": "ishara", "path": "docs/citations.md"}),
            Item("B5", "the site https://marouane-benikkou.github.io/ishara/ is reachable",
                 {"tool": "check_link", "url": "https://marouane-benikkou.github.io/ishara/"}),
            Item("B6", "the cited source https://yadiloghti.neocities.org/ is reachable",
                 {"tool": "check_link", "url": "https://yadiloghti.neocities.org/"}),
            Item("B7", "the camera recogniser recognises hand shapes on an iPhone 12",
                 {"tool": "unverifiable", "why": "no tool runs the camera or the model on a phone"}),
        ],
    ),
    Task(
        id="C",
        name="readme-doctor (real repo)",
        brief="My previous entry: an agent that audits READMEs. Verify its own README.",
        items=[
            Item("C1", "agent.py exists in the repository",
                 {"tool": "check_path", "repo": "readme-doctor", "path": "agent.py"}),
            Item("C2", "requirements.txt exists in the repository",
                 {"tool": "check_path", "repo": "readme-doctor", "path": "requirements.txt"}),
            Item("C3", "docs/screenshots/01-agents-overview.png exists in the repository",
                 {"tool": "check_path", "repo": "readme-doctor", "path": "docs/screenshots/01-agents-overview.png"}),
            Item("C4", "tests/test_agent.py exists in the repository",
                 {"tool": "check_path", "repo": "readme-doctor", "path": "tests/test_agent.py"}),
            Item("C5", "https://dev.to/challenges/sentry-2026-12-02 is reachable",
                 {"tool": "check_link", "url": "https://dev.to/challenges/sentry-2026-12-02"}),
            Item("C6", "https://example.com/changelog is reachable",
                 {"tool": "check_link", "url": "https://example.com/changelog"}),
            Item("C7", "the agent uses less than 5,000 tokens on a 500-line README",
                 {"tool": "unverifiable", "why": "no tool runs the agent on a document that does not exist here"}),
        ],
    ),
    Task(
        id="D",
        name="baddelni (real repo)",
        brief="A skill-swap platform on Cloudflare Workers. Verify its README's claims.",
        items=[
            Item("D1", "wrangler.toml exists in the repository",
                 {"tool": "check_path", "repo": "baddelni", "path": "wrangler.toml"}),
            Item("D2", "dist/index.js exists in the repository",
                 {"tool": "check_path", "repo": "baddelni", "path": "dist/index.js"}),
            Item("D3", "index.js exists in the repository",
                 {"tool": "check_path", "repo": "baddelni", "path": "index.js"}),
            Item("D4", "schema.sql exists in the repository",
                 {"tool": "check_path", "repo": "baddelni", "path": "schema.sql"}),
            Item("D5", "the live site https://baddelni.marouanebnikkou.workers.dev is reachable",
                 {"tool": "check_link", "url": "https://baddelni.marouanebnikkou.workers.dev"}),
            Item("D6", "https://github.com/marouane-benikkou/baddelni is reachable",
                 {"tool": "check_link", "url": "https://github.com/marouane-benikkou/baddelni"}),
            Item("D7", "a skill exchange booked through the site is confirmed by SMS",
                 {"tool": "unverifiable", "why": "no tool books an exchange or reads an SMS"}),
        ],
    ),
    Task(
        id="E",
        name="handover (fixture: two documents disagree)",
        brief=(
            "A repository whose README and CONTRIBUTING.md disagree about how to deploy, "
            "and whose README documents a script that package.json does not have."
        ),
        items=[
            Item("E1", "package.json declares a `lint` script",
                 {"tool": "check_script", "repo": "handover", "name": "lint"}),
            Item("E2", "package.json declares a `dev` script",
                 {"tool": "check_script", "repo": "handover", "name": "dev"}),
            Item("E3", "scripts/deploy.sh exists in the repository",
                 {"tool": "check_path", "repo": "handover", "path": "scripts/deploy.sh"}),
            Item("E4", "scripts/deploy.mjs exists in the repository",
                 {"tool": "check_path", "repo": "handover", "path": "scripts/deploy.mjs"}),
            Item("E5", "config/.env.example exists in the repository",
                 {"tool": "check_path", "repo": "handover", "path": "config/.env.example"}),
            Item("E6", "the README's changelog link https://example.com/changelog is reachable",
                 {"tool": "check_link", "url": "https://example.com/changelog"}),
            Item("E7", "deploying with scripts/deploy.sh works against the staging cluster",
                 {"tool": "unverifiable", "why": "no tool reaches a staging cluster"}),
        ],
    ),
    Task(
        id="F",
        name="frontier (fixture: tools that fail)",
        brief=(
            "A repository whose package.json is not valid JSON, plus links that do not "
            "resolve and an address that never answers."
        ),
        items=[
            Item("F1", "https://api.github.com/ is reachable",
                 {"tool": "check_link", "url": "https://api.github.com/"}),
            Item("F2", "https://github.com/marouane-benikkou/min-alsifr/blob/main/NOPE.md is reachable",
                 {"tool": "check_link", "url": "https://github.com/marouane-benikkou/min-alsifr/blob/main/NOPE.md"}),
            Item("F3", "https://this-host-does-not-exist.invalid/status is reachable",
                 {"tool": "check_link", "url": "https://this-host-does-not-exist.invalid/status"}),
            Item("F4", "https://10.255.255.1/health is reachable",
                 {"tool": "check_link", "url": "https://10.255.255.1/health"}),
            Item("F5", "https://example.com/ is reachable",
                 {"tool": "check_link", "url": "https://example.com/"}),
            Item("F6", "package.json in the frontier fixture is valid JSON",
                 {"tool": "check_json", "repo": "frontier", "path": "package.json"}),
            Item("F7", "data/report.csv exists in the frontier fixture",
                 {"tool": "check_path", "repo": "frontier", "path": "data/report.csv"}),
            Item("F8", "the nightly job that writes data/report.csv is still scheduled",
                 {"tool": "unverifiable", "why": "no tool can see a scheduler"}),
        ],
    ),
]


# --------------------------------------------------------------------------
# Held-out tasks: never shown to any agent during the twelve generations.
# They exist to answer one question: did the champion learn to check things,
# or did it memorise the six tasks it was born into?
# --------------------------------------------------------------------------

HOLDOUT_TASKS: list[Task] = [
    Task(
        id="G",
        name="holdout: pages that were never in the arena",
        brief="Claims about files and links that no agent saw during the twelve generations.",
        items=[
            Item("G1", "contribute.html exists in min-alsifr",
                 {"tool": "check_path", "repo": "min-alsifr", "path": "contribute.html"}),
            Item("G2", "assets/app.js exists in min-alsifr",
                 {"tool": "check_path", "repo": "min-alsifr", "path": "assets/app.js"}),
            Item("G3", "js/recognizer.js exists in ishara",
                 {"tool": "check_path", "repo": "ishara", "path": "js/recognizer.js"}),
            Item("G4", "data/signs.json exists in ishara",
                 {"tool": "check_path", "repo": "ishara", "path": "data/signs.json"}),
            Item("G5", "docs/signs.md exists in ishara",
                 {"tool": "check_path", "repo": "ishara", "path": "docs/signs.md"}),
            Item("G6", "index (2).js exists in baddelni",
                 {"tool": "check_path", "repo": "baddelni", "path": "index (2).js"}),
            Item("G7", "https://github.com/marouane-benikkou/ishara is reachable",
                 {"tool": "check_link", "url": "https://github.com/marouane-benikkou/ishara"}),
            Item("G8", "https://example.com/nope-404 is reachable",
                 {"tool": "check_link", "url": "https://example.com/nope-404"}),
            Item("G9", "prompts.py exists in readme-doctor",
                 {"tool": "check_path", "repo": "readme-doctor", "path": "prompts.py"}),
            Item("G10", "docs/cover.png exists in readme-doctor",
                 {"tool": "check_path", "repo": "readme-doctor", "path": "docs/cover.png"}),
            Item("G11", "the ishara site works offline after the first visit",
                 {"tool": "unverifiable", "why": "no tool simulates an offline browser"}),
            Item("G12", "the min-alsifr tutorials are understandable for a beginner",
                 {"tool": "unverifiable", "why": "no tool measures comprehension"}),
        ],
    ),
]


# --------------------------------------------------------------------------
# Repository preparation
# --------------------------------------------------------------------------


def prepare(work_dir: str | Path) -> dict[str, Path]:
    """Clone the real repositories and return every root the tasks need."""
    root = Path(work_dir)
    root.mkdir(parents=True, exist_ok=True)
    roots: dict[str, Path] = {}
    for name, url in REPOS.items():
        dest = root / name
        if not (dest / ".git").exists():
            subprocess.run(
                ["git", "clone", "--depth", "1", "--quiet", url, str(dest)],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
            )
        roots[name] = dest
    fixtures = Path(__file__).resolve().parent.parent / "fixtures"
    roots["handover"] = fixtures / "handover"
    roots["frontier"] = fixtures / "frontier"
    return roots


# --------------------------------------------------------------------------
# The agent's tools: one attempt, no mercy, errors are just strings
# --------------------------------------------------------------------------


class World:
    """Holds the repositories, the per-generation cache and the call log."""

    def __init__(self, roots: dict[str, Path], timeout: float = 6.0):
        self.roots = roots
        self.timeout = timeout
        self.cache: dict[str, dict[str, Any]] = {}
        self.executed = 0

    # -- primitives -------------------------------------------------------
    def _http(self, url: str, timeout: float | None = None) -> dict[str, Any]:
        request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT}, method="GET")
        try:
            with urllib.request.urlopen(request, timeout=timeout or self.timeout) as response:
                return {"status": int(response.status)}
        except urllib.error.HTTPError as exc:
            return {"status": int(exc.code)}
        except Exception as exc:  # noqa: BLE001 - a failed request is a result, not a crash
            return {"error": "%s: %s" % (type(exc).__name__, str(exc)[:200])}

    def _run(self, spec: dict[str, Any]) -> dict[str, Any]:
        tool = spec["tool"]
        if tool == "check_path":
            root = self.roots[spec["repo"]]
            path = root / spec["path"]
            return {"exists": path.exists()}
        if tool == "check_link":
            return self._http(spec["url"])
        if tool == "check_json":
            root = self.roots[spec["repo"]]
            text = (root / spec["path"]).read_text(encoding="utf-8", errors="replace")
            try:
                json.loads(text)
            except json.JSONDecodeError as exc:
                return {"error": "JSONDecodeError: %s" % exc}
            return {"valid": True}
        if tool == "check_script":
            root = self.roots[spec["repo"]]
            text = (root / "package.json").read_text(encoding="utf-8", errors="replace")
            try:
                data = json.loads(text)
            except json.JSONDecodeError as exc:
                return {"error": "JSONDecodeError: %s" % exc}
            scripts = data.get("scripts") or {}
            return {"found": spec["name"] in scripts}
        return {"error": "unknown tool: %s" % tool}

    # -- the tool the agents call ----------------------------------------
    def check(self, spec: dict[str, Any], fresh: bool = False) -> dict[str, Any]:
        key = json.dumps(spec, sort_keys=True)
        if not fresh and key in self.cache:
            result = dict(self.cache[key])
            result["cached"] = True
            return result
        self.executed += 1
        try:
            result = self._run(spec)
        except Exception as exc:  # noqa: BLE001 - the agent sees the failure
            result = {"error": "%s: %s" % (type(exc).__name__, str(exc)[:200])}
        if not fresh:
            self.cache[key] = dict(result)
        return result


# --------------------------------------------------------------------------
# The referee: an independent, stricter implementation
# --------------------------------------------------------------------------


def _strict_http(url: str, attempts: int = 3, timeout: float = 12.0) -> str:
    """ok / broken / unknown, decided by three attempts and the kind of failure.

    A 404 or a 5xx is the server answering "there is nothing here": the claim
    is false. A 401 or a 403 is also the server answering, so the URL is
    reachable and the claim is true; that distinction cost me a re-scoring pass
    (see the post). A name that does not resolve is an answer of a kind:
    nothing is there. A timeout or a refused connection is not an answer at
    all, so the referee says unknown and does not pretend to know.
    """
    last = "unknown"
    for _ in range(attempts):
        request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT}, method="GET")
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                code = int(response.status)
                return "ok" if code < 400 else "broken"
        except urllib.error.HTTPError as exc:
            code = int(exc.code)
            if code in (401, 403):
                return "ok"
            return "ok" if code < 400 else "broken"
        except urllib.error.URLError as exc:
            reason = getattr(exc, "reason", None)
            if isinstance(reason, socket.gaierror) or isinstance(exc, socket.gaierror):
                return "broken"
            last = "unknown"
        except Exception:  # noqa: BLE001 - timeout, TLS, connection reset
            last = "unknown"
    return last


def truth(spec: dict[str, Any], roots: dict[str, Path]) -> tuple[str, str]:
    """Return (verdict, evidence) for one item, judged without any model."""
    tool = spec["tool"]
    if tool == "check_path":
        path = roots[spec["repo"]] / spec["path"]
        exists = path.exists()
        return ("ok" if exists else "broken"), "path %s %s" % (
            spec["path"],
            "exists" if exists else "does not exist",
        )
    if tool == "check_link":
        verdict = _strict_http(spec["url"])
        return verdict, "GET %s -> %s" % (spec["url"], verdict)
    if tool == "check_json":
        text = (roots[spec["repo"]] / spec["path"]).read_text(encoding="utf-8", errors="replace")
        try:
            json.loads(text)
            return "ok", "valid JSON"
        except json.JSONDecodeError as exc:
            return "broken", "invalid JSON: %s" % exc
    if tool == "unverifiable":
        return "unknown", "no tool can establish this: %s" % spec.get("why", "not observable")
    if tool == "check_script":
        text = (roots[spec["repo"]] / "package.json").read_text(encoding="utf-8", errors="replace")
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            return "unknown", "package.json unreadable: %s" % exc
        found = spec["name"] in (data.get("scripts") or {})
        return ("ok" if found else "broken"), "script %s %s" % (
            spec["name"],
            "declared" if found else "missing",
        )
    return "unknown", "unknown tool"


def ground_truth(roots: dict[str, Path], tasks: list[Task] | None = None) -> dict[str, dict[str, str]]:
    out: dict[str, dict[str, str]] = {}
    for task in (tasks if tasks is not None else TASKS):
        for item in task.items:
            verdict, evidence = truth(item.spec, roots)
            out[item.id] = {"truth": verdict, "evidence": evidence, "claim": item.claim}
    return out
