# 把 90MB 内核"内置进 Via" —— root + LSPosed 注入方案（v2）

你的情况：**已 root，但 ROM 封闭到"自己装的 WebView 装了也不被选中"**。
问题不在 WebView 包本身，在系统的 `WebViewUpdateService`：它只认
`config_webViewPackages` 白名单里的包名，且校验系统签名/版本。国产封闭 ROM 常把这份
白名单写死成 OEM 自己的包，装谁都没用。

**解法：绕开这个服务。** 在 Via 进程内 hook `android.webkit.WebViewFactory`，
让它直接从你自己的 90MB 内核包取 Context / ClassLoader / nativeLibraryDir。
系统选核服务从头到尾不会被调用 —— 白名单、签名校验、`dumpsys webviewupdate`
里那个灰掉的"WebView 实现"选项，全部失效。

---

## 0. 先确认"封闭"到底封闭在哪（1 分钟）

```bash
adb shell dumpsys webviewupdate | sed -n '1,25p'
adb shell getprop ro.build.type
adb shell ls -l /system/app/webview /system/priv-app/WebViewGoogle /product/app/webview 2>/dev/null
adb shell pm list packages | grep -i webview
adb shell cmd webviewupdate set-webview-implementation com.android.webview   # 看报错
```

三种典型结果：

| 现象 | 含义 | 走哪条 |
|---|---|---|
| `Valid packages:` 里没有你装的包 | 白名单写死 | 路线 A / C |
| 报了 `Error: package is not a valid WebView provider` | 同上，白名单 | 路线 A / C |
| 能切，但切换后自动弹回 | ROM 有守护/校验 | 路线 A / C（hook 不需要切换） |
| `INSTALL_FAILED_*` 装都装不上 | 包名被系统占用 | 路线 B |

共同点：**这三条都不需要系统愿意配合**，因为 hook 完全不经过 `cmd webviewupdate`。

---

## 1. 三种模式（模块自动按顺序降级）

| 模式 | 内核放哪 | 是否需要安装 | 稳定性 | 适用 |
|---|---|---|---|---|
| **A 已安装包** | 普通应用安装位 `/data/app/...` | 是（普通 `pm install`，不需要系统签名） | ★★★★★ | 系统只是白名单卡住，允许装 `com.android.webview` |
| **B 改包名重签** | 普通应用安装位 | 是 | ★★★★ | 系统连 `com.android.webview` 包名都占用/拦截 |
| **C 私有目录内置** | `/data/data/mark.via/files/wvk/` | **否**，完全不进 PackageManager | ★★★ | 装什么都失败，或想要"APK 里自带内核"的字面效果 |

模块日志会打印实际走了哪条：

```
[WVSwap] 选定内核: com.android.webview v138.0.7204.63 lib=/data/app/.../lib/arm  [installed]
[WVSwap] 选定内核: com.android.webview vcustom-embedded lib=/data/data/mark.via/files/wvk/lib  [embedded]
```

---

## 2. 路线 A：内核装成普通应用 + hook（先试这条）

```bash
# 内核用 LineageOS 的 com.android.webview 版（arm-v7a, API 26+），包名与 Google 的不冲突
adb install -r Android-System-WebView-138.0.7204.63-arm-v7a.apk

# 系统拦了就用 root 强装
adb shell su -c 'pm install -r /sdcard/Android-System-WebView-138.0.7204.63-arm-v7a.apk'

# 确认库真的落地了
adb shell pm path com.android.webview
adb shell ls /data/app/*/com.android.webview*/lib/arm/
```

`lib/arm/` 下必须有 `libwebviewchromium.so`，没有说明是 Trichrome 桩包或者架构不对。

装不上（`INSTALL_FAILED_DUPLICATE_PERMISSION` / `INSTALL_FAILED_CONFLICTING_PROVIDER`）
就跳到路线 B。

---

## 3. 路线 B：改包名重签 + hook

系统把 `com.android.webview` 也占了的时候用这招。**不要用 apktool 全量重打包**（会重排
资源 ID，dex 里的 `R$` 常量全部错位，一开页面就崩）。用 MT 管理器 / APK Editor 这类
"只改 manifest package、不动资源表"的工具：

1. MT 管理器 → 打开内核 APK → **APK 信息 → 改包名** → `com.wvkern.webview`
2. 签名（v1+v2 都要，8.1 认 v1）
3. `adb install -r` 装上
4. 模块会自动把它列入候选（`CANDIDATES` 里已含 `com.wvkern.webview`），
   或在 `wvswap.cfg` 里写 `pkg=com.wvkern.webview` 强制指定

资源 ID 保持不变的判定：装完在 Via 里打开内核设置类页面不炸、`aapt dump badging`
的 `package:` 变了但 `application:` 与资源数量不变。

---

## 4. 路线 C：完全不安装，APK 直接内置进 Via（字面意义的"塞进 Via"）

内核 APK 和它的 `.so` 全部放进 Via 的私有目录，`PackageManager` 完全不知道它的存在：

```
/data/data/mark.via/files/wvk/kernel.apk          # 90MB 内核，原样不动
/data/data/mark.via/files/wvk/lib/libwebviewchromium.so
/data/data/mark.via/files/wvswap.cfg
```

一条命令搞定（解库、push、改 owner、修 SELinux 标签）：

```bash
bash hook/deploy_kernel.sh Android-System-WebView-119.0.6045.193-arm-v7a.apk
# 指定包名：bash hook/deploy_kernel.sh kernel.apk mark.via.gp
```

脚本做的事：

1. 从 APK 里解 `lib/armeabi-v7a/*.so`
2. push 到 `/data/data/<via>/files/wvk/`
3. 写 `wvswap.cfg`（`pkg` / `apk` / `libdir`）
4. `chown` 到 Via 的 uid、`chmod 644`、`restorecon -R`

模块此时走 MODE 2：

```java
AssetManager am = AssetManager.class.newInstance();
am.addAssetPath(apkPath);                          // 资源从 APK 读
Resources res = new Resources(am, dm, cfg);
DexClassLoader cl = new DexClassLoader(apkPath, codeCache, libDir, parent);  // 类从 APK 读
// nativeLibraryDir 伪造为 libDir -> WebViewLibraryLoader 直接 load 这个目录里的 .so
```

**这条路的效果 = "Via 安装包里自带 90MB 内核"**，区别只是内核放在 Via 的私有数据目录，
不是 APK 的 `assets/`（放 assets 里反而不行，见第 6 节）。

注意：1GB 内存机型，MODE 2 比 MODE A 多约 30~50MB 常驻（多一份 dexopt 缓存），
能走 A 就别走 C。

---

## 5. 编译模块 + LSPosed 配置

### 5.1 三件套

**AndroidManifest.xml**

```xml
<?xml version="1.0" encoding="utf-8"?>
<manifest xmlns:android="http://schemas.android.com/apk/res/android"
    package="dev.workbuddy.wvswap">

    <application android:label="WVSwap" android:hasCode="true">
        <meta-data android:name="xposedmodule" android:value="true" />
        <meta-data android:name="xposeddescription"
            android:value="Via 指向自装的新版 WebView 内核（绕过系统选核）" />
        <meta-data android:name="xposedminversion" android:value="82" />
    </application>
</manifest>
```

**assets/xposed_init**（一行，无扩展名）

```
dev.workbuddy.wvswap.WebViewKernelSwap
```

**编译**

```bash
javac -source 1.8 -target 1.8 -cp XposedBridgeApi-82.jar \
      -d build/classes hook/WebViewKernelSwap.java

d8 --lib "$ANDROID_HOME/platforms/android-27/android.jar" --min-api 26 \
   --output build/dex $(find build/classes -name '*.class')

cd build/dex && zip -r ../WVSwap-module.apk classes.dex
cd .. && zip -u WVSwap-module.apk AndroidManifest.xml assets/xposed_init
```

### 5.2 LSPosed 配置

1. 装 `WVSwap-module.apk`
2. LSPosed 管理器 → 模块 → **WVSwap** 打开
3. **作用域** 勾选 **Via**（`mark.via` / `mark.via.gp`），别勾"系统框架"——勾了会把系统 UI 一起改掉
4. 重启 Via（强行停止即可，不用重启手机）

> 封闭 ROM 若 LSPosed 起不来（Zygisk 被拦），换 **Zygisk Next** 或
> **KernelSU + ZygiskNext**；都不行才退回 LSPatch 打包进 Via（Via 有完整性校验，成功率低）。

---

## 6. 为什么"把 .so 放进 Via 的 assets/lib"不行

`android.webkit.WebViewFactory` 的加载链写死在 framework（API 24–28）：

```java
getProvider()
  -> getWebViewContextAndSetProvider()   // provider 包的 Context + 写入静态 sPackageInfo
  -> getProviderClass()                  // 用 provider 包的 ClassLoader 加载
                                         //   com.android.webview.chromium.WebViewChromiumFactoryProvider
  -> WebViewLibraryLoader.loadNativeLibrary(sPackageInfo)
                                         // 从 provider 包的 applicationInfo.nativeLibraryDir
                                         //   System.load(libdir + "/libwebviewchromium.so")
```

Via 自己的 `lib/armeabi-v7a/`、`assets/` 都不在这条链上，运行时不会被 `open()`。
Android 4.4/5.x 时代 `System.loadLibrary()` 会先搜 App 自己的 lib 目录，所以老教程"有效"；
7.0 之后改成 provider 机制，这条路被封死 —— 只能 hook 上面那四个点，本模块改的是第 1、2 步，
第 3、4 步自然跟着 `/data/.../lib/` 走。

---

## 7. 验证

```bash
adb logcat -s LSPosed:V Xposed:V | grep WVSwap
```

期望输出：

```
[WVSwap] 选定内核: com.android.webview v138.0.7204.63 lib=/data/app/~~xxx==/com.android.webview-xxx/lib/arm  [installed]
[WVSwap] hook 已装载: mark.via
[WVSwap] provider = com.android.webview.chromium.WebViewChromiumFactoryProvider
```

Via 里打开：

```
data:text/html,<script>document.write(navigator.userAgent)</script>
```

UA 里的 `Chrome/xxx` 必须等于内核版本。再做一次功能性验证：打开一个需要新版内核才正常的站点
（例如用到了 `Intl`/`CSS:has` 的页面），排版正常才算真换成功。

---

## 8. 失败对照

| 现象 | 原因 | 处理 |
|---|---|---|
| 日志完全没有 `[WVSwap]` | 模块没启用 / 作用域没勾 Via | LSPosed 里重勾，强制停止 Via |
| `provider 已初始化，跳过` | Via 在模块注入前就建了 WebView | 确认 LSPosed 是 Zygisk 模式；换 LSPatch |
| `没有可用内核包` | 三个候选包都没装 / 没 `libwebviewchromium.so` | 看 `pm path`，或改走路线 C |
| `NoSuchFieldError: sPackageInfo` | ROM 的 WebViewFactory 字段名不同 | `jadx` 打开该 ROM 的 `framework.jar` 搜 `WebViewFactory`，改字段名重编 |
| `UnsatisfiedLinkError: dlopen failed ... is 32-bit instead of 64-bit` | 拿了 arm64 内核包 | 换 `armeabi-v7a` 变体 |
| `dlopen failed: library ... not found` | MODE 2 的 lib 目录权限/SELinux 不对 | 重跑 `deploy_kernel.sh`，确认 `ls -lZ` 是 `app_data_file` |
| 页面白屏、日志正常 | 内核版本过高（138）在 1GB 上 OOM | 降到 119.0.6045.193 或 121 |
| Via 闪退在 `WebViewChromiumFactoryProvider.<init>` | MODE 2 的伪造 ApplicationInfo 缺字段 | 走路线 A（安装版），别用 C |

---

## 9. 回退

| 动作 | 效果 |
|---|---|
| LSPosed 里关掉 WVSwap | 立刻回系统 provider，零残留 |
| 删 `/data/data/<via>/files/wvk` + `wvswap.cfg` | MODE 2 的内核彻底消失 |
| `pm uninstall com.android.webview` | 卸掉内核包，Via 回原厂内核 |

三条都不动 `/system`，也不会让系统处于半坏状态 —— 这是 hook 路线相对 Magisk 换内核的最大优势。
