package dev.workbuddy.wvswap;

import android.app.Application;
import android.content.Context;
import android.content.ContextWrapper;
import android.content.pm.ApplicationInfo;
import android.content.pm.PackageInfo;
import android.content.pm.PackageManager;
import android.content.res.AssetManager;
import android.content.res.Resources;
import android.util.DisplayMetrics;

import java.io.File;
import java.io.FileInputStream;
import java.util.ArrayList;
import java.util.List;
import java.util.Properties;

import dalvik.system.DexClassLoader;

import de.robv.android.xposed.IXposedHookLoadPackage;
import de.robv.android.xposed.XC_MethodHook;
import de.robv.android.xposed.XposedBridge;
import de.robv.android.xposed.XposedHelpers;
import de.robv.android.xposed.callbacks.XC_LoadPackage;

/**
 * WebViewKernelSwap v2 —— 在 Via 进程内把 WebView 内核指到「自己的 90MB WebView 包」。
 *
 * 为什么需要它：封闭 ROM 的 WebViewUpdateService 有白名单/签名校验，自己装的 WebView
 * 即使存在也选不中。本模块在 Via 进程里绕过整个选核服务：
 *
 *   android.webkit.WebViewFactory.getProvider()
 *     -> getWebViewContextAndSetProvider()   <-- hook：换成内核包的 Context，并改 sPackageInfo
 *     -> getProviderClass()                     用该 Context 的 ClassLoader
 *     -> WebViewLibraryLoader.loadNativeLibrary(sPackageInfo)
 *                                               从 sPackageInfo.applicationInfo.nativeLibraryDir 加载 .so
 *
 * 三种内核来源（自动降级）：
 *   MODE 1  已安装的内核包（com.android.webview / 改包名重签后的包）—— 最稳
 *   MODE 2  APK 放在 Via 私有目录、不安装：DexClassLoader + 手工 libdir（真·内置）
 *   MODE 3  以上都失败 -> 不 setResult，交回系统原逻辑，Via 照旧能用
 *
 * 配置（可选）：/data/data/<host>/files/wvswap.cfg
 *   pkg=com.android.webview
 *   apk=/data/data/mark.via/files/wvk/kernel.apk
 *   libdir=/data/data/mark.via/files/wvk/lib
 */
public class WebViewKernelSwap implements IXposedHookLoadPackage {

    private static final String TAG = "WVSwap";
    private static final String[] HOST_PKGS = {"mark.via", "mark.via.gp"};
    private static final String[] CANDIDATES = {
            "com.android.webview",
            "com.wvkern.webview",      // MT 管理器改包名重签后的常见命名
            "com.google.android.webview",
    };
    private static final String CFG = "wvswap.cfg";
    private static final String FACTORY = "android.webkit.WebViewFactory";

    @Override
    public void handleLoadPackage(XC_LoadPackage.LoadPackageParam lp) {
        if (!isHost(lp.packageName)) return;

        try {
            final Class<?> factory = XposedHelpers.findClass(FACTORY, lp.classLoader);

            Object cached = XposedHelpers.getStaticObjectField(factory, "sProviderInstance");
            if (cached != null) {
                log("provider 已初始化，跳过（Via 启动太早，确认模块作用域已勾选）");
                return;
            }

            final Application app = currentApp();
            if (app == null) {
                log("拿不到 Application，放弃");
                return;
            }

            final Props cfg = Props.load(new File(app.getFilesDir(), CFG));
            final Kernel kernel = resolveKernel(app, cfg);
            if (kernel == null) {
                log("没有可用内核包，保持系统 provider（Via 仍可用）");
                return;
            }
            log("选定内核: " + kernel.describe());

            // ① 让 WebViewLibraryLoader 从内核的 nativeLibraryDir 取 .so
            XposedHelpers.findAndHookMethod(factory, "getWebViewContextAndSetProvider",
                    new XC_MethodHook() {
                        @Override
                        protected void beforeHookedMethod(MethodHookParam param) {
                            try {
                                XposedHelpers.setStaticObjectField(factory, "sPackageInfo", kernel.info);
                                param.setResult(kernel.context(app));
                            } catch (Throwable t) {
                                log("context 注入失败，回落系统: " + t);
                            }
                        }
                    });

            // ② 部分 ROM 内部会再问一次 loaded package info，保持一致
            try {
                XposedHelpers.findAndHookMethod(factory, "getLoadedPackageInfo",
                        new XC_MethodHook() {
                            @Override
                            protected void beforeHookedMethod(MethodHookParam param) {
                                param.setResult(kernel.info);
                            }
                        });
            } catch (Throwable ignored) {
                // 方法名随 ROM 变化，缺了不影响主路径
            }

            // ③ 只观察，不改返回值
            try {
                XposedHelpers.findAndHookMethod(factory, "getProvider",
                        new XC_MethodHook() {
                            @Override
                            protected void afterHookedMethod(MethodHookParam param) {
                                Object p = param.getResult();
                                log("provider = " + (p == null ? "null" : p.getClass().getName()));
                            }
                        });
            } catch (Throwable ignored) {
            }

            log("hook 已装载: " + lp.packageName);
        } catch (Throwable t) {
            log("hook 装载失败: " + t);
        }
    }

    // ---------------------------------------------------------------- 内核解析

    private static Kernel resolveKernel(Context ctx, Props cfg) {
        String forced = cfg.get("pkg", "");
        String apkPath = cfg.get("apk", "");
        String libDir = cfg.get("libdir", "");

        // MODE 1：已安装的包（含改包名重签版）
        List<String> order = new ArrayList<>();
        if (!forced.isEmpty()) order.add(forced);
        for (String c : CANDIDATES) if (!order.contains(c)) order.add(c);

        PackageManager pm = ctx.getPackageManager();
        for (String pkg : order) {
            try {
                PackageInfo pi = pm.getPackageInfo(pkg,
                        PackageManager.GET_SHARED_LIBRARY_FILES | PackageManager.GET_META_DATA);
                if (pi == null || pi.applicationInfo == null) continue;
                String dir = pi.applicationInfo.nativeLibraryDir;
                if (dir == null || !new File(dir, "libwebviewchromium.so").isFile()) continue;
                if (!hasChromiumClasses(ctx, pkg)) {
                    log("跳过 " + pkg + "：没有 chromium factory 类");
                    continue;
                }
                return Kernel.installed(pkg, pi);
            } catch (Throwable t) {
                // 未安装，继续下一个
            }
        }

        // MODE 2：不安装，APK + 解压出的 lib 全放 Via 私有目录
        if (!apkPath.isEmpty() && !libDir.isEmpty()) {
            File apk = new File(apkPath);
            File lib = new File(libDir);
            if (apk.isFile() && new File(lib, "libwebviewchromium.so").isFile()) {
                try {
                    return Kernel.manual("com.android.webview", apk, lib, ctx);
                } catch (Throwable t) {
                    log("MODE 2 失败: " + t);
                }
            } else {
                log("MODE 2 路径不完整: apk=" + apk.isFile() + " lib=" + lib.isDirectory());
            }
        }
        return null;
    }

    /** 粗检：内核包能否提供 chromium factory（避免把 Chrome 之类误当内核） */
    private static boolean hasChromiumClasses(Context ctx, String pkg) {
        try {
            Context c = ctx.createPackageContext(pkg, Context.CONTEXT_INCLUDE_CODE);
            Class.forName("com.android.webview.chromium.WebViewChromiumFactoryProvider",
                    false, c.getClassLoader());
            return true;
        } catch (Throwable t) {
            return false;
        }
    }

    // ---------------------------------------------------------------- 内核封装

    static final class Kernel {
        final PackageInfo info;
        final String pkg;
        final File apk;
        final File libDir;
        final boolean manual;
        private Context ctx;

        private Kernel(PackageInfo info, String pkg, File apk, File libDir, boolean manual) {
            this.info = info;
            this.pkg = pkg;
            this.apk = apk;
            this.libDir = libDir;
            this.manual = manual;
        }

        static Kernel installed(String pkg, PackageInfo pi) {
            return new Kernel(pi, pkg, null, null, false);
        }

        static Kernel manual(String pkg, File apk, File libDir, Context host) {
            ApplicationInfo ai = new ApplicationInfo();
            ai.packageName = pkg;
            ai.sourceDir = apk.getAbsolutePath();
            ai.publicSourceDir = apk.getAbsolutePath();
            ai.nativeLibraryDir = libDir.getAbsolutePath();
            ai.dataDir = host.getFilesDir().getParent();
            ai.targetSdkVersion = 27;
            ai.flags = ApplicationInfo.FLAG_INSTALLED;

            PackageInfo pi = new PackageInfo();
            pi.packageName = pkg;
            pi.applicationInfo = ai;
            pi.versionName = "custom-embedded";
            pi.versionCode = 999999;
            return new Kernel(pi, pkg, apk, libDir, true);
        }

        Context context(Context host) throws Exception {
            if (ctx != null) return ctx;
            if (!manual) {
                ctx = host.createPackageContext(pkg,
                        Context.CONTEXT_INCLUDE_CODE | Context.CONTEXT_IGNORE_SECURITY);
                return ctx;
            }
            // 手工 Context：资源与 ClassLoader 都指向 APK 本身
            AssetManager am = AssetManager.class.getDeclaredConstructor().newInstance();
            AssetManager.class.getMethod("addAssetPath", String.class)
                    .invoke(am, apk.getAbsolutePath());
            DisplayMetrics dm = host.getResources().getDisplayMetrics();
            Resources res = new Resources(am, dm, host.getResources().getConfiguration());
            DexClassLoader cl = new DexClassLoader(apk.getAbsolutePath(),
                    host.getCodeCacheDir().getAbsolutePath(),
                    libDir.getAbsolutePath(),
                    ClassLoader.getSystemClassLoader());
            ctx = new EmbeddedContext(host, res, cl, pkg, info.applicationInfo);
            return ctx;
        }

        String describe() {
            return pkg + " v" + info.versionName
                    + " lib=" + info.applicationInfo.nativeLibraryDir
                    + (manual ? " [embedded]" : " [installed]");
        }
    }

    /** 给 MODE 2 用的最小 Context：WebView 只用到 resources / assets / classloader / appinfo */
    static final class EmbeddedContext extends ContextWrapper {
        private final Resources res;
        private final ClassLoader cl;
        private final String pkg;
        private final ApplicationInfo ai;

        EmbeddedContext(Context base, Resources res, ClassLoader cl, String pkg, ApplicationInfo ai) {
            super(base);
            this.res = res;
            this.cl = cl;
            this.pkg = pkg;
            this.ai = ai;
        }

        @Override public Resources getResources() { return res; }
        @Override public AssetManager getAssets() { return res.getAssets(); }
        @Override public ClassLoader getClassLoader() { return cl; }
        @Override public String getPackageName() { return pkg; }
        @Override public ApplicationInfo getApplicationInfo() { return ai; }
        @Override public Context getApplicationContext() { return this; }
    }

    // ---------------------------------------------------------------- 杂项

    static final class Props {
        final Properties p = new Properties();

        static Props load(File f) {
            Props ps = new Props();
            if (f.isFile()) {
                try (FileInputStream in = new FileInputStream(f)) {
                    ps.p.load(in);
                } catch (Throwable ignored) {
                }
            }
            return ps;
        }

        String get(String k, String def) {
            String v = p.getProperty(k);
            return v == null ? def : v.trim();
        }
    }

    private static boolean isHost(String pkg) {
        for (String p : HOST_PKGS) if (p.equals(pkg)) return true;
        return false;
    }

    private static Application currentApp() {
        try {
            return (Application) XposedHelpers.callStaticMethod(
                    XposedHelpers.findClass("android.app.ActivityThread", null),
                    "currentApplication");
        } catch (Throwable t) {
            return null;
        }
    }

    private static void log(String msg) {
        XposedBridge.log("[" + TAG + "] " + msg);
    }
}
