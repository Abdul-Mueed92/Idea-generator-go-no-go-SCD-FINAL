# Idea-generator-go-no-go-SCD-FINAL
## Student 1 pipeline

Requires Python 3.12 or later. From the repository root, run these commands in PowerShell.
The SQLite file lives in your temporary directory and can be discarded between demos.

```powershell
$raw = Join-Path $env:TEMP 'show-hn-raw.json'
$clean = Join-Path $env:TEMP 'show-hn-clean.json'
$db = Join-Path $env:TEMP 'student1-kb.sqlite'
py -X utf8 services/scouts/collect_show_hn.py --limit 5 --comments 3 | Set-Content -Encoding utf8 $raw
py services/scouts/clean_show_hn.py $raw $raw | Set-Content -Encoding utf8 $clean
py -m student1.service --db $db ingest $clean
py -m unittest discover -s tests -v
```

The cleaner keys posts by source and post ID and comments by comment ID. Ingestion
builds stable IDs and chunks text into passages of up to 160 words. Search combines
term coverage and cosine similarity over hashed word embeddings, then prefers exact
phrases. SQLite keeps the initial setup small. Search scans the stored passages, so
the current evaluation measures a fixture baseline on five cards. The full-team corpus
and its retrieval evaluation remain integration work.

Run the services in separate terminals. Each exposes `GET /health` and `GET /ready`.

```powershell
py -m student1.service --db $db serve kb --port 8001
py -m student1.service serve scoring --port 8002
py -m student1.service serve verdict --port 8003
```

- KB `POST /search` accepts `query` and optional `limit`, `source`, `niche`, `since` and
  `until` (ISO dates). It returns evidence items. `POST /evidence` accepts an
  `evidence_id` and resolves it to the stored quote and source link.
  `GET /status` reports coverage and freshness.
- Market scorer `POST /rubric` accepts `dimension` and returns versioned anchors and
  illustrative examples for all six score levels.
- Market scorer `POST /score` accepts `dimension`, classified `evidence` and optional
  M10 `judgment`. Input observations carry `evidence_id`, `source`, `source_key` and
  `kind`. Competitors may also carry a shared `subject_key` to identify the same
  competitor across multiple reports. Supply independent source keys per underlying report.
  The orchestrator or model must classify the evidence and pass back real KB IDs.
- Verdict `POST /verdict` or `/whatif` accepts the payload shown in
  `tests/test_student1.py::portfolio`. Keep independent evidence separate from
  citation chunks. Send `null` for a known absent blocker or duplicate. The engine
  accepts critic-confirmed `accepted_objections` with claim ID, dimension and
  evidence IDs. The orchestrator owns actual rescoring and version persistence.
  What-if returns the smallest single-dimension change at hundredth-point
  precision. The Verdict Engine uses the least confident score for sensitivity
  and reads thresholds from the JSON file at `VERDICT_CONFIG` when set.

Each service has an image. Build from the repository root with
`docker build -f student1/Dockerfile.kb -t student1-kb:local .`; use
`Dockerfile.scoring` and `Dockerfile.verdict` for the other two. Mount a persistent
volume at `/data` for the KB. Use the KB image with its command overridden by
`python -m student1.service ingest /path/to/clean.json` to load that volume. The
standalone collector is for local sampling. The deployed collection path must
use the team's shared Tool Layer. Deploying and connecting to Student 2's services
is a team integration step.

For the scout image, build `student1/Dockerfile.scout` and set `TOOL_FETCH_URL` to
the team's Tool Layer endpoint. The proposed JSON contract is request
`{"url": "https://hacker-news.firebaseio.com/v0/showstories.json"}` and response
`{"data": [123, 456]}`. Item responses use the same envelope and carry the decoded
item object under `data`. The scout image requires the endpoint at startup.
The local collector can also use that URL when the environment variable is set.

### Verify the pipeline

From the repository root with Docker running:

```powershell
py -m unittest discover -s tests -v
py -m tests.smoke_student1
```

The unit suite checks retrieval against 20 queries over a saved Show HN snapshot.
The Docker check builds the four images, runs the scout against a local stand-in
for the Tool Layer, and verifies the path from collection through cleaning,
ingestion, search, evidence lookup, scoring, and the verdict endpoints. It also
checks the worked portfolio verdict and the insufficient-evidence gate. It uses
fixture scores and removes its temporary containers and network on exit.
