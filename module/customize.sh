#!/system/bin/sh
# Magisk 安装阶段执行。占位符 @APK_REL_PATH@ / @VERSION@ / @VIA_REL_PATH@ 由 build_module.py 替换。
SKIPUNZIP=0

ui_print "***********************************************"
ui_print "  Via Kernel Bundle  @VERSION@  (arm32 / API27)"
ui_print "***********************************************"

API=$(getprop ro.build.version.sdk)
ABI=$(getprop ro.product.cpu.abilist)
ROM=$(getprop ro.build.version.release)
ui_print "- Android $ROM (SDK $API)"
ui_print "- ABI: $ABI"

if [ "$API" -lt 21 ]; then
  abort "! 仅支持 Android 5.0+，本包面向 Android 8.x"
fi
if [ "$API" -ge 29 ]; then
  ui_print "! 本包是 Android 10 以前的单体 WebView（非 Trichrome）"
  ui_print "! Android 10+ 需要 TrichromeLibrary，请勿在 10+ 设备使用"
fi

case "$ABI" in
  *armeabi-v7a*) ui_print "- 架构匹配 armeabi-v7a" ;;
  *) ui_print "! 设备 ABI 列表不含 armeabi-v7a，本包内核可能无法加载" ;;
esac

APK_PATH="$MODPATH/@APK_REL_PATH@"
if [ -f "$APK_PATH" ]; then
  set_perm "$APK_PATH" 0 0 0644
  ui_print "- 内核已就位: @APK_REL_PATH@"
else
  abort "! 模块内缺少内核 APK，打包时未提供 --apk"
fi

VIA_PATH="$MODPATH/@VIA_REL_PATH@"
if [ -n "@VIA_REL_PATH@" ] && [ -f "$VIA_PATH" ]; then
  set_perm "$VIA_PATH" 0 0 0644
  ui_print "- Via 随包落地: @VIA_REL_PATH@"
fi

# 把 provider 名写进模块目录，卸载时可核对
echo "@PKG@" > "$MODPATH/.provider"

ui_print "- 重启后生效；若黑屏/网页白屏：Magisk 里禁用本模块再重启"
ui_print "- 验证: Via 设置→关于→点 logo，或 adb shell cat /data/local/tmp/via_webview.log"
