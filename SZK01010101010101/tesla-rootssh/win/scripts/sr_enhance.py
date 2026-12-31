#!/usr/bin/env python3
"""SR 显示增强（lane-smooth-tesla）—— libApVizGodot + ap_visualization.zip。

按原版 lib / zip 的 SHA-256 自动识别构建：
  · 2026.26.200.11（非 fsd-cn）
  · 2026.26.200.11 fsd-cn（无 AVX/SSE4.1 代码页；路口鸟瞰暂未适配，自动跳过并提示）
不认识的哈希安全中止，不盲改。

上游只发脚本不发产物。老做法是把 3 MB 的库和 155 MB 的资源包拉回本机、本机
构建再推回去 —— 一趟 310 MB，而且一开始就得 `sv stop apviz`：拉包的那几分钟里
车机 SR 画面（含车模）是空的，网慢一点看着就像卡死在这儿。

现在改成**在车机上原地构建**，来回只搬几十 KB：
  · lib：读 8 KB ELF 头（算段表布局）→ 车机上 cp 一份副本 → dd 打 28 处补丁
    （18 处 dd 补丁 + 10 处 hook）→ 追加段表页 + 代码页（base64，约 8 KB）；
  · zip：只读中央目录 + 4 个目标条目（shader + 三套配色）→ 本机改完把新压缩字
    节与头部字段 dd 写回副本，155 MB 不动；
  · apviz 全程照常跑，只在最后「停 → 换挂载 → 起」那几秒是断的。

子命令：
  --status                  车机侧现状（尺寸 / 哈希 / 挂载 / apviz 服务 / xpin）
  --apply                   一键启用
  --revert                  回到原版
  --build --lib X --zip Y   纯本地构建（离线验证，不碰车机）
"""
import os
import sys
import io
import re
import json
import zlib
import struct
import hashlib
import argparse
import base64
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mcu_mod  # noqa: E402
import lane_smooth_data as LSD  # noqa: E402

CM = "/home/tesla/car-menu"
LIB = "/usr/tesla/UI/lib/libApVizGodot.so.1.0.0"
ZIP = "/usr/tesla/UI/assets/ap_visualization.zip"
CA = CM + "/libApVizGodot.patch"
CZ = CM + "/ap_visualization.patch"
NA = CM + "/libApVizGodot.new"
NZ = CM + "/ap_visualization.new"
SVC = "apviz"
XPIN = mcu_mod.XPIN

PH, CODE, STATE = LSD.PH, LSD.CODE, LSD.STATE
CODE_SIZE, STATE_SIZE = LSD.CODE_SIZE, LSD.STATE_SIZE
LIB_NEW_SIZE = CODE + CODE_SIZE          # 2 627 856
ZIP_NEW_SIZE = 162966704                 # 上游 README 的成品尺寸

ORIG_LIB = "2b302656634bd2acfbfc0e7c4e16c07c253bddf3503e00a7b60e6acda98faa6d"
ORIG_ZIP = "c87b77f94d0cb5871e52e81ac01ff29b68f5fd1f41a77a7e33fe004ced9eabf0"
# 上游 README 的成品哈希（对账用：zlib 版本不同会让 zip 字节略有差异，不硬性要求）
NEW_LIB = "cd80f22434d5922971b8c1aad18a90baf776e4a26618845fba998fe38c0a624b"
NEW_ZIP = "c03c44875e2a05d2a00d4e99fad0d77129499fb23cba277245d37e66726dacd9"

# 2026.26.200.11 fsd-cn 基线（lib/zip 哈希均取自样本实测）
FSD_CN_ORIG_LIB = "de3592dcf1de79bd397eb6b0efd4887fac13aac1fe185f8efa25efebdda34052"
FSD_CN_ORIG_ZIP = "de19bdb307f9d75a5684745602d7da0356d2a789592e6d827d0462460f74bcce"
FSD_CN_PH = LSD.FSD_CN_PH
FSD_CN_CODE = LSD.FSD_CN_CODE
FSD_CN_STATE = LSD.FSD_CN_STATE
FSD_CN_CODE_SIZE = LSD.FSD_CN_CODE_SIZE
FSD_CN_STATE_SIZE = LSD.FSD_CN_STATE_SIZE
FSD_CN_LIB_NEW_SIZE = FSD_CN_CODE + FSD_CN_CODE_SIZE
FSD_CN_ZIP_NEW_SIZE = 125466891
FSD_CN_NEW_LIB = "67b33ce44ce2ed502bf35a9f725c759804360887af1fca46898005e7cd72a4e5"

# 上游 _build_ca.py 的 dd 补丁（文件偏移 + 原字节 + 新字节）
DDPATCH = [
    ("20 showBev",   1439984, "80bf492c000000c5f857c074", "b80000803f660f6ec0c39090"),
    ("22 C1a",       1353217, "0f97c2", "b20190"),
    ("22 C1b",       1353220, "83f001", "83c801"),
    ("23 C2",        1670048, "0f869d000000", "e99e00000090"),
    ("24 D",         1473216, "e80b37f3ff", "c5f857c090"),
    ("25 B1",        1582881, "743d", "9090"),
    ("25 B2",        2049900, "83f001", "31c090"),
    ("25 B3",        2049950, "0f84ac040000", "909090909090"),
    ("25 B4",        1968243, "7529", "9090"),
    ("25 B5",        2246032, "740a", "9090"),
    ("25 B6",        2245214, "0fb60573e60100", "b8010000009090"),
    ("26 cam1",      577496, "000000000000fc3f", "6666666666660040"),
    ("26 cam2",      577600, "000000000000f43f", "9a9999999999f53f"),
    ("26 cam3",      577384, "000000000000f83f", "333333333333fb3f"),
    ("28 Y1",        1928631, "742d", "eb2d"),
    ("32 truck",     2251260, "0f845e030000", "909090909090"),
    ("33 gate1",     1478682, "7624", "9090"),
    ("33 gate2",     1478749, "7621", "9090"),
]

# 上游 smooth.py 的 hook 点（虚拟地址, 原字节, 代码页符号, 是否 jmp, 调用后要补回的
# 原指令）。weights 那处必须补回 `mov rdi,[r15+0x708]`（reload scene）—— start_frame
# 返回时 rdi 已被它当临时寄存器用过，不补回去后面那次调用会拿野指针访问内存 → 崩。
HOOKS = [
    (0x14b2f0, "415741564155", "draw_frame", True, ""),
    (0x14b50f, "e8bc0ef5ff498bbf08070000c5fa11442478e8ba0ef5ff498bbf08070000c5fa11442454",
     "weights", False, "498bbf08070000"),
    (0x14b8df, "c5f828d3ffd0", "side", False, ""),
    (0x14c29a, "c5f828d3ffd0", "side", False, ""),
    (0x14c0d4, "c5fa7e4c242841ffd3", "ego", False, ""),
    (0x14c11c, "c5fa7e4c241841ffd3", "ego_right", False, ""),
    (0x14ca5c, "4c89fe41ffd2", "map_side", False, ""),
    (0x14cdaf, "4c89fe41ffd2", "map_side", False, ""),
    (0x1896f0, "488bbe08070000", "gold", False, ""),
    (0x189792, "c5f8292424", "second", False, ""),
]

# 上游 README 第 5 节的「关键字节」：落位后回读自检
KEYCHECKS = [
    (1439984, 12, "b80000803f660f6ec0c39090"),   # #20 showBev
    (1473216, 5, "c5f857c090"),                 # #24 laneHealth
    (1607408, 7, "e85e6c0f009090"),             # gold hook
    (2251260, 6, "909090909090"),               # #32 truck
    (1478682, 2, "9090"),                       # #33 gate1
    (1478749, 2, "9090"),                       # #33 gate2
]

# fsd-cn 的 18 条 DDPATCH（偏移为文件偏移，旧字节均已逐字节核对）
FSD_CN_DDPATCH = [
    ("20 showBev",   0x15cda0, "80bf492c0000000f57c07441", "b80000803f660f6ec0c39090"),
    ("22 C1a",       0x147953, "0f97c2", "b20190"),
    ("22 C1b",       0x147956, "83f001", "83c801"),
    ("23 C2",        0x19445d, "0f8699000000", "e99a00000090"),
    ("24 D",         0x162df8, "e84378f3ff", "0f57c09090"),
    ("25 B1",        0x17f512, "7434", "9090"),
    ("25 B2",        0x1ebfeb, "83f001", "31c090"),
    ("25 B3",        0x1ec01e, "0f84c4040000", "909090909090"),
    ("25 B4",        0x1dacb4, "7527", "9090"),
    ("25 B5",        0x2186f1, "740a", "9090"),
    ("25 B6",        0x21838f, "0fb605a2d80100", "b8010000009090"),
    ("26 cam1",      0x8c7b8, "000000000000fc3f", "6666666666660040"),
    ("26 cam2",      0x8c810, "000000000000f43f", "9a9999999999f53f"),
    ("26 cam3",      0x8c748, "000000000000f83f", "333333333333fb3f"),
    ("28 Y1",        0x1d1e5a, "742a", "eb2a"),
    ("32 truck",     0x219aef, "0f842b030000", "909090909090"),
    ("33 gate1",     0x165fc6, "7628", "9090"),
    ("33 gate2",     0x166009, "7625", "9090"),
]

# fsd-cn 的 10 处 hook（寄存器分配/栈槽与上游不同：ctx 在 rbx、右权重槽 0x58、
# theme alpha 槽 0xbc、map_side 两循环的 existing_count 都在 r12d、second 用 xmm8）
FSD_CN_HOOKS = [
    (0x148650, "415741564155", "draw_frame", True, ""),
    (0x14886b,
     "e8d02ff5ff488bbb08070000f30f11442478"
     "e8ce2ff5ff488bbb08070000f30f11442458",
     "weights", False, "488bbb08070000"),
    (0x148c07, "4889deffd0", "side", False, ""),
    (0x149580, "4889deffd0", "side", False, ""),
    (0x1493bc, "4889de41ffd3", "ego", False, ""),
    (0x149403, "4889de41ffd3", "ego_right", False, ""),
    (0x149d0b, "4c89ee41ffd2", "map_side1", False, ""),
    (0x14a03e, "4889de41ffd2", "map_side2", False, ""),
    (0x1868a0, "488bbe08070000", "gold", False, ""),
    (0x18694d, "440f290424", "second", False, ""),
]

FSD_CN_KEYCHECKS = [
    (0x15cda0, 12, "b80000803f660f6ec0c39090"),   # #20 showBev
    (0x162df8, 5, "0f57c09090"),                 # #24 laneHealth
    (0x1858a0, 7, "e8c49a0d009090"),             # gold hook
    (0x219aef, 6, "909090909090"),               # #32 truck
    (0x165fc6, 2, "9090"),                       # #33 gate1
    (0x166009, 2, "9090"),                       # #33 gate2
]


def _mk_profile(**kw):
    return kw


PROFILE_ORIG = _mk_profile(
    id="orig", name="2026.26.200.11", label="2026.26.200.11（非 fsd-cn）",
    orig_lib=ORIG_LIB, orig_zip=ORIG_ZIP,
    ph=PH, code=CODE, state=STATE,
    code_size=CODE_SIZE, state_size=STATE_SIZE,
    lib_new_size=LIB_NEW_SIZE, zip_new_size=ZIP_NEW_SIZE,
    code_bytes=LSD.code_bytes, symbols=LSD.SYMBOLS,
    ddpatch=DDPATCH, hooks=HOOKS, keychecks=KEYCHECKS,
    junc=True, new_lib=NEW_LIB, new_zip=NEW_ZIP,
)
PROFILE_FSD_CN = _mk_profile(
    id="fsd_cn", name="2026.26.200.11 fsd-cn", label="2026.26.200.11 fsd-cn",
    orig_lib=FSD_CN_ORIG_LIB, orig_zip=FSD_CN_ORIG_ZIP,
    ph=FSD_CN_PH, code=FSD_CN_CODE, state=FSD_CN_STATE,
    code_size=FSD_CN_CODE_SIZE, state_size=FSD_CN_STATE_SIZE,
    lib_new_size=FSD_CN_LIB_NEW_SIZE, zip_new_size=FSD_CN_ZIP_NEW_SIZE,
    code_bytes=LSD.fsd_cn_code_bytes, symbols=LSD.FSD_CN_SYMBOLS,
    ddpatch=FSD_CN_DDPATCH, hooks=FSD_CN_HOOKS, keychecks=FSD_CN_KEYCHECKS,
    junc=False, new_lib=FSD_CN_NEW_LIB, new_zip=None,
)
PROFILES = {p["id"]: p for p in (PROFILE_ORIG, PROFILE_FSD_CN)}


def _profile(profile=None):
    if profile is None:
        return PROFILE_ORIG
    if isinstance(profile, str):
        try:
            return PROFILES[profile]
        except KeyError:
            raise ValueError("未知构建配置：%s" % profile)
    return profile


def detect_lib_profile(stock):
    """按原版 lib 的 SHA-256 选构建；不认识返回 None。stock 可为 bytes 或哈希串。"""
    h = sha(stock) if isinstance(stock, (bytes, bytearray)) else str(stock)
    for p in PROFILES.values():
        if h == p["orig_lib"]:
            return p
    return None


def detect_zip_profile(stock):
    h = sha(stock) if isinstance(stock, (bytes, bytearray)) else str(stock)
    for p in PROFILES.values():
        if h == p["orig_zip"]:
            return p
    return None


def detect_build_info(lib_sha, zip_sha, lib_size, zip_size, probe_ok=None):
    """运行时按哈希/尺寸识别构建（含已打补丁挂载后的状态）。
    probe_ok(profile) -> bool 用于核对打补丁后的关键字节，避免同尺寸误判。"""
    lib_p, lib_state = None, "unknown"
    for p in PROFILES.values():
        if lib_sha and lib_sha == p["orig_lib"]:
            lib_p, lib_state = p, "orig"
            break
    if lib_p is None and lib_size:
        cands = [p for p in PROFILES.values() if p["lib_new_size"] == lib_size]
        if len(cands) == 1 and (probe_ok is None or probe_ok(cands[0])):
            lib_p, lib_state = cands[0], "patched"
    zip_p, zip_state = None, "unknown"
    if lib_p is not None:
        for p in PROFILES.values():
            if zip_sha and zip_sha == p["orig_zip"]:
                zip_p, zip_state = p, "orig"
                break
        if zip_p is not None and zip_p["id"] != lib_p["id"]:
            return {"supported": False, "profile": None, "name": "未知构建",
                    "lib_state": lib_state, "zip_state": zip_state,
                    "lib_profile": lib_p["id"], "zip_profile": zip_p["id"],
                    "reason": "lib 与 zip 属于不同构建"}
        if zip_p is None and zip_sha and zip_size == lib_p["zip_new_size"]:
            zip_p, zip_state = lib_p, "patched"
        elif zip_p is None and not zip_sha and not zip_size:
            zip_state = "missing"
    if lib_p is None:
        return {"supported": False, "profile": None, "name": "未知构建",
                "lib_state": lib_state, "zip_state": "unknown",
                "lib_profile": None, "zip_profile": None,
                "reason": "lib 哈希/尺寸不匹配任何已支持构建"}
    if zip_p is None:
        return {"supported": False, "profile": None, "name": lib_p["label"],
                "lib_state": lib_state, "zip_state": "unknown",
                "lib_profile": lib_p["id"], "zip_profile": None,
                "reason": "zip 哈希/尺寸不匹配当前构建"}
    return {"supported": True, "profile": lib_p, "name": lib_p["label"],
            "lib_state": lib_state, "zip_state": zip_state,
            "lib_profile": lib_p["id"], "zip_profile": zip_p["id"], "reason": ""}


# 路口鸟瞰（side_min=2/3）的 4 处关键字节：决策块头、决策块里的立即数、两处跳板
JUNC_KEYHEAD = "c341c685621b0000"


def _keylist(side=2, profile=None):
    """基础 6 处 + 路口鸟瞰 4 处（side=0 或该构建未适配路口鸟瞰时不含）。"""
    p = _profile(profile)
    ks = list(p["keychecks"])
    if side and p["junc"]:
        off = LSD.JUNC_VA - 0x1000
        ks += [(off, 8, JUNC_KEYHEAD),
               (off + LSD.JUNC_IMM, 1, "%02x" % side),
               (0x141992, 3, "e97af1"),
               (0x14093b, 5, "e928020000")]
    return ks


SHADER_KEY = "shaders/spline_segment.shader"
SKIN_RE = r"skins/m3_(day|night|daydark)_colors\.tres"


def emit(o):
    print(json.dumps(o, ensure_ascii=False))


def sha(b):
    return hashlib.sha256(b).hexdigest()


def q(s):
    return "'" + s.replace("'", "'\\''") + "'"


def tunnel_up():
    return mcu_mod.tunnel_up()


def ssh_ok(cmd, timeout=90):
    return mcu_mod.ssh_ok(cmd, timeout)


# ---------------------------------------------------------------- 写入表（纯本地算）

def _records(profile=None):
    """[(name, off, old, new)]：先 18 处 dd 补丁，后 10 处 hook，old/new 等长。"""
    p = _profile(profile)
    recs = []
    for name, off, oldhex, newhex in p["ddpatch"]:
        old, new = bytes.fromhex(oldhex), bytes.fromhex(newhex)
        if len(old) != len(new):
            raise ValueError("%s 的 old/new 长度不等" % name)
        recs.append((name, off, old, new))
    for va, expect_hex, name, jump, after in p["hooks"]:
        src = bytes.fromhex(expect_hex)
        to = p["symbols"][name]
        if not (p["code"] <= to < p["code"] + p["code_size"]):
            raise ValueError("hook %s 目标超出代码页：0x%x" % (name, to))
        dst = (b"\xe9" if jump else b"\xe8") + struct.pack("<i", to - va - 5) + bytes.fromhex(after)
        if len(dst) > len(src):
            raise ValueError("hook %s 太长：%d > %d" % (name, len(dst), len(src)))
        recs.append((name, va - 0x1000, src, dst + b"\x90" * (len(src) - len(dst))))
    return recs


def _elf_writes(head, size, profile=None):
    """原版 ELF 头（≥8 KB）+ 文件长度 → 新段表 / 代码页写入 [(off, bytes)]。
    约束与上游 smooth.py 的 build() 一致，不符就抛错（换固件时不会改坏文件）。"""
    p = _profile(profile)
    PH_, CODE_, STATE_ = p["ph"], p["code"], p["state"]
    CODE_SIZE_, STATE_SIZE_ = p["code_size"], p["state_size"]
    code = p["code_bytes"]()
    if len(code) != CODE_SIZE_:
        raise ValueError("代码页长度不符：%d != %d" % (len(code), CODE_SIZE_))
    if len(head) < 64 or head[:4] != b"\x7fELF" or head[4] != 2:
        raise ValueError("不是 64 位 ELF")
    e_phoff = struct.unpack_from("<Q", head, 32)[0]
    e_phentsize, e_phnum = struct.unpack_from("<HH", head, 54)
    ph = struct.Struct("<IIQQQQQQ")
    if e_phentsize != ph.size:
        raise ValueError("e_phentsize=%d 不是预期值" % e_phentsize)
    if e_phoff + e_phnum * ph.size > len(head):
        raise ValueError("段表超出已取回的头部（%d 字节）" % len(head))
    headers = [list(ph.unpack_from(head, e_phoff + i * ph.size)) for i in range(e_phnum)]
    hsize = (e_phnum + 1) * ph.size
    if not (size < PH_ and PH_ + hsize <= CODE_ and 0 < STATE_SIZE_ <= PH_ - STATE_):
        raise ValueError("段表/代码页布局超出预期（文件 %d 字节）" % size)
    headers[0][2:7] = [PH_, PH_, PH_, hsize, hsize]
    rw = [h for h in headers if h[0] == 1][-1]
    if rw[1] != 6:
        raise ValueError("最后一个 PT_LOAD 不是 RW")
    if rw[3] + rw[6] != STATE_:
        raise ValueError("RW 段尾 0x%x 与 .state 0x%x 不符" % (rw[3] + rw[6], STATE_))
    rw[6] += STATE_SIZE_
    headers.append([1, 5, PH_, PH_, PH_, CODE_ + CODE_SIZE_ - PH_,
                    CODE_ + CODE_SIZE_ - PH_, 4096])
    table = b"".join(ph.pack(*h) for h in headers)
    return [(32, struct.pack("<Q", PH_)),
            (56, struct.pack("<H", e_phnum + 1)),
            (PH_, table),
            (CODE_, code)]


def _junc_check_region(buf):
    """原版相机区（0x140540..0x141caf）哈希必须等于上游 CAMERA_HASH。buf 是整库或该区字节。"""
    return sha(buf) == LSD.JUNC_HASH


def build_lib(stock, side=2, profile=None):
    """原版 libApVizGodot → SR 增强后的字节（side=0 不含路口鸟瞰）。返回 (bytes, log)。
    profile 为空时按 stock 的 SHA-256 自动识别构建；不认识的哈希直接抛错。"""
    if profile is None:
        p = detect_lib_profile(stock)
        if p is None:
            raise ValueError(
                "原版库哈希不符或不支持的构建：本机 %s，目前支持 %s。"
                "本工具不会盲改未知构建。"
                % (sha(stock)[:16], "、".join(v["label"] + "（" + v["orig_lib"][:12] + "…）"
                                              for v in PROFILES.values())))
    else:
        p = _profile(profile)
        if sha(stock) != p["orig_lib"]:
            raise ValueError("原版库哈希不符：本机 %s，%s 构建要求 %s…"
                             % (sha(stock)[:16], p["label"], p["orig_lib"][:16]))
    log = ["构建：%s" % p["label"]]
    if p["junc"]:
        lo, hi = LSD.JUNC_LO, LSD.JUNC_HI   # 上游是对字节数组切片：这是文件偏移，不减 0x1000
        if not _junc_check_region(stock[lo:hi]):
            raise ValueError("原版相机区哈希不符（固件版本不对？）：%s" % sha(stock[lo:hi])[:16])
    d = bytearray(stock)
    for name, off, old, new in _records(p):
        cur = bytes(d[off:off + len(old)])
        if cur == new:
            log.append("%s 已打过" % name)
            continue
        if cur != old:
            raise ValueError("%s@%d 原字节不符：期望 %s 实得 %s"
                             % (name, off, old.hex(), cur.hex()))
        d[off:off + len(new)] = new
        log.append("%s ok" % name)
    writes = _elf_writes(bytes(d[:8192]), len(d), p)
    need = max(o + len(b) for o, b in writes)
    if len(d) < need:
        d.extend(bytes(need - len(d)))
    for o, blob in writes:
        d[o:o + len(blob)] = blob
    if side:
        if p["junc"]:
            for off, blob in LSD.junc_writes(side):
                d[off:off + len(blob)] = blob
            log.append("路口鸟瞰 side_min=%d（3 块）" % side)
        else:
            log.append("路口鸟瞰：%s 暂未适配，已跳过（side=%d）" % (p["label"], side))
    log.append("代码页 %d 字节；hook %d 处；产物 %d 字节"
               % (p["code_size"], len(p["hooks"]), len(d)))
    return bytes(d), log


# ---------------------------------------------------------------- 资源包（纯本地）

def _shading(shader):
    """上游 _build_cz.py 的 shader 改写（原样移植）。"""
    begin = shader.index(b"vec3 point(")
    end = shader.index(b"vec3 worldPos", begin)
    new = shader[:begin] + b"""
const float rim=0.35;
void vertex() {
    float lat=VERTEX.x;
    float lon=VERTEX.z+0.5;
    vec3 e=c2-c1;
    vec3 a=c1d+c2d-2.0*e;
    vec3 q=e-c1d-a;
    vec3 p=c1+lon*(c1d+lon*(q+lon*a));
    vec2 t=(c1d+lon*(2.0*q+3.0*lon*a)).xy;
    if(length(t)<0.0001) t=e.xy;
    t=length(t)>0.0001?normalize(t):vec2(1.0,0.0);
    v_uv=vec2(lat,dot(p.xy,t));
    float b=WORLD_MATRIX[3].x;
    if(abs(abs(b)-0.175)>0.001) b=0.0;
    vec2 w=t*(lat*u_weight+b)-vec2(b,0.0);
    if(u_dashed < -6.0) {
        float hw=mix(-6.0-u_dashed,4.0*color.r,lon);
        w=vec2(lat*hw,0.0);
        v_uv.y=1.0-smoothstep(3.0,4.0,hw)*(1.0-smoothstep(0.6,0.9,abs(t.x)));
        if(abs(lon-0.5)>0.499)
            p.xy+=(2.0*lon-1.0)*rim*vec2(1.0,t.y/max(t.x,0.35));
    }
    v_pos=vec4(w.x-p.y,-p.z,-p.x-w.y,1.0);
    """ + shader[end:]
    begin = new.index(b"float factor = smoothstep(")
    end = new.index(b"float feather", begin)
    new = new[:begin] + b"""
    float alpha=1.0;
    if(u_dashed > -1.0) {
        float cut=u_dashed*(1.0-smoothstep(-1.0,-0.5,u_dashed));
        alpha=smoothstep(-0.08,0.08,sin(v_uv.y*0.5+u_distance)-cut);
    }
    """ + new[end:]
    new = new.replace(b"ALPHA = clamp(", b"""
    if (u_dashed < -6.0) {
        float x=abs(v_uv.x);
        feather=v_uv.y*(1.0-0.16*x*x)*(1.0-smoothstep(0.90,1.0,x));
    }
    float z=-v_pos.z;
    float d=clamp(u_span.y/0.97,1.0,200.0);
    float fade=1.0-smoothstep(0.2*d,d,z);
    if(z<0.0 && u_span.y!=0.0) fade=1.0-z/u_span.y;
    float opacity=clamp(""")
    new = new.replace(b"(1.0-(-v_pos.z/u_span.y))", b"fade")
    new = new.replace(b"ALBEDO = color.rgb;", b"""
    if(u_dashed < -6.0){
        float f=smoothstep(-rim,rim,z-c1.x)-smoothstep(-rim,rim,z-c2.x);
        if(f<1.0) opacity=1.0-pow(1.0-opacity,f);
    }
    ALPHA=opacity;
    ALBEDO = (u_dashed < -6.0) ? vec3(color.g) : color.rgb;""")
    new = re.sub(rb"//[^\n]*", b"", new)
    return b"\n".join(i.strip() for i in new.splitlines() if i.strip())


def _palette(src, theme):
    colors = (("0.03137", "0.70"), ("0", "0.50")) if theme == "day" else \
             (("0.96078", "1"), ("0.85490", "1"))
    text = src.decode()
    for name, (v, a) in zip(("disengaged", "unavailable"), colors):
        text, n = re.subn(r"(?m)^lane_line_" + name + r" = Color\(.*?\)",
                          "lane_line_" + name + " = Color( " + v + ", " + v + ", "
                          + v + ", " + a + " )", text)
        if n != 1:
            raise ValueError("配色条目没找到：%s" % name)
    return text.replace(", ", ",").replace(" = ", "=").replace("( ", "(").replace(" )", ")").encode()


def _zip_transform(name, raw):
    """按条目名选改写：shader 走 _shading，三套配色走 _palette。"""
    if name == SHADER_KEY:
        return _shading(raw)
    m = re.fullmatch(SKIN_RE, name)
    if m:
        return _palette(raw, m.group(1))
    raise ValueError("不在改动清单里的条目：%s" % name)


def build_zip(stock, profile=None):
    """原版 ap_visualization.zip → 改 shader + 三套配色。返回 (bytes, log)。纯本地。
    profile 为空时按 stock 的 SHA-256 自动识别构建。"""
    if profile is None:
        p = detect_zip_profile(stock)
        if p is None:
            raise ValueError(
                "原版 zip 哈希不符或不支持的构建：本机 %s，目前支持 %s。本工具不会盲改未知构建。"
                % (sha(stock)[:16], "、".join(v["label"] + "（" + v["orig_zip"][:12] + "…）"
                                              for v in PROFILES.values())))
    else:
        p = _profile(profile)
        if sha(stock) != p["orig_zip"]:
            raise ValueError("原版 zip 哈希不符：本机 %s，%s 构建要求 %s…"
                             % (sha(stock)[:16], p["label"], p["orig_zip"][:16]))
    z = zipfile.ZipFile(io.BytesIO(stock))
    test = bytearray(stock)
    pos = z.start_dir
    changed, log = {}, []
    for e in z.infolist():
        cd = pos
        pos += 46 + sum(struct.unpack_from("<3H", stock, cd + 28))
        m = re.fullmatch(SKIN_RE, e.filename)
        if e.filename != SHADER_KEY and not m:
            continue
        new = _zip_transform(e.filename, z.read(e))
        changed[e.filename] = new
        off = e.header_offset
        start = off + 30 + sum(struct.unpack_from("<HH", stock, off + 26))
        packed = zlib.compress(new, 9)[2:-4]
        if len(packed) > e.compress_size:
            raise ValueError("%s 压缩后比原版还大，无法原地替换" % e.filename)
        crc = zlib.crc32(new)
        struct.pack_into("<III", test, off + 14, crc, len(packed), len(new))
        struct.pack_into("<III", test, cd + 16, crc, len(packed), len(new))
        test[start:start + len(packed)] = packed
        log.append("%s %d B" % (e.filename, len(packed)))
    with zipfile.ZipFile(io.BytesIO(bytes(test))) as ck:
        bad = ck.testzip()
        if bad:
            raise ValueError("重建后的 zip 校验失败：%s" % bad)
        for f, n in changed.items():
            if ck.read(f) != n:
                raise ValueError("重建后 %s 内容不符" % f)
    log.append("zip 重建 %d 个文件" % len(changed))
    return bytes(test), ["构建：%s" % p["label"]] + log


# ---------------------------------------------------------------- 车机侧：读

def _junc_state():
    """读决策块前 23 字节 + 两处跳板，判断路口鸟瞰是否打上（返回 (0/2/3, 原始串)）。"""
    cmd = ("echo __J__; echo J0 $(od -An -tx1 -j %d -N 23 %s 2>/dev/null | tr -d ' \\n'); "
           "echo J1 $(od -An -tx1 -j %d -N 7 %s 2>/dev/null | tr -d ' \\n'); "
           "echo J2 $(od -An -tx1 -j %d -N 10 %s 2>/dev/null | tr -d ' \\n'); echo __E__"
           % (LSD.JUNC_VA - 0x1000, LIB, 0x141992, LIB, 0x14093b, LIB))
    ok, o, e = ssh_ok(cmd, timeout=60)
    if not ok or "__J__" not in (o or ""):
        return 0, ""
    body = o.split("__J__", 1)[1].split("__E__", 1)[0]
    d = {}
    for line in body.splitlines():
        p = line.split()
        if len(p) == 2 and p[0] in ("J0", "J1", "J2"):
            d[p[0]] = p[1].lower()
    j0 = d.get("J0", "")
    if not j0.startswith(JUNC_KEYHEAD) or len(j0) < 2 * (LSD.JUNC_IMM + 1):
        return 0, j0
    if d.get("J1", "")[:6] != "e97af1" or d.get("J2", "")[:10] != "e928020000":
        return 0, j0
    try:
        sm = int(j0[2 * LSD.JUNC_IMM:2 * LSD.JUNC_IMM + 2], 16)
    except ValueError:
        return 0, j0
    return (sm if sm in (2, 3) else 0), j0


def _stat_raw():
    """一次 ssh 拿尺寸 / 哈希 / 挂载 / 服务 / xpin。返回 dict 或 None。"""
    cmds = [
        "echo __B__",
        'echo "SZ $(stat -c %%s %s 2>/dev/null)"' % LIB,
        'echo "SZ2 $(stat -c %%s %s 2>/dev/null)"' % ZIP,
        'echo "SH1 $(sha256sum %s 2>/dev/null | cut -d\' \' -f1)"' % LIB,
        'echo "SH2 $(sha256sum %s 2>/dev/null | cut -d\' \' -f1)"' % ZIP,
        'echo "MTA $(awk -v t=%s \'$2==t\' /proc/mounts 2>/dev/null | wc -l)"' % LIB,
        'echo "MTB $(awk -v t=%s \'$2==t\' /proc/mounts 2>/dev/null | wc -l)"' % ZIP,
        'echo "SV $(sv status %s 2>/dev/null | head -1)"' % SVC,
        'echo "XP $(cat %s 2>/dev/null || echo NA)"' % XPIN,
        "echo __E__",
    ]
    ok, o, e = ssh_ok("; ".join(cmds), timeout=60)
    if not ok or "__B__" not in (o or ""):
        return None, (e or "无输出")
    body = o.split("__B__", 1)[1].split("__E__", 1)[0]
    d = {}
    for line in body.splitlines():
        line = line.strip()
        if not line or " " not in line:
            continue
        k, _, v = line.partition(" ")
        if k in ("SZ", "SZ2", "SH1", "SH2", "MTA", "MTB", "SV", "XP"):
            d[k] = v.strip()
    return d, ""


def _read(path, off, length, timeout=300):
    """读车机上 path 的 [off, off+length)（tail -c +N | head -c M | base64）。"""
    cmd = "tail -c +%d %s 2>/dev/null | head -c %d | base64 | tr -d '\\n'" % (off + 1, path, length)
    ok, o, e = ssh_ok(cmd, timeout=timeout)
    if not ok:
        return None, (e or "读取失败")
    try:
        return base64.b64decode((o or "").strip()), ""
    except Exception as ex:
        return None, "base64 解码失败：%s" % ex


def _zip_cd():
    """读 zip 的 EOCD 与中央目录。返回 ({name: dict}, err)。
    注意 CD 里的相对头偏移只是「CD 内偏移」，写回时要加 cd_off。"""
    st, err = _stat_raw()
    if err:
        return None, err
    size = int(st.get("SZ2") or 0)
    if size <= 0:
        return None, "车机上找不到 %s" % ZIP
    tlen = min(size, 65557)
    tail, err = _read(ZIP, size - tlen, tlen)
    if err:
        return None, "读 zip 尾部失败：%s" % err
    i = tail.rfind(b"PK\x05\x06")
    if i < 0:
        return None, "找不到 zip EOCD（zip 不是普通格式？）"
    cd_size, cd_off = struct.unpack_from("<II", tail, i + 12)
    if cd_size == 0xFFFFFFFF or cd_off == 0xFFFFFFFF:
        return None, "zip 是 zip64，本工具未支持"
    if cd_off + cd_size > size:
        return None, "zip 中央目录越界（%d+%d > %d）" % (cd_off, cd_size, size)
    cd, err = _read(ZIP, cd_off, cd_size)
    if err:
        return None, "读 zip 中央目录失败：%s" % err
    if len(cd) != cd_size:
        return None, "中央目录长度不符：%d != %d" % (len(cd), cd_size)
    out, p = {}, 0
    while p + 46 <= len(cd) and cd[p:p + 4] == b"PK\x01\x02":
        (_vm, _vn, flags, method, _mt, _md, crc, csize, usize,
         nlen, elen, clen, _disk, _ia, _ea, rel) = struct.unpack_from(
            "<HHHHHHIIIHHHHHII", cd, p + 4)
        name = cd[p + 46:p + 46 + nlen].decode("utf-8", "replace")
        out[name] = {"cd": cd_off + p, "lho": rel, "csize": csize, "usize": usize,
                     "crc": crc, "flags": flags, "method": method, "cd_off": cd_off}
        p += 46 + nlen + elen + clen
    if not out:
        return None, "中央目录里没解析出任何条目"
    return out, ""


def _probe_patched_lib(profile):
    """回读已打补丁 lib 的第一处关键字节，核对确实是该构建的产物。"""
    off, n, exp = profile["keychecks"][0]
    buf, err = _read(LIB, off, n, timeout=30)
    return (not err) and buf is not None and buf.hex() == exp


def status():
    if not tunnel_up():
        return {"ok": False, "msg": "SSH 隧道未连通（先做① U 盘 Root，再启动服务）"}
    st, err = _stat_raw()
    if st is None:
        return {"ok": False, "msg": "读取车机状态失败：%s" % err}
    nl = int(st.get("MTA") or 0)
    nz = int(st.get("MTB") or 0)
    lib_sha = st.get("SH1") or ""
    zip_sha = st.get("SH2") or ""
    lib_size = int(st.get("SZ") or 0)
    zip_size = int(st.get("SZ2") or 0)
    ans = [None]

    def probe(p):
        if ans[0] is None:
            ans[0] = _probe_patched_lib(p)
        return ans[0]

    info = detect_build_info(lib_sha, zip_sha, lib_size, zip_size, probe)
    prof = info.get("profile")
    jside = 0
    if prof is not None and prof["junc"]:
        jside, _jraw = _junc_state()
    bits = []
    if lib_sha:
        bits.append("lib " + {"orig": "原版", "patched": "已打补丁"}.get(info["lib_state"], "未知"))
    if zip_sha:
        bits.append("zip " + {"orig": "原版", "patched": "已打补丁"}.get(info["zip_state"], "未知"))
    if info["supported"]:
        msg = "已识别构建：%s（%s）" % (info["name"], " / ".join(bits) if bits else "状态未知")
        if nl or nz:
            msg += "；当前已挂载 SR 增强"
    else:
        msg = "未识别的构建或状态：%s（lib %s / zip %s）—— 不会盲改" % (
            info.get("reason") or "哈希不匹配", lib_sha[:16] or "无", zip_sha[:16] or "无")
    return {"ok": True, "msg": msg,
            "build": info["name"], "build_supported": bool(info["supported"]),
            "flags": {
        "lib_present": bool(st.get("SZ")),
        "zip_present": bool(st.get("SZ2")),
        "md_lib": nl > 0,
        "md_zip": nz > 0,
        "svc": "run:" in (st.get("SV") or ""),
        "xpin_off": st.get("XP") == "0",
        "orig_lib_exposed": info["lib_state"] == "orig",
        "orig_zip_exposed": info["zip_state"] == "orig",
        "lib_patched": info["lib_state"] == "patched",
        "zip_patched": info["zip_state"] == "patched",
        "build_supported": bool(info["supported"]),
        "junc_supported": bool(prof and prof["junc"]),
        "junc": jside in (2, 3),
    }, "raw": {"build": info["name"],
               "build_supported": bool(info["supported"]),
               "lib_state": info["lib_state"], "zip_state": info["zip_state"],
               "lib_sha": lib_sha[:16],
               "junc_side": jside,
               "zip_sha": zip_sha[:16],
               "lib_size": st.get("SZ") or "", "zip_size": st.get("SZ2") or "",
               "layers_lib": nl, "layers_zip": nz,
               "sv": st.get("SV") or ""}}


# ---------------------------------------------------------------- 车机侧：写

def _dd(path, off, blob):
    b64 = base64.b64encode(blob).decode("ascii")
    return ("printf '%%s' %s | base64 -d | dd of=%s bs=1 seek=%d conv=notrunc 2>/dev/null"
            % (q(b64), path, off))


def _run_dd(path, writes, chunk=12000):
    """把 [(off, blob)] 分批（每批命令行 ≤ chunk 字符）dd 进车机上的 path。"""
    batches, cur, n = [], [], 0
    for off, blob in writes:
        c = _dd(path, off, blob)
        if cur and n + len(c) > chunk:
            batches.append("; ".join(cur))
            cur, n = [], 0
        cur.append(c)
        n += len(c)
    if cur:
        batches.append("; ".join(cur))
    for i, line in enumerate(batches):
        ok, o, e = ssh_ok(line + "; echo __W__", timeout=240)
        if not ok or "__W__" not in (o or ""):
            return False, "第 %d/%d 批失败：%s" % (i + 1, len(batches), (e or "无输出")[:160])
    return True, "%d 批 / %d 处" % (len(batches), len(writes))


def _clear_layers():
    """普通 umount 逐层清 LIB / ZIP 上的绑定层。返回 (层数剩余, lib_sha, zip_sha, err)。"""
    cmd = ("for t in %s %s; do n=$(awk -v t=$t '$2==t' /proc/mounts | wc -l); "
           "while [ \"$n\" -gt 0 ]; do umount $t || break; n=$((n-1)); done; done; "
           "echo LAYERS $(awk -v a=%s -v b=%s '$2==a||$2==b' /proc/mounts | wc -l); "
           "echo STOCK $(sha256sum %s 2>/dev/null | cut -d' ' -f1) "
           "$(sha256sum %s 2>/dev/null | cut -d' ' -f1)"
           % (LIB, ZIP, LIB, ZIP, LIB, ZIP))
    ok, o, e = ssh_ok(cmd, timeout=180)
    if not ok:
        return -1, "", "", (e or "清层失败")[:160]
    nl, hl, hz = -1, "", ""
    for line in (o or "").splitlines():
        p = line.split()
        if p[:1] == ["LAYERS"] and len(p) >= 2:
            nl = int(p[1])
        elif p[:1] == ["STOCK"] and len(p) >= 3:
            hl, hz = p[1], p[2]
    return nl, hl, hz, ""


def _svc_restart(wait=6):
    ok, o, e = ssh_ok("sv restart %s 2>/dev/null; sleep %d; sv status %s 2>/dev/null | head -1"
                      % (SVC, wait, SVC), timeout=120)
    return ok, (o or e).strip()


def _svc_start_restart(wait=2):
    """清层后立即拉回 apviz：先 sv start，失败再 sv restart（原版 apviz 先恢复运行）。"""
    ok, o, e = ssh_ok("sv start %s 2>/dev/null || sv restart %s 2>/dev/null; "
                      "sleep %d; sv status %s 2>/dev/null | head -1"
                      % (SVC, SVC, wait, SVC), timeout=120)
    return ok, (o or e).strip()


def _svc_status():
    ok, o, e = ssh_ok("sv status %s 2>/dev/null | head -1" % SVC, timeout=30)
    return (o or e).strip()


def _sha_of(path):
    ok, o, e = ssh_ok("sha256sum %s 2>/dev/null | cut -d' ' -f1" % path, timeout=60)
    return (o or "").strip()


def _zip_plan(profile=None):
    """读车机 zip 的 4 个目标条目 → 本机改写 → 返回 dd 写入表 [(off, bytes)] 与日志。
    只搬每个条目的压缩数据（shader ~几 KB，三份 tres 各几百 B）。"""
    _profile(profile)
    cd, err = _zip_cd()
    if err:
        return None, None, err
    names = [SHADER_KEY] + [n for n in cd if re.fullmatch(SKIN_RE, n)]
    writes, info = [], []
    for name in names:
        e = cd.get(name)
        if not e:
            return None, None, "zip 里找不到 %s" % name
        if e["flags"] & 0x08:
            return None, None, "%s 带 data descriptor 标志，未支持" % name
        if e["method"] not in (0, 8):
            return None, None, "%s 压缩方式 %d 未支持" % (name, e["method"])
        lho, err = _read(ZIP, e["lho"], 30)
        if err:
            return None, None, "读 %s 本地头失败：%s" % (name, err)
        if len(lho) != 30 or lho[:4] != b"PK\x03\x04":
            return None, None, "%s 本地头签名不对（lho=%d）" % (name, e["lho"])
        nlen, elen = struct.unpack_from("<HH", lho, 26)
        start = e["lho"] + 30 + nlen + elen
        packed, err = _read(ZIP, start, e["csize"])
        if err:
            return None, None, "读 %s 压缩数据失败：%s" % (name, err)
        if len(packed) != e["csize"]:
            return None, None, "%s 压缩数据长度不符：%d != %d" % (name, len(packed), e["csize"])
        try:
            raw = packed if e["method"] == 0 else zlib.decompress(packed, -15)
        except Exception as ex:
            return None, None, "%s 解压失败：%s" % (name, ex)
        if zlib.crc32(raw) != e["crc"]:
            return None, None, "%s 原 CRC 不符（读到的数据不对）" % name
        new = _zip_transform(name, raw)
        npk = zlib.compress(new, 9)[2:-4]
        if len(npk) > e["csize"]:
            return None, None, "%s 压缩后比原版还大（%d > %d）" % (name, len(npk), e["csize"])
        crc = zlib.crc32(new)
        writes.append((e["lho"] + 14, struct.pack("<III", crc, len(npk), len(new))))
        writes.append((e["cd"] + 16, struct.pack("<III", crc, len(npk), len(new))))
        writes.append((start, npk))
        info.append("%s %d→%d B" % (name, e["csize"], len(npk)))
    return writes, info, ""


def _keycheck(path=LIB, side=0, profile=None):
    """回读关键字节（上游 README 第 5 节 6 处 + 路口鸟瞰 4 处）。返回 (ok, [str])。"""
    keys = _keylist(side, profile)
    cmds = ["echo __K__"]
    for off, n, _exp in keys:
        cmds.append("echo K %d $(od -An -tx1 -j %d -N %d %s 2>/dev/null | tr -d ' \\n')"
                    % (off, off, n, path))
    cmds.append("echo __E__")
    ok, o, e = ssh_ok("; ".join(cmds), timeout=60)
    if not ok or "__K__" not in (o or ""):
        return False, ["回读失败：%s" % ((e or "无输出")[:120])]
    body = o.split("__K__", 1)[1].split("__E__", 1)[0]
    got = {}
    for line in body.splitlines():
        p = line.split()
        if len(p) == 3 and p[0] == "K":
            got[int(p[1])] = p[2].lower()
    lines, allok = [], True
    for off, _n, exp in keys:
        g = got.get(off, "")
        good = (g == exp)
        allok = allok and good
        lines.append("%s %d %s" % ("ok" if good else "BAD", off, g or "?"))
    return allok, lines


# ---------------------------------------------------------------- 启用 / 回滚

def _fail(steps, msg, restore=None):
    """失败返回；若仍有被停掉的 apviz 状态（restore 回调），先兜底拉回再返回。"""
    if restore is not None:
        restore()
    return {"ok": False, "msg": msg, "steps": steps}


def apply(do_restart=True, side=2):
    """一键启用。**构建全程 apviz 照常跑**，只有最后换挂载那几秒是停的。
    side = 路口鸟瞰门限（左右车道数之和 2 或 3）；0 = 不开路口鸟瞰。"""
    if not tunnel_up():
        return {"ok": False, "msg": "SSH 隧道未连通（先做① U 盘 Root，再启动服务）"}
    steps = []

    def step(name, ok, detail=""):
        steps.append({"step": name, "ok": bool(ok), "detail": str(detail)[:200]})

    apviz_stopped = False

    def restore_apviz():
        """清层/提前失败兜底：若本轮曾停过 apviz，则立即 sv start || sv restart 拉回原版。"""
        nonlocal apviz_stopped
        if not apviz_stopped:
            return True
        ok, det = _svc_start_restart(wait=2)
        step("拉回 apviz", ok, det)
        if ok:
            apviz_stopped = False
        return ok

    def fail(msg):
        return _fail(steps, msg, restore_apviz)

    st, err = _stat_raw()
    if st is None:
        return fail("读取车机状态失败：%s" % err)
    if not st.get("SZ"):
        return fail("车机上找不到 %s" % LIB)
    if not st.get("SZ2"):
        return fail("车机上找不到 %s" % ZIP)
    size = int(st["SZ"])
    step("读取现状", True, "lib %d B / zip %d B" % (size, int(st["SZ2"])))

    # 1) 清掉旧挂载层（只有真挂过才需要停 apviz）
    nl = int(st.get("MTA") or 0)
    nz = int(st.get("MTB") or 0)
    if nl or nz:
        # 先真正停掉 apviz，避免服务器重启后仍 mmap 占用 .so 导致 umount EBUSY
        apviz_stopped = True
        ok, o, e = ssh_ok("sv stop %s 2>/dev/null; sleep 2; echo STOPPED" % SVC, timeout=60)
        step("旧挂载在 → 停 apviz 清层", ok and "STOPPED" in (o or ""),
             (o or e).strip()[:120])
    try:
        nl2, hl, hz, cerr = _clear_layers()
    finally:
        # 无论清层成功或失败，立刻把原版 apviz 拉回来，后续失败路径不会留下黑屏
        restore_apviz()
    if cerr:
        step("清旧挂载", False, cerr)
        return fail("清旧挂载失败：%s" % cerr)
    step("清旧挂载", True, "剩余层 %d" % nl2)
    p_lib = detect_lib_profile(hl)
    p_zip = detect_zip_profile(hz)
    if p_lib is None or p_zip is None or p_lib["id"] != p_zip["id"]:
        step("识别构建", False, "lib %s / zip %s" % (hl[:16], hz[:16]))
        return fail("清完挂载后文件哈希不属于任何已支持构建（lib %s / zip %s；支持 %s）。"
                            "本工具不会盲改未知构建。"
                            % (hl[:16], hz[:16],
                               "、".join(v["label"] + " lib " + v["orig_lib"][:12] + "… zip "
                                         + v["orig_zip"][:12] + "…" for v in PROFILES.values())))
    prof = p_lib
    step("识别构建", True, prof["label"])
    step("核对原版哈希", True, "lib / zip 均为 %s 原版" % prof["label"])

    # 清层后重读尺寸：清层前看到的是被挂载覆盖后的尺寸（上一次已打过补丁的 2,627,856），
    # 拿它去套原版 ELF 的布局约束必然失败 → 重复点「一键启用」永远过不去。
    st, err = _stat_raw()
    if st is None or not st.get("SZ"):
        return fail("重读车机状态失败：%s" % (err or "无尺寸"))
    size = int(st["SZ"])
    zip_size0 = int(st.get("SZ2") or 0)
    step("清层后重读尺寸", True, "lib %d B / zip %d B" % (size, zip_size0))

    # 2) 只读地算写入表：ELF 头 8 KB + zip 中央目录 + 4 个条目
    try:
        head, herr = _read(LIB, 0, 8192, timeout=120)
        if herr:
            step("读取 ELF 头", False, herr)
            return fail("读取 ELF 头失败：%s" % herr)
        lib_w = _elf_writes(head, size, prof)
    except Exception as ex:
        step("解析 ELF 结构", False, ex)
        return fail("ELF 结构不符合预期：%s" % ex)

    # 路口鸟瞰要改相机区（0x140540..0x141caf）——先回读这一小段（约 6 KB）核对
    # 上游 CAMERA_HASH，不吻合就说明固件版本不对，此时还没动任何字节。
    # fsd-cn 尚未适配路口鸟瞰：安全跳过并明确提示，绝不套用旧偏移。
    if side and prof["junc"]:
        cam, cerr = _read(LIB, LSD.JUNC_LO, LSD.JUNC_HI - LSD.JUNC_LO, timeout=120)
        if cerr:
            step("回读相机区", False, cerr)
            return fail("回读相机区失败：%s" % cerr)
        if len(cam) != LSD.JUNC_HI - LSD.JUNC_LO or not _junc_check_region(cam):
            step("核对相机区哈希", False, sha(cam)[:16] if cam else "空")
            return fail("相机区哈希不符（期望 %s，实得 %s）—— 固件版本不对，未改任何字节"
                                % (LSD.JUNC_HASH[:16], (sha(cam)[:16] if cam else "空")))
        step("核对相机区哈希", True, "6 KB 与上游 CAMERA_HASH 一致")
    elif side:
        step("路口鸟瞰", True, "%s 暂未适配路口鸟瞰，已安全跳过（side=%d 未应用）"
             % (prof["label"], side))

    zw, zinfo, zerr = _zip_plan(prof)
    if zerr:
        step("解析 zip 条目", False, zerr)
        return fail("解析 zip 失败：%s" % zerr)
    step("算写入表", True, "ELF 头 8 KB；zip 4 个条目：%s" % "; ".join(zinfo))

    # 2b) 清理未被挂载的旧副本：/home 持久副本可能残留上次构建（尤其跨固件 OTA）的
    # .patch（约 122 MB）/.new（约 128 MB），不先删旧副本既会占空间（克隆到一半可能
    # No space left on device），也可能让旧固件副本被误用。此时旧挂载层已在第 1 步
    # 清掉，apviz 跑的是原版库，删除旧副本不影响画面。
    if nl2 != 0:
        step("清理旧副本", False, "仍有 %d 层旧挂载未清，无法安全删除旧副本" % nl2)
        return _fail(steps, "旧挂载仍有 %d 层未清，已中止（未删除任何旧副本）" % nl2)
    # 同时清理老版本遗留的 /var/car-menu（释放 /var 空间，避免旧挂载源错位）
    lg = mcu_mod.legacy_cleanup()
    step("清理旧路径 /var/car-menu", bool(lg.get("ok")),
         (lg.get("detail") or ("已清理" if lg.get("removed") else "无残留"))[:160])
    if not lg.get("ok"):
        return _fail(steps, "旧路径 /var/car-menu 清理失败（仍有旧挂载或无法删除）：%s"
                            % (lg.get("detail") or ""))
    ok, o, e = ssh_ok("rm -f %s %s %s %s && echo CLEANED" % (CA, CZ, NA, NZ), timeout=60)
    cleaned = bool(ok and "CLEANED" in (o or ""))
    step("清理旧副本", cleaned, (o or e).strip()[:120])
    if not cleaned:
        return _fail(steps, "清理旧 SR 副本失败：%s" % ((e or o or "").strip()[:160]))

    # 3) 车机上克隆两份副本（拷的是原版，此刻 apviz 还在跑）
    ok, o, e = ssh_ok("mkdir -p %s; cp -f %s %s && chmod 644 %s && "
                      "cp -f %s %s && chmod 644 %s && echo COPIED"
                      % (CM, LIB, NA, NA, ZIP, NZ, NZ), timeout=180)
    step("车机上克隆副本", ok and "COPIED" in (o or ""), (o or e).strip()[:120])
    if not ok:
        return fail("在车机上复制副本失败：%s" % e)

    # 4) 一路 dd：28 处补丁 → 段表 + 代码页 → zip 4 条目
    pw = [(off, new) for _n, off, _old, new in _records(prof)]
    ok, det = _run_dd(NA, pw)
    step("dd 写 %d 处补丁" % len(pw), ok, det)
    if not ok:
        return fail("写补丁失败：%s" % det)

    ok, det = _run_dd(NA, lib_w)
    step("dd 写段表 + 代码页", ok, det)
    if not ok:
        return fail("写段表/代码页失败：%s" % det)

    if side and prof["junc"]:
        jw = LSD.junc_writes(side)
        ok, det = _run_dd(NA, jw)
        step("dd 写路口鸟瞰 %d 块（side≥%d）" % (len(jw), side), ok, det)
        if not ok:
            return fail("写路口鸟瞰失败：%s" % det)

    ok, det = _run_dd(NZ, zw)
    step("dd 改 zip 4 个条目", ok, det)
    if not ok:
        return fail("改 zip 条目失败：%s" % det)

    # 5) 校验副本（还没挂上去，apviz 一直没停）
    ok, o, e = ssh_ok("echo N $(stat -c %%s %s) $(stat -c %%s %s)" % (NA, NZ), timeout=60)
    p = (o or "").split()
    if len(p) < 3:
        step("校验副本尺寸", False, "取不到副本尺寸")
        return fail("取不到副本尺寸")
    lib_size, zip_size = int(p[1]), int(p[2])
    if lib_size != prof["lib_new_size"] or zip_size != prof["zip_new_size"]:
        step("校验副本尺寸", False, "lib %d (期望 %d) / zip %d (期望 %d)"
             % (lib_size, prof["lib_new_size"], zip_size, prof["zip_new_size"]))
        return fail("副本尺寸不对：lib %d / zip %d（期望 %d / %d）"
                           % (lib_size, zip_size, prof["lib_new_size"], prof["zip_new_size"]))
    step("校验副本尺寸", True, "lib %d B / zip %d B" % (lib_size, zip_size))

    kc_side = side if prof["junc"] else 0
    kc_ok, kc_lines = _keycheck(NA, kc_side, prof)
    if not kc_ok:
        step("副本关键字节自检", False, "; ".join(kc_lines)[:180])
        return fail("副本关键字节自检没过（固件版本不对？）：%s" % "; ".join(kc_lines)[:200])
    step("副本关键字节自检", True, "%d/%d 与上游一致%s" % (len(kc_lines), len(kc_lines), "（含路口鸟瞰 side≥%d）" % side if kc_side else ""))

    # 6) 换挂载：apviz 唯一停着的一段
    ok, o, e = ssh_ok("mv -f %s %s && mv -f %s %s && chmod 644 %s %s && echo MOVED"
                      % (NA, CA, NZ, CZ, CA, CZ), timeout=120)
    step("落位（mv 到 .patch）", ok and "MOVED" in (o or ""), (o or e).strip()[:120])
    if not ok:
        return fail("落位失败：%s" % e)

    # remount,bind,exec 失败时回滚刚挂上的层（避免留下 noexec 层阻断库加载）
    ok, o, e = ssh_ok("sv stop %s 2>/dev/null; sleep 2; "
                      "if mount --bind %s %s; then "
                      "if mount -o remount,bind,exec,nosuid,nodev %s; then "
                      "if mount --bind %s %s; then echo MOUNTED; "
                      "else umount %s 2>/dev/null; echo ZIP_MOUNT_FAIL; fi; "
                      "else umount %s 2>/dev/null; echo REMOUNT_FAIL; fi; "
                      "else echo LIB_MOUNT_FAIL; fi"
                      % (SVC, CA, LIB, LIB, CZ, ZIP, LIB, LIB), timeout=120)
    mounted_ok = bool(ok and "MOUNTED" in (o or ""))
    step("停 apviz → bind-mount", mounted_ok, (o or e).strip()[:120])
    if not mounted_ok:
        _svc_restart(wait=3)        # 挂载挂了也要把 apviz 拉回来，别让画面空着
        return _fail(steps, "bind-mount 失败（已重新拉起 apviz）：%s"
                            % ((o or e or "").strip()[:160]),
                     restore_apviz)

    if do_restart:
        ok, det = _svc_restart(wait=6)
        step("重启 apviz", ok, det)

    # 7) 上挂载后回读：哈希 + 关键字节
    kc_ok, kc_lines = _keycheck(LIB, kc_side, prof)
    step("上挂载后关键字节自检", kc_ok, "; ".join(kc_lines)[:180])
    st2, _ = _stat_raw()
    hl2 = (st2 or {}).get("SH1", "")
    hz2 = (st2 or {}).get("SH2", "")
    ca_sha = _sha_of(CA)
    cz_sha = _sha_of(CZ)
    checks = [
        {"id": 1, "expect": ca_sha[:16], "got": hl2[:16], "ok": hl2 == ca_sha},
        {"id": 2, "expect": cz_sha[:16], "got": hz2[:16], "ok": hz2 == cz_sha},
    ]
    good = bool(kc_ok) and all(x["ok"] for x in checks) and hl2 != prof["orig_lib"]
    if good:
        try:
            import trs_state
            trs_state.set_sr(int(side) or 0)
        except Exception:
            pass
    expect_lib = prof.get("new_lib") or ""
    msg = ("已启用 SR 显示增强（构建：%s；车机重启后挂载失效，需回本页重跑）" % prof["label"]
           if good else "挂载后校验不一致，请看明细")
    if good and side and not prof["junc"]:
        msg += "；路口鸟瞰未应用（该构建暂未适配）"
    return {"ok": good, "msg": msg, "build": prof["label"],
            "steps": steps, "checks": checks,
            "note": "lib 新哈希 %s（上游成品 %s）；apviz 现状：%s"
                    % (ca_sha[:16], expect_lib[:16] or "-", _svc_status())}


def revert():
    """回到原版：停 apviz → 逐层普通 umount → 删副本 → 起 apviz → 核对原版哈希。"""
    if not tunnel_up():
        return {"ok": False, "msg": "SSH 隧道未连通（先做① U 盘 Root，再启动服务）"}
    steps = []

    def step(name, ok, detail=""):
        steps.append({"step": name, "ok": bool(ok), "detail": str(detail)[:200]})

    ok, o, e = ssh_ok("sv stop %s 2>/dev/null; sleep 2; echo STOPPED" % SVC, timeout=60)
    step("停 apviz", ok, (o or e).strip()[:80])

    nl, hl, hz, cerr = _clear_layers()
    if cerr:
        step("逐层卸载", False, cerr)
    else:
        step("逐层卸载", True, "剩余层 %d" % nl)

    ok, o, e = ssh_ok("rm -f %s %s %s %s && echo CLEANED" % (CA, CZ, NA, NZ), timeout=60)
    step("删除副本", ok and "CLEANED" in (o or ""), (o or e).strip()[:80])
    lg = mcu_mod.legacy_cleanup()
    if lg.get("mounts") or lg.get("removed") or not lg.get("ok"):
        step("清理旧路径 /var/car-menu", bool(lg.get("ok")),
             (lg.get("detail") or "")[:160])

    ok, det = _svc_restart(wait=6)
    step("起 apviz", ok, det)

    st, _ = _stat_raw()
    sh1 = (st or {}).get("SH1", "")
    sh2 = (st or {}).get("SH2", "")
    p_lib = detect_lib_profile(sh1)
    p_zip = detect_zip_profile(sh2)
    zip_ok = bool(p_zip) and (p_lib is None or p_zip["id"] == p_lib["id"])
    good = bool(p_lib) and zip_ok
    exp_lib = p_lib["orig_lib"] if p_lib else "未知"
    exp_zip = p_lib["orig_zip"] if (p_lib and zip_ok) else (p_zip["orig_zip"] if p_zip else "未知")
    checks = [
        {"id": 1, "expect": exp_lib[:16], "got": sh1[:16], "ok": bool(p_lib)},
        {"id": 2, "expect": exp_zip[:16], "got": sh2[:16], "ok": zip_ok},
    ]
    if good:
        try:
            import trs_state
            trs_state.set_sr(0)
        except Exception:
            pass
    supported = "、".join("%s lib %s… / zip %s…" % (v["label"], v["orig_lib"][:12],
                                                  v["orig_zip"][:12])
                          for v in PROFILES.values())
    return {"ok": good,
            "build": p_lib["label"] if good else "未知构建",
            "msg": ("已回到原版 libApVizGodot + ap_visualization（构建：%s）" % p_lib["label"])
                   if good else
                   ("已卸载并重启，但文件哈希不属于任何已支持构建的原版（lib %s / zip %s；支持 %s）"
                    "—— 请手工核对" % (sh1[:16], sh2[:16], supported)),
            "steps": steps, "checks": checks,
            "note": "apviz 现状：%s" % _svc_status()}


# ---------------------------------------------------------------- 入口

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--revert", action="store_true")
    ap.add_argument("--no-restart", action="store_true")
    ap.add_argument("--build", action="store_true", help="只本地构建（需 --lib / --zip）")
    ap.add_argument("--lib")
    ap.add_argument("--zip")
    ap.add_argument("--side", type=int, default=2, choices=(0, 2, 3),
                    help="路口鸟瞰门限：左右车道数之和 ≥ N（默认 2；0 = 不开）")
    a = ap.parse_args()

    if a.status:
        emit(status())
        return
    if a.build:
        if not (a.lib and a.zip):
            emit({"ok": False, "msg": "--build 需要 --lib 和 --zip"})
            return
        try:
            with open(a.lib, "rb") as f:
                lb = f.read()
            with open(a.zip, "rb") as f:
                zb = f.read()
            lp = detect_lib_profile(lb)
            zp = detect_zip_profile(zb)
            if lp is None:
                raise ValueError("lib 哈希 %s 不属于任何已支持构建" % sha(lb)[:16])
            if zp is None:
                raise ValueError("zip 哈希 %s 不属于任何已支持构建" % sha(zb)[:16])
            if lp["id"] != zp["id"]:
                raise ValueError("lib 属于 %s，zip 属于 %s，不是同一构建" % (lp["label"], zp["label"]))
            ln, l1 = build_lib(lb, side=a.side, profile=lp)
            zn, l2 = build_zip(zb, profile=zp)
        except Exception as ex:
            emit({"ok": False, "msg": "%s" % ex})
            return
        emit({"ok": True, "build": lp["label"], "build_id": lp["id"],
              "lib_sha": sha(ln), "zip_sha": sha(zn),
              "lib_size": len(ln), "zip_size": len(zn), "log": l1 + l2})
        return
    if a.apply:
        emit(apply(do_restart=not a.no_restart, side=a.side))
        return
    if a.revert:
        emit(revert())
        return
    emit({"ok": False, "msg": "需要 --status / --apply / --revert / --build 之一"})


if __name__ == "__main__":
    main()
