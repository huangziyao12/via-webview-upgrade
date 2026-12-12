#!/usr/bin/env bash
# via-webview / hook/deploy_kernel.sh
#
# 把 90MB 内核 APK 变成「Via 私有目录里的内置内核」（MODE 2，不安装、不被白名单拦）。
# 适用于：设备已 root、ROM 封闭到装了 WebView 也选不中的情况。
#
# 用法：
#   bash deploy_kernel.sh path/to/Android-System-WebView-119.0.6045.193-arm-v7a.apk
#   bash deploy_kernel.sh kernel.apk mark.via.gp
#
# 做的事：
#   1) 解出 lib/armeabi-v7a/*.so
#   2) push APK + lib 到 /data/data/<via>/files/wvk/
#   3) 写 wvswap.cfg（给 Xposed 模块读）
#   4) chown 到 Via 的 uid、restorecon 修 SELinux 标签
set -euo pipefail

APK="${1:-}"
VIA_PKG="${2:-}"

if [ -z "$APK" ] || [ ! -f "$APK" ]; then
  echo "用法: bash deploy_kernel.sh <内核APK> [Via包名 mark.via|mark.via.gp]"
  exit 1
fi

ADB="${ADB:-adb}"
SU() { $ADB shell "su -c '$1'"; }

# ---------- 找 Via 包名 ----------
if [ -z "$VIA_PKG" ]; then
  for p in mark.via mark.via.gp; do
    if $ADB shell pm list packages | tr -d '\r' | grep -q "^package:$p$"; then
      VIA_PKG="$p"; break
    fi
  done
fi
if [ -z "$VIA_PKG" ]; then
  echo "! 没找到 Via（mark.via / mark.via.gp），手动传第二个参数"
  exit 1
fi
echo "Via: $VIA_PKG"

# ---------- 设备侧信息 ----------
SDK=$($ADB shell getprop ro.build.version.sdk | tr -d '\r')
ABI=$($ADB shell getprop ro.product.cpu.abilist | tr -d '\r')
UID_=$($ADB shell "stat -c %u /data/data/$VIA_PKG" | tr -d '\r')
echo "SDK=$SDK  ABI=$ABI  uid=$UID_"
case "$ABI" in *armeabi-v7a*) ;; *) echo "! 设备 ABI 不含 armeabi-v7a";; esac

# ---------- 本地解库 ----------
TMP=$(mktemp -d)
python - "$APK" "$TMP" <<'PY'
import sys, zipfile, os
apk, out = sys.argv[1], sys.argv[2]
with zipfile.ZipFile(apk) as z:
    names = [n for n in z.namelist() if n.startswith("lib/armeabi-v7a/") and n.endswith(".so")]
    if not names:
        sys.exit("APK 里没有 lib/armeabi-v7a/*.so（arm64 包或 Trichrome 桩）")
    for n in names:
        dst = os.path.join(out, os.path.basename(n))
        with open(dst, "wb") as f:
            f.write(z.read(n))
        print("  extracted", os.path.basename(n), round(os.path.getsize(dst)/1048576, 1), "MB")
PY

# ---------- 推设备 ----------
WORK="/data/data/$VIA_PKG/files/wvk"
echo "-> mkdir $WORK"
SU "mkdir -p $WORK/lib"

echo "-> push apk"
$ADB push "$APK" "/sdcard/wvk-kernel.apk" >/dev/null
SU "cp /sdcard/wvk-kernel.apk $WORK/kernel.apk"
SU "rm -f /sdcard/wvk-kernel.apk"

echo "-> push libs"
for so in "$TMP"/*.so; do
  $ADB push "$so" "/sdcard/$(basename "$so")" >/dev/null
  SU "cp /sdcard/$(basename "$so") $WORK/lib/$(basename "$so")"
  SU "rm -f /sdcard/$(basename "$so")"
done

echo "-> 写 wvswap.cfg"
SU "printf 'pkg=com.android.webview\napk=$WORK/kernel.apk\nlibdir=$WORK/lib\n' > $WORK/wvswap.cfg"
SU "cp $WORK/wvswap.cfg /data/data/$VIA_PKG/files/wvswap.cfg"

echo "-> 修权限 / SELinux"
SU "chown -R $UID_:$UID_ $WORK"
SU "chown $UID_:$UID_ /data/data/$VIA_PKG/files/wvswap.cfg"
SU "chmod 755 $WORK $WORK/lib"
SU "chmod 644 $WORK/kernel.apk $WORK/wvswap.cfg $WORK/lib/*.so"
SU "restorecon -R $WORK"
SU "restorecon /data/data/$VIA_PKG/files/wvswap.cfg"

echo "-> 校验"
SU "ls -lZ $WORK $WORK/lib | head -20"

rm -rf "$TMP"
cat <<EOF

完成。接下来：
  1) LSPosed 里启用 WVSwap 模块，作用域勾选 Via
  2) 强行停止 Via，重开
  3) adb logcat -s LSPosed:V Xposed:V | grep WVSwap
     期望: [WVSwap] 选定内核: com.android.webview vcustom-embedded lib=... [embedded]
  4) Via 打开 data:text/html,<script>document.write(navigator.userAgent)</script>
     看 UA 里的 Chrome 版本是否变成内核版本

回退：删除 $WORK 和 wvswap.cfg，重启 Via 即回落系统 provider。
EOF
