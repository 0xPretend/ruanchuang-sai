"""One-click launcher for ZhiYu: starts unified MAR backend, opens flagship Web Dual-Device Showcase, and optionally boots Android + Wear OS emulators."""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
import webbrowser
from pathlib import Path
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parent
TOOLCHAIN = ROOT.parent / "work" / "toolchain"
SDK = TOOLCHAIN / "sdk"
EMU_USER = TOOLCHAIN / "emulator-user"


def locate_sdk(explicit: str | None) -> Path | None:
    for cand in [explicit, os.environ.get("ANDROID_HOME"), SDK, Path(os.environ.get("LOCALAPPDATA", ".")) / "Android/Sdk"]:
        if cand and (Path(cand) / "platform-tools" / ("adb.exe" if os.name == "nt" else "adb")).is_file():
            return Path(cand).resolve()
    return None


def boot_and_install_emulators(sdk: Path) -> None:
    env = dict(os.environ)
    if (EMU_USER / "avd" / "Zhiyu_watch.ini").is_file():
        env.update(
            ANDROID_USER_HOME=str(EMU_USER),
            ANDROID_EMULATOR_HOME=str(EMU_USER),
            ANDROID_AVD_HOME=str(EMU_USER / "avd"),
            ANDROID_ADB_SERVER_PORT="5041",
            ADB_SERVER_PORT="5041",
        )
        port_flag = ["-P", "5041"]
    else:
        port_flag = []

    adb = [str(sdk / "platform-tools" / ("adb.exe" if os.name == "nt" else "adb")), *port_flag]
    emu = str(sdk / "emulator" / ("emulator.exe" if os.name == "nt" else "emulator"))

    def booted():
        res = {"phone": None, "watch": None}
        out = subprocess.check_output([*adb, "devices"], env=env, text=True, errors="replace")
        for line in out.splitlines():
            if line.startswith("emulator-") and "\tdevice" in line:
                ser = line.split()[0]
                if subprocess.check_output([*adb, "-s", ser, "shell", "getprop", "sys.boot_completed"], env=env, text=True).strip() == "1":
                    ch = subprocess.check_output([*adb, "-s", ser, "shell", "getprop", "ro.build.characteristics"], env=env, text=True).strip()
                    res["watch" if "watch" in ch else "phone"] = ser
        return res

    cur = booted()
    for kind, avd, port in [("phone", "Zhiyu_phone", "5582"), ("watch", "Zhiyu_watch", "5584")]:
        if cur[kind]:
            continue
        opts = [emu, "-avd", avd, "-port", port, "-no-snapshot", "-gpu", "swiftshader_indirect", "-feature", "-Vulkan", "-no-boot-anim", "-no-metrics"]
        print(f"启动 {kind} 模拟器 ({avd})...", flush=True)
        subprocess.Popen(opts, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    deadline = time.monotonic() + 180
    while time.monotonic() < deadline:
        cur = booted()
        if cur["phone"] and cur["watch"]:
            break
        time.sleep(2)

    if cur["phone"]:
        print(f"安装并启动知域手机端 -> {cur['phone']}", flush=True)
        subprocess.run([*adb, "-s", cur["phone"], "shell", "input", "keyevent", "KEYCODE_WAKEUP"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        subprocess.run([*adb, "-s", cur["phone"], "shell", "wm", "dismiss-keyguard"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        subprocess.run([*adb, "-s", cur["phone"], "uninstall", "cn.zhiyu.mobile"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        subprocess.run([*adb, "-s", cur["phone"], "install", "-r", str(ROOT / "apk" / "zhiyu-phone.apk")], env=env, check=True)
        subprocess.run([*adb, "-s", cur["phone"], "shell", "am", "start", "-W", "-n", "cn.zhiyu.mobile/.PhoneActivity"], env=env, check=True)
    if cur["watch"]:
        print(f"安装并启动知域手表端 -> {cur['watch']}", flush=True)
        subprocess.run([*adb, "-s", cur["watch"], "shell", "input", "keyevent", "KEYCODE_WAKEUP"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        subprocess.run([*adb, "-s", cur["watch"], "uninstall", "cn.zhiyu.watch"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        subprocess.run([*adb, "-s", cur["watch"], "install", "-r", str(ROOT / "apk" / "zhiyu-watch.apk")], env=env, check=True)
        for _ in range(10):
            subprocess.run([*adb, "-s", cur["watch"], "shell", "am", "start", "-W", "-n", "cn.zhiyu.watch/.WatchActivity"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            time.sleep(1.5)


def main():
    parser = argparse.ArgumentParser(description="知域 ZhiYu 一键启动器")
    parser.add_argument("--port", type=int, default=18765)
    parser.add_argument("--with-emulators", action="store_true", help="同时启动 Android 手机与 Wear OS 圆屏手表真实模拟器并安装 APK")
    parser.add_argument("--no-browser", action="store_true", help="不自动打开浏览器")
    parser.add_argument("--sdk", default=None)
    args = parser.parse_args()

    url = f"http://127.0.0.1:{args.port}/"
    health = f"http://127.0.0.1:{args.port}/api/v1/health"

    env = dict(os.environ, ZHIYU_PORT=str(args.port))
    srv = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "backend.app:app", "--host", "127.0.0.1", "--port", str(args.port)],
        cwd=str(ROOT),
        env=env,
    )
    try:
        for _ in range(40):
            if srv.poll() is not None:
                raise RuntimeError("知域后端启动失败，请检查端口是否被占用")
            try:
                with urlopen(health, timeout=1) as r:
                    if r.status == 200:
                        break
            except Exception:
                time.sleep(0.2)
        print("=" * 64, flush=True)
        print(f"  知域 ZhiYu 统一后端与双端交互展示台已启动: {url}", flush=True)
        print("  真机/模拟器默认配对账号: demo  |  配对码: 202688", flush=True)
        print(f"  Android 模拟器服务地址: http://10.0.2.2:{args.port}/api/v1", flush=True)
        print("  提示: 网页右上角点「⚙ 配置 DeepSeek API」可随时接入你的 DeepSeek Key", flush=True)
        print("=" * 64, flush=True)

        if not args.no_browser:
            webbrowser.open(url)
        if args.with_emulators:
            sdk = locate_sdk(args.sdk)
            if not sdk:
                print("未检测到 Android SDK，仅运行网页双端展示台。", flush=True)
            else:
                boot_and_install_emulators(sdk)

        input("\n演示期间请保持此窗口打开；按回车键安全关闭服务...\n")
    except (KeyboardInterrupt, EOFError):
        pass
    finally:
        srv.terminate()
        try:
            srv.wait(timeout=6)
        except Exception:
            srv.kill()


if __name__ == "__main__":
    main()
