"""SQLite persistence, cross-device event versioning, idempotency, and async MAR executor."""

from __future__ import annotations

from collections import deque
import concurrent.futures
import hashlib
import hmac
import json
import secrets
import sqlite3
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from engine.mar_engine import MAREngine, VerificationRequest
from engine.visual_forensics import get_forensics_cache_stats


def uid() -> str:
    return str(uuid.uuid4())


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def encode_json(val: Any) -> str:
    return json.dumps(val, ensure_ascii=False, separators=(",", ":"))


class ApiProblem(Exception):
    def __init__(self, status: int, code: str, message: str, retryable: bool = False):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.retryable = retryable


class ZhiYuStore:
    def __init__(
        self,
        state_dir: Path,
        engine: Optional[MAREngine] = None,
        on_broadcast: Optional[Callable[[Dict[str, Any]], None]] = None,
    ):
        self.state_dir = state_dir.resolve()
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.assets_dir = self.state_dir / "assets"
        self.assets_dir.mkdir(exist_ok=True)
        self.ela_dir = self.state_dir / "ela"
        self.ela_dir.mkdir(exist_ok=True)
        self.db_path = self.state_dir / "zhiyu.sqlite"
        self.lock = threading.RLock()
        self.engine = engine or MAREngine()
        self.on_broadcast = on_broadcast

        code_file = self.state_dir / "pairing-code.txt"
        if not code_file.exists():
            code_file.write_text("202688", encoding="ascii")
        self.pairing_code = code_file.read_text(encoding="ascii").strip() or "202688"

        self.pool = concurrent.futures.ThreadPoolExecutor(max_workers=4, thread_name_prefix="mar-worker")
        self._task_latencies_ms: "deque[float]" = deque(maxlen=200)
        self._journal_mode: str = "WAL"
        self._init_db()

    def db(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=15)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        conn.execute("PRAGMA temp_store=MEMORY;")
        return conn

    def _init_db(self) -> None:
        with self.db() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS sessions (
                    digest TEXT PRIMARY KEY,
                    username TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS devices (
                    id TEXT PRIMARY KEY,
                    username TEXT NOT NULL,
                    device_type TEXT NOT NULL,
                    display_name TEXT NOT NULL,
                    capabilities TEXT NOT NULL,
                    last_seen_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS assets (
                    id TEXT PRIMARY KEY,
                    sha256 TEXT NOT NULL,
                    mime_type TEXT NOT NULL,
                    ext TEXT NOT NULL,
                    size INTEGER NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS events (
                    id TEXT PRIMARY KEY,
                    username TEXT NOT NULL,
                    title TEXT NOT NULL,
                    origin_device TEXT NOT NULL,
                    version INTEGER NOT NULL,
                    inputs TEXT NOT NULL,
                    task_id TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS tasks (
                    id TEXT PRIMARY KEY,
                    event_id TEXT NOT NULL,
                    version INTEGER NOT NULL,
                    mode TEXT NOT NULL,
                    status TEXT NOT NULL,
                    phase TEXT NOT NULL,
                    progress INTEGER NOT NULL,
                    detail TEXT NOT NULL,
                    inputs TEXT NOT NULL,
                    result TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS writes (
                    client_key TEXT PRIMARY KEY,
                    body_hash TEXT NOT NULL,
                    response TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_events_user_updated ON events(username, updated_at DESC);
                CREATE INDEX IF NOT EXISTS idx_tasks_event_ver ON tasks(event_id, version ASC);
                CREATE INDEX IF NOT EXISTS idx_devices_user ON devices(username);
                """
            )
            jm = conn.execute("PRAGMA journal_mode;").fetchone()
            if jm:
                self._journal_mode = str(jm[0]).upper()
            pending = [
                r["id"]
                for r in conn.execute("SELECT id FROM tasks WHERE status IN ('queued', 'running')")
            ]
        for task_id in pending:
            self.pool.submit(self._execute_task, task_id)

    def _emit(self, payload: Dict[str, Any]) -> None:
        if self.on_broadcast:
            try:
                self.on_broadcast(payload)
            except Exception:
                pass

    # ------------------------------------------------------------------
    # Auth & Device Management
    # ------------------------------------------------------------------
    def issue_token(self, username: str, password: str) -> str:
        if username != "demo" or not hmac.compare_digest(str(password), self.pairing_code):
            raise ApiProblem(401, "UNAUTHORIZED", "账号或配对码错误")
        return self._create_session(username)

    def issue_local_showcase_token(self) -> Dict[str, Any]:
        """Convenience session for localhost Web showcase + virtual phone/watch."""
        token = self._create_session("demo")
        phone_id = self.ensure_named_device("demo", "mobile", "知域旗舰手机 · 展示端", ["text", "image", "share"])
        watch_id = self.ensure_named_device("demo", "watch", "知域圆屏手表 · 展示端", ["voice_text", "watch_chip", "haptic"])
        return {
            "access_token": token,
            "pairing_code": self.pairing_code,
            "phone_device_id": phone_id,
            "watch_device_id": watch_id,
        }

    def _create_session(self, username: str) -> str:
        token = secrets.token_urlsafe(32)
        digest = hashlib.sha256(token.encode("utf-8")).hexdigest()
        with self.lock, self.db() as conn:
            conn.execute("INSERT INTO sessions VALUES (?, ?, ?)", (digest, username, utc_now()))
        return token

    def verify_token(self, token: str) -> str:
        if not token:
            raise ApiProblem(401, "UNAUTHORIZED", "缺少访问令牌，请重新绑定设备")
        digest = hashlib.sha256(token.encode("utf-8")).hexdigest()
        with self.db() as conn:
            row = conn.execute("SELECT username FROM sessions WHERE digest=?", (digest,)).fetchone()
        if not row:
            raise ApiProblem(401, "UNAUTHORIZED", "连接已失效，请重新绑定")
        return row["username"]

    def ensure_named_device(
        self, username: str, device_type: str, display_name: str, capabilities: List[str]
    ) -> str:
        with self.lock, self.db() as conn:
            row = conn.execute(
                "SELECT id FROM devices WHERE username=? AND device_type=? AND display_name=?",
                (username, device_type, display_name),
            ).fetchone()
            now = utc_now()
            if row:
                conn.execute("UPDATE devices SET last_seen_at=? WHERE id=?", (now, row["id"]))
                return row["id"]
            dev_id = uid()
            conn.execute(
                "INSERT INTO devices VALUES (?, ?, ?, ?, ?, ?)",
                (dev_id, username, device_type, display_name, encode_json(capabilities), now),
            )
            return dev_id

    def register_device(self, username: str, body: Dict[str, Any]) -> Dict[str, Any]:
        kind = str(body.get("device_type", "")).strip()
        if kind not in ("watch", "mobile", "phone"):
            raise ApiProblem(400, "INVALID_INPUT", "设备类型必须为 watch / mobile / phone")
        norm_kind = "watch" if kind == "watch" else "mobile"
        name = str(body.get("display_name") or ("知域手表" if norm_kind == "watch" else "知域手机")).strip()[:60]
        caps = body.get("capabilities")
        if not isinstance(caps, list):
            caps = ["voice_text", "watch_chip"] if norm_kind == "watch" else ["text", "image"]
        dev_id = uid()
        now = utc_now()
        with self.lock, self.db() as conn:
            conn.execute(
                "INSERT INTO devices VALUES (?, ?, ?, ?, ?, ?)",
                (dev_id, username, norm_kind, name, encode_json(caps), now),
            )
        self._emit({"type": "device.registered", "device_id": dev_id, "device_type": norm_kind, "display_name": name})
        return {"device_id": dev_id, "device_type": norm_kind, "display_name": name}

    def list_devices(self, username: str) -> List[Dict[str, Any]]:
        with self.db() as conn:
            rows = conn.execute(
                "SELECT * FROM devices WHERE username=? ORDER BY last_seen_at DESC", (username,)
            ).fetchall()
        return [
            {
                "device_id": r["id"],
                "device_type": r["device_type"],
                "display_name": r["display_name"],
                "capabilities": json.loads(r["capabilities"]),
                "last_seen_at": r["last_seen_at"],
            }
            for r in rows
        ]

    # ------------------------------------------------------------------
    # Assets (PNG / JPEG up to 10 MB)
    # ------------------------------------------------------------------
    def save_asset(self, raw: bytes, filename: str = "") -> Dict[str, Any]:
        if not raw or len(raw) > 10 * 1024 * 1024:
            raise ApiProblem(413, "FILE_TOO_LARGE", "图像为空或超过 10MB 限制")
        if raw.startswith(b"\x89PNG\r\n\x1a\n"):
            mime, ext = "image/png", "png"
        elif raw.startswith(b"\xff\xd8\xff"):
            mime, ext = "image/jpeg", "jpg"
        else:
            raise ApiProblem(400, "INVALID_INPUT", "仅支持 PNG 或 JPEG 图像文件")
        sha = hashlib.sha256(raw).hexdigest()
        asset_id = uid()
        file_path = self.assets_dir / f"{sha}.{ext}"
        if not file_path.exists():
            file_path.write_bytes(raw)
        with self.lock, self.db() as conn:
            conn.execute(
                "INSERT INTO assets VALUES (?, ?, ?, ?, ?, ?)",
                (asset_id, sha, mime, ext, len(raw), utc_now()),
            )
        return {"asset_id": asset_id, "mime_type": mime, "sha256": sha, "size": len(raw)}

    def resolve_asset_path(self, asset_id: str) -> Optional[Path]:
        if not asset_id:
            return None
        with self.db() as conn:
            row = conn.execute("SELECT sha256, ext FROM assets WHERE id=?", (asset_id,)).fetchone()
        if not row:
            return None
        p = self.assets_dir / f"{row['sha256']}.{row['ext']}"
        return p if p.is_file() else None

    # ------------------------------------------------------------------
    # Events, Incremental Evidence, Recheck & Versioning
    # ------------------------------------------------------------------
    def write_event(self, username: str, route: str, body: Dict[str, Any]) -> Dict[str, Any]:
        client_key = body.get("client_event_id")
        device_id = str(body.get("device_id", "")).strip()
        if not isinstance(client_key, str) or not 1 <= len(client_key) <= 128:
            raise ApiProblem(400, "INVALID_INPUT", "缺少有效的 client_event_id 幂等标识")

        fingerprint = hashlib.sha256(
            (username + "|" + route + "|" + json.dumps(body, sort_keys=True, ensure_ascii=False)).encode("utf-8")
        ).hexdigest()

        with self.lock, self.db() as conn:
            conn.execute("BEGIN IMMEDIATE")
            dev = conn.execute(
                "SELECT id, device_type, display_name FROM devices WHERE id=? AND username=?",
                (device_id, username),
            ).fetchone()
            if not dev:
                raise ApiProblem(403, "FORBIDDEN", "设备未绑定或无权访问")
            dev_type = dev["device_type"]
            conn.execute("UPDATE devices SET last_seen_at=? WHERE id=?", (utc_now(), device_id))

            prev_write = conn.execute("SELECT * FROM writes WHERE client_key=?", (client_key,)).fetchone()
            if prev_write:
                if prev_write["body_hash"] != fingerprint:
                    raise ApiProblem(409, "VERSION_CONFLICT", "同一提交标识内容发生变更")
                return json.loads(prev_write["response"])

            is_create = route == "/events"
            is_recheck = route.endswith("/recheck")
            mode = str(body.get("mode", "deep")).strip()
            if mode not in ("fast", "deep"):
                mode = "deep"

            inputs: List[Dict[str, Any]] = []
            if is_create:
                event_id = uid()
                version = 1
                title = str(body.get("title", "")).strip()[:120]
                if not title:
                    # Auto-derive short title from first text input
                    first_txt = next(
                        (
                            str(x.get("text", "")).strip()
                            for x in (body.get("inputs") or [])
                            if isinstance(x, dict) and x.get("text")
                        ),
                        "",
                    )
                    title = first_txt[:26] if first_txt else "多模态可信核验"
                origin_device = "watch" if dev_type == "watch" else "phone"
                created_at = utc_now()
            else:
                parts = route.strip("/").split("/")
                event_id = parts[1]
                row = conn.execute(
                    "SELECT * FROM events WHERE id=? AND username=?", (event_id, username)
                ).fetchone()
                if not row:
                    raise ApiProblem(404, "NOT_FOUND", "事件不存在或无权访问")
                version = row["version"] + 1
                title = row["title"]
                origin_device = row["origin_device"]
                created_at = row["created_at"]
                inputs = json.loads(row["inputs"])

            entries = body.get("inputs", [])
            if not isinstance(entries, list) or len(entries) > 12 or (not is_recheck and not entries):
                raise ApiProblem(400, "INVALID_INPUT", "缺少有效输入条目")

            for item in entries:
                if not isinstance(item, dict):
                    raise ApiProblem(400, "INVALID_INPUT", "输入项格式错误")
                kind = str(item.get("type", "")).strip()
                entry: Dict[str, Any] = {
                    "type": kind,
                    "input_id": uid(),
                    "device_id": device_id,
                    "device_type": "watch" if dev_type == "watch" else "phone",
                    "device_name": dev["display_name"],
                    "version": version,
                    "source": str(item.get("source") or ("watch_input" if dev_type == "watch" else "phone_input"))[:48],
                    "captured_at": str(item.get("captured_at") or utc_now())[:40],
                }
                if kind in ("text", "voice_text", "watch_chip"):
                    txt = item.get("text")
                    if not isinstance(txt, str) or not 0 < len(txt.strip()) <= 2400:
                        raise ApiProblem(400, "INVALID_INPUT", "文字输入不能为空或超过 2400 字")
                    entry["text"] = txt.strip()
                    if item.get("chip_label"):
                        entry["chip_label"] = str(item["chip_label"])[:24]
                elif kind == "image":
                    aid = str(item.get("asset_id", "")).strip()
                    if not conn.execute("SELECT 1 FROM assets WHERE id=?", (aid,)).fetchone():
                        raise ApiProblem(400, "INVALID_INPUT", "图像素材 asset_id 不存在")
                    entry["asset_id"] = aid
                else:
                    raise ApiProblem(400, "INVALID_INPUT", f"不支持的输入类型: {kind}")

                amb = item.get("ambient_context")
                if isinstance(amb, dict) and amb:
                    entry["ambient_context"] = {
                        "motion_state": str(amb.get("motion_state", "stationary"))[:24],
                        "linear_accel_mps2": float(amb.get("linear_accel_mps2", 0.0) or 0.0),
                        "gesture_triggered": bool(amb.get("gesture_triggered", False)),
                        "interaction_modality": str(amb.get("interaction_modality", kind))[:24],
                    }
                inputs.append(entry)

            task_id = uid()
            now = utc_now()
            inputs_json = encode_json(inputs)
            conn.execute(
                "INSERT INTO tasks VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, ?, ?)",
                (task_id, event_id, version, mode, "queued", "prepare", 5, "已进入 MAR 异步核验队列", inputs_json, now, now),
            )
            conn.execute(
                "INSERT OR REPLACE INTO events VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (event_id, username, title, origin_device, version, inputs_json, task_id, created_at, now),
            )
            out = {
                "event_id": event_id,
                "task_id": task_id,
                "version": version,
                "status": "queued",
                "origin_device": origin_device,
            }
            conn.execute(
                "INSERT INTO writes VALUES (?, ?, ?, ?)",
                (client_key, fingerprint, encode_json(out), now),
            )

        self._emit(
            {
                "type": "task.updated",
                "message_id": uid(),
                "event_id": event_id,
                "task_id": task_id,
                "version": version,
                "status": "queued",
                "phase": "prepare",
                "progress": 8,
                "title": title,
                "origin_device": origin_device,
                "triggered_by": "watch" if dev_type == "watch" else "phone",
                "detail": "正在启动 MAR 元认知多智能体核验…",
            }
        )
        self.pool.submit(self._execute_task, task_id)
        return out

    def _execute_task(self, task_id: str) -> None:
        with self.db() as conn:
            task = conn.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
            if not task:
                return
            event_row = conn.execute("SELECT * FROM events WHERE id=?", (task["event_id"],)).fetchone()
            prev_row = conn.execute(
                "SELECT result FROM tasks WHERE event_id=? AND version < ? AND status='completed' ORDER BY version DESC LIMIT 1",
                (task["event_id"], task["version"]),
            ).fetchone()
            conn.execute(
                "UPDATE tasks SET status='running', phase='prepare', progress=10, updated_at=? WHERE id=?",
                (utc_now(), task_id),
            )

        event_id = task["event_id"]
        version = task["version"]
        title = event_row["title"] if event_row else "多模态核验"
        previous_result = json.loads(prev_row["result"]) if (prev_row and prev_row["result"]) else None

        def on_progress(phase: str, info: Dict[str, Any]) -> None:
            pct = int(info.get("progress", 25))
            detail = str(info.get("detail", ""))
            with self.db() as conn:
                conn.execute(
                    "UPDATE tasks SET phase=?, progress=?, detail=?, updated_at=? WHERE id=?",
                    (phase, pct, detail, utc_now(), task_id),
                )
            self._emit(
                {
                    "type": "task.progress",
                    "message_id": uid(),
                    "event_id": event_id,
                    "task_id": task_id,
                    "version": version,
                    "status": "running",
                    "phase": phase,
                    "progress": pct,
                    "detail": detail,
                    "title": title,
                }
            )

        try:
            req = VerificationRequest(
                event_id=event_id,
                task_id=task_id,
                version=version,
                title=title,
                inputs=json.loads(task["inputs"]),
                asset_resolver=self.resolve_asset_path,
                ela_output_dir=self.ela_dir,
                previous_result=previous_result,
                mode=task["mode"],
            )
            t_task0 = time.perf_counter()
            result = self.engine.verify(req, on_progress=on_progress)
            self._task_latencies_ms.append(round((time.perf_counter() - t_task0) * 1000.0, 2))
            status = "completed"
            phase = "finalize"
            progress = 100
            detail = result.get("watch_headline") or "核验完成"
        except Exception as exc:
            result = {
                "error": {
                    "code": "ENGINE_UNAVAILABLE",
                    "message": f"核验服务执行异常：{str(exc)[:140]}",
                }
            }
            status = "failed"
            phase = "finalize"
            progress = 100
            detail = "核验执行失败，请重试"

        now = utc_now()
        with self.lock, self.db() as conn:
            conn.execute(
                "UPDATE tasks SET status=?, phase=?, progress=?, detail=?, result=?, updated_at=? WHERE id=?",
                (status, phase, progress, detail, encode_json(result), now, task_id),
            )
            # Only update event timestamp if this task is latest version (never overwrite newer version!)
            cur_ev = conn.execute("SELECT version FROM events WHERE id=?", (event_id,)).fetchone()
            if cur_ev and cur_ev["version"] == version:
                conn.execute("UPDATE events SET updated_at=? WHERE id=?", (now, event_id))

        # Broadcast final update + watch haptic cue
        self._emit(
            {
                "type": "task.updated",
                "message_id": uid(),
                "event_id": event_id,
                "task_id": task_id,
                "version": version,
                "status": status,
                "phase": phase,
                "progress": 100,
                "title": title,
                "verdict": result.get("verdict"),
                "distortion_type": result.get("distortion_type"),
                "summary": result.get("summary"),
                "watch_headline": result.get("watch_headline"),
                "watch_brief": result.get("watch_brief"),
                "watch_alert_level": result.get("watch_alert_level", "caution"),
                "haptic_pattern": {
                    "danger": "triple_urgent",
                    "caution": "double_gentle",
                    "safe": "single_confirm",
                }.get(result.get("watch_alert_level", "caution"), "double_gentle"),
            }
        )

    def _serialize_event(self, conn: sqlite3.Connection, row: sqlite3.Row, include_detail: bool) -> Dict[str, Any]:
        task = conn.execute("SELECT * FROM tasks WHERE id=?", (row["task_id"],)).fetchone()
        result = json.loads(task["result"]) if (task and task["result"]) else None
        inputs = json.loads(row["inputs"])
        img_asset = next((i.get("asset_id") for i in inputs if i.get("type") == "image"), None)
        watch_count = sum(1 for i in inputs if i.get("device_type") == "watch")
        phone_count = sum(1 for i in inputs if i.get("device_type") != "watch")

        out: Dict[str, Any] = {
            "event_id": row["id"],
            "title": row["title"],
            "origin_device": row["origin_device"],
            "latest_version": row["version"],
            "version": row["version"],
            "task_id": task["id"] if task else row["task_id"],
            "status": task["status"] if task else "queued",
            "phase": task["phase"] if task else "prepare",
            "progress": task["progress"] if task else 0,
            "detail": task["detail"] if task else "",
            "has_image": bool(img_asset),
            "image_asset_id": img_asset,
            "phone_inputs": phone_count,
            "watch_inputs": watch_count,
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }
        if result and "error" not in result:
            out.update(
                verdict=result.get("verdict"),
                distortion_type=result.get("distortion_type"),
                evidence_sufficiency=result.get("evidence_sufficiency"),
                summary=result.get("summary"),
                watch_headline=result.get("watch_headline"),
                watch_brief=result.get("watch_brief"),
                watch_alert_level=result.get("watch_alert_level"),
                domain_tags=(result.get("mar_trace") or {}).get("domain_tags", []),
            )
        if include_detail:
            out["inputs"] = inputs
            out["result"] = result
            history = []
            for h in conn.execute(
                "SELECT * FROM tasks WHERE event_id=? ORDER BY version ASC", (row["id"],)
            ):
                hr = json.loads(h["result"]) if h["result"] else {}
                history.append(
                    {
                        "version": h["version"],
                        "task_id": h["id"],
                        "status": h["status"],
                        "verdict": hr.get("verdict"),
                        "distortion_type": hr.get("distortion_type"),
                        "summary": hr.get("summary"),
                        "watch_headline": hr.get("watch_headline"),
                        "updated_at": h["updated_at"],
                        "input_count": len(json.loads(h["inputs"])),
                    }
                )
            out["history"] = history
        return out

    def list_events(self, username: str, limit: int = 50) -> Dict[str, Any]:
        with self.db() as conn:
            rows = conn.execute(
                "SELECT * FROM events WHERE username=? ORDER BY updated_at DESC LIMIT ?",
                (username, max(1, min(limit, 100))),
            ).fetchall()
            items = [self._serialize_event(conn, r, include_detail=False) for r in rows]
        return {"items": items, "next_cursor": None}

    def get_event(self, username: str, event_id: str) -> Dict[str, Any]:
        with self.db() as conn:
            row = conn.execute(
                "SELECT * FROM events WHERE id=? AND username=?", (event_id, username)
            ).fetchone()
            if not row:
                raise ApiProblem(404, "NOT_FOUND", "未找到该核验事件")
            return self._serialize_event(conn, row, include_detail=True)

    def delete_event(self, username: str, event_id: str) -> Dict[str, Any]:
        with self.lock, self.db() as conn:
            row = conn.execute(
                "SELECT id FROM events WHERE id=? AND username=?", (event_id, username)
            ).fetchone()
            if not row:
                raise ApiProblem(404, "NOT_FOUND", "事件不存在")
            conn.execute("DELETE FROM tasks WHERE event_id=?", (event_id,))
            conn.execute("DELETE FROM events WHERE id=?", (event_id,))
        self._emit({"type": "event.deleted", "event_id": event_id})
        return {"deleted": True, "event_id": event_id}

    def get_task(self, username: str, task_id: str) -> Dict[str, Any]:
        with self.db() as conn:
            row = conn.execute(
                """
                SELECT t.* FROM tasks t
                JOIN events e ON e.id = t.event_id
                WHERE t.id=? AND e.username=?
                """,
                (task_id, username),
            ).fetchone()
            if not row:
                raise ApiProblem(404, "NOT_FOUND", "未找到任务")
            return {
                "task_id": row["id"],
                "event_id": row["event_id"],
                "version": row["version"],
                "mode": row["mode"],
                "status": row["status"],
                "phase": row["phase"],
                "progress": row["progress"],
                "detail": row["detail"],
                "result": json.loads(row["result"]) if row["result"] else None,
            }

    def get_performance_snapshot(self) -> Dict[str, Any]:
        lats = sorted(self._task_latencies_ms)
        n = len(lats)
        task_stats = {
            "completed_samples": n,
            "mean_ms": round(sum(lats) / n, 2) if n else 0.0,
            "p50_ms": lats[n // 2] if n else 0.0,
            "p95_ms": lats[min(n - 1, int(n * 0.95))] if n else 0.0,
        }
        with self.db() as conn:
            ev_count = conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]
            task_count = conn.execute("SELECT COUNT(*) FROM tasks").fetchone()[0]
            dev_count = conn.execute("SELECT COUNT(*) FROM devices").fetchone()[0]
        return {
            "sqlite_journal_mode": self._journal_mode,
            "worker_threads": 4,
            "counts": {"events": ev_count, "tasks": task_count, "devices": dev_count},
            "mar_task_latency": task_stats,
            "forensics_cache": get_forensics_cache_stats(),
        }

    def shutdown(self) -> None:
        self.pool.shutdown(wait=False)
