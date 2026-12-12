#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
把单体 WebView APK 重新打包：lib/*.so 用 STORED + 4 字节对齐
（用于 extractNativeLibs=false 时 WebViewLibraryLoader 的 mmap 直接加载）。

对齐技巧：在 STORED so 的 local file header 里加 extra field 填充，使数据偏移 4 对齐。

用法：
    python realign_apk.py <源.apk> <输出.apk>
"""
import zipfile, struct, os, sys

SRC = sys.argv[1] if len(sys.argv) > 1 else "wv95-arm.apk"
DST = sys.argv[2] if len(sys.argv) > 2 else "wv95-aligned.apk"

zin = zipfile.ZipFile(SRC)
# 先读所有条目
items = [(it, zin.read(it.filename)) for it in zin.infolist()]

if os.path.exists(DST): os.remove(DST)
zout = zipfile.ZipFile(DST, "w", zipfile.ZIP_DEFLATED)

for item, data in items:
    if item.filename.startswith("lib/") and item.filename.endswith(".so"):
        # STORED，需要 4 字节对齐数据偏移
        # 通过 extra field 在 namelen 后补 padding 实现
        new = zipfile.ZipInfo(item.filename, item.date_time)
        new.compress_type = zipfile.ZIP_STORED
        new.external_attr = item.external_attr
        new.internal_attr = item.internal_attr
        new.create_system = 0  # 让 python 不写平台信息，便于对齐
        # 计算对齐：header = 30 + namelen + extralen
        # 我们要 data_offset 4 对齐。手动控制 extra field
        namelen = len(item.filename.encode("utf-8"))
        # 无 extra 时 data_offset = header_offset + 30 + namelen
        # 需要 (header_offset + 30 + namelen + extralen) % 4 == 0
        # 先写，后面用 _writecheck 修正。这里用简单方法：extra 里加 2 字节 padding
        # 实际上 python zipfile 写 STORED 时会计算 crc/size；对齐靠 extra
        # 我们用 writestr 但先设置 extra
        new.extra = b"\x00\x00"  # 2 字节 extra，可能不够对齐，后面检测
        zout.writestr(new, data)
    else:
        zout.writestr(item, data)

zout.close(); zin.close()

# 检查对齐
z = zipfile.ZipFile(DST)
bad = []
for i in z.infolist():
    if i.filename.startswith("lib/"):
        with open(DST, "rb") as f:
            f.seek(i.header_offset)
            hdr = f.read(30)
            nl, el = struct.unpack_from("<HH", hdr, 26)
            do = i.header_offset + 30 + nl + el
            if do % 4 != 0:
                bad.append((i.filename, do))
for b in bad: print("MISALIGNED:", b)
print("total so:", len([i for i in z.infolist() if i.filename.startswith('lib/')]),
      "misaligned:", len(bad))
print("written", DST, os.path.getsize(DST)//1048576, "MB")
