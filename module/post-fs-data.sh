#!/system/bin/sh
# Magisk post-fs-data 阶段执行（zygote 启动前）。
# 这里做两件「必须早于 zygote」的事：
#   1. 覆盖被删掉旧签名记录的 packages.xml
#   2. 设置 ro.* 只读属性，强制 WebView 单进程（见 README「低内存设备闪退」章节）

# ---- 1. 恢复修补后的 packages.xml（删掉目标包旧签名记录，绕过 PMS 签名校验）----
P=/data/local/tmp/packages-patched.xml
if [ -f "$P" ]; then
  cp "$P" /data/system/packages.xml
  chown system:system /data/system/packages.xml
  chmod 660 /data/system/packages.xml
  restorecon /data/system/packages.xml 2>/dev/null
  rm -f "$P"
fi

# ---- 2. 低内存 + WebView 单进程修复（避免 sandboxed_process0 SIGSEGV）----
# 症状：换新版内核后打开设置/网页闪退，crash buffer 出现
#   signal 11 SIGSEGV fault addr 0xac8adb2c
#   __cxa_finalize -> exit  (进程 com.google.android.webview:sandboxed_process0)
# 根因：1GB 低内存设备 ROM 漏设 ro.config.low_ram，导致新版内核（targetSdk>=29）
#       强制多进程，沙箱进程在 32 位 ARM + 8.x 上初始化异常退出时崩溃。
# 修复：让系统进入低内存模式 + 强制 WebView 单进程，沙箱进程整条链路被规避。
# 注意：resetprop 需要 Magisk 的 su 环境，且 ro.* 属性必须加 -n 绕过 property_service。
resetprop -n ro.config.low_ram true
resetprop -n ro.webview.multiprocess false
