"""Issue #57: the page is served before the first GitHub download finishes."""

from __future__ import annotations

import json
import shutil
import threading
import time
import urllib.request
from pathlib import Path

import pytest

import ingest.live as live
from ingest.attribute import load_bots
from tests.test_github_poller import MockGh

LEDGER = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "ledger-sample.md"


def _activity(port: int) -> dict:
    with urllib.request.urlopen(f"http://127.0.0.1:{port}/activity.json", timeout=5) as resp:
        return json.loads(resp.read())


@pytest.mark.parametrize("saved_snapshot", [True, False])
def test_serves_before_first_github_poll_finishes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, saved_snapshot: bool
) -> None:
    ledger = tmp_path / "task-ledger.md"
    shutil.copy(LEDGER, ledger)
    static = tmp_path / "dist"
    static.mkdir()
    activity = static / "activity.json"
    saved = {"meta": {"mode": "live", "github": "ok"}, "events": [{"id": "saved"}]}
    if saved_snapshot:
        activity.write_text(json.dumps(saved), encoding="utf-8")

    release = threading.Event()
    mock = MockGh()

    def slow_gh(args: list[str], **kwargs: object):
        release.wait(timeout=30)
        return mock(args, **kwargs)

    servers: list = []
    real_create = live.create_http_server

    def capture(daemon, **kwargs):
        httpd = real_create(daemon, **kwargs)
        servers.append(httpd)
        return httpd

    monkeypatch.setattr("ingest.github_poller.default_gh_runner", slow_gh)
    monkeypatch.setattr(live, "create_http_server", capture)
    monkeypatch.setattr(live.signal, "signal", lambda *_a: None)
    argv = [
        "--ledger", str(ledger),
        "--static-dir", str(static),
        "--activity-out", str(activity),
        "--cache-dir", str(tmp_path / "cache"),
        "--events-source", "off",
        "--port", "0",
    ]
    thread = threading.Thread(target=live.main, args=(argv,), daemon=True)
    thread.start()
    try:
        deadline = time.monotonic() + 5
        while not servers and time.monotonic() < deadline:
            time.sleep(0.02)
        assert servers, "server did not start while GitHub was still downloading"
        port = servers[0].server_address[1]

        first = _activity(port)
        if saved_snapshot:
            assert first == saved
        else:
            assert first["events"] == []
            assert first["meta"]["github"] == "never_run"
            assert "ledger" not in first["meta"]  # not read yet: no outage

        release.set()
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            now = _activity(port)
            if any(e.get("pr") for e in now["events"]):
                break
            time.sleep(0.05)
        assert any(e.get("pr") for e in now["events"])
        assert now["meta"]["github"] == "ok"
    finally:
        release.set()
        deadline = time.monotonic() + 15
        while not servers and time.monotonic() < deadline:
            time.sleep(0.02)
        if servers:
            servers[0].shutdown()
        thread.join(timeout=15)


def test_stop_during_first_poll_keeps_saved_snapshot(tmp_path: Path) -> None:
    ledger = tmp_path / "task-ledger.md"
    shutil.copy(LEDGER, ledger)
    activity = tmp_path / "activity.json"
    saved = json.dumps({"meta": {"mode": "live"}, "events": [{"id": "saved"}]})
    activity.write_text(saved, encoding="utf-8")
    polling, release = threading.Event(), threading.Event()

    def interrupted_gh(args: list[str], **_kwargs: object):
        polling.set()
        release.wait(timeout=30)
        return MockGh(fail=True)(args)  # the signal took gh down too

    daemon = live.LiveDaemon(
        ledger_path=ledger,
        activity_path=activity,
        static_dir=tmp_path,
        cache_dir=tmp_path / "cache",
        bots=load_bots(),
        github_runner=interrupted_gh,
        events_source="off",
    )
    daemon.start_polling()
    assert polling.wait(timeout=5)
    stopper = threading.Thread(target=daemon.stop_polling)
    stopper.start()
    assert daemon._stop.wait(timeout=5)
    release.set()
    stopper.join(timeout=10)
    daemon._poll_thread.join(timeout=10)
    assert not daemon._poll_thread.is_alive()
    assert activity.read_text(encoding="utf-8") == saved
