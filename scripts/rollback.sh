#!/usr/bin/env bash
# 一键回滚到原厂 WebView（设备 adb 恢复在线后执行）
# 用法: bash scripts/rollback.sh
# 环境变量:
#   ANDROID_SERIAL  设备序列号（adb devices 里看到的），多设备时必填
#   ADB             adb 可执行文件路径，默认用 PATH 里的 adb
set -u
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
export ADB="${ADB:-adb}"
export ANDROID_SERIAL="${ANDROID_SERIAL:-}"
export MSYS_NO_PATHCONV=1

SERIAL_ARG=""
[ -n "$ANDROID_SERIAL" ] && SERIAL_ARG="-s $ANDROID_SERIAL"

echo "== 等待设备 =="
$ADB $SERIAL_ARG wait-for-device
for i in $(seq 1 30); do
  [ "$($ADB $SERIAL_ARG shell getprop sys.boot_completed 2>/dev/null | tr -d '\r')" = "1" ] && break
  sleep 3
done

echo "== 禁用全部 WebView 相关模块 =="
$ADB $SERIAL_ARG shell "su -c 'for m in via_webview_upgrade webview_google95 webview_whitelist_patch; do touch /data/adb/modules/\$m/disable 2>/dev/null; done; rm -f /data/local/tmp/packages-patched.xml'"

echo "== 恢复原始 packages.xml 备份 =="
$ADB $SERIAL_ARG shell "su -c 'if [ -f /sdcard/Download/packages.xml.bak ]; then cp /sdcard/Download/packages.xml.bak /data/system/packages.xml; chown system:system /data/system/packages.xml; chmod 660 /data/system/packages.xml; restorecon /data/system/packages.xml; fi'"
echo "== 清理 PMS manifest 缓存 =="
$ADB $SERIAL_ARG shell "su -c 'rm -f /data/system/package_cache/1/webview-65'"

echo "== 重启 =="
$ADB $SERIAL_ARG reboot
sleep 50
for i in $(seq 1 40); do
  [ "$($ADB $SERIAL_ARG shell getprop sys.boot_completed 2>/dev/null | tr -d '\r')" = "1" ] && break
  sleep 5
done

echo "== 回滚结果 =="
$ADB $SERIAL_ARG shell "dumpsys webviewupdate" 2>&1 | tr -d '\r' | head -12
$ADB $SERIAL_ARG shell "dumpsys package com.android.webview | grep -E 'versionName|versionCode'" 2>&1 | tr -d '\r' | head -3
