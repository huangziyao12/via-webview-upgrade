#!/usr/bin/env bash
# 设备一旦 adb 上线：先采集状态，若系统未正常起来则自动回滚到原厂内核。
# 用法: bash scripts/watch_and_recover.sh
# 环境变量:
#   ANDROID_SERIAL  设备序列号（必填，脚本用它轮询设备上线）
#   ADB             adb 可执行文件路径，默认用 PATH 里的 adb
set -u
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
export ADB="${ADB:-adb}"
export ANDROID_SERIAL="${ANDROID_SERIAL:-}"
export MSYS_NO_PATHCONV=1

[ -z "$ANDROID_SERIAL" ] && { echo "请先 export ANDROID_SERIAL=<序列号>"; exit 1; }
SERIAL_ARG="-s $ANDROID_SERIAL"

echo "== 等待设备上线（最长约 9 分钟）=="
for i in $(seq 1 90); do
  L=$($ADB devices | tr -d '\r' | grep "^$ANDROID_SERIAL")
  ST=$(echo "$L" | awk '{print $2}')
  if [ "$ST" = "device" ]; then
    echo "ONLINE at $(date +%H:%M:%S)"
    sleep 5
    BC=$($ADB $SERIAL_ARG shell getprop sys.boot_completed 2>/dev/null | tr -d '\r')
    CUR=$($ADB $SERIAL_ARG shell cmd webviewupdate get-current-webview-package 2>/dev/null | tr -d '\r')
    VER=$($ADB $SERIAL_ARG shell "dumpsys package com.android.webview | grep -E 'versionName|versionCode'" 2>/dev/null | tr -d '\r' | head -3)
    echo "boot_completed=$BC"
    echo "current_provider=$CUR"
    echo "package=$VER"
    echo "== 最近内核加载日志 =="
    $ADB $SERIAL_ARG logcat -d 2>/dev/null | tr -d '\r' | grep -i -E "WebViewFactory|Loading com\.|PacProcessor|FATAL|AndroidRuntime" | head -15
    if [ "$BC" = "1" ] && [ -n "$CUR" ] && [ "$CUR" != "null" ]; then
      echo "== 系统已正常启动，不回滚 =="
      exit 0
    fi
    echo "== 系统未完成启动，执行回滚 =="
    bash "$ROOT/scripts/rollback.sh"
    exit 0
  fi
  sleep 6
done
echo "TIMEOUT: 设备仍未上线，需要人工长按电源 10s 强制重启或进 recovery"
