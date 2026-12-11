"""Zero-Configuration LAN Device Auto-Discovery Service (UDP Broadcast Responder + Metadata).

Design Pattern: Responder / Observer Pattern for Cross-Device Discovery.
Allows Android smartphones and Wear OS circular watches on the same Wi-Fi LAN (or emulator bridge)
to automatically locate the ZhiYu MAR Unified Server without typing IP addresses manually.
"""

from __future__ import annotations

import json
import logging
import os
import socket
import threading
from typing import Any, Dict, List, Optional

logger = logging.getLogger("zhiyu.discovery")

DISCOVERY_MAGIC_REQ = "ZHIYU_DISCOVER_V1"
DISCOVERY_MAGIC_ACK = "ZHIYU_DISCOVER_ACK_V1"
DEFAULT_DISCOVERY_PORT = 18766


def get_lan_ipv4_addresses() -> List[str]:
    """Enumerate reachable local RFC1918 / loopback IPv4 addresses."""
    ips: List[str] = []
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.settimeout(0.15)
            probe.connect(("10.255.255.255", 1))
            primary = probe.getsockname()[0]
            if primary and primary not in ips:
                ips.append(primary)
    except Exception:
        pass

    try:
        hostname = socket.gethostname()
        for info in socket.getaddrinfo(hostname, None, socket.AF_INET):
            addr = info[4][0]
            if addr and not addr.startswith("127.") and addr not in ips:
                ips.append(addr)
    except Exception:
        pass

    if "127.0.0.1" not in ips:
        ips.append("127.0.0.1")
    return ips


def build_discovery_payload(
    api_port: int = 18765,
    discovery_port: int = DEFAULT_DISCOVERY_PORT,
    engine_mode: str = "mar-hybrid-local",
) -> Dict[str, Any]:
    lan_ips = get_lan_ipv4_addresses()
    preferred_ip = next((ip for ip in lan_ips if not ip.startswith("127.")), "127.0.0.1")
    return {
        "magic": DISCOVERY_MAGIC_ACK,
        "service": "zhiyu-mar-unified",
        "version": "1.2.0",
        "engine_mode": engine_mode,
        "api_port": api_port,
        "discovery_port": discovery_port,
        "api_path": "/api/v1",
        "preferred_lan_base": f"http://{preferred_ip}:{api_port}/api/v1",
        "emulator_base": f"http://10.0.2.2:{api_port}/api/v1",
        "loopback_base": f"http://127.0.0.1:{api_port}/api/v1",
        "lan_ips": lan_ips,
        "capabilities": [
            "mar_metacognitive_debate",
            "cpu_visual_forensics_cached",
            "udp_lan_discovery",
            "wear_sensor_context_fusion",
            "idempotent_event_versioning",
        ],
    }


class LanDiscoveryResponder:
    """Lightweight background UDP broadcast responder for zero-config Phone/Watch pairing."""

    def __init__(
        self,
        api_port: int = 18765,
        discovery_port: Optional[int] = None,
        bind_host: str = "0.0.0.0",
    ) -> None:
        self.api_port = api_port
        self.requested_port = (
            int(os.environ.get("ZHIYU_DISCOVERY_PORT", str(DEFAULT_DISCOVERY_PORT)))
            if discovery_port is None
            else discovery_port
        )
        self.bind_host = bind_host
        self.bound_port: int = 0
        self._sock: Optional[socket.socket] = None
        self._thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self.requests_served: int = 0

    @property
    def active(self) -> bool:
        return self._sock is not None and self.bound_port > 0 and not self._stop_event.is_set()

    def start(self) -> bool:
        if self.requested_port < 0:
            return False
        if self.active:
            return True
        self._stop_event.clear()
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.settimeout(0.4)
            sock.bind((self.bind_host, self.requested_port))
            self.bound_port = sock.getsockname()[1]
            self._sock = sock
            self._thread = threading.Thread(
                target=self._serve_loop,
                name="zhiyu-udp-discovery",
                daemon=True,
            )
            self._thread.start()
            return True
        except OSError as exc:
            logger.info("UDP LAN discovery responder skipped on port %s: %s", self.requested_port, exc)
            self._sock = None
            self.bound_port = 0
            return False

    def _serve_loop(self) -> None:
        from engine.config import get_config

        while not self._stop_event.is_set() and self._sock is not None:
            try:
                data, addr = self._sock.recvfrom(1024)
            except socket.timeout:
                continue
            except OSError:
                break
            msg = data.decode("utf-8", errors="ignore").strip()
            if msg.startswith(DISCOVERY_MAGIC_REQ):
                payload = build_discovery_payload(
                    api_port=self.api_port,
                    discovery_port=self.bound_port or self.requested_port,
                    engine_mode=get_config().engine_mode,
                )
                raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                try:
                    self._sock.sendto(raw, addr)
                    self.requests_served += 1
                except OSError:
                    pass

    def stop(self) -> None:
        self._stop_event.set()
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=1.0)
        self._thread = None
        self.bound_port = 0
