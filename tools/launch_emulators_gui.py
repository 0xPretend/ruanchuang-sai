"""Launch visible interactive Android Phone + Wear OS Watch emulators and open both ZhiYu APKs."""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOLCHAIN = ROOT.parent / "work" / "toolchain"
SDK = TOOLCHAIN / "sdk"
EMU_USER = TOOLCHAIN / "emulator-user"
ADB = [str(SDK / "platform-tools" / "adb.exe"), "-P", "5041"]
EMU = str(SDK / "emulator" / "emulator.exe")

ENV = dict(
    os.environ,
    ANDROID_HOME=str(SDK),
    ANDROID_SDK_ROOT=str(SDK),
    ANDROID_USER_HOME=str(EMU_USER),
    ANDROID_EMULATOR_HOME=str(EMU_USER),
    ANDROID_AVD_HOME=str(EMU_USER / "avd"),
    ANDROID_ADB_SERVER_PORT="5041",
    ADB_SERVER_PORT="5041",
    ANDROID_VENDOR_KEYS=str(EMU_USER / "adbkey"),
)


def adb(*args, check=True) -> str:
    r = subprocess.run([*ADB, *args], env=ENV, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=35)
    if check and r.returncode != 0:
        raise RuntimeError(r.stderr.strip() or r.stdout.strip())
    return r.stdout.strip()


def booted() -> dict:
    res = {"phone": None, "watch": None}
    for line in adb("devices", check=False).splitlines():
        if line.startswith("emulator-") and "\tdevice" in line:
            ser = line.split()[0]
            if adb("-s", ser, "shell", "getprop", "sys.boot_completed", check=False) == "1":
                ch = adb("-s", ser, "shell", "getprop", "ro.build.characteristics", check=False)
                res["watch" if "watch" in ch else "phone"] = ser
    return res


def main():
    keep_alive = "--keep-alive" in sys.argv
    cur = booted()
    procs = []
    for kind, avd, port in [("phone", "Zhiyu_phone", "5582"), ("watch", "Zhiyu_watch", "5584")]:
        if cur[kind]:
            print(f"{kind} already running: {cur[kind]}", flush=True)
            continue
        cmd = [
            EMU,
            "-avd", avd,
            "-port", port,
            "-no-snapshot",
            "-gpu", "swiftshader_indirect",
            "-feature", "-Vulkan",
            "-no-boot-anim",
            "-no-metrics",
        ]
        p = subprocess.Popen(cmd, env=ENV, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        procs.append(p)
        print(f"Launched visible {kind} emulator ({avd}, pid={p.pid})", flush=True)

    deadline = time.monotonic() + 180
    while time.monotonic() < deadline:
        cur = booted()
        if cur["phone"] and cur["watch"]:
            break
        time.sleep(2)

    phone, watch = cur["phone"], cur["watch"]
    if phone:
        adb("-s", phone, "shell", "input", "keyevent", "KEYCODE_WAKEUP", check=False)
        adb("-s", phone, "shell", "wm", "dismiss-keyguard", check=False)
        adb("-s", phone, "uninstall", "cn.zhiyu.mobile", check=False)
        adb("-s", phone, "install", "-r", str(ROOT / "apk" / "zhiyu-phone.apk"))
        adb("-s", phone, "shell", "am", "start", "-W", "-n", "cn.zhiyu.mobile/.PhoneActivity")
        print(f"Phone app opened on {phone}", flush=True)

    if watch:
        adb("-s", watch, "shell", "input", "keyevent", "KEYCODE_WAKEUP", check=False)
        adb("-s", watch, "uninstall", "cn.zhiyu.watch", check=False)
        adb("-s", watch, "install", "-r", str(ROOT / "apk" / "zhiyu-watch.apk"))
        for _ in range(12):
            adb("-s", watch, "shell", "am", "start", "-W", "-n", "cn.zhiyu.watch/.WatchActivity", check=False)
            time.sleep(1.5)
        print(f"Watch app opened on {watch}", flush=True)

    print("Both interactive emulator windows are ready and staying open!", flush=True)
    if keep_alive:
        while any(p.poll() is None for p in procs):
            time.sleep(5)


if __name__ == "__main__":
    main()
