"""ZhiYu Unified ASGI Backend (REST /api/v1/* + WebSocket /ws + Web Showcase host)."""

from __future__ import annotations

import asyncio
from collections import deque
from contextlib import asynccontextmanager
import json
import logging
import os
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Set

from openai import OpenAI
from starlette.applications import Starlette
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.middleware.cors import CORSMiddleware
from starlette.requests import Request
from starlette.responses import FileResponse, HTMLResponse, JSONResponse, Response
from starlette.routing import Mount, Route, WebSocketRoute
from starlette.staticfiles import StaticFiles
from starlette.websockets import WebSocket, WebSocketDisconnect

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.discovery import LanDiscoveryResponder, build_discovery_payload
from backend.store import ApiProblem, ZhiYuStore, uid
from engine.config import get_config, update_runtime_config

logger = logging.getLogger("zhiyu.backend")

CASES_DIR = ROOT_DIR / "demo" / "cases"
WEB_DIR = ROOT_DIR / "web"
STATE_DIR = Path(os.environ.get("ZHIYU_STATE_DIR") or (ROOT_DIR / ".local"))


class WebSocketHub:
    def __init__(self) -> None:
        self.clients: Set[WebSocket] = set()
        self.loop: asyncio.AbstractEventLoop | None = None

    def bind_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self.loop = loop

    async def connect(self, ws: WebSocket) -> None:
        await ws.accept()
        self.clients.add(ws)

    def disconnect(self, ws: WebSocket) -> None:
        self.clients.discard(ws)

    def broadcast_threadsafe(self, payload: Dict[str, Any]) -> None:
        if not self.loop or not self.clients:
            return
        msg = json.dumps(payload, ensure_ascii=False)
        try:
            asyncio.run_coroutine_threadsafe(self._broadcast(msg), self.loop)
        except Exception:
            pass

    async def _broadcast(self, text: str) -> None:
        dead: List[WebSocket] = []
        for ws in list(self.clients):
            try:
                await ws.send_text(text)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.clients.discard(ws)


def _ok(data: Any, status_code: int = 200) -> JSONResponse:
    return JSONResponse({"data": data, "request_id": uid()}, status_code=status_code)


def _err(status_code: int, code: str, message: str, retryable: bool = False) -> JSONResponse:
    return JSONResponse(
        {"error": {"code": code, "message": message, "retryable": retryable}, "request_id": uid()},
        status_code=status_code,
    )


def _extract_bearer(request: Request) -> str:
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return request.query_params.get("token", "").strip()


def _load_presets() -> List[Dict[str, Any]]:
    mf = CASES_DIR / "cases_manifest.json"
    if not mf.is_file():
        return []
    items = json.loads(mf.read_text(encoding="utf-8"))
    for it in items:
        if it.get("image_file"):
            it["image_url"] = f"/api/v1/presets/image/{it['image_file']}"
        else:
            it["image_url"] = None
    return items


def _get_process_memory_mb() -> float:
    """Cross-platform process RSS memory probe without requiring heavy external deps."""
    try:
        if os.name == "nt":
            import ctypes
            from ctypes import wintypes

            class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
                _fields_ = [
                    ("cb", wintypes.DWORD),
                    ("PageFaultCount", wintypes.DWORD),
                    ("PeakWorkingSetSize", ctypes.c_size_t),
                    ("WorkingSetSize", ctypes.c_size_t),
                    ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                    ("PagefileUsage", ctypes.c_size_t),
                    ("PeakPagefileUsage", ctypes.c_size_t),
                ]

            pmc = PROCESS_MEMORY_COUNTERS()
            pmc.cb = ctypes.sizeof(PROCESS_MEMORY_COUNTERS)
            k32 = ctypes.windll.kernel32
            k32.GetCurrentProcess.restype = wintypes.HANDLE
            handle = k32.GetCurrentProcess()
            fn = getattr(k32, "K32GetProcessMemoryInfo", None) or ctypes.windll.psapi.GetProcessMemoryInfo
            fn.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESS_MEMORY_COUNTERS), wintypes.DWORD]
            fn.restype = wintypes.BOOL
            if fn(handle, ctypes.byref(pmc), pmc.cb):
                return round(pmc.WorkingSetSize / (1024 * 1024), 2)
        else:
            import resource

            rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
            return round(rss / 1024.0, 2)
    except Exception:
        pass
    return 0.0


def create_app(state_dir: Path | None = None, discovery_port: int | None = None) -> Starlette:
    hub = WebSocketHub()
    store = ZhiYuStore(state_dir or STATE_DIR, on_broadcast=hub.broadcast_threadsafe)
    api_port = int(os.environ.get("ZHIYU_PORT", "18765"))
    discovery = LanDiscoveryResponder(api_port=api_port, discovery_port=discovery_port)
    http_latencies_ms: "deque[float]" = deque(maxlen=500)

    def _authed_user(request: Request) -> str:
        return store.verify_token(_extract_bearer(request))

    async def _read_json(request: Request) -> Dict[str, Any]:
        try:
            data = await request.json()
            if not isinstance(data, dict):
                raise ValueError("JSON root must be object")
            return data
        except Exception:
            raise ApiProblem(400, "INVALID_INPUT", "请求体必须为合法 JSON 对象")

    async def health(request: Request) -> Response:
        cfg = get_config()
        return _ok(
            {
                "status": "ok",
                "engine_ready": True,
                "engine_mode": cfg.engine_mode,
                "model": cfg.model if cfg.has_live_llm else "MAR-Hybrid-Local-v2",
                "has_live_llm": cfg.has_live_llm,
                "pairing_user": "demo",
                "discovery_udp_port": discovery.bound_port or discovery.requested_port,
            }
        )

    async def discovery_endpoint(request: Request) -> Response:
        cfg = get_config()
        payload = build_discovery_payload(
            api_port=api_port,
            discovery_port=discovery.bound_port or discovery.requested_port,
            engine_mode=cfg.engine_mode,
        )
        payload["udp_responder_active"] = discovery.active
        payload["udp_requests_served"] = discovery.requests_served
        return _ok(payload)

    async def metrics_endpoint(request: Request) -> Response:
        lats = sorted(http_latencies_ms)
        n = len(lats)
        rest_stats = {
            "samples": n,
            "mean_ms": round(sum(lats) / n, 2) if n else 0.0,
            "p50_ms": lats[n // 2] if n else 0.0,
            "p95_ms": lats[min(n - 1, int(n * 0.95))] if n else 0.0,
        }
        snap = store.get_performance_snapshot()
        snap["rest_api_latency"] = rest_stats
        snap["process_rss_mb"] = _get_process_memory_mb()
        snap["ws_active_clients"] = len(hub.clients)
        snap["udp_discovery_active"] = discovery.active
        return _ok(snap)

    async def auth_token(request: Request) -> Response:
        body = await _read_json(request)
        token = store.issue_token(str(body.get("username", "")), str(body.get("password", "")))
        return _ok({"access_token": token, "token_type": "bearer"})

    async def auth_showcase(request: Request) -> Response:
        # Allowed on local loopback / Android emulator bridge for seamless competition demo
        client_host = request.client.host if request.client else ""
        if client_host not in ("127.0.0.1", "::1", "localhost", "testclient", ""):
            raise ApiProblem(403, "FORBIDDEN", "快速展示登录仅限本机环回环境使用")
        return _ok(store.issue_local_showcase_token())

    async def devices_endpoint(request: Request) -> Response:
        user = _authed_user(request)
        if request.method == "GET":
            return _ok({"devices": store.list_devices(user)})
        body = await _read_json(request)
        return _ok(store.register_device(user, body), status_code=201)

    async def upload_asset(request: Request) -> Response:
        _authed_user(request)
        form = await request.form()
        file = form.get("file")
        if file is None:
            raise ApiProblem(400, "INVALID_INPUT", "缺少 multipart 字段 file")
        raw = await file.read()
        info = store.save_asset(raw, getattr(file, "filename", ""))
        info["url"] = f"/api/v1/assets/{info['asset_id']}"
        return _ok(info, status_code=201)

    async def get_asset(request: Request) -> Response:
        asset_id = request.path_params["asset_id"]
        path = store.resolve_asset_path(asset_id)
        if not path:
            return _err(404, "NOT_FOUND", "素材不存在")
        return FileResponse(path)

    async def get_ela_asset(request: Request) -> Response:
        name = Path(request.path_params["filename"]).name
        path = store.ela_dir / name
        if not path.is_file():
            return _err(404, "NOT_FOUND", "ELA 取证图不存在")
        return FileResponse(path, media_type="image/png")

    async def list_presets(request: Request) -> Response:
        return _ok({"presets": _load_presets()})

    async def preset_image(request: Request) -> Response:
        name = Path(request.path_params["filename"]).name
        path = CASES_DIR / name
        if not path.is_file():
            return _err(404, "NOT_FOUND", "样例图片不存在")
        return FileResponse(path, media_type="image/png")

    async def launch_preset(request: Request) -> Response:
        user = _authed_user(request)
        case_id = request.path_params["case_id"]
        body = await _read_json(request)
        device_id = str(body.get("device_id", "")).strip()
        preset = next((p for p in _load_presets() if p["case_id"] == case_id), None)
        if not preset:
            raise ApiProblem(404, "NOT_FOUND", "样例不存在")

        inputs: List[Dict[str, Any]] = [
            {
                "type": "voice_text" if preset["recommended_origin"] == "watch" else "text",
                "text": preset["text"],
                "source": "watch_voice" if preset["recommended_origin"] == "watch" else "user_share",
            }
        ]
        if preset.get("image_file"):
            img_path = CASES_DIR / preset["image_file"]
            if img_path.is_file():
                saved = store.save_asset(img_path.read_bytes(), preset["image_file"])
                inputs.append({"type": "image", "asset_id": saved["asset_id"], "source": "user_upload"})

        out = store.write_event(
            user,
            "/events",
            {
                "device_id": device_id,
                "client_event_id": body.get("client_event_id") or uid(),
                "title": preset["title"],
                "mode": body.get("mode", "deep"),
                "inputs": inputs,
            },
        )
        return _ok(out, status_code=202)

    async def events_collection(request: Request) -> Response:
        user = _authed_user(request)
        if request.method == "GET":
            limit = int(request.query_params.get("limit", "50"))
            return _ok(store.list_events(user, limit=limit))
        body = await _read_json(request)
        if "client_event_id" not in body and request.headers.get("idempotency-key"):
            body["client_event_id"] = request.headers["idempotency-key"]
        return _ok(store.write_event(user, "/events", body), status_code=202)

    async def event_item(request: Request) -> Response:
        user = _authed_user(request)
        event_id = request.path_params["event_id"]
        if request.method == "DELETE":
            return _ok(store.delete_event(user, event_id))
        return _ok(store.get_event(user, event_id))

    async def event_evidence(request: Request) -> Response:
        user = _authed_user(request)
        event_id = request.path_params["event_id"]
        body = await _read_json(request)
        if "client_event_id" not in body and request.headers.get("idempotency-key"):
            body["client_event_id"] = request.headers["idempotency-key"]
        return _ok(store.write_event(user, f"/events/{event_id}/evidence", body), status_code=202)

    async def event_recheck(request: Request) -> Response:
        user = _authed_user(request)
        event_id = request.path_params["event_id"]
        body = await _read_json(request)
        if "client_event_id" not in body and request.headers.get("idempotency-key"):
            body["client_event_id"] = request.headers["idempotency-key"]
        return _ok(store.write_event(user, f"/events/{event_id}/recheck", body), status_code=202)

    async def task_item(request: Request) -> Response:
        user = _authed_user(request)
        return _ok(store.get_task(user, request.path_params["task_id"]))

    async def mar_config_endpoint(request: Request) -> Response:
        _authed_user(request)
        if request.method == "GET":
            return _ok(get_config().public_dict())
        body = await _read_json(request)
        persist = bool(body.get("persist", True))
        cfg = update_runtime_config(body, persist_local=persist)
        hub.broadcast_threadsafe({"type": "config.updated", "config": cfg.public_dict()})
        return _ok(cfg.public_dict())

    async def mar_config_test(request: Request) -> Response:
        _authed_user(request)
        cfg = get_config()
        if not cfg.has_live_llm:
            return _ok({"ok": False, "engine_mode": cfg.engine_mode, "message": "尚未配置 DeepSeek API Key，当前使用本地混合 MAR 推理引擎。"})
        try:
            client = OpenAI(api_key=cfg.api_key, base_url=cfg.base_url, timeout=15.0)
            resp = await asyncio.to_thread(
                lambda: client.chat.completions.create(
                    model=cfg.model,
                    messages=[{"role": "user", "content": "请回复OK"}],
                    max_tokens=8,
                    temperature=0,
                )
            )
            reply = (resp.choices[0].message.content or "").strip()
            return _ok({"ok": True, "engine_mode": cfg.engine_mode, "model": cfg.model, "message": f"连通成功（{cfg.model}）：{reply}"})
        except Exception as exc:
            return _ok({"ok": False, "engine_mode": cfg.engine_mode, "message": f"连通失败：{str(exc)[:160]}"})

    async def ws_endpoint(websocket: WebSocket) -> None:
        await hub.connect(websocket)
        try:
            await websocket.send_text(
                json.dumps(
                    {
                        "type": "ws.connected",
                        "engine_mode": get_config().engine_mode,
                        "pairing_code": store.pairing_code,
                    },
                    ensure_ascii=False,
                )
            )
            while True:
                msg = await websocket.receive_text()
                if msg == "ping":
                    await websocket.send_text(json.dumps({"type": "pong"}))
        except WebSocketDisconnect:
            pass
        finally:
            hub.disconnect(websocket)

    async def web_index(request: Request) -> Response:
        idx = WEB_DIR / "index.html"
        if not idx.is_file():
            return HTMLResponse("<h1>ZhiYu Backend Ready</h1><p>Web Showcase UI not built yet.</p>")
        return FileResponse(idx)

    async def api_exception_handler(request: Request, exc: ApiProblem) -> Response:
        return _err(exc.status, exc.code, exc.message, exc.retryable)

    @asynccontextmanager
    async def lifespan(_app: Starlette):
        hub.bind_loop(asyncio.get_running_loop())
        discovery.start()
        try:
            yield
        finally:
            discovery.stop()
            store.shutdown()

    routes = [
        Route("/", web_index, methods=["GET"]),
        Route("/api/v1/health", health, methods=["GET"]),
        Route("/api/v1/discovery", discovery_endpoint, methods=["GET"]),
        Route("/api/v1/metrics", metrics_endpoint, methods=["GET"]),
        Route("/api/v1/auth/token", auth_token, methods=["POST"]),
        Route("/api/v1/auth/showcase", auth_showcase, methods=["POST"]),
        Route("/api/v1/devices", devices_endpoint, methods=["GET", "POST"]),
        Route("/api/v1/assets", upload_asset, methods=["POST"]),
        Route("/api/v1/assets/ela/{filename:str}", get_ela_asset, methods=["GET"]),
        Route("/api/v1/assets/{asset_id:str}", get_asset, methods=["GET"]),
        Route("/api/v1/presets", list_presets, methods=["GET"]),
        Route("/api/v1/presets/image/{filename:str}", preset_image, methods=["GET"]),
        Route("/api/v1/presets/{case_id:str}/launch", launch_preset, methods=["POST"]),
        Route("/api/v1/events", events_collection, methods=["GET", "POST"]),
        Route("/api/v1/events/{event_id:str}", event_item, methods=["GET", "DELETE"]),
        Route("/api/v1/events/{event_id:str}/evidence", event_evidence, methods=["POST"]),
        Route("/api/v1/events/{event_id:str}/recheck", event_recheck, methods=["POST"]),
        Route("/api/v1/tasks/{task_id:str}", task_item, methods=["GET"]),
        Route("/api/v1/config/mar", mar_config_endpoint, methods=["GET", "POST"]),
        Route("/api/v1/config/mar/test", mar_config_test, methods=["POST"]),
        WebSocketRoute("/ws", ws_endpoint),
        WebSocketRoute("/api/v1/ws", ws_endpoint),
    ]
    if WEB_DIR.is_dir():
        routes.append(Mount("/static", StaticFiles(directory=str(WEB_DIR)), name="static"))

    app = Starlette(
        routes=routes,
        exception_handlers={ApiProblem: api_exception_handler},
        lifespan=lifespan,
    )

    async def timing_middleware(request: Request, call_next):
        t0 = time.perf_counter()
        response = await call_next(request)
        dt_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        if request.url.path.startswith("/api/v1") and request.url.path != "/api/v1/metrics":
            http_latencies_ms.append(dt_ms)
        response.headers["X-Process-Time-Ms"] = str(dt_ms)
        return response

    app.add_middleware(BaseHTTPMiddleware, dispatch=timing_middleware)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.state.store = store
    app.state.hub = hub
    app.state.discovery = discovery
    return app


app = create_app()

if __name__ == "__main__":
    import uvicorn

    port = int(os.environ.get("ZHIYU_PORT", "18765"))
    print(f"ZhiYu Unified MAR Server -> http://127.0.0.1:{port}/  (API /api/v1, pairing: demo / {app.state.store.pairing_code})", flush=True)
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
