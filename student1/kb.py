from collections import Counter
from dataclasses import asdict
from datetime import datetime, timezone
import hashlib
import json
import math
import re
import sqlite3

from student1.contracts import EvidenceItem, IdeaCard


def tokens(text):
    return re.findall(r"[^\W_]+", text.casefold())


def embed(words):
    vector = Counter()
    for word in words:
        digest = hashlib.blake2b(word.encode(), digest_size=4).digest()
        bucket = int.from_bytes(digest, "big") % 4096
        vector[bucket] += 1
    length = math.sqrt(sum(value * value for value in vector.values()))
    return {str(key): value / length for key, value in vector.items()}


class KnowledgeBase:
    def __init__(self, path):
        self.db = sqlite3.connect(path, timeout=15)
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS cards (id TEXT PRIMARY KEY, payload TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS chunks (
                id TEXT PRIMARY KEY, card TEXT NOT NULL, url TEXT NOT NULL,
                quote TEXT NOT NULL, embedding TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS chunks_card ON chunks(card);
        """)

    def close(self):
        self.db.close()

    def ingest(self, stories):
        with self.db:
            for story in stories:
                card_id = f"card_{story['source']}_{story['source_id']}"
                title = story["title"].removeprefix("Show HN:").strip()
                card = IdeaCard(
                    card_id, title, story["source"], story["discussion_url"],
                    story["published_at"], story["fetched_at"], story["text"], title,
                    niche_tags=story.get("niche_tags", []),
                    product_url=story.get("product_url"),
                )
                current = self.db.execute(
                    "SELECT payload FROM cards WHERE id=?", (card_id,)
                ).fetchone()
                if current and json.loads(current[0])["fetched_at"] > card.fetched_at:
                    continue
                self.db.execute("INSERT OR REPLACE INTO cards VALUES (?, ?)",
                                (card_id, json.dumps(asdict(card))))
                documents = [(f"{card_id}#post", card.url, f"{title}\n{card.text}".strip())]
                documents.extend(
                    (f"{card_id}#comment_{comment['id']}", comment["url"], comment["text"])
                    for comment in story["comments"]
                )
                for doc_id, url, text in documents:
                    words = text.split()
                    self.db.execute(
                        "DELETE FROM chunks WHERE card=? AND (id=? OR id GLOB ?)",
                        (card_id, doc_id, doc_id + "_*"),
                    )
                    for offset in range(0, len(words), 160):
                        chunk_id = doc_id if offset == 0 else f"{doc_id}_{offset // 160}"
                        quote = " ".join(words[offset:offset + 160])
                        self.db.execute("INSERT OR REPLACE INTO chunks VALUES (?, ?, ?, ?, ?)",
                                        (chunk_id, card_id, url, quote,
                                         json.dumps(embed(tokens(quote)))))

    def status(self):
        cards = [json.loads(row[0]) for row in self.db.execute("SELECT payload FROM cards")]
        return {
            "cards": len(cards),
            "chunks": self.db.execute("SELECT COUNT(*) FROM chunks").fetchone()[0],
            "source_counts": dict(Counter(card["source"] for card in cards)),
            "niche_counts": dict(Counter(tag for card in cards for tag in card["niche_tags"])),
            "latest_fetch": max((card["fetched_at"] for card in cards), default=None),
        }

    def get_evidence(self, evidence_id):
        row = self.db.execute(
            "SELECT chunks.id, card, quote, json_extract(payload, '$.source'), chunks.url "
            "FROM chunks JOIN cards ON card=cards.id WHERE chunks.id=?",
            (evidence_id,),
        ).fetchone()
        if row is None:
            raise LookupError(evidence_id)
        return asdict(EvidenceItem(*row, datetime.now(timezone.utc).isoformat()))

    def search(self, query, limit=10, source=None, niche=None, since=None, until=None):
        if not isinstance(limit, int) or not 1 <= limit <= 100:
            raise ValueError("limit must be between 1 and 100")
        query_words = tokens(query)
        query_vector = embed(query_words)
        if not query_vector:
            return []
        terms = set(query_words)
        ranked = []
        for chunk_id, card_id, url, quote, vector, payload in self.db.execute(
            "SELECT chunks.id, card, chunks.url, quote, embedding, payload "
            "FROM chunks JOIN cards ON card=cards.id"
        ):
            card = json.loads(payload)
            date = card["published_at"][:10]
            if ((source and card["source"] != source)
                or (niche and niche not in card["niche_tags"])
                or (since and date < since)
                or (until and date > until)):
                continue
            words = tokens(quote)
            lexical = len(set(words) & terms) / len(terms)
            if not lexical:
                continue
            embedding = json.loads(vector)
            cosine = sum(value * embedding.get(key, 0) for key, value in query_vector.items())
            ranked.append((0.55 * lexical + 0.45 * cosine, chunk_id, card_id, url, quote, card["source"]))
        candidates = sorted(ranked, key=lambda row: (-row[0], row[1]))[:max(limit * 4, 20)]
        phrase = " ".join(query_words)
        candidates.sort(key=lambda row: (
            -(row[0] + 0.15 * (phrase in " ".join(tokens(row[4])))), row[1]
        ))
        now = datetime.now(timezone.utc).isoformat()
        return [asdict(EvidenceItem(chunk_id, card_id, quote, platform, url, now))
                for _, chunk_id, card_id, url, quote, platform in candidates[:limit]]
