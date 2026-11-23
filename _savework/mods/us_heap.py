# -*- coding: utf-8 -*-
"""纯静态解析 .NET 程序集的 #US 字符串堆，提取界面文本（不加载、不执行）。"""
import struct, sys


def u16(d, o):
    return struct.unpack_from("<H", d, o)[0]


def u32(d, o):
    return struct.unpack_from("<I", d, o)[0]


def sections(d, pe):
    coff = pe + 4
    nsec = u16(d, coff + 2)
    optsz = u16(d, coff + 16)
    opt = coff + 20
    magic = u16(d, opt)
    dd = opt + (96 if magic == 0x10B else 112)
    sec = opt + optsz
    out = []
    for i in range(nsec):
        o = sec + i * 40
        name = d[o:o + 8].rstrip(b"\0").decode("ascii", "ignore")
        vsize = u32(d, o + 8)
        va = u32(d, o + 12)
        rsize = u32(d, o + 16)
        raw = u32(d, o + 20)
        out.append((name, va, max(vsize, rsize), raw))
    return out, dd


def rva2off(secs, rva):
    for name, va, size, raw in secs:
        if va <= rva < va + size:
            return raw + (rva - va)
    return None


def compressed_uint(d, p):
    b = d[p]
    if b & 0x80 == 0:
        return b, p + 1
    if b & 0xC0 == 0x80:
        return ((b & 0x3F) << 8) | d[p + 1], p + 2
    return (((b & 0x1F) << 24) | (d[p + 1] << 16) | (d[p + 2] << 8) | d[p + 3]), p + 4


def main(path):
    d = open(path, "rb").read()
    pe = u32(d, 0x3C)
    if d[pe:pe + 4] != b"PE\0\0":
        raise SystemExit("不是 PE 文件")
    secs, dd = sections(d, pe)
    cli_rva, cli_size = struct.unpack_from("<II", d, dd + 14 * 8)
    if not cli_rva:
        raise SystemExit("不是 .NET 程序集")
    cli_off = rva2off(secs, cli_rva)
    md_rva = u32(d, cli_off + 8)
    md_off = rva2off(secs, md_rva)
    if d[md_off:md_off + 4] != b"BSJB":
        raise SystemExit("metadata 签名不符")

    vlen = u32(d, md_off + 12)
    p = md_off + 16 + vlen
    p += (4 - vlen % 4) % 4
    flags = u16(d, p)
    nstreams = u16(d, p + 2)
    p += 4
    streams = {}
    for _ in range(nstreams):
        off = u32(d, p)
        size = u32(d, p + 4)
        p += 8
        name_bytes = b""
        while d[p] != 0:
            name_bytes += d[p:p + 1]
            p += 1
        p += 1
        p += (4 - (len(name_bytes) + 1) % 4) % 4
        streams[name_bytes.decode("ascii", "ignore")] = (md_off + off, size)

    print("流:", ", ".join("%s(%d)" % (k, v[1]) for k, v in streams.items()))
    if "#US" not in streams:
        raise SystemExit("没有 #US 堆")

    base, size = streams["#US"]
    p = base + 1  # 第一个字节是 0
    end = base + size
    strings = []
    while p < end:
        try:
            length, p2 = compressed_uint(d, p)
        except IndexError:
            break
        if length == 0:
            p += 1
            continue
        if p2 + length > end:
            break
        raw = d[p2:p2 + length - 1]
        try:
            s = raw.decode("utf-16-le")
        except Exception:
            s = raw.decode("utf-16-le", "ignore")
        if s.strip():
            strings.append(s)
        p = p2 + length
    print("用户字符串数:", len(strings))
    print("=" * 60)
    for s in strings:
        print(repr(s))


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "BepInEx/plugins/DarkElfCheats/DarkElfCheats.dll")
