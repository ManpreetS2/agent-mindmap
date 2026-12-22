"""Issue #62: ledger text and data/events go through the same secret filter."""

from __future__ import annotations

import base64
import json
import threading
import time
import urllib.request
from pathlib import Path

import pytest

from ingest import build
from ingest.attribute import load_bots
from ingest.events_fetch import EVENTS_API_PATH, EventsFetcher
from ingest.github_poller import ETagCache, GhResponse
from ingest.ledger_fetch import LEDGER_API_PATH, LedgerFetcher
from ingest.ledger_parser import event_id, parse_ledger, scrub_ledger_text
from ingest.live import LiveDaemon, create_http_server

HIDDEN = "hidden: may contain a secret"
# Every string here must be absent from everything the app writes or serves.
SECRETS = (
    "alice@example.com",
    "hunter2canary",
    "MIIEcanarykeybody",
    "ghp_canary123",
    "QZ-999",
)

LEDGER = """# Ledger
## key ghp_canary123

| Task ID | Project | Owner | Mode | Model | Status | Evidence |
|---|---|---|---|---|---|---|
| MM-001 | MINDMAP: rotate ghp_canary123 | DEV 2 alice@example.com | m | x | IN_REVIEW | PR #7 |
| MM-002 | MINDMAP: clean | Architect | m | x | DONE ask alice@example.com | PR #8 |

- 2026-10-19 8:45 PM PDT Director: mail alice@example.com about MM-001
- 2026-10-19 8:46 PM PDT Architect: PASS MM-002 token ghp_canary123
- 2026-10-19T20:47:00-07:00 | DEV 1 | handoff | MM-003 | use ghp_canary123 -> Architect
- 2026-10-19 8:48 PM PDT | DEV 1 | note | MM-004 | Authorization:
QZ-999 hunter2canary
- 2026-10-19 8:49 PM PDT Director: -----BEGIN PRIVATE KEY-----
MIIEcanarykeybody
-----END PRIVATE KEY-----
- 2026-10-19 8:50 PM PDT Director: agent-mindmap PR #9 merged as abc1234 by alice@example.com
loose prose hunter2canary@example.org
- 2026-10-19 8:51 PM PDT Director: clean line
"""


def _net(i: str, **extra) -> dict:
    return {"id": i, "ts": "2026-10-20T12:00:00+00:00", "sender": "dev-1",
            "group": "build", "type": "message", "summary": "all good",
            "provenance": "agent-reported", **extra}


EVENTS = "\n".join(
    [
        json.dumps(_net("e1", summary="mail alice@example.com", task_id="MM-001")),
        json.dumps(_net("e2", sender="UNKNOWN", summary="~Architect ghp_canary123")),
        json.dumps(_net("e3", related_id="ghp_canary123",
                        recipients=["architect", "alice@example.com"])),
        json.dumps(_net("e4", note="hunter2canary@example.org")),
        "not json ghp_canary123",
        json.dumps({"id": "bad", "summary": "alice@example.com"}),
    ]
)


def _contents(name: str, text: str) -> GhResponse:
    body = {"name": name, "path": name, "encoding": "base64",
            "content": base64.b64encode(text.encode()).decode(), "sha": "1"}
    return GhResponse(status=200, headers={"etag": 'W/"x"'}, body=json.dumps(body))


class Gh:
    def __init__(self) -> None:
        self.cached = False

    def __call__(self, args: list[str], **_: object) -> GhResponse:
        path = args[0]
        if self.cached and any("If-None-Match" in a for a in args):
            return GhResponse(status=304, headers={}, body="")
        if path == LEDGER_API_PATH:
            return _contents("ledger.md", LEDGER)
        if path == EVENTS_API_PATH:
            return _contents("events.jsonl", EVENTS)
        if path.endswith("per_page=100"):
            return GhResponse(status=200, headers={}, body="[]")
        return GhResponse(status=200, headers={}, body='{"id": 1}')


def _assert_clean(*blobs: str) -> None:
    for blob in blobs:
        for secret in SECRETS:
            assert secret not in blob


def _files(root: Path) -> str:
    return "\n".join(p.read_text("utf-8") for p in root.rglob("*") if p.is_file())


def _check_ledger(activity: dict) -> None:
    tasks = {t["id"]: t for t in activity["tasks"]}
    one, two = tasks["MM-001"], tasks["MM-002"]
    assert (one["project"], one["title"]) == ("mindmap", f"MINDMAP: {HIDDEN}")
    assert (one["owner"], one["status"], one["prs"]) == ("DEV 2", "IN_REVIEW", [7])
    assert (two["status"], two["prs"], two["title"]) == ("DONE", [8], "MINDMAP: clean")
    events = [e for e in activity["events"] if e["source_url"] != "live:network-events"]
    hidden = [e for e in events if e["raw"] == HIDDEN]
    assert len(hidden) == 7
    assert len({e["id"] for e in events}) == len(events)
    by_task = {(e["type"], e["task_id"]): e for e in hidden}
    verdict = by_task["verdict", "MM-002"]
    assert (verdict["actor"], verdict["verdict"]) == ("architect", "PASS")
    handoff = by_task["handoff", "MM-003"]
    assert (handoff["actor"], handoff["target"]) == ("dev-1", "architect")
    assert ("note", "MM-004") in by_task
    merged = next(e for e in hidden if e["type"] == "merged")
    assert (merged["pr"], merged["sha"], merged["repo"]) == (
        9, "abc1234", "ManpreetS2/agent-mindmap")
    assert any(e["raw"].endswith("clean line") for e in events)


def test_ledger_and_events_from_gh_live(tmp_path: Path, capsys, caplog) -> None:
    gh = Gh()
    out, cache = tmp_path / "out", tmp_path / "cache"
    daemon = LiveDaemon(
        ledger_source="gh", activity_path=out / "activity.json", static_dir=out,
        cache_dir=cache, bots=load_bots(), github_runner=gh,
    )
    for cached in (False, True):  # fresh, then 304
        gh.cached = cached
        daemon.run_poll_cycle()
        daemon.maybe_rebuild(force=True)
        activity = json.loads(daemon.activity_bytes_for_serve())
        _check_ledger(activity)
        net = {e["id"]: e for e in daemon.network_events_after(None)}
        assert set(net) == {"e1", "e2", "e3", "e4"}
        assert net["e1"]["summary"] == net["e2"]["summary"] == HIDDEN
        assert net["e1"]["task_id"] == "MM-001"
        mapped = {e["id"]: e for e in activity["events"]}
        assert (mapped["e2"]["actor"], mapped["e1"]["raw"]) == ("architect", HIDDEN)

    server = create_http_server(daemon, port=0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        base = "http://127.0.0.1:%d" % server.server_address[1]
        served = urllib.request.urlopen(base + "/activity.json").read().decode()
        health = urllib.request.urlopen(base + "/healthz").read().decode()
    finally:
        server.shutdown()
        server.server_close()
    assert json.loads(health)["hidden_events"] == 9  # 7 ledger + 2 events
    captured = capsys.readouterr()
    _assert_clean(
        served, health, json.dumps(daemon.network_events_after(None)),
        _files(tmp_path), captured.out + captured.err + caplog.text,
    )


@pytest.mark.parametrize("source", ["path", "gh"])
def test_build_cli(tmp_path: Path, source, monkeypatch, capsys, caplog) -> None:
    ledger = tmp_path / "task-ledger.md"
    ledger.write_text(LEDGER, encoding="utf-8")
    out, cache = tmp_path / "out" / "activity.json", tmp_path / "cache"
    monkeypatch.setattr("ingest.ledger_fetch.default_gh_runner", Gh())
    args = ["--ledger-source", source, "--out", str(out), "--skip-github",
            "--cache-dir", str(cache)]
    if source == "path":
        args += ["--ledger", str(ledger)]
    assert build.main(args) == 0
    _check_ledger(json.loads(out.read_text()))
    captured = capsys.readouterr()
    _assert_clean(out.read_text(), captured.out + captured.err + caplog.text)
    if source == "gh":
        _assert_clean(_files(cache))
    assert ledger.read_text(encoding="utf-8") == LEDGER  # never modified


def test_ids_are_not_hashes_of_hidden_text() -> None:
    line = "- 2026-10-19 8:45 PM PDT Director: password alice@example.com"
    parsed = parse_ledger(line)
    assert parsed.events[0]["raw"] == HIDDEN
    assert parsed.events[0]["id"] != event_id("ledger", line)
    assert "alice" not in repr(parsed)


@pytest.mark.parametrize(
    "fetcher, path, old",
    [
        (LedgerFetcher, LEDGER_API_PATH, LEDGER),
        (EventsFetcher, EVENTS_API_PATH, EVENTS),
    ],
)
@pytest.mark.parametrize("status", [304, 500])
def test_cache_from_an_older_version_is_rewritten(
    tmp_path: Path, fetcher, path, old, status
) -> None:
    ETagCache(tmp_path).put(path, 'W/"a"', old)
    runner = lambda args, **_: GhResponse(status=status, headers={}, body="")
    result = fetcher(cache_dir=tmp_path, runner=runner).fetch()
    etag, body = ETagCache(tmp_path).get(path)
    assert etag == 'W/"a"'
    _assert_clean(body, result.text or "", _files(tmp_path))


def test_line_with_only_the_event_type_hidden_is_still_marked() -> None:
    line = "- 2026-10-19 8:45 PM PDT | DEV 1 | a@example.com | MM-001 | hi"
    event = parse_ledger(line).events[0]
    assert (event["raw"], event["actor"], event["task_id"]) == (HIDDEN, "dev-1", "MM-001")


ENTRY = "- 2026-10-19 8:46 PM PDT Director: PASS MM-002 agent-mindmap PR #9"
ROW = "| MM-001 | MINDMAP: clean | DEV 1 | m | x | DONE | PR #7 |"
NOTE = "- 2026-10-19 8:45 PM PDT Director: "


@pytest.mark.parametrize("gap", ["\n", "\n\n", "\r\n"])
@pytest.mark.parametrize(
    "before",
    [
        NOTE + "she is our standard bearer",
        NOTE + "the standard bearer of these:",
        NOTE + "bearer of x=",
        NOTE + "set the Authorization:",
        NOTE + "rotate the bearer token",
        "Authorization:",
        "standard bearer",
    ],
)
@pytest.mark.parametrize("after", [ENTRY, ROW, "- loose bullet MM-003", "## Heading"])
def test_a_clean_next_entry_is_kept(before: str, gap: str, after: str) -> None:
    parsed = parse_ledger(f"{before}{gap}{after}")
    assert after in scrub_ledger_text(f"{before}{gap}{after}")
    if after == ROW:
        assert [t["id"] for t in parsed.tasks] == ["MM-001"]
    elif after == ENTRY:
        assert ENTRY in [e["raw"] for e in parsed.events]


def test_next_entry_with_its_own_secret_is_still_hidden() -> None:
    text = f"{NOTE}standard bearer\n{ENTRY} ask alice@example.com\n"
    assert "alice" not in scrub_ledger_text(text)


@pytest.mark.parametrize("newline", ["\n", "\r\n", "\n\n"])
@pytest.mark.parametrize(
    "header",
    [
        "Authorization: Basic",
        "Authorization: token",
        "Authorization: Bearer",
        "Authorization:\nBasic",
        "Authorization: ApiKey",
        "Bearer token",
    ],
)
@pytest.mark.parametrize("prefix", ["", NOTE, "- 2026-10-19 8:45 PM PDT | DEV 1 | note | MM-1 | "])
def test_wrapped_value_is_hidden(prefix: str, header: str, newline: str) -> None:
    value = "aHVudGVyMjpjYW5hcnk="
    text = f"{prefix}{header}\n{value}\n{ENTRY}\n".replace("\n", newline)
    parsed = parse_ledger(text)
    assert value not in scrub_ledger_text(text) + repr(parsed)
    assert ENTRY in [e["raw"] for e in parsed.events]


@pytest.mark.parametrize(
    "line",
    [
        NOTE + "mail a@example.com",
        "Authorization: x=",
        "-----BEGIN PRIVATE KEY-----",
        "Bearer abc " * 3,
    ],
)
def test_scrub_time_grows_linearly(line: str) -> None:
    def seconds(count: int) -> float:
        text = f"{line}\n" * count
        best = float("inf")
        for _ in range(3):
            start = time.process_time()
            scrub_ledger_text(text)
            best = min(best, time.process_time() - start)
        return best

    # Eight times the input: about 8x when linear, about 64x when quadratic.
    assert seconds(4000) < 24 * seconds(500) + 0.05
