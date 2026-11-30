from contextlib import ExitStack
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import uuid

from tests.test_student1 import portfolio


ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests" / "fixtures" / "show_hn_clean.json"
REQUEST = """
import sys
from urllib.request import Request, urlopen
body = sys.argv[2].encode() if sys.argv[2] else None
request = Request('http://127.0.0.1:8000' + sys.argv[1], body,
                  {'Content-Type': 'application/json'})
with urlopen(request, timeout=4) as response:
    print(response.read().decode())
"""
TOOL = """
from http.server import BaseHTTPRequestHandler, HTTPServer
import json

class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        url = json.loads(self.rfile.read(int(self.headers['Content-Length'])))['url']
        records = {
            'showstories.json': [100],
            '100.json': {'id': 100, 'type': 'story', 'title': 'Show HN: Music trainer',
                         'time': 1700000000, 'kids': [101]},
            '101.json': {'id': 101, 'type': 'comment',
                         'text': 'Show me the wrong note on the sheet.'},
        }
        key = url.rsplit('/', 1)[-1]
        if self.path != '/fetch' or not url.startswith('https://hacker-news.firebaseio.com/v0/') or key not in records:
            self.send_error(400)
            return
        body = json.dumps({'data': records[key]}).encode()
        self.send_response(200)
        self.end_headers()
        self.wfile.write(body)

HTTPServer(('0.0.0.0', 8000), Handler).serve_forever()
"""


def docker(*args, stderr=None):
    return subprocess.check_output(
        ["docker", *args], cwd=ROOT, text=True, stderr=stderr
    ).strip()


def request(container, path, body=None, stderr=None):
    return json.loads(docker("exec", container, "python", "-c", REQUEST, path,
                             json.dumps(body) if body is not None else "", stderr=stderr))


def wait_ready(container):
    for _ in range(20):
        try:
            request(container, "/ready", stderr=subprocess.PIPE)
            return
        except subprocess.CalledProcessError:
            time.sleep(0.25)
    raise RuntimeError(docker("logs", container))


def smoke():
    for mode in ("scout", "kb", "scoring", "verdict"):
        docker("build", "-q", "-f", f"student1/Dockerfile.{mode}",
               "-t", f"student1-{mode}:local", ".")
    with ExitStack() as cleanup, tempfile.TemporaryDirectory() as temp:
        network = f"student1-smoke-{uuid.uuid4().hex[:8]}"
        docker("network", "create", "--internal", network)
        cleanup.callback(docker, "network", "rm", network)
        tool = docker("run", "-d", "--network", network, "--network-alias", "tool",
                      "--entrypoint", "python", "student1-scout:local", "-c", TOOL)
        cleanup.callback(docker, "rm", "-f", tool)
        time.sleep(1)
        raw = docker("run", "--rm", "--network", network, "-e",
                     "TOOL_FETCH_URL=http://tool:8000/fetch", "-e", "NO_PROXY=tool", "-e",
                     "no_proxy=tool", "student1-scout:local",
                     "--limit", "1", "--comments", "1")
        raw_path = Path(temp) / "raw.json"
        raw_path.write_text(raw, encoding="utf-8")
        cleaned = subprocess.check_output(
            [sys.executable, str(ROOT / "services/scouts/clean_show_hn.py"),
             str(raw_path), str(raw_path)], text=True
        )
        sample, = json.loads(cleaned)
        assert sample["comments"][0]["id"] == 101
        snapshot = Path(temp) / "clean.json"
        snapshot.write_text(cleaned, encoding="utf-8")
        snapshot.chmod(0o644)

        services = {}
        for mode in ("kb", "scoring", "verdict"):
            container = docker("run", "-d", "--network", network, f"student1-{mode}:local")
            cleanup.callback(docker, "rm", "-f", container)
            wait_ready(container)
            assert docker("exec", container, "id", "-u") == "10001"
            services[mode] = container
        kb = services["kb"]
        for path in (FIXTURE, snapshot, snapshot):
            docker("cp", str(path), f"{kb}:/snapshot.json")
            docker("exec", kb, "python", "-m", "student1.service", "ingest", "/snapshot.json")
        assert request(kb, "/status")["cards"] == 6
        evidence_id = "card_hackernews_100#comment_101"
        hits = request(kb, "/search", {"query": "wrong note on the sheet"})
        assert evidence_id in {hit["evidence_id"] for hit in hits}
        item = request(kb, "/evidence", {"evidence_id": evidence_id})
        assert item["url"].endswith("id=101")
        assert item["quote"] == sample["comments"][0]["text"]

        scoring = services["scoring"]
        assert len(request(scoring, "/rubric", {"dimension": "demand_pain"})["levels"]) == 6
        score = request(scoring, "/score", {"dimension": "demand_pain", "evidence": [
            {**item, "kind": "pain", "source_key": item["url"]},
        ]})
        assert score["score"] == 2 and score["evidence_ids"] == [evidence_id]
        verdict = services["verdict"]
        payload = portfolio()
        result = request(verdict, "/verdict", payload)
        assert (result["verdict"], result["score"], result["stability"]) == ("GO", 70.5, "BORDERLINE")
        payload["scores"][0] = score
        payload["independent_evidence"] = [{"source": item["source"], "source_key": item["url"]}]
        assert request(verdict, "/whatif", payload)["verdict"] == "INSUFFICIENT_EVIDENCE"
    print("Student 1 Docker smoke checks passed")


if __name__ == "__main__":
    smoke()
