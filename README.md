# Via 浏览器 WebView 内核升级（Android 8.x / 32 位 / 封闭 ROM 完整复现）

把一台 **Android 8.1、32 位（armeabi-v7a）、1GB RAM、已 Root 的封闭 ROM 设备**（VORMOR X5pro）上
的 WebView 内核从 **61 升级到 95**，并解决过程中遇到的全部坑，整理成可复现的完整方案。

> **快速开始**：懒得看原理只想动手？直接下载 [Release 一键工具包](#release-一键工具包)，
> 解压后 `bash oneclick.sh <内核APK>` 一条命令搞定。

> 目标软件是 Via 浏览器（`mark.via`），但方案本身**不依赖 Via**：任何走系统 WebView 的 App
> （微信、QQ、各类内置网页的 App）都适用，只是 Via 恰好是"无自带内核、纯依赖系统 WebView"的典型。

---

## 目录

- [Release 一键工具包](#release-一键工具包)
- [0. 一句话结论](#0-一句话结论)
- [1. 背景与机制](#1-背景与机制)
- [2. 最终成功方案（三条关键）](#2-最终成功方案三条关键)
- [3. 完整复现步骤](#3-完整复现步骤)
- [4. 踩坑记录（死路）](#4-踩坑记录死路)
- [5. 已知问题与修复：打开设置闪退](#5-已知问题与修复打开设置闪退)
- [6. 验证](#6-验证)
- [7. 回滚](#7-回滚)
- [8. 备选方案：LSPosed Hook](#8-备选方案lsposed-hook)
- [9. 仓库文件说明](#9-仓库文件说明)
- [10. 免责声明](#10-免责声明)

---

## Release 一键工具包

不想手动跑每一步？下载 Release 里的自包含工具包（含可执行工具二进制，无需装 Android SDK）：

**下载**：
https://github.com/huangziyao12/via-webview-upgrade/releases/download/v1.0/via-webview-upgrade-toolkit-v1.0.zip

**用法**：

```bash
unzip via-webview-upgrade-toolkit-v1.0.zip
cd toolkit
bash oneclick.sh <内核APK路径>            # Linux / macOS / Git Bash
oneclick.bat <内核APK路径>               # Windows
```

工具包已内置 `zipalign` / `apksigner` / `aapt2`，脚本自动完成：
拉 framework-res → 白名单补丁 → 提取 so → 打包模块 → 推设备 → 刷入 → 验证，
含低内存闪退修复。详见 `toolkit/README.md`。

> **内核 APK 从哪来**：APKMirror 搜 "Android System WebView arm-v7a"（最高 119），
> 或 LineageOS 编译版（com.android.webview，最高 138）。必须选 **armeabi-v7a 单体包**。

---

## 0. 一句话结论

**封闭 ROM 不让你"换 WebView 实现"，是因为 `WebViewUpdateService` 只认
`config_webview_packages.xml` 白名单里的包名 + 系统签名。绕开的办法是：**

1. **改 framework-res 白名单**，把 OEM 的旧包名替换成 Google WebView 包名；
2. **把新版内核 APK 以原生包名放进系统槽位**（Magisk systemless overlay，不碰 `/system`）；
3. **把 native 库放到 `lib/arm/`**（8.1 加载器读的是这个路径，不是 `armeabi-v7a`）；
4. **低内存设备补 `ro.config.low_ram`**，避免新版内核多进程渲染崩溃。

最终达成：Via 内核 `61 → 95.0.4638.74`，系统设置、网页渲染全部正常。

---

## 1. 背景与机制

### 1.1 Via 是怎么找内核的

Via 本身只有约 4MB，**没有自带内核**。渲染全部交给系统 WebView：

```
Via (mark.via)
  └─ android.webkit.WebView
       └─ WebViewFactory（进程内首次使用时初始化）
            └─ WebViewUpdateService 选中的 "provider 包"
                 ├─ com.google.android.webview   （带 GMS 的机器）
                 └─ com.android.webview          （AOSP / 国产 ROM）
```

所以"给 Via 内置新版 WebView" 的真实含义是：**把系统 WebView Provider 换成更新的 Chromium 构建**。

### 1.2 三条硬约束

1. **包名必须在白名单里**（framework-res 的 `config_webview_packages.xml`），不能自己编一个包名。
2. **路径必须和 `pm path` 报告的 codePath 完全一致**，否则覆盖不到。
3. **Android 8.1 的 WebView 是单体 APK**（引擎 `.so` 直接塞 APK 里，80MB 左右），
   不是 Android 10+ 的 Trichrome 桩 + TrichromeLibrary 双包结构——这对我们有利：一个 APK 就能换。

### 1.3 版本上界（32 位 + 1GB）

| 内核来源 | 可用最高版本 | 包名 | 说明 |
|---|---|---|---|
| Google 官方 WebView | **119.0.6045.193**（arm-v7a, 80MB） | com.google.android.webview | APKMirror 标注 `Max: Android 9.0` |
| LineageOS 编译 WebView | **138.0.7204.63**（arm-v7a, 87MB, API 26+） | com.android.webview | 8.x 分支仍在维护的最高版本 |
| Cromite SystemWebView | 32 位仅社区提取版（如 121） | com.android.webview | 带内置去广告/反指纹，版本偏旧 |

> **1GB 内存别追 138+**：Chromium 每升一个大版本，渲染进程常驻内存都在涨，119~121 在 1GB/32 位
> 机器上已接近舒适上限。追新只会换来白屏、重载、后台被杀。

---

## 2. 最终成功方案（三条关键）

### 关键 1：白名单绕过（改 framework-res）

改 framework-res.apk 内 `res/xml/config_webview_packages.xml`，把 `com.mediatek.webview`
替换成 `com.google.android.webview`（**必须等长或正确处理二进制 XML 字符串池**）。

**坑**：二进制 XML 的 UTF-8 字符串池格式是「2 字节长度前缀 + 内容 + NUL 结尾」，
chunk 大小必须 4 字节对齐。不对齐 → `Corrupt XML binary file` → system_server 崩溃循环。

用仓库里的 `tools/patch_webview_config.py`（已处理对齐），然后通过 Magisk 模块 systemless
overlay 覆盖 framework-res.apk（绕 dm-verity enforcing）。

### 关键 2：原生包名落系统槽位

`system/app/WebViewGoogle/WebViewGoogle.apk`，**保持原生包名 `com.google.android.webview`**。

**坑**：改包名会破坏 dex 里 `R$` 资源 ID → 一加载就 `Package not found`。必须用原生包名。

### 关键 3：native 库路径

8.1 的 `WebViewLibraryLoader` 找 `lib/<instructionSet>/` = `lib/arm/`（**不是 armeabi-v7a**）。
4 个 `.so` 放 `/system/app/WebViewGoogle/lib/arm/`。

### 关键 4：低内存设备补 low_ram（见第 5 节）

---

## 3. 完整复现步骤

### 前置条件

- 设备已 Root（Magisk 27 实测可用）
- 电脑装了 adb + Python 3
- 一台 Android 8.x / 32 位 / 1GB 的封闭 ROM 设备

### Step 1：拿到内核 APK 和 so

```bash
# 从 APKMirror 下 Google WebView 95（arm-v7a 单体包），或 LineageOS 编译版
# 解出 lib/armeabi-v7a/ 下的 4 个 so
unzip -l webview-95-arm.apk 'lib/*'
```

需要的 4 个 so：`libwebviewchromium.so`、`libarcore_sdk_c.so`、
`libchromium_android_linker.so`、`libcrashpad_handler_trampoline.so`。

### Step 2：做白名单补丁

```bash
# 从设备拉 framework-res.apk
adb pull /system/framework/framework-res.apk

# 补丁（把 com.mediatek.webview 换成 com.google.android.webview，按你设备实际情况改参数）
python tools/patch_webview_config.py framework-res.apk framework-res-patched.apk \
    com.mediatek.webview com.google.android.webview

# 用 aapt2 校验补丁结果合法
aapt2 dump xmltree framework-res-patched.apk --file res/xml/config_webview_packages.xml
```

### Step 3：打包 Magisk 模块

仓库的 `build_module.py` 一键打包（自动校验内核 APK、渲染脚本占位符）：

```bash
python build_module.py \
    --apk webview-95-arm.apk \
    --pkg com.google.android.webview \
    --target system/app/WebViewGoogle \
    --apkname WebViewGoogle.apk \
    --version 95.0.4638.74 \
    --out out/WebView95-system-Magisk.zip
```

> 注意：`--target` 必须和 `pm path com.google.android.webview` 报告的 codePath 一致。

### Step 4：把 so 放到模块的 `system/app/WebViewGoogle/lib/arm/`

build_module.py 不会自动解 so（它只放 APK），需要手动把 4 个 so 加进模块 zip 的
`system/app/WebViewGoogle/lib/arm/` 目录。或者直接在设备上用 root 放：

```bash
adb push libwebviewchromium.so /sdcard/
adb shell su -c 'mkdir -p /system/app/WebViewGoogle/lib/arm'
adb shell su -c 'cp /sdcard/libwebviewchromium.so /system/app/WebViewGoogle/lib/arm/'
# ... 其余 3 个 so 同理
```

### Step 5：刷入 + 删旧签名记录

```bash
# Magisk App → 模块 → 从本地安装 → 选 zip → 重启
```

如果覆盖的是**同名已存在包**，会报 `signature changed; retaining data`，需要删掉
packages.xml 里的旧签名记录（仓库的 post-fs-data.sh 已内置这段逻辑）：

```bash
# 从设备拉 packages.xml，删掉 com.google.android.webview 的 <package> 块，另存为 packages-patched.xml
# 放回 /data/local/tmp/packages-patched.xml，重启时 post-fs-data.sh 会自动覆盖
adb shell su -c 'rm -f /data/system/package_cache/1/webview-*'
```

### Step 6：重启并验证

```bash
adb reboot
# 重启后
adb shell dumpsys webviewupdate
adb shell dumpsys package com.google.android.webview | grep versionName
```

---

## 4. 踩坑记录（死路）

| 路线 | 死因 |
|---|---|
| 覆盖 `com.android.webview` 同名 | PMS 签名拒签 `signature changed; retaining data` |
| LineageOS 100 内核 | `NoClassDefFoundError: android.webkit.PacProcessor`（API 28 类，8.1 没有） |
| LSPosed hook 注入 Via | 这台 8.1 MTK ROM 不注入普通 app 进程（Via maps 无 XposedBridge） |
| 改包名重签（com.android.webview） | `Package not found`（R$ 资源 ID 绑定破坏） |
| 95 so 放 `lib/armeabi-v7a/` | 加载器找的是 `lib/arm/`，路径错导致 `libwebviewchromium.so not found` |

---

## 5. 已知问题与修复：打开设置闪退

### 症状

换新版内核后，打开系统「设置」或任意触发 WebView 渲染的页面闪退。crash buffer 出现：

```
signal 11 (SIGSEGV), code 1 (SEGV_MAPERR), fault addr 0xac8adb2c
#00 pc ac8adb2c  <unknown>
#01 pc 00054315  /system/lib/libc.so (__cxa_finalize+152)
#02 pc 0001718b  /system/lib/libc.so (exit+10)
name: com.google.android.webview:s  >>> sandboxed_process0
```

### 根因

1. 1GB 低内存设备（MemTotal ≈ 987648 kB），但 ROM **漏设 `ro.config.low_ram=true`**。
2. 系统未进入低内存模式 → `webview_zygote32` 正常启动 → 新版内核（targetSdk ≥ 29）
   **强制多进程**，渲染跑在独立 `sandboxed_process0` 沙箱进程。
3. 沙箱进程在 32 位 ARM + 8.1 上初始化异常（`Failed to make and chown /acct/uid_99001:
   Permission denied` + `can't load with relro file; address space not reserved`），
   退出阶段 `__cxa_finalize` 遍历全局析构函数时函数指针损坏 → SIGSEGV。
4. 旧内核（targetSdk 27）默认单进程，所以之前一直正常。

### 修复（已在 `module/post-fs-data.sh` 落地）

```sh
resetprop -n ro.config.low_ram true
resetprop -n ro.webview.multiprocess false
```

效果：系统进入低内存模式 + WebView 强制单进程，`webview_zygote32` 不再启动，沙箱进程崩溃
整条链路被规避。

> 注意：`resetprop` 需要 Magisk 的 su 环境，`ro.*` 属性必须加 `-n` 绕过 property_service。

---

## 6. 验证

```bash
# 内核版本
adb shell dumpsys webviewupdate | grep "Current WebView"
# 期望: (com.google.android.webview, 95.0.4638.74)

# 单进程生效（低内存修复后）
adb shell dumpsys webviewupdate | grep -i multiprocess
# 期望: Multiprocess enabled: false

# Via 进程加载的 so
adb shell "cat /proc/$(pidof mark.via)/maps | grep webviewchromium"
# 期望: 至少一处 libwebviewchromium.so

# 崩溃日志应为空
adb logcat -d -b crash | grep -i "signal 11"
```

在 Via 里打开 `data:text/html,<script>document.write(navigator.userAgent)</script>`，
UA 里的 `Chrome/xxx` 应等于内核版本号。

---

## 7. 回滚

```bash
bash scripts/rollback.sh    # 禁用全部 WebView 模块 + 恢复 packages.xml 备份 + 清缓存 + 重启
bash scripts/watch_and_recover.sh  # 设备上线后自动检测，异常自动回滚
```

回滚脚本会自动：
1. 禁用 `via_webview_upgrade` / `webview_google95` / `webview_whitelist_patch` 三个模块
2. 恢复 `/sdcard/Download/packages.xml.bak`（若有备份）
3. 清 PMS manifest 缓存 `/data/system/package_cache/1/webview-*`
4. 重启并打印回滚结果

---

## 8. 备选方案：LSPosed Hook

如果不想改 framework-res（怕 system_server 崩溃循环），还有一条 hook 路线：在 Via 进程内
hook `WebViewFactory`，绕过选核服务直接把内核指到自装包。详见 [`hook/README.md`](hook/README.md)。

| 方案 | 优点 | 缺点 |
|---|---|---|
| **Magisk 换核（本仓库主线）** | 全 App 生效、稳定、不依赖框架注入 | 要改 framework-res，风险稍高 |
| **LSPosed Hook** | 不动 /system，回退零残留 | 只对 Via 生效；部分 ROM 不注入普通 app 进程 |

---

## 9. 仓库文件说明

```
.
├── build_module.py              # 内核 APK(+Via) → 单文件 Magisk 模块（自动校验 + 占位符渲染）
├── module/                      # Magisk 模块模板
│   ├── customize.sh             #   安装阶段校验（SDK/ABI）
│   ├── service.sh               #   开机后可选强制切 provider + 记日志
│   ├── post-fs-data.sh          #   zygote 前：恢复 packages.xml + 低内存单进程修复
│   ├── uninstall.sh
│   └── META-INF/                #   Magisk 模块安装脚本
├── tools/
│   ├── patch_webview_config.py  #   白名单补丁（二进制 XML 字符串池 + 4 字节对齐）
│   ├── rename_pkg.py            #   等长改 AXML 包名（最终证明此路不通，保留作参考）
│   ├── realign_apk.py           #   APK so STORED + 4 字节对齐
│   └── axml_info.py             #   纯 Python 解析 AXML（包名/version/minSdk）
├── hook/                        # 备选：LSPosed Hook 方案
│   ├── WebViewKernelSwap.java
│   ├── deploy_kernel.sh
│   └── README.md
└── scripts/
    ├── rollback.sh              #   一键回滚
    └── watch_and_recover.sh     #   守护 + 自动回滚
```

---

## 10. 免责声明

本项目仅用于**技术研究与设备自用**。换 WebView 内核涉及修改系统级组件，操作前请备份
`packages.xml` 和原厂 framework-res.apk。因操作导致的系统崩溃、数据丢失、保修失效，
作者不承担责任。请勿将本方案用于任何侵犯他人权益的用途。
