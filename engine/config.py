"""Runtime configuration for ZhiYu MAR Engine (DeepSeek-first + OpenAI-compatible VLM)."""

from __future__ import annotations

import os
import threading
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Dict, Optional

ROOT_DIR = Path(__file__).resolve().parent.parent
ENV_FILES = [ROOT_DIR / ".env", ROOT_DIR / ".env.local"]


def _load_dotenv() -> None:
    for path in ENV_FILES:
        if not path.is_file():
            continue
        for raw_line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, val = line.split("=", 1)
            key = key.strip()
            val = val.strip().strip('"').strip("'")
            if key and key not in os.environ and val:
                os.environ[key] = val


_load_dotenv()


@dataclass
class MARConfig:
    api_key: str = ""
    base_url: str = "https://api.deepseek.com/v1"
    model: str = "deepseek-chat"
    vision_api_key: str = ""
    vision_base_url: str = ""
    vision_model: str = ""
    temperature: float = 0.0
    default_rounds: int = 2
    deep_rounds: int = 3
    fast_rounds: int = 1
    route_threshold: float = 0.55
    relevance_threshold: float = 0.62
    enable_web_search: bool = True
    serper_api_key: str = ""
    llm_timeout_s: float = 45.0
    search_timeout_s: float = 3.0

    @property
    def has_live_llm(self) -> bool:
        return bool(self.api_key and self.api_key.strip() and not self.api_key.startswith("sk-your"))

    @property
    def has_vision_llm(self) -> bool:
        return bool(self.vision_model and (self.vision_api_key or self.api_key))

    @property
    def engine_mode(self) -> str:
        if self.has_live_llm:
            return "deepseek-mar-live" if "deepseek" in self.base_url.lower() or "deepseek" in self.model.lower() else "llm-mar-live"
        return "mar-hybrid-local"

    def public_dict(self) -> Dict[str, Any]:
        masked = ""
        if self.has_live_llm:
            k = self.api_key.strip()
            masked = f"{k[:6]}...{k[-4:]}" if len(k) > 12 else "configured"
        return {
            "engine_mode": self.engine_mode,
            "has_live_llm": self.has_live_llm,
            "has_vision_llm": self.has_vision_llm,
            "api_key_masked": masked,
            "base_url": self.base_url,
            "model": self.model,
            "vision_model": self.vision_model,
            "default_rounds": self.default_rounds,
            "deep_rounds": self.deep_rounds,
            "route_threshold": self.route_threshold,
            "relevance_threshold": self.relevance_threshold,
            "enable_web_search": self.enable_web_search,
        }


_lock = threading.RLock()
_config: Optional[MARConfig] = None


def _build_initial_config() -> MARConfig:
    api_key = (
        os.environ.get("DEEPSEEK_API_KEY")
        or os.environ.get("MAR_API_KEY")
        or os.environ.get("OPENAI_API_KEY")
        or ""
    ).strip()
    base_url = (
        os.environ.get("DEEPSEEK_BASE_URL")
        or os.environ.get("MAR_BASE_URL")
        or "https://api.deepseek.com/v1"
    ).strip()
    model = (
        os.environ.get("DEEPSEEK_MODEL")
        or os.environ.get("MAR_MODEL")
        or "deepseek-chat"
    ).strip()
    return MARConfig(
        api_key=api_key,
        base_url=base_url,
        model=model,
        vision_api_key=os.environ.get("MAR_VISION_API_KEY", "").strip(),
        vision_base_url=os.environ.get("MAR_VISION_BASE_URL", "").strip(),
        vision_model=os.environ.get("MAR_VISION_MODEL", "").strip(),
        temperature=float(os.environ.get("MAR_TEMPERATURE", "0.0")),
        default_rounds=int(os.environ.get("MAR_DEFAULT_ROUNDS", "2")),
        deep_rounds=int(os.environ.get("MAR_DEEP_ROUNDS", "3")),
        fast_rounds=int(os.environ.get("MAR_FAST_ROUNDS", "1")),
        route_threshold=float(os.environ.get("MAR_ROUTE_THRESHOLD", "0.55")),
        relevance_threshold=float(os.environ.get("MAR_RELEVANCE_THRESHOLD", "0.62")),
        enable_web_search=os.environ.get("MAR_ENABLE_WEB_SEARCH", "true").lower() not in ("0", "false", "no"),
        serper_api_key=os.environ.get("SERPER_API_KEY", "").strip(),
    )


def get_config() -> MARConfig:
    global _config
    with _lock:
        if _config is None:
            _config = _build_initial_config()
        return _config


def update_runtime_config(patch: Dict[str, Any], persist_local: bool = False) -> MARConfig:
    global _config
    with _lock:
        cfg = get_config()
        if "api_key" in patch and patch["api_key"] is not None:
            val = str(patch["api_key"]).strip()
            if val != "__KEEP__":
                cfg.api_key = val
        if "base_url" in patch and patch["base_url"]:
            cfg.base_url = str(patch["base_url"]).strip()
        if "model" in patch and patch["model"]:
            cfg.model = str(patch["model"]).strip()
        if "vision_model" in patch and patch["vision_model"] is not None:
            cfg.vision_model = str(patch["vision_model"]).strip()
        if "vision_base_url" in patch and patch["vision_base_url"] is not None:
            cfg.vision_base_url = str(patch["vision_base_url"]).strip()
        if "vision_api_key" in patch and patch["vision_api_key"] is not None:
            val = str(patch["vision_api_key"]).strip()
            if val != "__KEEP__":
                cfg.vision_api_key = val
        if "enable_web_search" in patch:
            cfg.enable_web_search = bool(patch["enable_web_search"])
        if "default_rounds" in patch:
            cfg.default_rounds = max(1, min(3, int(patch["default_rounds"])))
        if "deep_rounds" in patch:
            cfg.deep_rounds = max(1, min(3, int(patch["deep_rounds"])))
        if persist_local:
            env_path = ROOT_DIR / ".env.local"
            lines = [
                f"DEEPSEEK_API_KEY={cfg.api_key}",
                f"DEEPSEEK_BASE_URL={cfg.base_url}",
                f"DEEPSEEK_MODEL={cfg.model}",
                f"MAR_ENABLE_WEB_SEARCH={'true' if cfg.enable_web_search else 'false'}",
            ]
            if cfg.vision_model:
                lines.append(f"MAR_VISION_MODEL={cfg.vision_model}")
            env_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return cfg
