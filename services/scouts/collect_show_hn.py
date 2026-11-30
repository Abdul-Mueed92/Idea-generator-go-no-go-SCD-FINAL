"""Collect a small, raw Show HN snapshot for Student 1's source review."""

import argparse
from datetime import datetime, timezone
import json
import os
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

API = "https://hacker-news.firebaseio.com/v0"
DISCUSSION = "https://news.ycombinator.com/item?id="
RETRYABLE = {429, 500, 502, 503, 504}


def fetch(path):
    target = f"{API}/{path}.json"
    headers = {"User-Agent": "CS4032-Student-ShowHN-Collector/0.1"}
    tool_url = os.environ.get("TOOL_FETCH_URL")
    if tool_url:
        request = Request(tool_url, data=json.dumps({"url": target}).encode(),
                          headers={**headers, "Content-Type": "application/json"},
                          method="POST")
    else:
        request = Request(target, headers=headers)
    for attempt in range(3):
        time.sleep(0.25 if attempt == 0 else 2**attempt)
        try:
            with urlopen(request, timeout=15) as response:
                result = json.load(response)
                if tool_url:
                    return result["data"]
                return result
        except HTTPError as error:
            if error.code not in RETRYABLE or attempt == 2:
                raise
            # Leave longer cooldowns to the person running the sample.
            if error.headers.get("Retry-After"):
                raise
        except (URLError, TimeoutError):
            if attempt == 2:
                raise


def collect(limit, comment_limit):
    records = []
    for story_id in fetch("showstories"):
        story = fetch(f"item/{story_id}")
        if not story or story.get("deleted") or story.get("dead"):
            continue
        if story.get("type") != "story" or not story.get("title", "").startswith("Show HN:"):
            continue

        comments = []
        for comment_id in story.get("kids", [])[:comment_limit]:
            comment = fetch(f"item/{comment_id}")
            if not comment or comment.get("deleted") or comment.get("dead"):
                continue
            if comment.get("type") != "comment" or not comment.get("text"):
                continue
            comments.append({
                "id": comment_id,
                "url": f"{DISCUSSION}{comment_id}",
                "text_html": comment["text"],
            })

        records.append({
            "source": "hackernews",
            "source_id": story_id,
            "title": story["title"],
            "discussion_url": f"{DISCUSSION}{story_id}",
            "product_url": story.get("url"),
            "published_unix": story["time"],
            "fetched_at": datetime.now(timezone.utc).isoformat(),
            "text_html": story.get("text"),
            "comments": comments,
        })
        if len(records) == limit:
            break
    return records


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, choices=range(1, 21), default=5,
                        metavar="1–20")
    parser.add_argument("--comments", type=int, choices=range(6), default=3,
                        metavar="0–5")
    args = parser.parse_args()
    try:
        records = collect(args.limit, args.comments)
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(f"Collection failed: {error}", file=sys.stderr)
        return 1
    if len(records) < args.limit:
        print(f"Collected {len(records)} of {args.limit} requested stories.", file=sys.stderr)
    print(json.dumps(records, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
