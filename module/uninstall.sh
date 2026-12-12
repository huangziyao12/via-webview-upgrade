#!/system/bin/sh
# 卸载模块时执行（Magisk 会删除 /data/adb/modules/<id>）
# 说明：Magisk 卸载后系统 WebView 自动回落到原厂 APK，无需额外还原。
# 若曾用 pm disable 禁用过原厂 provider，请手动恢复：
#   su -c "pm enable com.google.android.webview"
rm -f /data/local/tmp/via_webview.log 2>/dev/null
exit 0
