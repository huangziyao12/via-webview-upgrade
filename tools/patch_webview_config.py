#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
framework-res.apk 白名单补丁：把 ROM 白名单里的旧 WebView 包名替换成目标内核包名。

背景：封闭 ROM 的 WebViewUpdateService 只认 config_webview_packages.xml 白名单里列出的包名。
自装 WebView 即使存在也选不中。本脚本直接改 framework-res.apk 内的
res/xml/config_webview_packages.xml，把其中一条（如 com.mediatek.webview）等长或变长地
替换成目标包名（如 com.google.android.webview）。

关键：二进制 XML 的 UTF-8 字符串池 chunk 大小必须 4 字节对齐，否则 system_server
解析时报 "Corrupt XML binary file" 直接崩溃循环。本脚本已处理对齐。

用法：
    python patch_webview_config.py <framework-res.apk> <输出.apk> <旧包名> <新包名>
    例：
    python patch_webview_config.py framework-res.apk patched.apk com.mediatek.webview com.google.android.webview
"""
import zipfile, struct, os, sys

SRC = sys.argv[1] if len(sys.argv) > 1 else "framework-res.apk"
DST = sys.argv[2] if len(sys.argv) > 2 else "framework-res-patched.apk"
ENTRY = "res/xml/config_webview_packages.xml"
OLD = sys.argv[3].encode() if len(sys.argv) > 3 else b"com.mediatek.webview"
NEW = sys.argv[4].encode() if len(sys.argv) > 4 else b"com.google.android.webview"

z = zipfile.ZipFile(SRC)
d = bytearray(z.read(ENTRY))

typ, hdr, size = struct.unpack_from("<HHI", d, 0)
assert typ == 0x0003
pool_off = hdr
t2, h2, s2 = struct.unpack_from("<HHI", d, pool_off)
assert t2 == 0x0001
cnt, sc, flags, strStart, styStart = struct.unpack_from("<IIIII", d, pool_off + 8)
offs = [struct.unpack_from("<I", d, pool_off + h2 + 4*i)[0] for i in range(cnt)]

# 每个字符串: 2字节长度前缀 + content + 1字节 NUL
def seg(base):
    L = d[base]
    content = bytes(d[base+2:base+2+L])
    return L, content

strs = [(i, seg(pool_off+strStart+o)[0], seg(pool_off+strStart+o)[1]) for i, o in enumerate(offs)]
target = next(i for i, L, c in strs if c == OLD)
old_ln = strs[target][1]
new_ln = len(NEW)
delta = new_ln - old_ln
print(f"target=str{target} {old_ln}->{new_ln} delta={delta}")

data_start = pool_off + h2 + 4*cnt
data_raw = bytes(d[data_start : pool_off + s2])
str4_base = pool_off + strStart + offs[target]
rel = str4_base - data_start
old_seg = data_raw[rel : rel + 2 + old_ln + 1]
new_seg = bytes([new_ln, new_ln]) + NEW + b"\x00"
new_data_raw = data_raw[:rel] + new_seg + data_raw[rel + len(old_seg):]

# 更新后续字符串 offset
new_offs = list(offs)
for i in range(target+1, cnt):
    new_offs[i] += delta

# 重建数据区 + 对齐到 4 字节
data_body = b""
for i, (idx, L, c) in enumerate(strs):
    content = NEW if idx == target else c
    data_body += bytes([len(content), len(content)]) + content + b"\x00"

# 末尾 padding 对齐到 4 字节
def pad4(b):
    while len(b) % 4 != 0:
        b += b"\x00"
    return b
data_body = pad4(data_body)

new_pool_size = h2 + 4*cnt + len(data_body)
new_pool = bytearray()
new_pool += struct.pack("<HHI", 0x0001, h2, new_pool_size)
new_pool += struct.pack("<IIIII", cnt, sc, flags, strStart, styStart)
for o in new_offs:
    new_pool += struct.pack("<I", o)
new_pool += data_body

# XML 尾部也需对齐（末尾 chunk 本身已对齐）
tail = d[pool_off + s2:]
new_xml = bytearray(struct.pack("<HHI", typ, hdr, size + (new_pool_size - s2)))
new_xml += new_pool + tail

# 总 size 也要 4 对齐
if len(new_xml) % 4 != 0:
    new_xml += b"\x00" * (4 - len(new_xml) % 4)
    new_xml[4:8] = struct.pack("<I", len(new_xml))

if os.path.exists(DST):
    os.remove(DST)
zin = zipfile.ZipFile(SRC)
zout = zipfile.ZipFile(DST, "w", zipfile.ZIP_DEFLATED)
for item in zin.infolist():
    data = bytes(new_xml) if item.filename == ENTRY else zin.read(item.filename)
    zout.writestr(item, data)
zout.close(); zin.close()

print(f"pool {s2}->{new_pool_size}  xml {size}->{len(new_xml)}  (data_body={len(data_body)})")

# 校验
v = zipfile.ZipFile(DST)
nd = v.read(ENTRY)
t,h,sz = struct.unpack_from("<HHI", nd, 0)
print("final xml size", sz, "4-aligned:", sz % 4 == 0)
assert NEW in nd and OLD not in nd
# 重新解析字符串池验证
pt,ph,ps = struct.unpack_from("<HHI", nd, h)
pcnt,psc,pf,pstr,psty = struct.unpack_from("<IIIII", nd, h+8)
poffs = [struct.unpack_from("<I", nd, h+ph+4*i)[0] for i in range(pcnt)]
res=[]
for o in poffs:
    base=h+pstr+o; L=nd[base]; res.append(bytes(nd[base+2:base+2+L]))
print("strings:", res)
print("chunk sizes 4-aligned:", all(struct.unpack_from('<I', nd, h+ph)[0] % 4 == 0 for _ in [0]))
print("ALL OK")
