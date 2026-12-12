#!/usr/bin/env python3
"""等长填充法修改 APK 二进制 AndroidManifest.xml 的 package 字符串。

只改 AXML 字符串池里某一条 UTF-16 字符串的内容与长度前缀，
不改动字符串池总大小、偏移表、资源 ID 或任何其它 chunk。
因此 dex 里的 R$ 常量、资源索引全部保持不变。
"""
import struct
import sys
import zipfile


def find_string_pool(axml):
    t, hs, size = struct.unpack_from("<HHI", axml, 0)
    assert t == 0x0003, "not RES_XML_TYPE"
    off = hs
    while off + 8 <= size:
        t2, hs2, s2 = struct.unpack_from("<HHI", axml, off)
        if t2 == 0x0001:  # RES_STRING_POOL_TYPE
            cnt, styled, flags, str_start, sty_start = struct.unpack_from("<IIIII", axml, off + 8)
            assert not (flags & 0x100), "UTF-8 string pool not supported"
            return off, hs2, s2, cnt, str_start
        off += s2
        if s2 == 0:
            break
    raise RuntimeError("string pool not found")


def read_string(axml, base):
    ln = struct.unpack_from("<H", axml, base)[0]
    hdr = 2
    if ln & 0x8000:
        ln = ((ln & 0x7FFF) << 16) | struct.unpack_from("<H", axml, base + 2)[0]
        hdr = 4
    return ln, axml[base + hdr: base + hdr + ln * 2]


def main(src, dst, old, new):
    zin = zipfile.ZipFile(src)
    axml = bytearray(zin.read("AndroidManifest.xml"))
    off, hs2, chunk_size, cnt, str_start = find_string_pool(axml)
    table = off + hs2
    data = off + str_start

    target = old.encode("utf-16le")
    replacement = new.encode("utf-16le")
    assert len(replacement) <= len(target), "new package must not be longer than old one"

    hits = []
    for i in range(cnt):
        o = struct.unpack_from("<I", axml, table + 4 * i)[0]
        base = data + o
        ln, raw = read_string(axml, base)
        if raw == target:
            hits.append((i, base, ln))

    if len(hits) != 1:
        raise RuntimeError("expected exactly one occurrence, got %d: %r" % (len(hits), hits))

    i, base, ln = hits[0]
    hdr = 2 if ln < 0x8000 else 4
    # 写回长度前缀
    struct.pack_into("<H", axml, base, len(new))
    # 写回 UTF-16 数据，剩余部分用 \u0000 填充，保持总长度不变
    pad = (len(target) - len(replacement)) // 2
    axml[base + hdr: base + hdr + len(target)] = replacement + b"\x00\x00" * pad
    print("patched string #%d: %s -> %s (pad=%d chars)" % (i, old, new, pad))

    with zipfile.ZipFile(dst, "w") as zout:
        for item in zin.infolist():
            payload = bytes(axml) if item.filename == "AndroidManifest.xml" else zin.read(item.filename)
            # 去掉原签名块
            if item.filename.startswith("META-INF/") and (
                item.filename.endswith(".SF") or item.filename.endswith(".RSA")
                or item.filename.endswith(".DSA") or item.filename.endswith(".EC")
                or item.filename == "META-INF/MANIFEST.MF"
            ):
                continue
            zi = zipfile.ZipInfo(item.filename, date_time=item.date_time)
            zi.compress_type = item.compress_type
            zi.external_attr = item.external_attr
            zi.internal_attr = item.internal_attr
            zi.create_system = item.create_system
            zout.writestr(zi, payload)
    print("wrote", dst)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4])
