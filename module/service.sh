#!/system/bin/sh
# 开机后：可选强制切换 provider + 记录状态到 /data/local/tmp/via_webview.log
# 占位符 @PKG@ / @FORCE@ 由 build_module.py 替换
PKG="@PKG@"
FORCE="@FORCE@"
LOG=/data/local/tmp/via_webview.log

(
  i=0
  while [ "$(getprop sys.boot_completed)" != "1" ] && [ $i -lt 90 ]; do
    sleep 2
    i=$((i + 1))
  done
  sleep 5

  CUR=$(cmd webviewupdate get-current-webview-package 2>/dev/null | tr -d '\r')

  if [ "$FORCE" = "1" ] && [ -n "$PKG" ] && [ "$CUR" != "$PKG" ]; then
    echo "[$(date)] force switch $CUR -> $PKG" >> "$LOG"
    cmd webviewupdate set-webview-implementation "$PKG" >> "$LOG" 2>&1
    sleep 3
    CUR=$(cmd webviewupdate get-current-webview-package 2>/dev/null | tr -d '\r')
  fi

  {
    echo "===== $(date) boot ====="
    echo "current: $CUR"
    dumpsys webviewupdate 2>/dev/null | grep -E "Current WebView package|Minimum WebView version|Valid packages"
    dumpsys package com.google.android.webview 2>/dev/null | grep -E "versionName|codePath"
    dumpsys package com.android.webview 2>/dev/null | grep -E "versionName|codePath"
  } >> "$LOG" 2>&1
) &
