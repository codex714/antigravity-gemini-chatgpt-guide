#!/usr/bin/env python3
"""
Zero-dependency daily publisher for GitHub + optional Dev.to / Hashnode syndication.
Moves 1 Markdown article from queue/ -> docs/, rebuilds the README.md index table,
and optionally cross-posts via official APIs if Secrets are configured.
"""

import datetime
import json
import os
import re
import shutil
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS_DIR = ROOT / "docs"
QUEUE_DIR = ROOT / "queue"
README_PATH = ROOT / "README.md"
INDEX_START = "<!-- AUTO-INDEX-START -->"
INDEX_END = "<!-- AUTO-INDEX-END -->"


def parse_markdown(path: Path):
    text = path.read_text(encoding="utf-8")
    title = path.stem
    tags = ["ai", "gemini", "chatgpt", "antigravity"]
    summary = ""
    body = text

    # Parse optional YAML frontmatter
    fm_match = re.match(r"^---\s*\n(.*?)\n---\s*\n(.*)$", text, re.S)
    if fm_match:
        fm_raw, body = fm_match.group(1), fm_match.group(2).strip()
        for line in fm_raw.splitlines():
            if ":" not in line:
                continue
            k, v = line.split(":", 1)
            k, v = k.strip().lower(), v.strip().strip('"').strip("'")
            if k == "title" and v:
                title = v
            elif k == "summary" and v:
                summary = v
            elif k == "tags" and v:
                tags = [t.strip() for t in v.strip("[]").split(",") if t.strip()][:4]

    if title == path.stem:
        h1 = re.search(r"^#\s+(.+)$", body, re.M)
        if h1:
            title = h1.group(1).strip()

    if not summary:
        for para in body.split("\n\n"):
            p = para.strip()
            if p and not p.startswith("#") and not p.startswith(">") and not p.startswith("|"):
                summary = re.sub(r"[`*_#\[\]]", "", p)[:72].strip()
                break

    return {"title": title, "summary": summary, "tags": tags, "body": body}


def rebuild_readme_index():
    if not README_PATH.exists():
        return
    readme = README_PATH.read_text(encoding="utf-8")
    if INDEX_START not in readme or INDEX_END not in readme:
        print("README index markers not found; skipping index update.")
        return

    docs = sorted(DOCS_DIR.glob("*.md"))
    lines = [
        "| # | 文章标题 | 核心看点 |",
        "|---:|---|---|",
    ]
    for i, doc in enumerate(docs, 1):
        meta = parse_markdown(doc)
        rel = f"docs/{doc.name}"
        lines.append(f"| {i:02d} | [{meta['title']}]({rel}) | {meta['summary']} |")

    today = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8))).strftime("%Y-%m-%d")
    block = f"{INDEX_START}\n\n> 最近更新：`{today}` · 已收录 **{len(docs)}** 篇实战指南\n\n" + "\n".join(lines) + f"\n\n{INDEX_END}"
    updated = re.sub(
        re.escape(INDEX_START) + r".*?" + re.escape(INDEX_END),
        block,
        readme,
        flags=re.S,
    )
    README_PATH.write_text(updated, encoding="utf-8")
    print(f"Updated README.md index with {len(docs)} articles.")


def publish_to_devto(meta: dict, slug: str):
    api_key = os.environ.get("DEVTO_API_KEY", "").strip()
    if not api_key:
        return
    site_url = os.environ.get("SITE_URL", "https://cyaichong.com").rstrip("/")
    body_devto = meta["body"].replace("?ref=github", "?ref=devto")
    payload = {
        "article": {
            "title": meta["title"],
            "published": True,
            "body_markdown": body_devto,
            "tags": [re.sub(r"[^a-z0-9]", "", t.lower()) for t in meta["tags"] if t][:4],
            "canonical_url": f"{site_url}/?ref=devto&post={slug}",
        }
    }
    req = urllib.request.Request(
        "https://dev.to/api/articles",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "api-key": api_key, "User-Agent": "cyaichong-publisher/1.0"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            res = json.loads(resp.read().decode("utf-8"))
            print(f"[Dev.to] Published: {res.get('url')}")
    except urllib.error.HTTPError as e:
        print(f"[Dev.to] Error {e.code}: {e.read().decode('utf-8', errors='ignore')}")


def publish_to_hashnode(meta: dict, slug: str):
    token = os.environ.get("HASHNODE_TOKEN", "").strip()
    pub_id = os.environ.get("HASHNODE_PUB_ID", "").strip()
    if not token or not pub_id:
        return
    site_url = os.environ.get("SITE_URL", "https://cyaichong.com").rstrip("/")
    body_hn = meta["body"].replace("?ref=github", "?ref=hashnode")
    query = """
    mutation PublishPost($input: PublishPostInput!) {
      publishPost(input: $input) {
        post { url }
      }
    }
    """
    payload = {
        "query": query,
        "variables": {
            "input": {
                "title": meta["title"],
                "contentMarkdown": body_hn,
                "publicationId": pub_id,
                "originalArticleURL": f"{site_url}/?ref=hashnode&post={slug}",
            }
        },
    }
    req = urllib.request.Request(
        "https://gql.hashnode.com/",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": token, "User-Agent": "cyaichong-publisher/1.0"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            res = json.loads(resp.read().decode("utf-8"))
            print(f"[Hashnode] Response: {json.dumps(res, ensure_ascii=False)[:200]}")
    except urllib.error.HTTPError as e:
        print(f"[Hashnode] Error {e.code}: {e.read().decode('utf-8', errors='ignore')}")


def main():
    DOCS_DIR.mkdir(parents=True, exist_ok=True)
    QUEUE_DIR.mkdir(parents=True, exist_ok=True)

    queued = sorted(QUEUE_DIR.glob("*.md"))
    if not queued:
        print("Queue is empty. Rebuilding README index only.")
        rebuild_readme_index()
        return

    next_file = queued[0]
    target = DOCS_DIR / next_file.name
    shutil.move(str(next_file), str(target))
    print(f"Published to GitHub docs/: {target.name}")

    meta = parse_markdown(target)
    rebuild_readme_index()

    publish_to_devto(meta, target.stem)
    publish_to_hashnode(meta, target.stem)


if __name__ == "__main__":
    main()
