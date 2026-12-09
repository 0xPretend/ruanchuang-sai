"""Fast offline APK builder & signer using local Android SDK build-tools + Kotlin 1.9 + D8."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WORKSPACE = ROOT.parent
TOOLCHAIN = WORKSPACE / "work" / "toolchain"
SDK = TOOLCHAIN / "sdk"
BT = SDK / "build-tools" / "35.0.0"
ANDROID_JAR = SDK / "platforms" / "android-35" / "android.jar"
GRADLE_LIB = TOOLCHAIN / "gradle-8.9" / "lib"
KOTLIN_STDLIB = next(GRADLE_LIB.glob("kotlin-stdlib-1.9*.jar"))

JAVA_CANDIDATES = [
    os.environ.get("JAVA_HOME"),
    r"C:\Program Files\Java\jdk-21.0.10",
    r"C:\Program Files\Java\jdk-21",
]
JAVA_HOME = next((Path(p) for p in JAVA_CANDIDATES if p and (Path(p) / "bin" / "java.exe").is_file()), None)
if JAVA_HOME is None:
    raise SystemExit("JDK 21 not found; please set JAVA_HOME.")

JAVA = JAVA_HOME / "bin" / "java.exe"
JAVAC = JAVA_HOME / "bin" / "javac.exe"
KEYTOOL = JAVA_HOME / "bin" / "keytool.exe"

BUILD_DIR = ROOT / ".build"
APK_DIR = ROOT / "apk"
BUILD_DIR.mkdir(parents=True, exist_ok=True)
APK_DIR.mkdir(parents=True, exist_ok=True)


def run(cmd, cwd: Path | None = None):
    print("+", " ".join(str(x) for x in cmd[:4]), "...", flush=True)
    subprocess.run([str(x) for x in cmd], check=True, cwd=str(cwd) if cwd else None)


def _short_path(p: Path) -> str:
    if os.name != "nt":
        return str(p)
    import ctypes
    buf = ctypes.create_unicode_buffer(512)
    res = ctypes.windll.kernel32.GetShortPathNameW(str(p), buf, 512)
    return buf.value if res else str(p)


def ensure_keystore() -> Path:
    ks = BUILD_DIR / "debug.jks"
    if not ks.exists():
        run(
            [
                KEYTOOL,
                "-genkeypair",
                "-keystore",
                ks,
                "-storepass",
                "android",
                "-keypass",
                "android",
                "-alias",
                "androiddebugkey",
                "-dname",
                "CN=ZhiYu Debug, O=ZhiYu, C=CN",
                "-keyalg",
                "RSA",
                "-keysize",
                "2048",
                "-validity",
                "3650",
            ]
        )
    return ks


def build_apk(kind: str) -> Path:
    is_watch = kind == "watch"
    pkg = "cn.zhiyu.watch" if is_watch else "cn.zhiyu.mobile"
    mod = ROOT / ("apps/watch" if is_watch else "apps/mobile") / "src/main"
    work = BUILD_DIR / kind
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    gen_dir = work / "gen"
    r_classes = work / "r_classes"
    gen_dir.mkdir()
    r_classes.mkdir()

    kt_files = sorted((mod / "java").rglob("*.kt")) + sorted((ROOT / "protocol/src/main/java").rglob("*.kt"))
    manifest_src = (mod / "AndroidManifest.xml").read_text(encoding="utf-8")
    manifest_fixed = manifest_src.replace(
        "<manifest ",
        f'<manifest package="{pkg}" android:versionCode="2" android:versionName="1.0.0" ',
        1,
    )
    manifest_out = work / "AndroidManifest.xml"
    manifest_out.write_text(manifest_fixed, encoding="utf-8")

    # Use relative paths inside ROOT so aapt2.exe never chokes on non-ASCII Windows parent directories
    rel_res = (mod / "res").relative_to(ROOT)
    rel_work = work.relative_to(ROOT)
    rel_android_jar = Path(os.path.relpath(ANDROID_JAR, ROOT))
    run([BT / "aapt2.exe", "compile", "--dir", rel_res, "-o", rel_work / "res.zip"], cwd=ROOT)
    run(
        [
            BT / "aapt2.exe",
            "link",
            "-o",
            rel_work / "base.apk",
            "-I",
            rel_android_jar,
            "--manifest",
            rel_work / "AndroidManifest.xml",
            "--java",
            rel_work / "gen",
            "--min-sdk-version",
            "30" if is_watch else "28",
            "--target-sdk-version",
            "33",
            rel_work / "res.zip",
        ],
        cwd=ROOT,
    )

    r_javas = list(gen_dir.rglob("*.java"))
    if r_javas:
        run([JAVAC, "-source", "1.8", "-target", "1.8", "-d", r_classes, *r_javas])

    libcp = os.pathsep.join(str(x) for x in GRADLE_LIB.glob("*.jar"))
    app_cp = os.pathsep.join([str(ANDROID_JAR), str(KOTLIN_STDLIB), str(r_classes)])
    run(
        [
            JAVA,
            "-Xmx512m",
            "-Dfile.encoding=UTF-8",
            "-cp",
            libcp,
            "org.jetbrains.kotlin.cli.jvm.K2JVMCompiler",
            "-no-stdlib",
            "-no-reflect",
            "-jvm-target",
            "1.8",
            "-classpath",
            app_cp,
            "-d",
            work / "app.jar",
            *kt_files,
        ]
    )

    d8_inputs = [work / "app.jar", KOTLIN_STDLIB]
    r_class_files = list(r_classes.rglob("*.class"))
    if r_class_files:
        r_jar = work / "r.jar"
        with zipfile.ZipFile(r_jar, "w") as zf:
            for cf in r_class_files:
                zf.write(cf, cf.relative_to(r_classes))
        d8_inputs.append(r_jar)

    run(
        [
            JAVA,
            "-Xmx512m",
            "-cp",
            BT / "lib/d8.jar",
            "com.android.tools.r8.D8",
            "--lib",
            ANDROID_JAR,
            "--min-api",
            "30" if is_watch else "28",
            "--output",
            work / "dex.zip",
            *d8_inputs,
        ]
    )

    staged = work / "withdex.apk"
    shutil.copyfile(work / "base.apk", staged)
    with zipfile.ZipFile(staged, "a") as apk_zip, zipfile.ZipFile(work / "dex.zip") as dex_zip:
        for name in dex_zip.namelist():
            apk_zip.writestr(name, dex_zip.read(name))

    run([BT / "zipalign.exe", "-f", "-p", "4", staged, work / "aligned.apk"])
    ks = ensure_keystore()
    out_apk = APK_DIR / f"zhiyu-{kind}.apk"
    run(
        [
            JAVA,
            "-jar",
            BT / "lib/apksigner.jar",
            "sign",
            "--ks",
            ks,
            "--ks-pass",
            "pass:android",
            "--key-pass",
            "pass:android",
            "--out",
            out_apk,
            work / "aligned.apk",
        ]
    )
    run([JAVA, "-jar", BT / "lib/apksigner.jar", "verify", out_apk])
    print(f"OK -> {out_apk} ({out_apk.stat().st_size:,} bytes)", flush=True)
    return out_apk


def main():
    targets = sys.argv[1:] or ["phone", "watch"]
    for t in targets:
        build_apk(t)


if __name__ == "__main__":
    main()
