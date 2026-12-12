#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
via-webview / build_module.py  (v2)
把 Android 8.x 单体 WebView 内核 APK（~80-90MB）+ 可选 Via APK 打包成一个 Magisk 模块，
一次刷入即完成「内核就位 + provider 锁定 + （可选）Via 随模块落地」。

v2 新增：
  --via-apk       把 Via APK 一并放进模块（默认 system/app/ViaBrowser/Via.apk）
  --lock-provider  开机强制 cmd webviewupdate set-webview-implementation <pkg>

用法：
  python build_module.py \
      --apk  Android-System-WebView-119.0.6045.193-arm-v7a.apk \
      --pkg  com.google.android.webview \
      --target system/priv-app/WebViewGoogle \
      --apkname WebViewGoogle.apk \
      --version 119.0.6045.193 \
      --via-apk Via-5.x.apk \
      --lock-provider \
      --out out/ViaKernel119-arm32-Magisk.zip

关键约束（脚本自动检查）：
  1. 只能用于 Android < 10：API 29+ 的 WebView 是 Trichrome 桩，需搭 TrichromeLibrary。
  2. APK 必须内含 armeabi-v7a 的 libwebviewchromium.so，否则 32 位设备加载失败。
  3. --target 必须与设备 pm path 的 codePath 一致，否则模块覆盖不到。
"""
import argparse
import hashlib
import os
import shutil
import stat
import sys
import tempfile
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
TEMPLATE = os.path.join(HERE, "module")


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def inspect_apk(path, abi):
    msgs, ok = [], True
    try:
        with zipfile.ZipFile(path) as z:
            names = z.namelist()
            size = os.path.getsize(path)
    except zipfile.BadZipFile:
        return False, ["APK 不是合法 zip 文件"]

    libs = [n for n in names if n.startswith("lib/") and n.endswith(".so")]
    abi_libs = [n for n in libs if n.startswith("lib/%s/" % abi)]
    big_libs = [n for n in abi_libs if "webviewchromium" in n or "monochrome" in n]

    if big_libs:
        msgs.append("  [OK] 内核库: %s" % ", ".join(big_libs))
    else:
        ok = False
        msgs.append("  [X ] 缺 lib/%s/libwebviewchromium.so" % abi)
        msgs.append("       -> 拿到 arm64 包，或 Android 10+ 的 Trichrome 桩包")
    if "classes.dex" not in names:
        ok = False
        msgs.append("  [X ] 无 classes.dex")
    if size < 40 * 1024 * 1024:
        msgs.append("  [!] 仅 %.1f MB，非 80MB 级单体内核，确认不是 split 包"
                    % (size / 1048576.0))
    else:
        msgs.append("  [OK] 体积 %.1f MB" % (size / 1048576.0))
    return ok, msgs


def build(args):
    if not os.path.isdir(TEMPLATE):
        sys.exit("模板目录不存在: %s" % TEMPLATE)

    tmp = tempfile.mkdtemp(prefix="wvmod_")
    root = os.path.join(tmp, "pkg")
    shutil.copytree(TEMPLATE, root)

    apk_rel = args.target.strip("/") + "/" + args.apkname
    dst = os.path.join(root, apk_rel.replace("/", os.sep))
    os.makedirs(os.path.dirname(dst), exist_ok=True)

    print("[1/5] 校验内核 APK")
    if args.apk:
        ok, msgs = inspect_apk(args.apk, args.abi)
        for m in msgs:
            print(m)
        if not ok and not args.force:
            sys.exit("校验未通过（确认无误加 --force）")
        shutil.copy2(args.apk, dst)
        digest = sha256(args.apk)
    else:
        with open(dst, "wb") as f:
            f.write(b"PLACEHOLDER_APK")
        digest = "placeholder"
        print("  [--no-apk] 占位文件，仅验证结构")

    print("[2/5] Via 打包")
    via_rel = ""
    if args.via_apk:
        if not os.path.isfile(args.via_apk):
            sys.exit("Via APK 不存在: %s" % args.via_apk)
        via_rel = "system/%s/%s" % (args.via_dir.strip("/"), args.via_name)
        vdst = os.path.join(root, via_rel.replace("/", os.sep))
        os.makedirs(os.path.dirname(vdst), exist_ok=True)
        shutil.copy2(args.via_apk, vdst)
        print("  [OK] %s (%.1f MB, sha256=%s)"
              % (via_rel, os.path.getsize(args.via_apk) / 1048576.0,
                 sha256(args.via_apk)[:16] + "..."))
    else:
        print("  [--via-apk 未指定] 仅装内核，Via 保持普通应用")

    print("[3/5] 生成 module.prop")
    version_code = args.version_code or "".join(c for c in args.version if c.isdigit())[:10] or "1"
    desc = ("%s %s for Android 8.x %s. 内含系统 WebView 内核%s，Via 直接受益（Via 无自带内核）。"
            % (args.pkg, args.version, args.abi,
               "与 Via APK" if args.via_apk else ""))
    prop = (
        "id=%s\nname=%s\nversion=%s\nversionCode=%s\nauthor=WorkBuddy\ndescription=%s\n"
        % (args.id, args.name, args.version, version_code, desc)
    )
    with open(os.path.join(root, "module.prop"), "w", encoding="utf-8", newline="\n") as f:
        f.write(prop)

    print("[4/5] 渲染脚本占位符")
    subs = {
        "@APK_REL_PATH@": apk_rel,
        "@VERSION@": args.version,
        "@PKG@": args.pkg,
        "@FORCE@": "1" if args.lock_provider else "0",
        "@VIA_REL_PATH@": via_rel,
    }
    for name in ("customize.sh", "service.sh"):
        p = os.path.join(root, name)
        with open(p, "r", encoding="utf-8") as f:
            text = f.read()
        for k, v in subs.items():
            text = text.replace(k, v)
        with open(p, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
    print("  provider=%s  lock=%s" % (args.pkg, bool(args.lock_provider)))

    print("[5/5] 打包")
    out = os.path.abspath(args.out)
    os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
    if os.path.exists(out):
        os.remove(out)
    exec_files = {
        "META-INF/com/google/android/update-binary",
        "customize.sh", "service.sh", "uninstall.sh", "post-fs-data.sh",
    }
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for base, _dirs, files in os.walk(root):
            for fn in sorted(files):
                full = os.path.join(base, fn)
                rel = os.path.relpath(full, root).replace(os.sep, "/")
                zi = zipfile.ZipInfo(rel)
                zi.compress_type = zipfile.ZIP_DEFLATED
                zi.external_attr = (stat.S_IFREG | (0o755 if rel in exec_files else 0o644)) << 16
                zi.date_time = (2026, 1, 1, 0, 0, 0)
                with open(full, "rb") as src:
                    zf.writestr(zi, src.read())
    shutil.rmtree(tmp, ignore_errors=True)

    print("\n完成: %s" % out)
    print("大小: %.2f MB" % (os.path.getsize(out) / 1048576.0))
    tag = "placeholder" if digest == "placeholder" else digest[:16] + "..."
    print("内核: %s  sha256=%s" % (apk_rel, tag))
    if args.via_apk:
        print("Via : %s" % via_rel)
    print("刷入: Magisk App → 模块 → 从本地安装 → 重启 → Via 设置→关于→点 logo 看内核版本")


def main():
    p = argparse.ArgumentParser(description="WebView 内核(+Via) → 单文件 Magisk 模块")
    p.add_argument("--apk", help="内核 APK；省略则生成结构样例")
    p.add_argument("--pkg", default="com.google.android.webview")
    p.add_argument("--target", default="system/priv-app/WebViewGoogle")
    p.add_argument("--apkname", default="WebViewGoogle.apk")
    p.add_argument("--abi", default="armeabi-v7a")
    p.add_argument("--via-apk", default="", help="把 Via APK 一起打进模块")
    p.add_argument("--via-dir", default="app/ViaBrowser", help="Via 在 system 下的子目录")
    p.add_argument("--via-name", default="Via.apk")
    p.add_argument("--lock-provider", action="store_true", help="开机强制切到 --pkg 内核")
    p.add_argument("--id", default="via_webview_upgrade")
    p.add_argument("--name", default="Via Kernel Bundle (arm32)")
    p.add_argument("--version", default="119.0.6045.193")
    p.add_argument("--version-code", default="")
    p.add_argument("--out", default="out/ViaKernel-Magisk.zip")
    p.add_argument("--force", action="store_true")
    build(p.parse_args())


if __name__ == "__main__":
    main()
