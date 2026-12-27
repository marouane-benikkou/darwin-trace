#!/usr/bin/env python3
"""Publish the post to dev.to and push its images to the repository.

    python publish.py --post post.md --article 5380961 --dry-run
    python publish.py --post post.md --article 5380961

Images referenced from `docs/` are uploaded to the repository first and the
markdown is rewritten to the raw URL, because dev.to needs a public URL for
every image.
"""

from __future__ import annotations

import argparse
import base64
import json
import pathlib
import urllib.error
import urllib.request

REPO = "marouane-benikkou/darwin-trace"
GH_TOKEN = pathlib.Path("/home/sandbox/.gh_darwin").read_text().strip()
DEVTO = pathlib.Path("/home/sandbox/.vault/dev-to-api-key-readme-doctor-493f99/password").read_text().strip()

TITLE = "I let 24 agents evolve for 12 generations. Sentry recorded every lie, mutation, and extinction."
TAGS = ["devchallenge", "sentrychallenge"]


def gh(method: str, path: str, payload=None):
    request = urllib.request.Request(
        "https://api.github.com" + path,
        data=json.dumps(payload).encode() if payload is not None else None,
        method=method,
        headers={
            "Authorization": "token " + GH_TOKEN,
            "Accept": "application/vnd.github+json",
            "Content-Type": "application/json",
            "User-Agent": "darwin-trace",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=90) as response:
            body = response.read().decode()
            return response.status, (json.loads(body) if body.strip() else {})
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode()[:300]


def upload(path: pathlib.Path) -> str:
    """Put a file in the repo and return its raw URL."""
    rel = path.as_posix()
    content = base64.b64encode(path.read_bytes()).decode()
    status, existing = gh("GET", "/repos/%s/contents/%s" % (REPO, rel))
    payload = {"message": "docs: %s" % path.name, "content": content, "branch": "main"}
    if status == 200 and isinstance(existing, dict):
        payload["sha"] = existing["sha"]
    status, body = gh("PUT", "/repos/%s/contents/%s" % (REPO, rel), payload)
    if status not in (200, 201):
        raise SystemExit("upload failed for %s: %s %s" % (rel, status, body))
    return "https://raw.githubusercontent.com/%s/main/%s" % (REPO, rel)


def devto(method: str, path: str, payload=None):
    request = urllib.request.Request(
        "https://dev.to/api" + path,
        data=json.dumps(payload).encode() if payload is not None else None,
        method=method,
        headers={"api-key": DEVTO, "Content-Type": "application/json", "User-Agent": "darwin-trace"},
    )
    try:
        with urllib.request.urlopen(request, timeout=90) as response:
            body = response.read().decode()
            return response.status, (json.loads(body) if body.strip() else {})
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode()[:500]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--post", default="post.md")
    parser.add_argument("--article", default="5380961")
    parser.add_argument("--docs", default="docs")
    parser.add_argument("--cover", default="docs/cover-288.png")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    body = pathlib.Path(args.post).read_text(encoding="utf-8")

    images = sorted(pathlib.Path(args.docs).glob("*.png"))
    mapping = {}
    for image in images:
        if args.dry_run:
            mapping[image.as_posix()] = "(dry run)"
            continue
        mapping[image.as_posix()] = upload(image)
        print("uploaded", image.name)

    for local, url in mapping.items():
        body = body.replace(local, url)

    if args.dry_run:
        print(body[:1500])
        return 0

    cover_url = mapping.get(pathlib.Path(args.cover).as_posix(), "")
    payload = {
        "article": {
            "title": TITLE,
            "body_markdown": body,
            "tags": TAGS,
            "published": True,
            "main_image": cover_url,
        }
    }
    status, response = devto("PUT", "/articles/%s" % args.article, payload)
    print("dev.to:", status)
    if status not in (200, 201):
        print(response)
        return 1
    print("url:", response.get("url"))
    print("tags:", response.get("tag_list"), "cover:", response.get("cover_image"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
