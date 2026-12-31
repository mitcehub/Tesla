#!/usr/bin/env python3
"""Tests for dual-build SR enhancement (2026.26.200.11 and fsd-cn)."""
import base64
import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MAC_DIR = os.path.join(ROOT, "mac")
WIN_DIR = os.path.join(ROOT, "win", "scripts")
if MAC_DIR not in sys.path:
    sys.path.insert(0, MAC_DIR)

import sr_enhance as SR  # noqa: E402
import lane_smooth_data as LSD  # noqa: E402

SAMPLE_LIB = "/tmp/sr-fsd-cn/libApVizGodot.so.1.0.0"
SAMPLE_ZIP_DIR = "/tmp/sr-fsd-cn/zip_entries"


def _sha(b):
    return hashlib.sha256(b).hexdigest()


def _objdump_cmd():
    exe = shutil.which("llvm-objdump")
    if exe:
        return [exe]
    if shutil.which("xcrun"):
        r = subprocess.run(["xcrun", "--find", "llvm-objdump"],
                           capture_output=True, text=True)
        if r.returncode == 0 and r.stdout.strip():
            return ["xcrun", "llvm-objdump"]
    return None


def _disasm_code_page(code):
    """Wrap raw x86-64 bytes in a minimal ELF .text section and disassemble it."""
    cmd = _objdump_cmd()
    if not cmd:
        return None
    shstr = b"\x00.text\x00.shstrtab\x00"
    text_off = 0x40
    shstr_off = (text_off + len(code) + 7) & ~7
    shoff = (shstr_off + len(shstr) + 7) & ~7
    ehdr = bytearray(64)
    ehdr[:4] = b"\x7fELF"
    ehdr[4] = 2
    ehdr[5] = 1
    ehdr[6] = 1
    struct.pack_into("<H", ehdr, 16, 2)      # ET_EXEC
    struct.pack_into("<H", ehdr, 18, 62)     # x86-64
    struct.pack_into("<I", ehdr, 20, 1)
    struct.pack_into("<Q", ehdr, 24, SR.FSD_CN_CODE)
    struct.pack_into("<Q", ehdr, 40, shoff)
    struct.pack_into("<H", ehdr, 52, 64)
    struct.pack_into("<H", ehdr, 58, 64)
    struct.pack_into("<H", ehdr, 60, 3)
    struct.pack_into("<H", ehdr, 62, 2)

    def sh(name, typ, flags, addr, off, size, align):
        return struct.pack("<IIQQQQIIQQ", name, typ, flags, addr, off, size, 0, 0, align, 0)

    shs = (sh(0, 0, 0, 0, 0, 0, 0)
           + sh(1, 1, 0x6, SR.FSD_CN_CODE, text_off, len(code), 16)
           + sh(7, 3, 0, 0, shstr_off, len(shstr), 1))
    blob = (bytes(ehdr) + code + b"\0" * (shstr_off - text_off - len(code)) + shstr
            + b"\0" * (shoff - shstr_off - len(shstr)) + shs)
    with tempfile.TemporaryDirectory() as td:
        path = os.path.join(td, "code.elf")
        with open(path, "wb") as f:
            f.write(blob)
        out = subprocess.run(cmd + ["-d", "-z", "--x86-asm-syntax=intel", path],
                             capture_output=True, text=True)
        if out.returncode != 0:
            return None
        return out.stdout


def _parse_disasm(text, base):
    ins = []
    pat = re.compile(r"^\s*([0-9a-f]+):\s+([0-9a-f]{2}(?: [0-9a-f]{2})*)\s+(.*)$")
    for line in text.splitlines():
        m = pat.match(line)
        if not m:
            continue
        va = int(m.group(1), 16)
        bs = bytes.fromhex(m.group(2))
        if va < base:
            continue
        ins.append((va, bs, m.group(3)))
    return ins


class TestBuildProfiles(unittest.TestCase):
    def test_profiles_auto_selected_by_sha(self):
        self.assertIs(SR.detect_lib_profile(SR.ORIG_LIB), SR.PROFILE_ORIG)
        self.assertIs(SR.detect_zip_profile(SR.ORIG_ZIP), SR.PROFILE_ORIG)
        self.assertIs(SR.detect_lib_profile(SR.FSD_CN_ORIG_LIB), SR.PROFILE_FSD_CN)
        self.assertIs(SR.detect_zip_profile(SR.FSD_CN_ORIG_ZIP), SR.PROFILE_FSD_CN)
        self.assertIsNone(SR.detect_lib_profile("0" * 64))
        self.assertIsNone(SR.detect_zip_profile("f" * 64))
        with self.assertRaises(ValueError) as cm:
            SR.build_lib(b"not a renderer")
        self.assertIn("fsd-cn", str(cm.exception))
        with self.assertRaises(ValueError) as cm:
            SR.build_zip(b"not a zip")
        self.assertIn("fsd-cn", str(cm.exception))

    def test_detect_build_info_stock_patched_unknown(self):
        # stock builds
        info = SR.detect_build_info(SR.ORIG_LIB, SR.ORIG_ZIP, SR.LIB_NEW_SIZE - 9000,
                                    SR.ZIP_NEW_SIZE)
        self.assertTrue(info["supported"])
        self.assertEqual(info["profile"]["id"], "orig")
        self.assertEqual((info["lib_state"], info["zip_state"]), ("orig", "orig"))
        info = SR.detect_build_info(SR.FSD_CN_ORIG_LIB, SR.FSD_CN_ORIG_ZIP, 2288504,
                                    125466891)
        self.assertTrue(info["supported"])
        self.assertEqual(info["profile"]["id"], "fsd_cn")
        self.assertEqual((info["lib_state"], info["zip_state"]), ("orig", "orig"))
        # mounted patched original (hashes differ from stock, sizes match)
        info = SR.detect_build_info("aa" * 32, "bb" * 32, SR.LIB_NEW_SIZE,
                                    SR.ZIP_NEW_SIZE, probe_ok=lambda p: p["id"] == "orig")
        self.assertTrue(info["supported"])
        self.assertEqual(info["profile"]["id"], "orig")
        self.assertEqual((info["lib_state"], info["zip_state"]), ("patched", "patched"))
        # mounted patched fsd-cn
        info = SR.detect_build_info("cc" * 32, "dd" * 32, SR.FSD_CN_LIB_NEW_SIZE,
                                    SR.FSD_CN_ZIP_NEW_SIZE,
                                    probe_ok=lambda p: p["id"] == "fsd_cn")
        self.assertTrue(info["supported"])
        self.assertEqual(info["profile"]["id"], "fsd_cn")
        self.assertEqual((info["lib_state"], info["zip_state"]), ("patched", "patched"))
        # patched size but key bytes don't match -> reject
        info = SR.detect_build_info("cc" * 32, "dd" * 32, SR.FSD_CN_LIB_NEW_SIZE,
                                    SR.FSD_CN_ZIP_NEW_SIZE, probe_ok=lambda p: False)
        self.assertFalse(info["supported"])
        # unknown hashes / sizes
        info = SR.detect_build_info("11" * 32, "22" * 32, 12345, 67890)
        self.assertFalse(info["supported"])
        self.assertEqual(info["name"], "未知构建")
        # mismatch between lib build and zip build
        info = SR.detect_build_info(SR.ORIG_LIB, SR.FSD_CN_ORIG_ZIP, 2288504, 125466891)
        self.assertFalse(info["supported"])


class TestTablesAndCodePage(unittest.TestCase):
    def test_ddpatch_and_hooks_lengths_and_targets(self):
        for prof in (SR.PROFILE_ORIG, SR.PROFILE_FSD_CN):
            self.assertEqual(len(prof["ddpatch"]), 18)
            for name, _off, oldhex, newhex in prof["ddpatch"]:
                self.assertEqual(len(bytes.fromhex(oldhex)), len(bytes.fromhex(newhex)), name)
            self.assertEqual(len(prof["hooks"]), 10)
            recs = SR._records(prof)
            self.assertEqual(len(recs), 28)
            for i, (va, expect_hex, name, jump, after) in enumerate(prof["hooks"]):
                src = bytes.fromhex(expect_hex)
                _hname, hoff, hsrc, dst = recs[18 + i]
                self.assertEqual(_hname, name)
                self.assertEqual(hoff, va - 0x1000)
                self.assertEqual(hsrc, src)
                self.assertEqual(len(dst), len(src))
                self.assertEqual(dst[0], 0xE9 if jump else 0xE8)
                rel = struct.unpack_from("<i", dst, 1)[0]
                self.assertEqual(va + 5 + rel, prof["symbols"][name])
                self.assertEqual(dst[5:5 + len(bytes.fromhex(after))].hex(), after)
            # keycheck bytes must match computed patch bytes
            recs_by_off = {off: new for _n, off, _old, new in recs}
            for off, n, exp in prof["keychecks"]:
                self.assertEqual(recs_by_off[off][:n].hex(), exp)

    def test_fsd_code_b64_lengths_and_determinism(self):
        code = LSD.fsd_cn_code_bytes()
        self.assertEqual(len(code), LSD.FSD_CN_CODE_SIZE)
        self.assertEqual(base64.b64decode(LSD.FSD_CN_CODE_B64), code)
        self.assertGreater(LSD.FSD_CN_CODE_SIZE, 1000)
        for name, addr in LSD.FSD_CN_SYMBOLS.items():
            self.assertTrue(LSD.FSD_CN_CODE <= addr < LSD.FSD_CN_CODE + LSD.FSD_CN_CODE_SIZE,
                            name)
        # wrapper entry bytes
        self.assertTrue(code.startswith(b"\x41\x57\x41\x56\x41\x55"))
        self.assertTrue(code[LSD.FSD_CN_SYMBOLS["weights"] - LSD.FSD_CN_CODE:].startswith(
            b"\x48\x8d\xb4\x24\x80\x00\x00\x00"))
        self.assertTrue(code[LSD.FSD_CN_SYMBOLS["second"] - LSD.FSD_CN_CODE:].startswith(
            b"\x44\x0f\x29\x44\x24\x08"))
        # fsd-cn has no junction_camera adaptation -> keylist never adds junc bytes
        self.assertEqual(len(SR._keylist(2, SR.PROFILE_FSD_CN)), 6)
        self.assertEqual(len(SR._keylist(2, SR.PROFILE_ORIG)), 10)

    def test_fsd_code_page_zero_avx_and_ranges(self):
        code = LSD.fsd_cn_code_bytes()
        text = _disasm_code_page(code)
        if text is None:
            self.skipTest("llvm-objdump not available")
        ins = _parse_disasm(text, SR.FSD_CN_CODE)
        self.assertTrue(ins)
        pos = SR.FSD_CN_CODE
        bad = []
        bad_abs = []
        bad_align = []
        forbidden_mnemonic = re.compile(
            r"^(v[a-z0-9]+|andn|bextr|blsi|blsmsk|blsr|bzhi|mulx|pdep|pext|"
            r"rorx|sarx|shlx|shrx|tzcnt|lzcnt|movbe)$")
        ext_targets = set()
        expected_ext = {
            0x186850,  # original (drawLaneLine)
            0x186060,  # single (drawSingleLaneSpline)
            0x15e180,  # ego_lane
            0x15e040,  # rainbow
            0x15e0a0,  # snow
            0x9fa30,   # steady_clock::now PLT
            0x15b8b0,  # leftLaneSevAlpha
            0x15b8c0,  # rightLaneSevAlpha
            0x148656,  # resume_scene
        }
        rip_targets = []
        for va, bs, txt in ins:
            if va != pos:
                self.fail("disassembly gap/overlap at 0x%x (expected 0x%x)" % (va, pos))
            pos += len(bs)
            operand_text = txt.split("#", 1)[0]
            toks = operand_text.split()
            mnemonic = toks[0] if toks else ""
            if (bs[0] in (0xC4, 0xC5, 0x62) or forbidden_mnemonic.match(mnemonic)
                    or "ymm" in operand_text or "zmm" in operand_text
                    or re.search(r"\bk[0-7]\b", operand_text)):
                bad.append((hex(va), bs.hex(), txt))
            # 禁止任何非 RIP 相对的绝对地址操作数（拦截 -fno-pie 的 32/32S 绝对寻址）
            for expr in re.findall(r"\[([^\]]*)\]", operand_text):
                am = re.fullmatch(r"\s*(?:ds:)?0x([0-9a-f]+)\s*", expr)
                if am and 0x200000 <= int(am.group(1), 16) <= 0x290000:
                    bad_abs.append((hex(va), bs.hex(), txt))
            if mnemonic in ("movaps", "movdqa", "movapd"):
                for expr in re.findall(r"\[([^\]]*)\]", operand_text):
                    e = expr.strip()
                    if e.startswith("rsp"):
                        off = 0 if e == "rsp" else int(e.split()[2], 16) * (1 if "+" in e else -1)
                        # second wrapper 经 call 进入：wrapper rsp = caller rsp - 8，
                        # 所以 [rsp+8] 恰好是 caller 对齐的 [rsp]（原指令本身就是 movaps [rsp]）。
                        if not (off % 16 == 0 or
                                (va == LSD.FSD_CN_SYMBOLS["second"] and off == 8)):
                            bad_align.append((hex(va), txt, off))
                    elif e.startswith("rip"):
                        disp = int(re.search(r"[+-] 0x([0-9a-f]+)", e).group(1), 16)
                        if e.split()[1] == "-":
                            disp = -disp
                        tgt = va + len(bs) + disp
                        if tgt % 16:
                            bad_align.append((hex(va), txt, tgt))
                    else:
                        bad_align.append((hex(va), txt, "unexpected base"))
            if bs[0] in (0xE8, 0xE9) and len(bs) == 5:
                tgt = va + 5 + struct.unpack_from("<i", bs, 1)[0]
                if not (SR.FSD_CN_CODE <= tgt < SR.FSD_CN_CODE + SR.FSD_CN_CODE_SIZE):
                    ext_targets.add(tgt)
            rm = re.search(r"\[rip ([+-]) 0x([0-9a-f]+)\]", txt)
            if rm:
                disp = int(rm.group(2), 16)
                if rm.group(1) == "-":
                    disp = -disp
                rip_targets.append((va, va + len(bs) + disp))
        self.assertEqual(pos, SR.FSD_CN_CODE + SR.FSD_CN_CODE_SIZE)
        self.assertEqual(bad, [])
        self.assertEqual(bad_abs, [])
        self.assertEqual(bad_align, [])
        self.assertEqual(ext_targets, expected_ext)
        self.assertGreater(len(rip_targets), 50)
        for va, tgt in rip_targets:
            ok = (LSD.FSD_CN_STATE <= tgt < LSD.FSD_CN_STATE + LSD.FSD_CN_STATE_SIZE or
                  SR.FSD_CN_CODE <= tgt < SR.FSD_CN_CODE + SR.FSD_CN_CODE_SIZE)
            self.assertTrue(ok, "bad rip-relative access at 0x%x -> 0x%x" % (va, tgt))

    def test_map_side_wrappers_use_r12d_count(self):
        text = _disasm_code_page(LSD.fsd_cn_code_bytes())
        if text is None:
            self.skipTest("llvm-objdump not available")
        ins = _parse_disasm(text, SR.FSD_CN_CODE)
        by_va = {va: re.sub(r"\s+", " ", txt).strip() for va, _bs, txt in ins}
        for name in ("map_side1", "map_side2"):
            va = LSD.FSD_CN_SYMBOLS[name]
            seq = " | ".join(by_va[a] for a in sorted(by_va)
                             if va <= a < va + 0x20)
            self.assertIn("mov r9d, r12d", seq, name)
            self.assertNotIn("mov r9d, ebx", seq, name)
            self.assertNotIn("mov r9d, ebp", seq, name)

    def test_relative_jump_ddpatch_targets_unchanged(self):
        """所有 0f8x->e9 与 7x->eb 的 jcc 改写，跳转目标 VA 必须与改写前完全相同。"""
        checked = 0
        for prof in (SR.PROFILE_ORIG, SR.PROFILE_FSD_CN):
            for name, off, oldhex, newhex in prof["ddpatch"]:
                old = bytes.fromhex(oldhex)
                new = bytes.fromhex(newhex)
                if len(old) == 6 and old[0] == 0x0F and 0x80 <= old[1] <= 0x8F and new[0] == 0xE9:
                    old_t = off + 6 + struct.unpack_from("<i", old, 2)[0]
                    new_t = off + 5 + struct.unpack_from("<i", new, 1)[0]
                    self.assertEqual(old_t, new_t, (prof["id"], name))
                    checked += 1
                elif len(old) == 2 and 0x70 <= old[0] <= 0x7F and new[0] == 0xEB:
                    old_t = off + 2 + struct.unpack_from("<b", old, 1)[0]
                    new_t = off + 2 + struct.unpack_from("<b", new, 1)[0]
                    self.assertEqual(old_t, new_t, (prof["id"], name))
                    checked += 1
        self.assertGreaterEqual(checked, 4)
        # 明确锁住 #23 C2 修复：VA 0x19545d + 5 + 0x9a == 0x1954fc
        p = SR.PROFILE_FSD_CN
        rec = [x for x in p["ddpatch"] if x[0] == "23 C2"][0]
        self.assertEqual(rec[3], "e99a00000090")
        self.assertEqual(0x19445D + 0x1000 + 5 + 0x9A, 0x1954FC)


class TestZipRules(unittest.TestCase):
    CASES = [
        ("shaders/spline_segment.shader", 2786, 1098, 0xF88C51EC),
        ("skins/m3_day_colors.tres", 1672, 610, 0xE98222CE),
        ("skins/m3_night_colors.tres", 1688, 593, 0x85359340),
        ("skins/m3_daydark_colors.tres", 1688, 593, 0x85359340),
    ]

    def test_fsd_zip_entries_compress_within_original_csize(self):
        paths = {
            "shaders/spline_segment.shader": "shaders/spline_segment.shader",
            "skins/m3_day_colors.tres": "skins/m3_day_colors.tres",
            "skins/m3_night_colors.tres": "skins/m3_night_colors.tres",
            "skins/m3_daydark_colors.tres": "skins/m3_daydark_colors.tres",
        }
        if not os.path.isdir(SAMPLE_ZIP_DIR):
            self.skipTest("fsd-cn zip sample entries not present")
        for name, orig_len, orig_csize, crc in self.CASES:
            path = os.path.join(SAMPLE_ZIP_DIR, paths[name])
            if not os.path.exists(path):
                self.skipTest("missing sample " + path)
            with open(path, "rb") as f:
                raw = f.read()
            self.assertEqual(len(raw), orig_len)
            new = SR._zip_transform(name, raw)
            packed = zlib.compress(new, 9)[2:-4]
            self.assertLessEqual(len(packed), orig_csize)
            self.assertEqual(zlib.decompress(packed, -15), new)
            self.assertEqual(zlib.crc32(new) & 0xFFFFFFFF, crc)


class TestOfflineFsdPatch(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not os.path.exists(SAMPLE_LIB):
            raise unittest.SkipTest("fsd-cn lib sample not present")
        with open(SAMPLE_LIB, "rb") as f:
            cls.stock = f.read()
        if _sha(cls.stock) != SR.FSD_CN_ORIG_LIB:
            raise unittest.SkipTest("fsd-cn lib sample hash mismatch")

    def test_build_lib_end_to_end_headers_patches_hooks(self):
        out, log = SR.build_lib(self.stock, side=2)
        self.assertEqual(len(out), SR.FSD_CN_LIB_NEW_SIZE)
        self.assertEqual(_sha(out), SR.FSD_CN_NEW_LIB)
        self.assertTrue(any("路口鸟瞰" in line and "跳过" in line for line in log))
        # ELF header / program headers
        ph = struct.Struct("<IIQQQQQQ")
        e_phoff = struct.unpack_from("<Q", out, 32)[0]
        e_phentsize, e_phnum = struct.unpack_from("<HH", out, 54)
        self.assertEqual(e_phoff, SR.FSD_CN_PH)
        self.assertEqual(e_phentsize, 56)
        self.assertEqual(e_phnum, 12)
        hs = [ph.unpack_from(out, e_phoff + i * 56) for i in range(12)]
        hsize = 12 * 56
        self.assertEqual(hs[0][0], 6)  # PT_PHDR
        self.assertEqual(hs[0][2:7], (SR.FSD_CN_PH, SR.FSD_CN_PH, SR.FSD_CN_PH,
                                      hsize, hsize))
        rw = hs[5]
        self.assertEqual(rw[0], 1)
        self.assertEqual(rw[1], 6)
        self.assertEqual(rw[3] + rw[6], SR.FSD_CN_STATE + SR.FSD_CN_STATE_SIZE)
        last = hs[-1]
        self.assertEqual(last[0], 1)
        self.assertEqual(last[1], 5)
        self.assertEqual(last[2], SR.FSD_CN_PH)
        self.assertEqual(last[3], SR.FSD_CN_PH)
        self.assertEqual(last[5], SR.FSD_CN_CODE + SR.FSD_CN_CODE_SIZE - SR.FSD_CN_PH)
        self.assertEqual(last[2] % 4096, last[3] % 4096)
        segs = sorted(((h[3] & ~0xFFF), ((h[3] + h[6] + 0xFFF) & ~0xFFF))
                      for h in hs if h[0] == 1)
        for a, b in zip(segs, segs[1:]):
            self.assertLessEqual(a[1], b[0])
        # 18 DDPATCH bytes exact
        for name, off, _oldhex, newhex in SR.FSD_CN_DDPATCH:
            new = bytes.fromhex(newhex)
            self.assertEqual(out[off:off + len(new)], new, name)
        # 10 HOOKS bytes and rel32 targets exact
        for va, oldhex, name, jump, after in SR.FSD_CN_HOOKS:
            off = va - 0x1000
            src = bytes.fromhex(oldhex)
            to = LSD.FSD_CN_SYMBOLS[name]
            dst = ((b"\xe9" if jump else b"\xe8")
                   + struct.pack("<i", to - va - 5) + bytes.fromhex(after))
            dst = dst + b"\x90" * (len(src) - len(dst))
            self.assertEqual(out[off:off + len(src)], dst, name)
            self.assertEqual(va + 5 + struct.unpack_from("<i", out, off + 1)[0], to)
        # injected code page matches embedded data
        self.assertEqual(out[SR.FSD_CN_CODE:SR.FSD_CN_CODE + SR.FSD_CN_CODE_SIZE],
                         LSD.fsd_cn_code_bytes())
        # patch/hook regions decode to complete instructions (no truncation)
        cmd = _objdump_cmd()
        if cmd:
            with tempfile.TemporaryDirectory() as td:
                path = os.path.join(td, "patched.so")
                with open(path, "wb") as f:
                    f.write(out)
                for name, off, _oh, nh in SR.FSD_CN_DDPATCH:
                    if name.startswith("26 "):
                        continue
                    va = off if off < 0x97CA0 else off + 0x1000
                    length = len(bytes.fromhex(nh))
                    r = subprocess.run(
                        cmd + ["-d", "--x86-asm-syntax=intel",
                               "--start-address=%d" % va,
                               "--stop-address=%d" % (va + length), path],
                        capture_output=True, text=True)
                    if r.returncode != 0:
                        continue
                    ins = _parse_disasm(r.stdout, va)
                    self.assertTrue(ins, name)
                    pos = va
                    for a, bs, _t in ins:
                        self.assertEqual(a, pos, name)
                        pos += len(bs)
                    self.assertEqual(pos, va + length, name)


class TestStatusRevertRuntime(unittest.TestCase):
    def _st(self, lib_sha, zip_sha, lib_size, zip_size, mta=0, mtb=0):
        return {"SZ": str(lib_size), "SZ2": str(zip_size),
                "SH1": lib_sha, "SH2": zip_sha, "MTA": str(mta), "MTB": str(mtb),
                "SV": "run: apviz: (pid 1) 1s", "XP": "0"}, ""

    def test_status_stock_and_patched_both_builds(self):
        with mock.patch.object(SR, "tunnel_up", return_value=True):
            # stock fsd-cn
            with mock.patch.object(SR, "_stat_raw", return_value=self._st(
                    SR.FSD_CN_ORIG_LIB, SR.FSD_CN_ORIG_ZIP, 2288504, 125466891)), \
                    mock.patch.object(SR, "_junc_state", side_effect=AssertionError("no junc for fsd-cn")):
                r = SR.status()
            self.assertTrue(r["ok"])
            self.assertTrue(r["build_supported"])
            self.assertIn("fsd-cn", r["build"])
            self.assertTrue(r["flags"]["orig_lib_exposed"])
            self.assertTrue(r["flags"]["orig_zip_exposed"])
            self.assertFalse(r["flags"]["junc_supported"])
            self.assertIn("已识别构建", r["msg"])

            # patched/mounted fsd-cn (unknown new hashes, sizes match, probe ok)
            with mock.patch.object(SR, "_stat_raw", return_value=self._st(
                    "aa" * 32, "bb" * 32, SR.FSD_CN_LIB_NEW_SIZE,
                    SR.FSD_CN_ZIP_NEW_SIZE, 1, 1)), \
                    mock.patch.object(SR, "_probe_patched_lib", return_value=True), \
                    mock.patch.object(SR, "_junc_state", side_effect=AssertionError("no junc")):
                r = SR.status()
            self.assertTrue(r["build_supported"])
            self.assertIn("fsd-cn", r["build"])
            self.assertTrue(r["flags"]["md_lib"] and r["flags"]["md_zip"])
            self.assertTrue(r["flags"]["lib_patched"] and r["flags"]["zip_patched"])
            self.assertFalse(r["flags"]["orig_lib_exposed"])

            # patched/mounted original build
            with mock.patch.object(SR, "_stat_raw", return_value=self._st(
                    "cc" * 32, "dd" * 32, SR.LIB_NEW_SIZE, SR.ZIP_NEW_SIZE, 1, 1)), \
                    mock.patch.object(SR, "_probe_patched_lib", return_value=True), \
                    mock.patch.object(SR, "_junc_state", return_value=(2, "raw")):
                r = SR.status()
            self.assertTrue(r["build_supported"])
            self.assertEqual(r["raw"]["build"], SR.PROFILE_ORIG["label"])
            self.assertTrue(r["flags"]["junc"] and r["flags"]["junc_supported"])

            # unknown hashes -> unsupported, no blind touch
            with mock.patch.object(SR, "_stat_raw", return_value=self._st(
                    "11" * 32, "22" * 32, 12345, 67890)):
                r = SR.status()
            self.assertFalse(r["build_supported"])
            self.assertFalse(r["flags"]["build_supported"])
            self.assertIn("未识别", r["msg"])

    def test_revert_recognizes_both_builds_and_rejects_unknown(self):
        for prof in (SR.PROFILE_ORIG, SR.PROFILE_FSD_CN):
            with mock.patch.object(SR, "tunnel_up", return_value=True), \
                    mock.patch.object(SR, "ssh_ok",
                                      side_effect=lambda c, timeout=90: (True, "CLEANED\n", "")), \
                    mock.patch.object(SR, "_clear_layers",
                                      return_value=(0, prof["orig_lib"], prof["orig_zip"], "")), \
                    mock.patch.object(SR, "_svc_restart", return_value=(True, "run: apviz")), \
                    mock.patch.object(SR, "_stat_raw",
                                      return_value=({"SH1": prof["orig_lib"],
                                                     "SH2": prof["orig_zip"]}, "")), \
                    mock.patch.object(SR, "_svc_status", return_value="run: apviz"), \
                    mock.patch("trs_state.set_sr"):
                r = SR.revert()
            self.assertTrue(r["ok"], r)
            self.assertIn(prof["label"], r["msg"])
            self.assertTrue(all(c["ok"] for c in r["checks"]))

        with mock.patch.object(SR, "tunnel_up", return_value=True), \
                mock.patch.object(SR, "ssh_ok",
                                  side_effect=lambda c, timeout=90: (True, "CLEANED\n", "")), \
                mock.patch.object(SR, "_clear_layers", return_value=(0, "11" * 32, "22" * 32, "")), \
                mock.patch.object(SR, "_svc_restart", return_value=(True, "run: apviz")), \
                mock.patch.object(SR, "_stat_raw",
                                  return_value=({"SH1": "11" * 32, "SH2": "22" * 32}, "")), \
                mock.patch.object(SR, "_svc_status", return_value="run: apviz"):
            r = SR.revert()
        self.assertFalse(r["ok"])
        self.assertIn("不属于任何已支持构建", r["msg"])

    def test_apply_restores_apviz_when_clear_layers_fails(self):
        st = self._st("11" * 32, "22" * 32, 2288504, 125466891, mta=1, mtb=1)[0]
        events = []

        def ssh(cmd, timeout=90):
            events.append(cmd)
            if "sv stop" in cmd:
                return True, "STOPPED\n", ""
            if "sv start" in cmd:
                return True, "run: apviz: (pid 2) 1s\n", ""
            return True, "ok\n", ""

        def clear():
            events.append("__CLEAR__")
            return -1, "", "", "umount failed: EBUSY"

        with mock.patch.object(SR, "tunnel_up", return_value=True), \
                mock.patch.object(SR, "_stat_raw", return_value=(st, "")), \
                mock.patch.object(SR, "ssh_ok", side_effect=ssh), \
                mock.patch.object(SR, "_clear_layers", side_effect=clear):
            r = SR.apply(side=2)
        self.assertFalse(r["ok"])
        self.assertIn("清旧挂载失败", r["msg"])
        stop_i = next(i for i, c in enumerate(events) if "sv stop apviz" in c)
        clear_i = events.index("__CLEAR__")
        starts = [i for i, c in enumerate(events)
                  if "sv start apviz" in c and "sv restart apviz" in c]
        self.assertEqual(len(starts), 1, events)
        self.assertLess(stop_i, clear_i)
        self.assertLess(clear_i, starts[0])
        self.assertTrue(any(s["step"] == "拉回 apviz" and s["ok"] for s in r["steps"]))

    def test_apply_restores_apviz_before_unknown_hash_abort_after_clear(self):
        st = self._st("11" * 32, "22" * 32, 2288504, 125466891, mta=1, mtb=1)[0]
        events = []

        def ssh(cmd, timeout=90):
            events.append(cmd)
            if "sv stop" in cmd:
                return True, "STOPPED\n", ""
            if "sv start" in cmd:
                return True, "run: apviz: (pid 2) 1s\n", ""
            return True, "ok\n", ""

        def clear():
            events.append("__CLEAR__")
            return 0, "aa" * 32, "bb" * 32, ""

        with mock.patch.object(SR, "tunnel_up", return_value=True), \
                mock.patch.object(SR, "_stat_raw", return_value=(st, "")), \
                mock.patch.object(SR, "ssh_ok", side_effect=ssh), \
                mock.patch.object(SR, "_clear_layers", side_effect=clear):
            r = SR.apply(side=2)
        self.assertFalse(r["ok"])
        self.assertIn("不属于任何已支持构建", r["msg"])
        stop_i = next(i for i, c in enumerate(events) if "sv stop apviz" in c)
        clear_i = events.index("__CLEAR__")
        starts = [i for i, c in enumerate(events)
                  if "sv start apviz" in c and "sv restart apviz" in c]
        self.assertEqual(len(starts), 1, events)
        self.assertLess(stop_i, clear_i)
        self.assertLess(clear_i, starts[0])
        self.assertTrue(any(s["step"] == "识别构建" and not s["ok"] for s in r["steps"]))
        self.assertTrue(any(s["step"] == "拉回 apviz" and s["ok"] for s in r["steps"]))

    def test_apply_rejects_unknown_stock_hashes_before_writing(self):
        st = self._st("11" * 32, "22" * 32, 2288504, 125466891)[0]
        with mock.patch.object(SR, "tunnel_up", return_value=True), \
                mock.patch.object(SR, "_stat_raw", return_value=(st, "")), \
                mock.patch.object(SR, "_clear_layers", return_value=(0, "11" * 32, "22" * 32, "")), \
                mock.patch.object(SR, "_run_dd", side_effect=AssertionError("must not write")):
            r = SR.apply(side=2)
        self.assertFalse(r["ok"])
        self.assertIn("不会盲改", r["msg"])
        self.assertEqual(r["steps"][-1]["step"], "识别构建")
        self.assertFalse(r["steps"][-1]["ok"])


class TestMacWinParity(unittest.TestCase):
    def test_sr_scripts_byte_identical(self):
        for fname in ("sr_enhance.py", "lane_smooth_data.py"):
            with open(os.path.join(MAC_DIR, fname), "rb") as fm, \
                    open(os.path.join(WIN_DIR, fname), "rb") as fw:
                self.assertEqual(fm.read(), fw.read(), "mismatch in " + fname)


if __name__ == "__main__":
    unittest.main()
