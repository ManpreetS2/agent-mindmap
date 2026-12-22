"""Ledger outages and recoveries reach activity.json, and one bad poll does not stop the thread."""

import json
import time
from pathlib import Path
from unittest.mock import patch

import pytest

from ingest.github_poller import GitHubPollResult
from ingest.ledger_fetch import LedgerFetchResult
from ingest.live import LiveDaemon

ROOT = Path(__file__).resolve().parents[1]
LEDGER = (ROOT / "tests" / "fixtures" / "ledger-sample.md").read_text(encoding="utf-8")


def _daemon(tmp_path: Path, source: str) -> LiveDaemon:
    bots = json.loads((ROOT / "config" / "bots.json").read_text(encoding="utf-8"))
    return LiveDaemon(
        ledger_path=tmp_path / "ledger.md",
        activity_path=tmp_path / "activity.json",
        static_dir=tmp_path,
        cache_dir=tmp_path / "cache",
        bots=bots["bots"] if isinstance(bots, dict) else bots,
        ledger_source=source,
        events_source="off",
    )


def _cycle(daemon: LiveDaemon, fetch: LedgerFetchResult | None = None) -> str:
    gh = GitHubPollResult(events=[], meta_github="ok")
    with (
        patch("ingest.live.poll_github", return_value=gh),
        patch("ingest.live.fetch_ledger_from_gh", return_value=fetch),
    ):
        daemon.run_poll_cycle()
    return json.loads(daemon.activity_path.read_text(encoding="utf-8"))["meta"]["ledger"]


def test_github_ledger_outage_and_recovery_reach_the_snapshot(tmp_path: Path) -> None:
    daemon = _daemon(tmp_path, "gh")
    ok = LedgerFetchResult(text=LEDGER, meta_ledger="ok")
    down = LedgerFetchResult(text=None, meta_ledger="error", errors=["HTTP 503"])
    assert _cycle(daemon, ok) == "ok"
    assert _cycle(daemon, down) == "error"
    with patch("ingest.live.fetch_ledger_from_gh", return_value=down):
        assert daemon.poll_ledger_once() is False  # same outage: no needless rebuild
    assert _cycle(daemon, ok) == "ok"


def test_half_written_ledger_file_is_an_error_then_recovers(tmp_path: Path) -> None:
    daemon = _daemon(tmp_path, "path")
    path = tmp_path / "ledger.md"
    path.write_text(LEDGER, encoding="utf-8")
    assert _cycle(daemon) == "ok"
    path.write_bytes(LEDGER.encode() + "é".encode()[:1])
    assert _cycle(daemon) == "error"
    path.write_text(LEDGER, encoding="utf-8")
    assert _cycle(daemon) == "ok"


@pytest.mark.parametrize("step", ["poll_ledger_once", "poll_github_once", "maybe_rebuild"])
def test_poll_thread_survives_an_unexpected_error(tmp_path: Path, step: str) -> None:
    daemon = _daemon(tmp_path, "path")
    daemon.ledger_poll_sec = daemon.gh_poll_sec = daemon.events_poll_sec = 0.02
    calls: list[int] = []

    def boom(**_: object) -> bool:
        calls.append(1)
        raise RuntimeError("unexpected")

    with (
        patch("ingest.live.poll_github", return_value=GitHubPollResult(events=[], meta_github="ok")),
        patch.object(daemon, step, side_effect=boom),
    ):
        daemon.start_polling()
        deadline = time.monotonic() + 5
        while len(calls) < 3 and time.monotonic() < deadline:
            time.sleep(0.02)
        alive = daemon._poll_thread is not None and daemon._poll_thread.is_alive()
        daemon._stop.set()
        daemon._refresh_pending.set()
        daemon._poll_thread.join(timeout=5)
    assert len(calls) >= 3
    assert alive
