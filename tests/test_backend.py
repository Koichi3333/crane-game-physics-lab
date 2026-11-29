"""Backend: WebSocket protocol, coins over the wire, reconnect without charge (C01-C05 over WS)."""

import json
import time

import pytest
from fastapi.testclient import TestClient

from crane_backend.server import create_app


@pytest.fixture
def client():
    with TestClient(create_app(time_scale=20.0)) as c:
        yield c


def recv_until(ws, pred, limit=4000):
    for _ in range(limit):
        msg = json.loads(ws.receive_text())
        if pred(msg):
            return msg
    raise AssertionError("expected message not received")


def is_event(name):
    return lambda m: m.get("type") == "event" and m.get("event") == name


def test_stages_and_health(client):
    stages = client.get("/api/stages").json()
    assert {s["name"] for s in stages["stages"]} >= {"bridge", "flat_grasp"}
    assert stages["default"] == "bridge"
    assert client.get("/api/health").json()["ok"] is True
    man = client.get("/assets/bridge/manifest.json").json()
    assert man["scene"]["name"] == "bridge"


def test_hello_then_state_and_coin_flow(client):
    with client.websocket_connect("/ws?stage=bridge") as ws:
        hello = json.loads(ws.receive_text())
        assert hello["type"] == "hello" and hello["protocol"] == 1
        assert hello["scene"] == {"name": "bridge", "version": 1}
        assert hello["manifest"] == "/assets/bridge/manifest.json"
        state = recv_until(ws, lambda m: m.get("type") == "state")
        assert state["phase"] == "WAIT_COIN" and state["coins_used"] == 0 and state["controls_enabled"] is False
        # C01 over the wire
        ws.send_text(json.dumps({"type": "input", "seq": 1, "move": [1, 0], "action": "aim"}))
        assert recv_until(ws, is_event("input_rejected"))["reason"] == "insert_coin_first"
        # C02 / C03
        ws.send_text(json.dumps({"type": "coin_insert", "request_id": "c-1"}))
        assert recv_until(ws, is_event("coin_accepted"))["coins_used"] == 1
        ws.send_text(json.dumps({"type": "coin_insert", "request_id": "c-1"}))
        recv_until(ws, is_event("coin_duplicate"))
        ws.send_text(json.dumps({"type": "coin_insert", "request_id": "c-2"}))
        assert recv_until(ws, is_event("coin_rejected"))["reason"] == "play_in_progress"
        ws.send_text(json.dumps({"type": "input", "seq": 2, "move": [0, 0], "action": "drop"}))
        result = recv_until(ws, is_event("play_result"))
        assert result["play_id"] == 1
        st = recv_until(ws, lambda m: m.get("type") == "state" and m["phase"] == "WAIT_COIN")
        assert st["coins_used"] == 1 and "lag_ms" in st and st["stage"] == "bridge"
        assert {b["id"] for b in st["bodies"]} >= {"prize_001", "claw_head"}


def test_reconnect_same_session_does_not_charge(client):
    with client.websocket_connect("/ws?stage=bridge") as ws:
        sid = json.loads(ws.receive_text())["session_id"]
        ws.send_text(json.dumps({"type": "coin_insert", "request_id": "c-1"}))
        recv_until(ws, is_event("coin_accepted"))
        ws.send_text(json.dumps({"type": "input", "seq": 1, "move": [1, 0], "action": "aim"}))
    time.sleep(0.2)
    with client.websocket_connect(f"/ws?session={sid}") as ws:
        hello = json.loads(ws.receive_text())
        assert hello["session_id"] == sid
        recv_until(ws, is_event("reconnected"))
        st = recv_until(ws, lambda m: m.get("type") == "state")
        assert st["phase"] == "AIM" and st["coins_used"] == 1 and st["connected"] is True and st["last_seq"] == 1
        ws.send_text(json.dumps({"type": "coin_insert", "request_id": "c-1"}))  # client resends after reconnect
        recv_until(ws, is_event("coin_duplicate"))
        ws.send_text(json.dumps({"type": "input", "seq": 1, "move": [1, 0]}))
        assert recv_until(ws, is_event("input_rejected"))["reason"] == "stale_seq"


def test_new_session_starts_fresh_and_unknown_stage(client):
    with client.websocket_connect("/ws?stage=flat_grasp") as ws:
        hello = json.loads(ws.receive_text())
        assert hello["stage"] == "flat_grasp"
        st = recv_until(ws, lambda m: m.get("type") == "state")
        assert st["coins_used"] == 0 and st["scene"]["name"] == "flat_grasp"
    with client.websocket_connect("/ws?stage=nope") as ws:
        assert json.loads(ws.receive_text())["reason"] == "unknown_stage"


def test_set_stage_and_malformed(client):
    with client.websocket_connect("/ws?stage=bridge") as ws:
        ws.receive_text()
        ws.send_text("{not json")
        assert recv_until(ws, is_event("input_rejected"))["reason"] == "malformed"
        ws.send_text(json.dumps({"type": "set_stage", "stage": "flat_grasp"}))
        hello = recv_until(ws, lambda m: m.get("type") == "hello")
        assert hello["stage"] == "flat_grasp" and hello["manifest"] == "/assets/flat_grasp/manifest.json"
        recv_until(ws, is_event("stage_changed"))
        ws.send_text(json.dumps({"type": "set_stage", "stage": "missing"}))
        assert recv_until(ws, is_event("input_rejected"))["reason"] == "unknown_stage"


def test_rate_limit(client):
    with client.websocket_connect("/ws?stage=bridge") as ws:
        ws.receive_text()
        for i in range(120):
            ws.send_text(json.dumps({"type": "get_state"}))
        recv_until(ws, is_event("input_rejected") , limit=8000)
