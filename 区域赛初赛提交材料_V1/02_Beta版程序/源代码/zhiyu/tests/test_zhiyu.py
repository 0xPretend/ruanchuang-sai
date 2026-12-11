"""End-to-end automated tests for ZhiYu MAR Engine, REST API, Idempotency & Cross-Device Co-Reasoning."""

from __future__ import annotations

import sys
import time
from pathlib import Path

import pytest
from starlette.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.app import create_app
from engine.config import MARConfig
from engine.mar_engine import MAREngine


@pytest.fixture()
def client_env(tmp_path: Path):
    app = create_app(state_dir=tmp_path / "state", discovery_port=0)
    # Keep unit tests deterministic and offline without consuming live DeepSeek tokens
    app.state.store.engine = MAREngine(config=MARConfig(api_key="", enable_web_search=False))
    with TestClient(app) as client:
        code = app.state.store.pairing_code
        r = client.post("/api/v1/auth/token", json={"username": "demo", "password": code})
        assert r.status_code == 200
        token = r.json()["data"]["access_token"]
        headers = {"Authorization": f"Bearer {token}"}

        r_phone = client.post(
            "/api/v1/devices",
            headers=headers,
            json={"device_type": "mobile", "display_name": "测试手机", "capabilities": ["text", "image"]},
        )
        assert r_phone.status_code == 201
        phone_id = r_phone.json()["data"]["device_id"]

        r_watch = client.post(
            "/api/v1/devices",
            headers=headers,
            json={"device_type": "watch", "display_name": "测试圆屏手表", "capabilities": ["voice_text", "watch_chip"]},
        )
        assert r_watch.status_code == 201
        watch_id = r_watch.json()["data"]["device_id"]

        yield {
            "app": app,
            "client": client,
            "headers": headers,
            "phone_id": phone_id,
            "watch_id": watch_id,
            "code": code,
        }


def wait_for_completed(client: TestClient, headers: dict, event_id: str, min_version: int = 1, timeout: float = 20.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        resp = client.get(f"/api/v1/events/{event_id}", headers=headers)
        assert resp.status_code == 200
        ev = resp.json()["data"]
        if ev["latest_version"] >= min_version and ev["status"] in ("completed", "failed"):
            return ev
        time.sleep(0.15)
    raise AssertionError(f"Event {event_id} did not complete version {min_version} in {timeout}s")


def test_health_and_auth_guards(client_env):
    c = client_env["client"]
    h = c.get("/api/v1/health")
    assert h.status_code == 200
    assert h.json()["data"]["status"] == "ok"

    # Unauthenticated request rejected
    assert c.get("/api/v1/events").status_code == 401
    # Wrong pairing code rejected
    assert c.post("/api/v1/auth/token", json={"username": "demo", "password": "wrong"}).status_code == 401
    # Unregistered device rejected
    bad_dev = c.post(
        "/api/v1/events",
        headers=client_env["headers"],
        json={
            "device_id": "nonexistent-device",
            "client_event_id": "bad-1",
            "title": "test",
            "inputs": [{"type": "text", "text": "hello"}],
        },
    )
    assert bad_dev.status_code == 403


def test_lego_dragon_cross_device_metacognitive_reversal(client_env):
    """MAR Paper Fig.3: Phone initiates -> V1 uncertain -> Watch 1-tap chip -> V2 supported!"""
    c = client_env["client"]
    hdr = client_env["headers"]

    r1 = c.post(
        "/api/v1/presets/lego_dragon_mar/launch",
        headers=hdr,
        json={"device_id": client_env["phone_id"], "client_event_id": "lego-v1", "mode": "deep"},
    )
    assert r1.status_code == 202
    ev_id = r1.json()["data"]["event_id"]

    ev1 = wait_for_completed(c, hdr, ev_id, min_version=1)
    res1 = ev1["result"]
    assert res1["verdict"] == "insufficient_evidence"
    assert len(res1["watch_prompts"]) >= 2
    assert len(res1["mar_trace"]["debate_rounds"]) >= 1
    assert res1["mar_trace"]["debate_rounds"][0]["believer"]["self_critique"]
    assert res1["mar_trace"]["debate_rounds"][0]["skeptic"]["self_critique"]

    # Watch 1-tap chip intervention (zero typing!)
    first_chip = res1["watch_prompts"][0]
    r2 = c.post(
        f"/api/v1/events/{ev_id}/evidence",
        headers=hdr,
        json={
            "device_id": client_env["watch_id"],
            "client_event_id": "lego-v2-watch-chip",
            "mode": "deep",
            "inputs": [
                {
                    "type": "watch_chip",
                    "text": first_chip["payload"],
                    "chip_label": first_chip["label"],
                    "source": "watch_metacognitive_chip",
                }
            ],
        },
    )
    assert r2.status_code == 202
    assert r2.json()["data"]["version"] == 2

    ev2 = wait_for_completed(c, hdr, ev_id, min_version=2)
    res2 = ev2["result"]
    assert res2["verdict"] == "supported"
    assert res2["distortion_type"] == "none"
    assert res2["version_diff"]["has_previous"] is True
    assert res2["version_diff"]["verdict_changed"] is True
    assert ev2["phone_inputs"] >= 2
    assert ev2["watch_inputs"] == 1
    assert len(ev2["history"]) == 2


def test_watch_first_independent_health_voice_check(client_env):
    """Watch initiates independently without Phone -> health rumor contradicted."""
    c = client_env["client"]
    hdr = client_env["headers"]

    r = c.post(
        "/api/v1/presets/health_vinegar_watch/launch",
        headers=hdr,
        json={"device_id": client_env["watch_id"], "client_event_id": "watch-health-1", "mode": "deep"},
    )
    assert r.status_code == 202
    ev_id = r.json()["data"]["event_id"]
    ev = wait_for_completed(c, hdr, ev_id, min_version=1)
    assert ev["origin_device"] == "watch"
    assert ev["result"]["verdict"] == "contradicted"
    assert ev["result"]["distortion_type"] == "text"
    assert ev["result"]["watch_alert_level"] == "danger"
    assert len(ev["result"]["evidence"]) >= 1


def test_bridge_aigc_ela_visual_forensics_and_heatmap_serving(client_env):
    """Bridge AIGC card triggers genuine ELA high anomaly and serves ELA heatmap PNG."""
    c = client_env["client"]
    hdr = client_env["headers"]

    r = c.post(
        "/api/v1/presets/bridge_aigc_forged/launch",
        headers=hdr,
        json={"device_id": client_env["phone_id"], "client_event_id": "bridge-1", "mode": "deep"},
    )
    assert r.status_code == 202
    ev_id = r.json()["data"]["event_id"]
    ev = wait_for_completed(c, hdr, ev_id, min_version=1)
    res = ev["result"]
    assert res["verdict"] == "contradicted"
    assert res["distortion_type"] == "image"
    vf = res["visual_forensics"]
    assert vf["has_image"] is True
    assert vf["ela"]["level"] == "high_anomaly"
    assert vf["ela"]["anomaly_score"] >= 0.65
    ela_file = vf["ela_preview_asset"]
    assert ela_file
    img_resp = c.get(f"/api/v1/assets/ela/{ela_file}")
    assert img_resp.status_code == 200
    assert img_resp.content.startswith(b"\x89PNG\r\n\x1a\n")


def test_metro_old_image_phash_reverse_match(client_env):
    c = client_env["client"]
    hdr = client_env["headers"]
    r = c.post(
        "/api/v1/presets/metro_flood_old_img/launch",
        headers=hdr,
        json={"device_id": client_env["phone_id"], "client_event_id": "metro-1", "mode": "deep"},
    )
    assert r.status_code == 202
    ev = wait_for_completed(c, hdr, r.json()["data"]["event_id"])
    assert ev["result"]["verdict"] == "contradicted"
    assert ev["result"]["distortion_type"] == "cross_modal"
    assert len(ev["result"]["visual_forensics"]["reverse_matches"]) >= 1


def test_nobel_regression_and_idempotency_and_recheck_and_delete(client_env):
    c = client_env["client"]
    hdr = client_env["headers"]

    # Create V1
    payload = {
        "device_id": client_env["phone_id"],
        "client_event_id": "nobel-idem-1",
        "title": "莫言诺奖核验",
        "inputs": [{"type": "text", "text": "莫言获得诺贝尔文学奖"}],
    }
    r1 = c.post("/api/v1/events", headers=hdr, json=payload)
    r1_dup = c.post("/api/v1/events", headers=hdr, json=payload)
    assert r1.status_code == 202 and r1_dup.status_code == 202
    assert r1.json()["data"]["task_id"] == r1_dup.json()["data"]["task_id"]
    assert r1.json()["data"]["version"] == 1

    # Conflicting body with same idempotency key -> 409
    bad_dup = dict(payload, title="被篡改标题")
    assert c.post("/api/v1/events", headers=hdr, json=bad_dup).status_code == 409

    ev_id = r1.json()["data"]["event_id"]
    ev1 = wait_for_completed(c, hdr, ev_id, min_version=1)
    assert ev1["result"]["verdict"] == "insufficient_evidence"

    # Watch adds 2013 -> V2 contradicted with Nobel official link
    r2 = c.post(
        f"/api/v1/events/{ev_id}/evidence",
        headers=hdr,
        json={
            "device_id": client_env["watch_id"],
            "client_event_id": "nobel-v2-2013",
            "inputs": [{"type": "watch_chip", "text": "2013"}],
        },
    )
    assert r2.status_code == 202
    ev2 = wait_for_completed(c, hdr, ev_id, min_version=2)
    assert ev2["result"]["verdict"] == "contradicted"
    assert any("nobelprize.org" in (e.get("source_url") or "") for e in ev2["result"]["evidence"])

    # Recheck preserves inputs -> V3
    r3 = c.post(
        f"/api/v1/events/{ev_id}/recheck",
        headers=hdr,
        json={"device_id": client_env["watch_id"], "client_event_id": "nobel-v3-recheck", "mode": "deep"},
    )
    assert r3.status_code == 202
    ev3 = wait_for_completed(c, hdr, ev_id, min_version=3)
    assert ev3["latest_version"] == 3
    assert len(ev3["inputs"]) == 2

    # Privacy deletion
    assert c.delete(f"/api/v1/events/{ev_id}", headers=hdr).status_code == 200
    assert c.get(f"/api/v1/events/{ev_id}", headers=hdr).status_code == 404


def test_web_showcase_and_config_masking(client_env):
    c = client_env["client"]
    hdr = client_env["headers"]
    assert c.get("/").status_code == 200
    assert c.get("/static/styles.css").status_code == 200
    assert c.get("/static/app.js").status_code == 200

    cfg = c.get("/api/v1/config/mar", headers=hdr).json()["data"]
    assert "api_key" not in cfg
    assert "engine_mode" in cfg


def test_lan_discovery_http_and_udp_responder(client_env):
    import json
    import socket

    c = client_env["client"]
    app = client_env["app"]

    # 1. HTTP zero-config discovery beacon
    r = c.get("/api/v1/discovery")
    assert r.status_code == 200
    assert "X-Process-Time-Ms" in r.headers
    data = r.json()["data"]
    assert data["magic"] == "ZHIYU_DISCOVER_ACK_V1"
    assert data["service"] == "zhiyu-mar-unified"
    assert "udp_lan_discovery" in data["capabilities"]
    assert data["udp_responder_active"] is True

    # 2. Live UDP datagram broadcast probe -> JSON ACK round-trip
    udp_port = app.state.discovery.bound_port
    assert udp_port > 0
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.settimeout(2.0)
        sock.sendto(b"ZHIYU_DISCOVER_V1", ("127.0.0.1", udp_port))
        raw, _ = sock.recvfrom(2048)
    ack = json.loads(raw.decode("utf-8"))
    assert ack["magic"] == "ZHIYU_DISCOVER_ACK_V1"
    assert ack["api_path"] == "/api/v1"


def test_watch_ambient_sensor_context_fusion(client_env):
    c = client_env["client"]
    hdr = client_env["headers"]

    r = c.post(
        "/api/v1/events",
        headers=hdr,
        json={
            "device_id": client_env["watch_id"],
            "client_event_id": "watch-sensor-ctx-1",
            "title": "步行通勤听闻核验",
            "mode": "fast",
            "inputs": [
                {
                    "type": "voice_text",
                    "text": "饭局听长辈说每天喝白醋泡鸡蛋加柠檬水能彻底根治糖尿病。",
                    "source": "watch_voice_primary",
                    "ambient_context": {
                        "motion_state": "walking",
                        "linear_accel_mps2": 2.18,
                        "gesture_triggered": True,
                        "interaction_modality": "voice",
                    },
                }
            ],
        },
    )
    assert r.status_code == 202
    ev = wait_for_completed(c, hdr, r.json()["data"]["event_id"])
    ctx = ev["result"]["context_awareness"]
    assert ctx["motion_state"] == "walking"
    assert ctx["gesture_triggered_count"] == 1
    assert "wrist_gesture" in ctx["modalities_used"]
    assert ctx["watch_delivery_policy"] == "haptic_first_glanceable"


def test_visual_forensics_lru_cache_speedup(tmp_path: Path):
    from engine.fact_verifier import load_reverse_image_index
    from engine.visual_forensics import clear_forensics_cache, get_forensics_cache_stats, inspect_image

    clear_forensics_cache()
    img_path = ROOT / "demo" / "cases" / "case_bridge_aigc.png"
    ref_idx = load_reverse_image_index()

    rep_cold = inspect_image(img_path, asset_id="a1", reference_index=ref_idx, ela_output_dir=tmp_path / "ela1")
    assert rep_cold.cache_hit is False
    assert rep_cold.ela["level"] == "high_anomaly"

    rep_warm = inspect_image(img_path, asset_id="a2", reference_index=ref_idx, ela_output_dir=tmp_path / "ela2")
    assert rep_warm.cache_hit is True
    assert rep_warm.asset_id == "a2"
    assert (tmp_path / "ela2" / rep_warm.ela_preview_asset).is_file()
    assert rep_warm.elapsed_ms <= max(rep_cold.elapsed_ms, 15.0)
    stats = get_forensics_cache_stats()
    assert stats["hits"] >= 1 and stats["misses"] >= 1


def test_performance_metrics_and_concurrent_stability(client_env):
    import concurrent.futures

    c = client_env["client"]
    hdr = client_env["headers"]

    def _probe(i: int) -> int:
        resp = c.get("/api/v1/presets" if i % 2 == 0 else "/api/v1/health", headers=hdr)
        return resp.status_code

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        codes = list(pool.map(_probe, range(16)))
    assert all(code == 200 for code in codes)

    m = c.get("/api/v1/metrics").json()["data"]
    assert m["sqlite_journal_mode"] in ("WAL", "MEMORY")
    assert m["rest_api_latency"]["samples"] >= 16
    assert "forensics_cache" in m
    assert m["process_rss_mb"] >= 0.0
