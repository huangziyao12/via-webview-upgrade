#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""最小 AXML 解析：从 APK 的 AndroidManifest.xml 读 package / minSdk / targetSdk / versionCode。
不依赖 aapt/aapt2，纯 Python 读二进制 XML。"""
import struct
import sys
import zipfile

RES_MIN_SDK = 0x0101020c
RES_TARGET_SDK = 0x01010270
RES_VERSION_CODE = 0x0101021b


def read_pool(buf, off):
    typ, hsize, size = struct.unpack_from("<HHI", buf, off)
    if typ != 0x0001:
        raise ValueError("not string pool")
    count, style_count, flags, strings_start, styles_start = struct.unpack_from("<IIIII", buf, off + 8)
    utf8 = bool(flags & (1 << 8))
    offsets = struct.unpack_from("<%dI" % count, buf, off + hsize)
    base = off + strings_start
    out = []
    for o in offsets:
        p = base + o
        if utf8:
            n = buf[p]
            p += 1
            if n & 0x80:
                n = ((n & 0x7F) << 8) | buf[p]
                p += 1
            n2 = buf[p]
            p += 1
            if n2 & 0x80:
                p += 1
            out.append(buf[p:p + n].decode("utf-8", "replace"))
        else:
            n = struct.unpack_from("<H", buf, p)[0]
            p += 2
            if n & 0x8000:
                n = ((n & 0x7FFF) << 16) | struct.unpack_from("<H", buf, p)[0]
                p += 2
            out.append(buf[p:p + n * 2].decode("utf-16-le", "replace"))
    return out


def parse(path):
    with zipfile.ZipFile(path) as z:
        buf = z.read("AndroidManifest.xml")
    typ, hsize, size = struct.unpack_from("<HHI", buf, 0)
    if typ != 0x0003:
        raise ValueError("not AXML")
    off = hsize
    pool = None
    resmap = []
    result = {}
    while off < len(buf) - 8:
        ctyp, chsize, csize = struct.unpack_from("<HHI", buf, off)
        if csize == 0:
            break
        if ctyp == 0x0001 and pool is None:
            pool = read_pool(buf, off)
        elif ctyp == 0x0180:
            n = (csize - chsize) // 4
            resmap = list(struct.unpack_from("<%dI" % n, buf, off + chsize))
        elif ctyp == 0x0102:
            name_idx = struct.unpack_from("<I", buf, off + 20)[0]
            tag = pool[name_idx] if pool and name_idx < len(pool) else ""
            a_start, a_size, a_count = struct.unpack_from("<HHH", buf, off + 24)
            abase = off + 16 + a_start
            for i in range(a_count):
                p = abase + i * a_size
                ns, aname, raw = struct.unpack_from("<III", buf, p)
                dsize, res0, dtype, data = struct.unpack_from("<HBBI", buf, p + 12)
                key = pool[aname] if pool and aname < len(pool) else ""
                rid = resmap[aname - 1] if 0 < aname <= len(resmap) else 0
                val = None
                if dtype == 0x03:
                    val = pool[data] if pool and data < len(pool) else data
                elif dtype in (0x10, 0x11):
                    val = data
                elif dtype == 0x12:
                    val = bool(data)
                if rid == RES_MIN_SDK:
                    result["minSdk"] = val
                elif rid == RES_TARGET_SDK:
                    result["targetSdk"] = val
                elif rid == RES_VERSION_CODE:
                    result["versionCode"] = val
                elif tag == "manifest" and key == "package":
                    result["package"] = val
                # 按属性名兜底（ROM/构建工具的资源 ID 映射不一定标准）
                if key in ("minSdkVersion", "targetSdkVersion", "versionCode", "versionName", "package"):
                    result.setdefault("byName_" + key, val)
        off += csize
    return result


if __name__ == "__main__":
    for p in sys.argv[1:]:
        try:
            info = parse(p)
        except Exception as e:
            info = {"error": str(e)}
        import os
        print(os.path.basename(p), "->", info)
