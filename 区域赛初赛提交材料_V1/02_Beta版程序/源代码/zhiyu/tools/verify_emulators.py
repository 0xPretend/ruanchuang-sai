"""Automated real dual-emulator (Android Phone + Wear OS Circular Watch) verification & screenshot capture."""

from __future__ import annotations

import os
import re
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parent.parent
TOOLCHAIN = ROOT.parent / "work" / "toolchain"
SDK = TOOLCHAIN / "sdk"
EMU_USER = TOOLCHAIN / "emulator-user"
ADB = SDK / "platform-tools" / "adb.exe"
EMU = SDK / "emulator" / "emulator.exe"
SHOTS = ROOT / "demo" / "screenshots"
SHOTS.mkdir(parents=True, exist_ok=True)


def make_env() -> dict:
    env = dict(os.environ)
    env.update(
        ANDROID_HOME=str(SDK),
        ANDROID_SDK_ROOT=str(SDK),
        ANDROID_USER_HOME=str(EMU_USER),
        ANDROID_EMULATOR_HOME=str(EMU_USER),
        ANDROID_AVD_HOME=str(EMU_USER / "avd"),
        ANDROID_ADB_SERVER_PORT="5041",
        ADB_SERVER_PORT="5041",
        ANDROID_VENDOR_KEYS=str(EMU_USER / "adbkey"),
    )
    return env


ENV = make_env()


def adb(*args, check=True, timeout=30) -> str:
    res = subprocess.run(
        [str(ADB), "-P", "5041", *args],
        env=ENV,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )
    if check and res.returncode != 0:
        raise RuntimeError(f"adb {args} failed: {res.stderr.strip() or res.stdout.strip()}")
    return res.stdout.strip()


def screencap(serial: str, out_path: Path) -> None:
    raw = subprocess.check_output(
        [str(ADB), "-P", "5041", "-s", serial, "exec-out", "screencap", "-p"],
        env=ENV,
        timeout=20,
    )
    out_path.write_bytes(raw)
    print(f"Captured {out_path.name} ({len(raw):,} bytes)", flush=True)


def dump_ui(serial: str) -> ET.Element:
    adb("-s", serial, "shell", "uiautomator", "dump", "/sdcard/ui.xml")
    xml_text = adb("-s", serial, "shell", "cat", "/sdcard/ui.xml")
    idx = xml_text.find("<?xml")
    if idx > 0:
        xml_text = xml_text[idx:]
    return ET.fromstring(xml_text)


def find_and_tap(serial: str, substring: str, timeout: float = 12.0, scroll_if_missing: bool = True) -> bool:
    deadline = time.monotonic() + timeout
    swiped = 0
    while time.monotonic() < deadline:
        try:
            tree = dump_ui(serial)
            for node in tree.iter("node"):
                txt = node.attrib.get("text", "") + " " + node.attrib.get("content-desc", "")
                if substring in txt:
                    b = node.attrib.get("bounds", "")
                    m = re.match(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]", b)
                    if m:
                        x1, y1, x2, y2 = map(int, m.groups())
                        cx, cy = (x1 + x2) // 2, (y1 + y2) // 2
                        adb("-s", serial, "shell", "input", "tap", str(cx), str(cy))
                        print(f"[{serial}] Tapped '{substring}' at ({cx},{cy})", flush=True)
                        return True
            if scroll_if_missing and swiped < 3:
                swiped += 1
                adb("-s", serial, "shell", "input", "swipe", "190", "300", "190", "120", "250")
                time.sleep(0.6)
                continue
        except Exception:
            pass
        time.sleep(0.8)
    print(f"[{serial}] WARN: Could not find '{substring}'", flush=True)
    return False


def wait_for_text(serial: str, substring: str, timeout: float = 20.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            tree = dump_ui(serial)
            for node in tree.iter("node"):
                txt = node.attrib.get("text", "")
                if substring in txt:
                    return True
        except Exception:
            pass
        time.sleep(0.9)
    return False


def list_booted() -> dict:
    groups = {"phone": None, "watch": None}
    out = adb("devices", check=False)
    for line in out.splitlines():
        if line.startswith("emulator-") and "\tdevice" in line:
            ser = line.split()[0]
            boot = adb("-s", ser, "shell", "getprop", "sys.boot_completed", check=False)
            if boot == "1":
                ch = adb("-s", ser, "shell", "getprop", "ro.build.characteristics", check=False)
                if "watch" in ch:
                    groups["watch"] = ser
                else:
                    groups["phone"] = ser
    return groups


def main():
    state_dir = ROOT / ".verify_state"
    if state_dir.exists():
        import shutil
        shutil.rmtree(state_dir, ignore_errors=True)
    state_dir.mkdir(parents=True, exist_ok=True)
    (state_dir / "pairing-code.txt").write_text("202688", encoding="ascii")

    # 1. Start real backend server
    srv_env = dict(os.environ, ZHIYU_STATE_DIR=str(state_dir), ZHIYU_PORT="18765")
    srv = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "backend.app:app", "--host", "127.0.0.1", "--port", "18765"],
        cwd=str(ROOT),
        env=srv_env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    spawned_emus = []
    try:
        for _ in range(40):
            try:
                with urlopen("http://127.0.0.1:18765/api/v1/health", timeout=1) as r:
                    if r.status == 200:
                        break
            except Exception:
                time.sleep(0.25)
        else:
            raise RuntimeError("Backend server failed to start")
        print("Backend healthy on 127.0.0.1:18765", flush=True)

        # 2. Boot emulators headless if not already running
        groups = list_booted()
        for kind, avd, port, ram in [
            ("phone", "Zhiyu_phone", "5582", "1232"),
            ("watch", "Zhiyu_watch", "5584", "1024"),
        ]:
            if groups[kind]:
                continue
            log_p = state_dir / f"{kind}-emu.log"
            cmd = [
                str(EMU),
                "-avd", avd,
                "-port", port,
                "-no-window",
                "-no-snapshot",
                "-no-audio",
                "-no-boot-anim",
                "-gpu", "swiftshader_indirect",
                "-memory", ram,
                "-cores", "2",
                "-no-metrics",
                "-feature", "-Vulkan",
            ]
            p = subprocess.Popen(cmd, env=ENV, stdout=log_p.open("wb"), stderr=subprocess.STDOUT)
            spawned_emus.append((kind, port, p))
            print(f"Booting {avd} (pid {p.pid})...", flush=True)

        deadline = time.monotonic() + 180
        while time.monotonic() < deadline:
            groups = list_booted()
            if groups["phone"] and groups["watch"]:
                break
            time.sleep(2.5)
        if not (groups["phone"] and groups["watch"]):
            raise RuntimeError(f"Emulators failed to boot: {groups}")
        phone, watch = groups["phone"], groups["watch"]
        print(f"Both emulators ready: phone={phone}, watch={watch}", flush=True)

        # Wake & unlock screens
        for ser in (phone, watch):
            adb("-s", ser, "shell", "input", "keyevent", "KEYCODE_WAKEUP", check=False)
            adb("-s", ser, "shell", "wm", "dismiss-keyguard", check=False)

        # 3. Uninstall any old debug-signed build & install fresh signed APKs
        adb("-s", phone, "uninstall", "cn.zhiyu.mobile", check=False)
        adb("-s", watch, "uninstall", "cn.zhiyu.watch", check=False)
        adb("-s", phone, "install", "-r", str(ROOT / "apk" / "zhiyu-phone.apk"))
        adb("-s", watch, "install", "-r", str(ROOT / "apk" / "zhiyu-watch.apk"))

        # 4. Launch both apps & wait until Wear OS SystemUI finishes "Starting..." overlay
        adb("-s", phone, "shell", "am", "start", "-W", "-n", "cn.zhiyu.mobile/.PhoneActivity")
        for _ in range(25):
            adb("-s", watch, "shell", "input", "keyevent", "KEYCODE_WAKEUP", check=False)
            adb("-s", watch, "shell", "am", "start", "-W", "-n", "cn.zhiyu.watch/.WatchActivity", check=False)
            time.sleep(2.0)
            if wait_for_text(watch, "连接知域服务", timeout=2.5):
                break

        find_and_tap(phone, "一键绑定知域服务", timeout=12)
        for _ in range(3):
            find_and_tap(watch, "一键配对绑定", timeout=10)
            if wait_for_text(watch, "今日守护", timeout=6):
                break
        assert wait_for_text(watch, "今日守护", timeout=15), "Watch did not reach home screen after binding"
        time.sleep(1.5)

        screencap(watch, SHOTS / "01-watch-home-orb.png")
        screencap(phone, SHOTS / "02-phone-feed.png")

        # 5. Open Phone Compose & launch Case 1 (MAR Paper Fig.3 Lego Dragon!)
        find_and_tap(phone, "图文采集", timeout=10)
        time.sleep(1.5)
        screencap(phone, SHOTS / "03-phone-compose.png")
        find_and_tap(phone, "布莱顿海滩乐高龙", timeout=12)
        assert wait_for_text(phone, "待核实", timeout=45), "Phone did not show V1 待核实"
        time.sleep(1.5)
        screencap(phone, SHOTS / "04-phone-lego-v1.png")

        # 6. Watch receives V1 -> open Sentinel -> inspect 1-tap Metacognitive Chips!
        assert wait_for_text(watch, "图文待确认", timeout=15), "Watch did not sync V1 图文待确认"
        find_and_tap(watch, "图文待确认", timeout=10)
        assert wait_for_text(watch, "带回家后补拍", timeout=15), "Watch did not display 1-tap chip 带回家后补拍"
        time.sleep(1.0)
        screencap(watch, SHOTS / "05-watch-lego-v1-chips.png")

        # 7. Watch 1-tap chip -> V2 Metacognitive Reversal!
        find_and_tap(watch, "带回家后补拍", timeout=10)
        assert wait_for_text(watch, "证据支持属实", timeout=25), "Watch did not flip to V2 证据支持属实"
        time.sleep(1.0)
        screencap(watch, SHOTS / "06-watch-lego-v2-supported.png")

        assert wait_for_text(phone, "V2 · 证据支持", timeout=20), "Phone did not sync V2 证据支持"
        time.sleep(1.0)
        screencap(phone, SHOTS / "07-phone-lego-v2-diff.png")

        # 8. Watch-First Independent Voice Check (Health Rumor!)
        find_and_tap(watch, "返回表盘", timeout=10)
        time.sleep(1.0)
        adb("-s", watch, "shell", "input", "tap", "192", "185")  # Tap center VoiceOrbView
        time.sleep(1.2)
        screencap(watch, SHOTS / "08-watch-voice-hub.png")
        find_and_tap(watch, "白醋泡鸡蛋治糖尿病", timeout=10)
        assert wait_for_text(watch, "健康谣言", timeout=25), "Watch-first health check did not complete"
        time.sleep(1.0)
        screencap(watch, SHOTS / "09-watch-danger-alert.png")

        # 9. Phone launches Case 4 (Bridge AIGC) & toggles REAL ELA Forensic Heatmap!
        find_and_tap(phone, "图文采集", timeout=10)
        time.sleep(1.2)
        find_and_tap(phone, "网红跨海大桥", timeout=12)
        assert wait_for_text(phone, "切换 ELA 热力图", timeout=25), "Bridge ELA button not visible"
        find_and_tap(phone, "切换 ELA 热力图", timeout=10)
        time.sleep(1.8)
        screencap(phone, SHOTS / "10-phone-ela-heatmap.png")

        print("ALL DUAL-EMULATOR SCENARIOS & SCREENSHOTS VERIFIED SUCCESSFULLY!", flush=True)
    finally:
        for _, port, p in spawned_emus:
            adb("-s", f"emulator-{port}", "emu", "kill", check=False)
            try:
                p.wait(timeout=8)
            except Exception:
                p.terminate()
        srv.terminate()
        try:
            srv.wait(timeout=6)
        except Exception:
            srv.kill()


if __name__ == "__main__":
    main()
