"""Normalize raw Show HN snapshots and combine repeated observations."""

import argparse
from datetime import datetime, timezone
from html.parser import HTMLParser
import json
from pathlib import Path
import sys
import unicodedata


class TextExtractor(HTMLParser):
    BLOCKS = {"p", "br", "div", "li", "blockquote", "pre", "ul", "ol"}
    HIDDEN = {"script", "style"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.hidden = None

    def handle_starttag(self, tag, attrs):
        if tag in self.HIDDEN:
            self.hidden = tag
        elif tag in self.BLOCKS:
            self.parts.append(" ")

    def handle_endtag(self, tag):
        if tag == self.hidden:
            self.hidden = None
        elif tag in self.BLOCKS:
            self.parts.append(" ")

    def handle_data(self, data):
        if self.hidden is None:
            self.parts.append(data)


def normalize_text(value):
    return " ".join(unicodedata.normalize("NFC", value).split())


def clean_html(value):
    parser = TextExtractor()
    parser.feed(value or "")
    parser.close()
    return normalize_text("".join(parser.parts))


def normalize_records(snapshots):
    records = {}
    for snapshot in snapshots:
        if not isinstance(snapshot, list):
            raise ValueError("Each snapshot must be a JSON array")
        for story in snapshot:
            key = (story["source"], story["source_id"])
            fetched = datetime.fromisoformat(story["fetched_at"])
            if fetched.tzinfo is None:
                raise ValueError("fetched_at must include a timezone")
            fetched_at = fetched.astimezone(timezone.utc).isoformat(timespec="microseconds")
            previous, comments = records.get(key, (None, {}))
            if previous is None or fetched_at >= previous["fetched_at"]:
                previous = {
                    "source": key[0],
                    "source_id": key[1],
                    "title": normalize_text(story["title"]),
                    "discussion_url": story["discussion_url"],
                    "product_url": story.get("product_url"),
                    "published_at": datetime.fromtimestamp(
                        story["published_unix"], timezone.utc
                    ).isoformat(),
                    "fetched_at": fetched_at,
                    "text": clean_html(story.get("text_html")),
                }
            for comment in story["comments"]:
                comment_id = comment["id"]
                prior = comments.get(comment_id)
                if prior is None or fetched_at >= prior[0]:
                    comments[comment_id] = (fetched_at, {
                        "id": comment_id,
                        "url": comment["url"],
                        "text": clean_html(comment["text_html"]),
                    })
            records[key] = previous, comments

    return [
        {**story, "comments": [item for _, item in comments.values() if item["text"]]}
        for story, comments in records.values()
    ]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshots", type=Path, nargs="+", help="Raw JSON snapshots")
    args = parser.parse_args()
    try:
        records = normalize_records(
            json.loads(path.read_text(encoding="utf-8-sig")) for path in args.snapshots
        )
    except (OSError, ValueError, KeyError, TypeError, OverflowError) as error:
        parser.exit(1, f"Could not clean snapshot: {error}\n")
    print(json.dumps(records, indent=2))


if __name__ == "__main__":
    sys.exit(main())
