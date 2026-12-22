"""Issue #58: events hidden by the secret filter stay visible, without their text."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from ingest.github_poller import ETagCache, _scrub_text, poll_github
from ingest.live import LiveDaemon
from ingest.attribute import load_bots
from tests.test_github_poller import MockGh, _single_pr_mapping

HIDDEN = "hidden: may contain a secret"
REPO = "ManpreetS2/fencepost"
LEDGER = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "ledger-sample.md"
# Every string here must be absent from caches, snapshots, health and logs.
SECRETS = (
    "alice@example.com",
    "Bearer tokens",
    "hunter2canary",
    "MIIEcanarykeybody",
    "QZ-999",
)


def _mapping() -> dict:
    mapping = _single_pr_mapping()
    pr = mapping[f"repos/{REPO}/pulls?state=all&per_page=100"][0]
    number = pr["number"]
    # No task id in branch or title, so it can only come from the hidden body.
    pr["title"], pr["head"] = "tidy up", {"ref": "feat/tidy"}
    pr["body"] = "~Architect\nTask MM-777\nContact alice@example.com"
    url = f"https://github.com/{REPO}/pull/{number}"

    def item(i: int, body: str) -> dict:
        return {"id": i, "body": body, "html_url": f"{url}#r{i}",
                "created_at": "2026-10-20T12:00:00Z",
                "submitted_at": "2026-10-20T12:00:00Z",
                "diff_hunk": body}

    base = f"repos/{REPO}/pulls/{number}"
    mapping[f"{base}/reviews?per_page=100"] = [
        item(9001, "~Architect PASS\nask alice@example.com")
    ]
    mapping[f"{base}/comments?per_page=100"] = [
        item(9002, "we should rotate Bearer tokens"),
        item(9003, "-----BEGIN PRIVATE KEY-----\nMIIEcanarykeybody\nMM-1"),
    ]
    mapping[f"repos/{REPO}/issues/{number}/comments?per_page=100"] = [
        item(9004, "Authorization:\nQZ-999 hunter2canary")
    ]
    mapping[f"{base}/commits?per_page=100"] = [
        {
            "sha": "abcdef1234567890abcdef1234567890abcdef12",
            "commit": {
                "message": "fix: tidy up\n\nCo-Authored-By: A <alice@example.com>",
                "author": {"date": "2026-10-20T12:00:00Z", "email": "alice@example.com"},
            },
        }
    ]
    # The live daemon polls both allowed repos.
    other = "ManpreetS2/agent-mindmap"
    mapping[f"repos/{other}"] = {"id": 2}
    mapping[f"repos/{other}/pulls?state=all&per_page=100"] = []
    return mapping


def _assert_clean(*blobs: str) -> None:
    for blob in blobs:
        for secret in SECRETS:
            assert secret not in blob


def _files(root: Path) -> str:
    return "\n".join(p.read_text("utf-8") for p in root.rglob("*") if p.is_file())


def _check(events: list[dict]) -> None:
    hidden = [e for e in events if e["raw"] == HIDDEN]
    assert len(hidden) == 4
    review = next(e for e in hidden if e["type"] == "verdict")
    assert (review["actor"], review["verdict"]) == ("architect", "PASS")
    opened = next(e for e in events if e["type"] == "pr_opened")
    assert (opened["actor"], opened["task_id"]) == ("architect", "MM-777")
    push = next(e for e in events if e["type"] == "pr_updated")
    assert push["raw"] == "fix: tidy up"  # clean subject is still shown


def test_hidden_events_shown_and_text_never_kept(tmp_path: Path, capsys, caplog) -> None:
    cache = tmp_path / "cache"
    gh = MockGh(_mapping())
    for _ in range(2):  # fresh, then 304 from cache
        result = poll_github(cache_dir=cache, runner=gh, repos=(REPO,))
        _check(result.events)
        _assert_clean(json.dumps(result.events), str(result.errors), _files(cache))
    assert 304 in gh.status_codes

    ledger = tmp_path / "ledger.md"
    shutil.copy(LEDGER, ledger)
    daemon = LiveDaemon(
        ledger_path=ledger,
        activity_path=tmp_path / "out" / "activity.json",
        static_dir=tmp_path / "out",
        cache_dir=cache,
        bots=load_bots(),
        github_runner=MockGh(_mapping()),
        events_source="off",
    )
    daemon.run_poll_cycle()
    assert daemon.health().github_status == "ok"
    health = daemon.health().to_json()
    assert health["hidden_events"] == 4
    captured = capsys.readouterr()
    _assert_clean(
        daemon.activity_bytes_for_serve().decode(),
        json.dumps(health),
        json.dumps(daemon.network_events_after(None)),
        _files(tmp_path / "out"),
        _files(cache),
        captured.out + captured.err + caplog.text,
    )
    assert HIDDEN in daemon.activity_bytes_for_serve().decode()


def test_text_cached_by_an_older_version_is_scrubbed(tmp_path: Path) -> None:
    cache = tmp_path / "cache"
    path = f"repos/{REPO}/pulls/1/comments?per_page=100"
    ledger = f"repos/{REPO}/contents/ledger.md?ref=data/ledger"
    old = ETagCache(cache)
    old.put(path, 'W/"a"', [{"body": "mail alice@example.com"}])
    old.put(ledger, 'W/"b"', "owner alice@example.com")  # not the poller's entry

    poll_github(cache_dir=cache, runner=MockGh(fail=True), repos=(REPO,))

    reread = ETagCache(cache)
    assert reread.get(path)[0] == 'W/"a"'
    assert "alice" not in json.dumps(reread.get(path)[1])
    assert reread.get(ledger)[1] == "owner alice@example.com"


@pytest.mark.parametrize(
    "text",
    [
        "Bearer\n\nZQ-123",
        "Bearer \n \n\t\nZQ-123 then",
        "Authorization:\n\nToken ZQ-123",
        "Authorization: Basic ZQ-123",
        "Bearer token:\n\nZQ-123",
        "Bearer ZQ-123",
        "mail ZQ-123@example.com",
        "key ghp_abc_ZQ-123",
        "-----BEGIN PRIVATE KEY-----\n\nZQ-123",
    ],
)
def test_task_id_that_may_be_part_of_a_secret_is_dropped(text: str) -> None:
    assert "ZQ-123" not in _scrub_text(text, load_bots())


@pytest.mark.parametrize(
    "text",
    [
        "MM-020: ask alice@example.com",
        "ask alice@example.com about MM-020",
        "MM-020 rotate Bearer tokens",
        "Bearer tokens\nMM-020",
    ],
)
def test_task_id_clearly_outside_the_secret_is_kept(text: str) -> None:
    assert _scrub_text(text, load_bots()).endswith(" MM-020")


def test_hidden_title_keeps_task_id_on_the_other_events(tmp_path: Path) -> None:
    mapping = _mapping()
    pr = mapping[f"repos/{REPO}/pulls?state=all&per_page=100"][0]
    pr["title"], pr["body"] = "MM-020: mail alice@example.com", ""
    result = poll_github(cache_dir=tmp_path, runner=MockGh(mapping), repos=(REPO,))
    assert {e["task_id"] for e in result.events} == {"MM-020"}
    _assert_clean(json.dumps(result.events))
