#!/usr/bin/env python3
"""Phase 1 + Phase 2 fsd-cn adaptation regression tests."""
import base64
import hashlib
import importlib.util
import json
import os
import re
import struct
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MAC_DIR = os.path.join(ROOT, "mac")
WIN_DIR = os.path.join(ROOT, "win", "scripts")
for d_ in (MAC_DIR,):
    if d_ not in sys.path:
        sys.path.insert(0, d_)

import car_patch  # noqa: E402
import tesla_groups  # noqa: E402
import mcu_mod  # noqa: E402
import car_config  # noqa: E402
import qtcarserver  # noqa: E402


def _sym_lay():
    return {
        "segs": [(0x1000, 0x0, 0x2000)],
        "secs": {
            ".dynstr": {"off": 100, "size": 200},
            ".dynsym": {"off": 400, "size": 48},
        },
    }


class _FakeLibDevice:
    """离线模拟 /var/car-menu/lib*.patch 及其字节（供 apply/revert 回滚测试）。"""

    def __init__(self, applied=(), profile="fsd-cn"):
        self.profile = profile
        self.overlay = {}
        self.enabled = set(applied)
        self.cmds = []
        self.umount_calls = []
        for gid in applied:
            for p in car_patch._eff_patches(gid, self.profile):
                self.overlay[(p["var"], int(p["off"]))] = p["new"].lower()

    def probe(self, ids, profile=None):
        bt = {}
        for gid in ids:
            if car_patch.KINDS[gid] != "lib":
                continue
            for i, p in enumerate(car_patch._eff_patches(gid, self.profile)):
                k = (p["var"], int(p["off"]))
                bt["%s_%d" % (gid, i)] = self.overlay.get(k, p["old"]).lower()
        return {"bt": bt}, ""

    def ssh(self, cmd, timeout=90):
        self.cmds.append(cmd)
        for m in re.finditer(
                r"printf '((?:\\x[0-9a-fA-F]{2})*)' \| dd of=(\S+) bs=1 seek=(\d+) conv=notrunc",
                cmd):
            data = bytes.fromhex(m.group(1).replace("\\x", ""))
            path, off = m.group(2), int(m.group(3))
            var = next(v for v, f in car_patch.FILES.items() if f["copy"] == path)
            self.overlay[(var, off)] = data.hex()
        if "echo cleaned" in cmd:
            return True, "cleaned\n", ""
        if "sv restart" in cmd or "sv status" in cmd or cmd.startswith("sv stop"):
            return True, "run: ok\n", ""
        if "mount --bind" in cmd:
            return True, "mounted\n", ""
        return True, "ok\n", ""

    def state(self):
        return set(self.enabled)

    def note(self, gid, on):
        if on:
            self.enabled.add(gid)
        else:
            self.enabled.discard(gid)

    def umount(self, target):
        self.umount_calls.append(target)
        return True, "left=0"


class TestPhase1Noelon(unittest.TestCase):
    def test_state_noelon_dynamic_target_count(self):
        ok_odin = {"ICE_INFO_EXECUTE-SCRIPT.py": ("1", "0"),
                   "ICE_INFO_SV-COMMAND.py": ("1", "0"),
                   "CID_EXEC.py": ("1", "0")}
        # fsd-cn: 16/16 存在目标都桩化 + odin 完成 → on
        d = {"n_stub": "16", "n_target": "16", "no": ok_odin}
        st = car_patch._state_noelon(d)
        self.assertEqual(st["state"], "on")
        self.assertEqual(st["svc_total"], 16)
        self.assertEqual(st["patches"], 16 + len(car_patch.ODIN_FILES))
        # 原版 17/17
        st17 = car_patch._state_noelon({"n_stub": "17", "n_target": "17", "no": ok_odin})
        self.assertEqual(st17["state"], "on")
        # 16/17 仍为 partial，不误判完成
        st_bad = car_patch._state_noelon({"n_stub": "16", "n_target": "17", "no": ok_odin})
        self.assertEqual(st_bad["state"], "partial")
        # 全未桩且 odin 未改 → off
        st_off = car_patch._state_noelon({
            "n_stub": "0", "n_target": "16",
            "no": {k: ("0", "0") for k in ok_odin}})
        self.assertEqual(st_off["state"], "off")
        # 目标数为 0 不能算完成
        st_zero = car_patch._state_noelon({"n_stub": "0", "n_target": "0", "no": ok_odin})
        self.assertNotEqual(st_zero["state"], "on")

    def test_probe_queries_actual_existing_target_services(self):
        cmds = []

        def fake_ssh_ok(cmd, timeout=90):
            cmds.append(cmd)
            body = ["echo __B__", "NS 16", "NT 16", "NK 1"]
            for _, base, _o, _n in car_patch.ODIN_FILES:
                body.append("NO %s 1 0" % base)
            body.append("echo __E__")
            return True, "\n".join(body) + "\n", ""

        with mock.patch.object(car_patch, "ssh_ok", side_effect=fake_ssh_ok):
            d, err = car_patch._probe(["noelon"])
        self.assertEqual(err, "")
        self.assertEqual(d["n_target"], "16")
        self.assertEqual(d["n_stub"], "16")
        joined = "\n".join(cmds)
        self.assertIn("NT ", joined)
        self.assertIn("data-upload-manager", joined)
        self.assertEqual(car_patch._state_noelon(d)["state"], "on")

    def test_apply_noelon_dynamic_count_success_and_failure(self):
        cmds = []

        def fake_ssh_ok(cmd, timeout=90):
            cmds.append(cmd)
            if "__NE__" in cmd:
                return True, "noise\n__NE__ 16 16\n", ""
            if "mkdir -p /var/car-menu/odin" in cmd:
                return True, "1\n1\n1\n", ""
            if "mount --bind /var/car-menu/odin" in cmd:
                return True, "ok\n", ""
            return True, "ok\n", ""

        with mock.patch.object(car_patch, "ssh_ok", side_effect=fake_ssh_ok), \
                mock.patch.object(car_patch, "status",
                                  return_value={"ok": True, "groups": {"noelon": {"state": "on"}}}), \
                mock.patch.object(car_patch, "_note_group"):
            res = car_patch.apply_noelon()
        self.assertTrue(res["ok"], res)
        self.assertTrue(res["steps"][0]["ok"])
        self.assertIn("16/16", res["steps"][0]["detail"])
        self.assertIn("16 个后台服务", res["msg"])
        self.assertIn("__NE__", "\n".join(cmds))

        def fake_fail(cmd, timeout=90):
            if "__NE__" in cmd:
                return True, "__NE__ 16 15\n", ""
            if "mkdir -p /var/car-menu/odin" in cmd:
                return True, "1\n1\n1\n", ""
            return True, "ok\n", ""

        with mock.patch.object(car_patch, "ssh_ok", side_effect=fake_fail), \
                mock.patch.object(car_patch, "status",
                                  return_value={"ok": True, "groups": {"noelon": {"state": "partial"}}}), \
                mock.patch.object(car_patch, "_note_group"):
            res2 = car_patch.apply_noelon()
        self.assertFalse(res2["ok"])
        self.assertFalse(res2["steps"][0]["ok"])
        self.assertIn("15/16", res2["steps"][0]["detail"])


class TestPhase1SymsAndReloc(unittest.TestCase):
    def test_groups_syms_and_moved_unique_sites(self):
        self.assertEqual([g["id"] for g in tesla_groups.GROUPS],
                         ["vent", "theater", "drivemodes", "otahide", "summon", "fsd"])
        # 原 extras 仅剩的两处 fsd-cn 独有站点并入 vent / drivemodes，且不污染原版构建
        vent = car_patch._eff_patches("vent", "fsd-cn")
        cv = [p for p in vent if p["var"] == "CV"
              and p.get("sym") == "_ZN12VehicleUtils19supportsVentShutoffEv"][0]
        self.assertEqual((cv["off"], cv["old"], cv["new"]),
                         (7284608, "e90b22e8ff", "b001c39090"))
        dm = car_patch._eff_patches("drivemodes", "fsd-cn")
        gui = [p for p in dm if p["var"] == "CG"
               and p.get("sym") == "_ZN12VehicleUtils23isStopsLocationApprovedEv"][0]
        self.assertEqual((gui["off"], gui["old"], gui["new"]),
                         (57940704, "488d6424f8", "b001c39090"))
        # 原版构建不包含这两处 fsd-cn 补充，也不产生跳过噪音
        self.assertFalse(any(p["var"] == "CV"
                             for p in car_patch._eff_patches("vent", "default")))
        self.assertFalse(any(p["var"] == "CG" and p.get("sym") ==
                             "_ZN12VehicleUtils23isStopsLocationApprovedEv"
                             for p in car_patch._eff_patches("drivemodes", "default")))
        self.assertEqual(car_patch._skipped_entries("vent", "default"), [])
        self.assertEqual(car_patch._skipped_entries("drivemodes", "default"), [])
        for gid in ("vent", "theater", "drivemodes", "otahide", "summon", "fsd"):
            for p in car_patch._eff_patches(gid, "fsd-cn"):
                if p.get("sym"):
                    self.assertTrue(p["sym"].startswith("_Z"), (gid, p))
                self.assertEqual(len(p["old"]) % 2, 0, (gid, p))
                self.assertEqual(len(p["new"]) % 2, 0, (gid, p))

    def test_sym_off_reads_enough_bytes_for_long_old(self):
        mcu_mod._DYN_CACHE.clear()
        rec = struct.pack("<IBBHQQ", 5, 0, 0, 1, 0x1020, 16)
        reads = []

        def fake_rd(path, off, n, timeout=90):
            reads.append((path, off, n))
            return b"\x11" * n

        with mock.patch.object(mcu_mod, "_sym_stname", return_value=(5, None)), \
                mock.patch.object(mcu_mod, "_dynsym_blob", return_value=(rec + b"\x00" * 24, None)), \
                mock.patch.object(mcu_mod, "_rd", side_effect=fake_rd):
            r, err = mcu_mod._sym_off("/fake", _sym_lay(), "_Zlongfunc")
            self.assertIsNone(err)
            self.assertGreaterEqual(reads[-1][2], 32)
            self.assertEqual(len(r["old"]), 64)
            r2, err2 = mcu_mod._sym_off("/fake", _sym_lay(), "_Zlongfunc", n=12)
            self.assertIsNone(err2)
            self.assertEqual(reads[-1][2], 12)
            self.assertEqual(len(r2["old"]), 24)

    def test_ensure_layout_relocates_12byte_old_and_reports_short(self):
        fake_g = {
            "id": "fakegrp", "title": "t", "desc": "d",
            "patches": [
                {"sub": "long", "var": "CG", "off": 111,
                 "old": "aa" * 12, "sym": "_ZN3Foo3barEv", "new": "bb" * 12},
            ],
        }
        saved = {}
        with mock.patch.dict(car_patch.BY_ID, {"fakegrp": fake_g}), \
                mock.patch.object(car_patch, "_layout", return_value={}), \
                mock.patch.object(car_patch, "_file_sizes", return_value={"CG": "100"}), \
                mock.patch.object(car_patch, "_save_layout", side_effect=lambda l: saved.setdefault("l", l) or True), \
                mock.patch.object(mcu_mod, "_elf_layout", return_value={"segs": [], "secs": {}}), \
                mock.patch.object(mcu_mod, "_sym_off",
                                  return_value=({"off": 222, "old": "cc" * 32, "size": 50}, None)) as ms:
            n, notes = car_patch._ensure_layout("fakegrp", ["CG"], force=True)
        self.assertEqual(n, 1)
        self.assertEqual(notes, [])
        self.assertGreaterEqual(ms.call_args.kwargs.get("n", 32), 32)
        lay = saved["l"]["fakegrp"]["map"]
        key = next(iter(lay))
        self.assertEqual(lay[key]["off"], 222)
        self.assertEqual(lay[key]["old"], "cc" * 12)

        with mock.patch.dict(car_patch.BY_ID, {"fakegrp": fake_g}), \
                mock.patch.object(car_patch, "_layout", return_value={}), \
                mock.patch.object(car_patch, "_file_sizes", return_value={"CG": "100"}), \
                mock.patch.object(car_patch, "_save_layout", return_value=True), \
                mock.patch.object(mcu_mod, "_elf_layout", return_value={"segs": [], "secs": {}}), \
                mock.patch.object(mcu_mod, "_sym_off",
                                  return_value=({"off": 222, "old": "cc" * 4, "size": 50}, None)):
            n2, notes2 = car_patch._ensure_layout("fakegrp", ["CG"], force=True)
        self.assertEqual(n2, 0)
        self.assertTrue(any("入口字节不够长" in x for x in notes2), notes2)

    def test_patch_sym_entries_missing_symbol_is_loud_failure(self):
        r_ok = {"off": 16, "old": "4157415641", "size": 80, "vaddr": 0x20, "sym": "_Zfoo"}
        cmds = []

        def fake_ssh_ok(cmd, timeout=90):
            cmds.append(cmd)
            if "echo P0" in cmd:
                return True, "P0 b001c39090\n", ""
            return True, "", ""

        targets = [("foo", "_Zfoo"), ("bar", "_Zbar")]
        with mock.patch.object(mcu_mod, "_elf_layout", return_value={"segs": [], "secs": {}}), \
                mock.patch.object(mcu_mod, "_sym_off",
                                  side_effect=[(r_ok, None), (None, "在 .dynstr 里找不到符号名 _Zbar")]), \
                mock.patch.object(mcu_mod, "ssh_ok", side_effect=fake_ssh_ok):
            pr, err = mcu_mod._patch_sym_entries("/fake", targets)
        self.assertIsNone(err)
        self.assertFalse(pr["ok"])
        self.assertEqual(len(pr["missing"]), 1)
        self.assertEqual(pr["missing"][0]["name"], "bar")
        self.assertTrue(any(s["name"] == "bar" and s["status"].startswith("miss") for s in pr["skipped"]))
        # 有符号缺失时一处都不写（不能把半成品挂到车机）
        self.assertEqual(pr["written"], [])
        self.assertFalse(any("dd of=" in c for c in cmds))

    def test_gui_locate_and_qcs_reject_short_entry_reads(self):
        r_short = {"off": 16, "old": "4157", "size": 10, "vaddr": 0x20, "sym": "_Zfoo"}
        with mock.patch.object(mcu_mod, "_elf_layout", return_value={"segs": [], "secs": {}}), \
                mock.patch.object(mcu_mod, "_sym_off", return_value=(r_short, None)):
            r = mcu_mod._gui_locate()
        self.assertFalse(r["ok"])
        self.assertIn("不足 6 字节", r["msg"])
        with mock.patch.object(mcu_mod, "_elf_layout", return_value={"segs": [], "secs": {}}), \
                mock.patch.object(mcu_mod, "_sym_off", return_value=(r_short, None)):
            patches, err = mcu_mod._locate_qcs_patches()
        self.assertIsNone(patches)
        self.assertIn("不足 6 字节", err)

    def test_apply_webcam_full_missing_symbol_aborts_without_mount(self):
        cmds = []

        def fake_ssh_ok(cmd, timeout=90):
            cmds.append(cmd)
            if "echo __NO_XPIN__" in cmd:
                return True, "__NO_XPIN__\n", ""
            if cmd.startswith("test -f "):
                return True, "ok\n", ""
            if "awk -v t=" in cmd and "{print 1}" in cmd:
                return True, ("1\n" if mcu_mod.BINPATH in cmd else ""), ""
            if "sv status " in cmd:
                return True, "run: qtcar-carserver: (pid 1) 2s\n", ""
            if "sv stop " in cmd:
                return True, "stopped\n", ""
            if "mkdir -p /home/tesla/car-menu" in cmd:
                return True, "exists\n", ""
            if "sv start " in cmd or "sv restart " in cmd:
                return True, "run: ok\n", ""
            return True, "ok\n", ""

        pr = {"ok": False, "written": [],
              "skipped": [{"name": "x", "status": "miss: nope"}],
              "missing": [{"name": "x", "sym": "_Zx", "error": "nope"}]}
        pr_ok = {"ok": True, "written": [{"name": "x", "off": 0, "ok": True, "bytes": "b001c39090"}],
                 "skipped": [], "missing": []}
        with mock.patch.object(mcu_mod, "tunnel_up", return_value=True), \
                mock.patch.object(mcu_mod, "ssh_ok", side_effect=fake_ssh_ok), \
                mock.patch.object(mcu_mod, "_patch_sym_entries",
                                  side_effect=[(pr, None), (pr_ok, None), (pr_ok, None)]) as mp, \
                mock.patch.object(mcu_mod, "note_state"):
            res = mcu_mod.apply_webcam_full(do_restart=True)
        self.assertFalse(res["ok"])
        # 第一个文件失败后立即中止，不再调用后续库也零挂载
        self.assertEqual(mp.call_count, 1)
        self.assertFalse(any("mount --bind" in c for c in cmds))
        # 合并后先做 OTA 副本校验（只读探针会带路径），但绝不写/挂 GUI、VAPI 副本
        self.assertFalse(any((mcu_mod.GUI_COPY in c or mcu_mod.VAPI_COPY in c)
                             and ("chmod" in c or "cp -f" in c or "mount --bind" in c)
                             for c in cmds))
        self.assertFalse(any("sv restart qtcar 2>" in c or "sv restart qtcar-vehicle" in c
                             for c in cmds))
        self.assertFalse(any("remote_photobooth_enabled" in c for c in cmds))
        self.assertFalse(any("FEATURE_CamViewerServiceEnabled" in c for c in cmds))
        # 停过的 qtcar-carserver 必须拉回来
        self.assertTrue(any("sv start qtcar-carserver" in c for c in cmds))

    def test_apply_webcam_full_stops_after_second_file_failure(self):
        cmds = []

        def fake_ssh_ok(cmd, timeout=90):
            cmds.append(cmd)
            if "echo __NO_XPIN__" in cmd:
                return True, "__NO_XPIN__\n", ""
            if cmd.startswith("test -f "):
                return True, "ok\n", ""
            if "awk -v t=" in cmd and "{print 1}" in cmd:
                return True, ("1\n" if mcu_mod.BINPATH in cmd else ""), ""
            if "sv status " in cmd:
                return True, "run: qtcar-carserver: (pid 1) 2s\n", ""
            if "sv stop " in cmd:
                return True, "stopped\n", ""
            if "mkdir -p /home/tesla/car-menu" in cmd:
                return True, "exists\n", ""
            if "sv start " in cmd or "sv restart " in cmd:
                return True, "run: ok\n", ""
            if "mount --bind" in cmd:
                return True, "mounted\n", ""
            return True, "ok\n", ""

        pr_ok = {"ok": True, "written": [{"name": "x", "off": 0, "ok": True, "bytes": "b001c39090"}],
                 "skipped": [], "missing": []}
        pr_fail = {"ok": False, "written": [],
                   "skipped": [{"name": "y", "status": "miss: nope"}],
                   "missing": [{"name": "y", "sym": "_Zy", "error": "nope"}]}
        with mock.patch.object(mcu_mod, "tunnel_up", return_value=True), \
                mock.patch.object(mcu_mod, "ssh_ok", side_effect=fake_ssh_ok), \
                mock.patch.object(mcu_mod, "_patch_sym_entries",
                                  side_effect=[(pr_ok, None), (pr_fail, None), (pr_ok, None)]) as mp, \
                mock.patch.object(mcu_mod, "note_state"):
            res = mcu_mod.apply_webcam_full(do_restart=True)
        self.assertFalse(res["ok"])
        self.assertEqual(mp.call_count, 2)
        # 第 1 个文件（QtCarServer）已正常挂载；第 2 个文件失败后不再碰 VAPI
        self.assertTrue(any("mount --bind" in c and mcu_mod.PATCHED in c for c in cmds))
        self.assertFalse(any(mcu_mod.VAPI_COPY in c and ("chmod" in c or "cp -f" in c
                                                          or "mount --bind" in c) for c in cmds))
        self.assertFalse(any("sv restart qtcar-vehicle" in c for c in cmds))


class TestPhase1LocateAndConfig(unittest.TestCase):
    def _known_file(self, good=True):
        fd, path = tempfile.mkstemp()
        os.close(fd)
        total = 0xC1852C + 16
        buf = bytearray(total)
        k = qtcarserver.KNOWN["2026.26.200.11"]
        for p in k["patches"]:
            old = bytes.fromhex(p["old"])
            buf[p["offset"]:p["offset"] + len(old)] = old
        if not good:
            buf[0xC183F7] = 0x00
        with open(path, "wb") as f:
            f.write(buf)
        return path, hashlib.sha256(bytes(buf)).hexdigest()

    def test_qtcarserver_fallback_refuses_non_known_build(self):
        path, sha = self._known_file(good=True)
        try:
            with mock.patch.object(qtcarserver, "_load_deps",
                                   side_effect=ImportError("No module named 'capstone'")):
                r = qtcarserver.locate(path)
            self.assertTrue(r["ok"], r)
            self.assertEqual(r["source"], "builtin")
            self.assertEqual(r["sha256"], sha)
            self.assertIn("内置偏移", r["note"])
        finally:
            os.unlink(path)

        path2, sha2 = self._known_file(good=False)
        try:
            with mock.patch.object(qtcarserver, "_load_deps",
                                   side_effect=ImportError("No module named 'elftools'")):
                r2 = qtcarserver.locate(path2)
            self.assertFalse(r2["ok"])
            self.assertIn("缺少 capstone/pyelftools", r2["msg"])
            self.assertIn("不能套用", r2["msg"])
            self.assertIn("fsd-cn", r2["msg"])
            self.assertEqual(r2["sha256"], sha2)
        finally:
            os.unlink(path2)

    def test_car_config_dump_marks_live_missing_keys_and_export(self):
        catalog = [
            {"key": "K_PRESENT", "kind": "Bool", "module": "M", "desc": "d1", "default": "false"},
            {"key": "K_MISSING", "kind": "Bool", "module": "M", "desc": "d2", "default": "true"},
        ]
        live = {"K_PRESENT": "true"}
        with mock.patch.object(car_config, "load_catalog", return_value=catalog), \
                mock.patch.object(car_config, "tunnel_up", return_value=True), \
                mock.patch.object(car_config, "read_live", return_value=(live, None)), \
                mock.patch.object(car_config, "save_initial"), \
                mock.patch.object(car_config, "load_initial", return_value={}):
            d = car_config.dump()
        self.assertEqual(d["total"], 2)
        self.assertEqual(d["live_missing"], 1)
        it = {x["key"]: x for x in d["items"]}
        self.assertFalse(it["K_PRESENT"]["live_missing"])
        self.assertEqual(it["K_PRESENT"]["source"], "live")
        self.assertEqual(it["K_PRESENT"]["current"], "true")
        self.assertTrue(it["K_MISSING"]["live_missing"])
        self.assertEqual(it["K_MISSING"]["source"], "default")
        self.assertEqual(it["K_MISSING"]["current"], "true")
        # 保持旧字段向后兼容
        for k in ("key", "kind", "module", "desc", "default", "current",
                  "initial", "changed", "editable"):
            self.assertIn(k, it["K_MISSING"])
        with tempfile.TemporaryDirectory() as td:
            out = os.path.join(td, "cfg.csv")
            with mock.patch.object(car_config, "dump", return_value=d), \
                    mock.patch.object(car_config, "ensure_backup"):
                car_config.export_csv(out)
            with open(out, encoding="utf-8-sig") as f:
                txt = f.read()
            self.assertIn("车机是否有此键", txt)
            self.assertIn("本构建无此键", txt)

    def test_car_config_dump_offline_does_not_mark_missing(self):
        catalog = [{"key": "K1", "kind": "Bool", "module": "M", "desc": "d", "default": "false"}]
        with mock.patch.object(car_config, "load_catalog", return_value=catalog), \
                mock.patch.object(car_config, "tunnel_up", return_value=False), \
                mock.patch.object(car_config, "load_initial", return_value={}):
            d = car_config.dump()
        self.assertTrue(d["offline"])
        self.assertEqual(d["live_missing"], 0)
        self.assertFalse(d["items"][0]["live_missing"])
        self.assertEqual(d["items"][0]["source"], "offline")

    def test_car_config_missing_key_not_marked_changed(self):
        catalog = [{"key": "K_MISSING", "kind": "Bool", "module": "M", "desc": "d", "default": "true"}]
        with mock.patch.object(car_config, "load_catalog", return_value=catalog), \
                mock.patch.object(car_config, "tunnel_up", return_value=True), \
                mock.patch.object(car_config, "read_live", return_value=({"OTHER": "x"}, None)), \
                mock.patch.object(car_config, "save_initial"), \
                mock.patch.object(car_config, "load_initial", return_value={"K_MISSING": "false"}):
            d = car_config.dump()
        it = d["items"][0]
        self.assertTrue(it["live_missing"])
        self.assertFalse(it["changed"])

    def test_car_config_export_offline_marks_unknown_column_dash(self):
        d = {"items": [{"editable": True, "key": "K1", "current": "false", "initial": None,
                        "desc": "d", "module": "M", "kind": "Bool",
                        "live_missing": False, "source": "offline"}]}
        with tempfile.TemporaryDirectory() as td:
            out = os.path.join(td, "cfg.csv")
            with mock.patch.object(car_config, "dump", return_value=d), \
                    mock.patch.object(car_config, "ensure_backup"):
                car_config.export_csv(out)
            with open(out, encoding="utf-8-sig") as f:
                lines = f.read().splitlines()
        self.assertTrue(lines[0].endswith("车机是否有此键"))
        self.assertTrue(lines[1].endswith(",-"), lines[1])


class TestPhase2DataAndProfiles(unittest.TestCase):
    def setUp(self):
        self._orig_prof = car_patch._PROFILE
        car_patch._PROFILE = "fsd-cn"

    def tearDown(self):
        car_patch._PROFILE = self._orig_prof

    def test_detect_profile_and_per_build_entries(self):
        self.assertEqual(car_patch.detect_profile({"CG": "79864856"}), "fsd-cn")
        self.assertEqual(car_patch.detect_profile({"CV": 13733768, "CU": 5391480}), "fsd-cn")
        self.assertEqual(car_patch.detect_profile({"CG": 87861240}), "default")
        self.assertEqual(car_patch.detect_profile({}), "default")
        self.assertEqual(car_patch.detect_profile({"CG": "79864856", "CV": "1"}), "default")
        # AP 限速双构建表
        g = tesla_groups.BY_ID["drivemodes"]
        ap = [p for p in g["patches"] if p["sub"] == "AP 速度限制（2 处）"]
        self.assertEqual([p["off"] for p in ap], [7900101, 7932238])
        e_f = [car_patch._entry_for_build(p, "fsd-cn")[0] for p in ap]
        e_d = [car_patch._entry_for_build(p, "default")[0] for p in ap]
        self.assertEqual([(x["off"], x["old"], x["new"]) for x in e_f],
                         [(7531762, "83e07f", "83c880"), (7537822, "83e001", "31c090")])
        self.assertEqual([(x["off"], x["old"], x["new"]) for x in e_d],
                         [(7900101, "83e07f", "83c880"), (7932238, "83e001", "31c090")])
        # 跳过条目
        intro = [p for p in tesla_groups.BY_ID["vent"]["patches"]
                 if "supportsVehicleIntro" in p["sub"]][0]
        self.assertIsNone(car_patch._entry_for_build(intro, "fsd-cn")[0])
        self.assertIn("fsd-cn", car_patch._entry_for_build(intro, "fsd-cn")[1])
        self.assertIsNotNone(car_patch._entry_for_build(intro, "default")[0])
        uss2 = [p for p in g["patches"] if "USS" in p["sub"]][1]
        self.assertIsNone(car_patch._entry_for_build(uss2, "fsd-cn")[0])
        self.assertIsNotNone(car_patch._entry_for_build(uss2, "default")[0])

    def test_fsd_group_base_offsets_restored_and_fsd_cn_in_per_build(self):
        # B2 回归：fsd 组基础 off/old 必须是原版（上游 f41d777）值，fsd-cn 放 per_build
        default_exp = [(63995552, "4157415641"), (7693984, "4157415641"),
                       (63981584, "4155415455"), (7680016, "4155415455"),
                       (63857824, "4154555348"), (7556256, "4154555348"),
                       (64005184, "4883ec08e8"), (7703616, "4883ec08e8"),
                       (63860672, "4154555348"), (7559104, "4154555348"),
                       (64004080, "4154555348"), (7702512, "4154555348"),
                       (64004512, "4154555348"), (7702944, "4154555348"),
                       (64004352, "4156534883"), (7702784, "4156534883"),
                       (64004672, "4155415455"), (7703104, "4155415455"),
                       (47042240, "4155415455"), (7968896, "4155415455"),
                       (47040880, "55534883ec"), (7967536, "55534883ec"),
                       (47041008, "55534883ec"), (7967664, "55534883ec")]
        fsdcn_exp = [(57967088, "4157415641"), (7333648, "4157415641"),
                     (57953872, "4155415455"), (7320432, "4155415455"),
                     (57843056, "4154555348"), (7209616, "4154555348"),
                     (57976288, "488d6424f8"), (7342848, "488d6424f8"),
                     (57845872, "4154555348"), (7212432, "4154555348"),
                     (57975216, "4154555348"), (7341776, "4154555348"),
                     (57975632, "4154555348"), (7342192, "4154555348"),
                     (57975472, "415653488d"), (7342032, "415653488d"),
                     (57975792, "4155415455"), (7342352, "4155415455"),
                     (43965952, "4155415455"), (7567472, "4155415455"),
                     (43964704, "5553488d64"), (7566224, "5553488d64"),
                     (43964832, "5553488d64"), (7566352, "5553488d64")]
        pats = tesla_groups.BY_ID["fsd"]["patches"]
        self.assertEqual(len(pats), 24)
        self.assertEqual([(p["off"], p["old"]) for p in pats], default_exp)
        for p in pats:
            self.assertIn("fsd-cn", p.get("per_build") or {})
            self.assertNotIn("sym", p["per_build"]["fsd-cn"])
            self.assertTrue(p["sym"].startswith("_Z"))
        eff_d = car_patch._eff_patches("fsd", "default")
        eff_f = car_patch._eff_patches("fsd", "fsd-cn")
        self.assertEqual([(p["off"], p["old"]) for p in eff_d], default_exp)
        self.assertEqual([(p["off"], p["old"]) for p in eff_f], fsdcn_exp)
        self.assertEqual([p["sym"] for p in eff_d], [p["sym"] for p in eff_f])

    def test_fsd_cn_effective_counts_and_skips(self):
        exp = {
            "vent": (2, 1), "theater": (12, 0), "drivemodes": (24, 1),
            "otahide": (4, 0), "summon": (3, 0), "fsd": (24, 0),
        }
        for gid, (neff, nskip) in exp.items():
            eff = car_patch._eff_patches(gid, "fsd-cn")
            sk = car_patch._skipped_entries(gid, "fsd-cn")
            self.assertEqual(len(eff), neff, gid)
            self.assertEqual(len(sk), nskip, gid)
            for x in sk:
                self.assertTrue(x["reason"])
        # fsd-cn 关键站点
        dm = {(p["var"], p["off"]): p for p in car_patch._eff_patches("drivemodes", "fsd-cn")}
        self.assertIn(("CV", 7531762), dm)
        self.assertEqual(dm[("CV", 7531762)]["old"], "83e07f")
        self.assertIn(("CV", 7537822), dm)
        self.assertEqual(dm[("CV", 7537822)]["old"], "83e001")
        self.assertIn(("CV", 9494911), dm)
        self.assertEqual(dm[("CV", 9494911)]["old"], "0f85db000000")
        self.assertEqual(dm[("CV", 9494911)]["new"], "909090909090")
        self.assertIn(("CV", 7212768), dm)
        self.assertEqual(dm[("CV", 7212768)]["sym"], "_ZN12VehicleUtils19isSmartShiftAllowedEv")
        # 原版构建保持原有条目数且不跳过
        for gid in ("vent", "theater", "drivemodes", "otahide", "summon", "fsd"):
            g = tesla_groups.BY_ID[gid]
            self.assertEqual(len(car_patch._eff_patches(gid, "default")),
                             car_patch._total_for_build(g, "default"), gid)
            self.assertEqual(car_patch._skipped_entries(gid, "default"), [], gid)

    def test_phase12_rest_fsd_cn_adapted_sites_exact(self):
        def emap(gid):
            return {(p["var"], int(p["off"])): p
                    for p in car_patch._eff_patches(gid, "fsd-cn")}

        # 智能召唤：SSE 两处 1000.0f + Utils quit 调用点
        sm = emap("summon")
        self.assertEqual(
            (sm[("CG", 44353809)]["old"], sm[("CG", 44353809)]["new"]),
            ("0f57c06685c90f859b0100006683fa10f30f1143180f867afbffff",
             "c7431800007a446683fa10909090909090909090900f867afbffff"))
        self.assertEqual(
            (sm[("CG", 44353840)]["old"], sm[("CG", 44353840)]["new"]),
            ("0f57c06685c90f856c0100006683fa16f30f11431c0f8662fbffff",
             "c7431c00007a446683fa16909090909090909090900f8662fbffff"))
        self.assertEqual((sm[("CU", 4675737)]["old"], sm[("CU", 4675737)]["new"]),
                         ("e842eee3ff", "b801000000"))
        for k in (("CG", 44353809), ("CG", 44353840), ("CU", 4675737)):
            self.assertEqual(len(sm[k]["old"]), len(sm[k]["new"]), k)

        # 剧场 Boombox 9 处
        th = emap("theater")
        exp_th = {
            ("CG", 45055970): ("e8898861ff", "b801000000"),
            ("CG", 45056091): ("e8108861ff", "b801000000"),
            ("CG", 45056113): ("e8fa8761ff", "b801000000"),
            ("CG", 45056381): ("e8ee8661ff", "b801000000"),
            ("CG", 45057300): ("e8578361ff", "b801000000"),
            ("CG", 44923482): ("e8f18d63ff", "31c0909090"),
            ("CG", 44923962): ("e8118c63ff", "31c0909090"),
            ("CG", 44923970): ("7504", "eb2c"),
            ("CG", 45057565): ("e84e9361ff", "e82e9361ff"),
        }
        for k, (old, new) in exp_th.items():
            self.assertIn(k, th)
            self.assertEqual((th[k]["old"], th[k]["new"]), (old, new), k)

        # 加速模式 4 处 + TLSSC 国家批准（显式比较函数恒 true）+ USS site1 原厂字节修正
        dm = emap("drivemodes")
        exp_acc = {
            ("CG", 60524606): ("0f85bc000000", "909090909090"),
            ("CG", 60524678): ("e8559375fe", "e9c7020000"),
            ("CG", 60437074): ("be03000000", "be02000000"),
            ("CG", 60437136): ("400fb6f68d4602c3", "b8020000009090c3"),
            ("CG", 57850768): ("4154555348", "b001c39090"),
        }
        for k, (old, new) in exp_acc.items():
            self.assertIn(k, dm)
            self.assertEqual((dm[k]["old"], dm[k]["new"]), (old, new), k)
            self.assertEqual(len(old), len(new), k)
        self.assertEqual(dm[("CG", 57850768)]["sym"],
                         "_ZN12VehicleUtils26isStopsApprovedCountryCodeEv")
        self.assertEqual(dm[("CV", 9494911)]["old"], "0f85db000000")
        # 仍跳过条目的证据保留
        uss_sk = [x for x in car_patch._skipped_entries("drivemodes", "fsd-cn")
                  if "USS" in x["sub"]]
        self.assertEqual(len(uss_sk), 1)
        self.assertIn("RUBBERBAND_status", uss_sk[0]["reason"])
        self.assertIn("0xcb69e8", uss_sk[0]["reason"])
        vent_sk = car_patch._skipped_entries("vent", "fsd-cn")
        self.assertEqual(len(vent_sk), 1)
        self.assertIn("supportsVehicleIntro", vent_sk[0]["reason"])
        self.assertIn("strings", vent_sk[0]["reason"])

    def test_effective_entries_have_no_conflicting_overlaps(self):
        for prof in ("fsd-cn", "default"):
            allp = []
            sym_targets = {}
            for g in tesla_groups.GROUPS:
                for i, p in enumerate(car_patch._eff_patches(g["id"], prof)):
                    allp.append((g["id"], p))
                    if p.get("sym"):
                        sym_targets.setdefault((p["var"], p["sym"]), set()).add(
                            p["new"].lower())
                    self.assertIsNone(
                        car_patch._conflicting_other_entry(g["id"], p, prof),
                        (prof, g["id"], p))
            for k, news in sym_targets.items():
                self.assertEqual(len(news), 1, (prof, k, news))
            for a in range(len(allp)):
                for b in range(a + 1, len(allp)):
                    ga, pa = allp[a]
                    gb, pb = allp[b]
                    if pa["var"] != pb["var"]:
                        continue
                    a0, a1 = int(pa["off"]), int(pa["off"]) + len(pa["new"]) // 2
                    b0, b1 = int(pb["off"]), int(pb["off"]) + len(pb["new"]) // 2
                    if a0 < b1 and b0 < a1:
                        self.assertEqual(a0, b0, (prof, ga, gb, pa, pb))
                        self.assertEqual(pa["new"].lower(), pb["new"].lower(),
                                         (prof, ga, gb, pa, pb))
                        self.assertEqual((pa.get("sym")), (pb.get("sym")),
                                         (prof, ga, gb, pa, pb))

    def test_entry_conflict_detection_for_unequal_length_targets(self):
        # B1 回归：同符号 4B/5B/6B/14B 不同目标不能被当作共用，且必须识别为冲突/毒化
        a = {"var": "CG", "off": 100, "old": "4883ec08", "sym": "_Zfoo",
             "new": "b001c390"}
        b = {"var": "CG", "off": 100, "old": "488d6424f8", "sym": "_Zfoo",
             "new": "b001c39090"}
        c = {"var": "CG", "off": 100, "old": "4156534883ec", "sym": "_Zfoo",
             "new": "b801000000c3"}
        d = {"var": "CG", "off": 100, "old": "415455534883ec2064488b2c2528",
             "sym": "_Zfoo", "new": "b001c39090909090909090909090"}
        for x in (b, c, d):
            self.assertTrue(car_patch._entry_conflict(a, x), x)
            self.assertFalse(car_patch._entry_shared(a, x), x)
        self.assertTrue(car_patch._bytes_match_target("b001c390", "b001c39090"))
        self.assertTrue(car_patch._bytes_match_target("b801000000", "b801000000c3"))
        self.assertTrue(car_patch._bytes_match_target("b001c390909090",
                                                      "b001c39090909090909090909090"))
        # 同站点同目标仍视为共用
        a2 = dict(a, new="b001c39090", old="488d6424f8")
        self.assertTrue(car_patch._entry_shared(b, a2))

        fake_groups = [
            {"id": "a", "title": "a", "desc": "", "patches": [a]},
            {"id": "b", "title": "b", "desc": "", "patches": [b]},
            {"id": "c", "title": "c", "desc": "", "patches": [c]},
        ]
        with mock.patch.object(car_patch, "GROUPS", fake_groups), \
                mock.patch.object(car_patch, "BY_ID", {g["id"]: g for g in fake_groups}), \
                mock.patch.object(car_patch, "KINDS",
                                  {"a": "lib", "b": "lib", "c": "lib"}), \
                mock.patch.object(car_patch, "_layout", return_value={}):
            # 自身目标前缀 / 其它组冲突目标的完整字节或前缀都算毒化
            self.assertTrue(car_patch._hit_poisoned(b, {"old": "b001c390"}, gid="b"))
            self.assertTrue(car_patch._hit_poisoned(b, {"old": "b801000000"}, gid="b"))
            self.assertTrue(car_patch._hit_poisoned(b, {"old": "b801000000c3"}, gid="b"))
            self.assertFalse(car_patch._hit_poisoned(b, {"old": "488d6424f8"}, gid="b"))
            oid, q = car_patch._conflicting_other_entry("b", b)
            self.assertIn(oid, ("a", "c"))
            self.assertTrue(car_patch._entry_conflict(b, q))

    def test_apply_aborts_on_conflicting_targets_between_groups(self):
        fa = {"id": "vent", "title": "Vent", "desc": "", "patches": [
            {"sub": "x", "var": "CG", "off": 100, "old": "4883ec08",
             "sym": "_Zfoo", "new": "b001c390"}]}
        fb = {"id": "theater", "title": "Theater", "desc": "", "patches": [
            {"sub": "y", "var": "CG", "off": 100, "old": "4883ec08",
             "sym": "_Zfoo", "new": "b001c39090"}]}
        cmds = []

        def fake_ssh(cmd, timeout=90):
            cmds.append(cmd)
            return True, "ok\n", ""

        with mock.patch.object(car_patch, "GROUPS", [fa, fb]), \
                mock.patch.object(car_patch, "BY_ID",
                                  {"vent": fa, "theater": fb}), \
                mock.patch.object(car_patch, "KINDS",
                                  {"vent": "lib", "theater": "lib"}), \
                mock.patch.object(car_patch, "TITLES",
                                  {"vent": "Vent", "theater": "Theater"}), \
                mock.patch.object(car_patch, "DESCS", {"vent": "", "theater": ""}), \
                mock.patch.object(car_patch, "ALL_IDS", ["vent", "theater"]), \
                mock.patch.object(car_patch, "_PROFILE", "default"), \
                mock.patch.object(car_patch, "_layout", return_value={}), \
                mock.patch.object(car_patch, "_refresh_profile",
                                  side_effect=self._refresh_to("default")), \
                mock.patch.object(car_patch, "_probe",
                                  return_value=({"bt": {"theater_0": "4883ec08"}}, "")), \
                mock.patch.object(car_patch.mcu_mod, "xpin_off",
                                  return_value=(True, "ok", [])), \
                mock.patch.object(car_patch, "ssh_ok", side_effect=fake_ssh), \
                mock.patch.object(car_patch, "_note_group"):
            res = car_patch.apply_lib("theater")
        self.assertFalse(res["ok"], res)
        self.assertIn("冲突", res["msg"])
        self.assertFalse(any("dd of=" in c for c in cmds), cmds)

    def test_known_old_recovery_for_conflicting_same_symbol_entries(self):
        # 同符号不同目标长度时仍能从另一组已知条目找回原厂 old，防止缓存毒化
        a = {"var": "CG", "off": 100, "old": "488d6424f8", "sym": "_Zfoo",
             "new": "b001c390"}
        b = {"var": "CG", "off": 100, "old": "488d6424f8", "sym": "_Zfoo",
             "new": "b001c39090"}
        fake_groups = [
            {"id": "a", "title": "a", "desc": "", "patches": [a]},
            {"id": "b", "title": "b", "desc": "", "patches": [b]},
        ]
        lay = {"a": {"sz": {"CG": "1"}, "n": 1,
                     "map": {car_patch._pkey(a): {"off": 100, "old": "488d6424f8"}}}}
        with mock.patch.object(car_patch, "GROUPS", fake_groups), \
                mock.patch.object(car_patch, "BY_ID", {g["id"]: g for g in fake_groups}), \
                mock.patch.object(car_patch, "KINDS",
                                  {"a": "lib", "b": "lib"}), \
                mock.patch.object(car_patch, "_layout", return_value={}):
            rec = car_patch._known_old_for("b", lay, "CG", 100, "b001c39090",
                                           10, "default", sym="_Zfoo")
        self.assertEqual(rec, "488d6424f8")

    def test_sym_and_offset_consistency(self):
        for prof in ("fsd-cn", "default"):
            sym_positions = {}
            for g in tesla_groups.GROUPS:
                gid = g["id"]
                gvars = set(car_patch._group_vars(gid))
                within_off, within_sym = {}, {}
                for p in car_patch._eff_patches(gid, prof):
                    self.assertIn(p["var"], gvars, (prof, gid, p))
                    koff = (p["var"], int(p["off"]))
                    self.assertNotIn(koff, within_off, (prof, gid, p))
                    within_off[koff] = p
                    if p.get("sym"):
                        ksym = (p["var"], p["sym"])
                        # 同组内不允许同 (var, sym) 出现两处不同偏移（B1）
                        self.assertNotIn(ksym, within_sym, (prof, gid, p, within_sym.get(ksym)))
                        within_sym[ksym] = p
                        prev = sym_positions.get(ksym)
                        cur = (int(p["off"]), p["old"].lower(), p["new"].lower())
                        if prev is None:
                            sym_positions[ksym] = cur
                        elif prof == "fsd-cn":
                            # fsd-cn 下跨组同 (var, sym) 必须落在同一偏移且字节一致
                            # （原版构建的 extras/media 为 fsd-cn 布局条目，靠符号重定位适配，不在此列）
                            self.assertEqual(cur, prev, (prof, gid, ksym, p))

    def test_theater_base_bytes_preserved_and_fsd_cn_five_bytes(self):
        t = tesla_groups.BY_ID["theater"]["patches"]
        self.assertEqual((t[0]["off"], t[0]["old"], t[0]["new"]),
                         (47288112, "415455534883ec2064488b2c2528",
                          "b001c39090909090909090909090"))
        self.assertEqual((t[1]["off"], t[1]["old"], t[1]["new"]),
                         (53530928, "4156534883ec", "b801000000c3"))
        self.assertEqual((t[2]["off"], t[2]["old"], t[2]["new"]),
                         (63853440, "4156534883ec", "b001c3909090"))
        ed = car_patch._eff_patches("theater", "default")[:3]
        self.assertEqual([x["new"] for x in ed], [t[0]["new"], t[1]["new"], t[2]["new"]])
        ef = car_patch._eff_patches("theater", "fsd-cn")[:3]
        self.assertEqual(
            [(x["var"], x["off"], x["old"], x["new"], x["sym"]) for x in ef],
            [("CG", 44200640, "5389f3e858", "b001c39090",
              "_ZN14TheaterManager14theaterAllowedEi"),
             ("CG", 49444928, "415653488d", "b001c39090",
              "_ZN12VideoManager28allowVideoPlaybackInAllGearsEv"),
             ("CG", 57838912, "415653488d", "b001c39090",
              "_ZN12VehicleUtils27fullscreenAppsInGearAllowedEv")])
        for x in ef:
            self.assertEqual(len(x["new"]) // 2, 5)

    def test_file_sizes_falls_back_to_original_when_copy_missing(self):
        cmds = []

        def fake_ssh(cmd, timeout=90):
            cmds.append(cmd)
            return True, "CG 79864856\n", ""

        with mock.patch.object(car_patch, "ssh_ok", side_effect=fake_ssh):
            sz = car_patch._file_sizes(["CG"])
        self.assertEqual(sz, {"CG": "79864856"})
        self.assertIn(car_patch.FILES["CG"]["copy"], cmds[0])
        self.assertIn(car_patch.FILES["CG"]["path"], cmds[0])
        self.assertIn("||", cmds[0])
        with mock.patch.object(car_patch, "_file_sizes", return_value={"CG": "79864856"}):
            self.assertEqual(car_patch._refresh_profile(["CG"]), "fsd-cn")

    def test_probe_detects_profile_from_og_and_reprobes(self):
        calls = []
        eff_f = car_patch._eff_patches("otahide", "fsd-cn")

        def fake_ssh(cmd, timeout=90):
            calls.append(cmd)
            body = ["echo __B__", "SZ CG ", "OG CG 79864856", "MT CG ", "XP NA"]
            if len(calls) > 1:
                for i, p in enumerate(eff_f):
                    body.append("BT otahide %d %s" % (i, p["old"]))
            body.append("echo __E__")
            return True, "\n".join(body) + "\n", ""

        car_patch._PROFILE = "default"
        with mock.patch.object(car_patch, "ssh_ok", side_effect=fake_ssh), \
                mock.patch.object(car_patch, "_layout", return_value={}):
            d, err = car_patch._probe(["otahide"])
        self.assertEqual(err, "")
        self.assertEqual(len(calls), 2)
        self.assertIn("40052272", calls[0])   # 第一次按旧 default profile 生成的默认偏移
        self.assertIn("37540960", calls[1])   # 识别到 fsd-cn 后按符号表偏移重探
        self.assertEqual(car_patch._PROFILE, "fsd-cn")
        self.assertEqual(d["bt"]["otahide_0"], eff_f[0]["old"])

    def test_status_without_copy_recognizes_fsd_cn(self):
        cmds = []
        eff_f = car_patch._eff_patches("summon", "fsd-cn")

        def fake_ssh(cmd, timeout=90):
            cmds.append(cmd)
            if "echo __B__" in cmd:
                body = ["echo __B__", "OG CG 79864856", "OG CU 5391480",
                        "SZ CG ", "SZ CU ", "MT CG ", "MT CU ", "XP NA", "echo __E__"]
                for i, p in enumerate(eff_f):
                    body.insert(-1, "BT summon %d %s" % (i, p["old"]))
                return True, "\n".join(body) + "\n", ""
            if "stat -c %s" in cmd:
                return True, "CG 79864856\nCU 5391480\n", ""
            return True, "ok\n", ""

        with mock.patch.object(car_patch, "tunnel_up", return_value=True), \
                mock.patch.object(car_patch, "ssh_ok", side_effect=fake_ssh), \
                mock.patch.object(car_patch, "_layout", return_value={}):
            st = car_patch.status(["summon"])
        self.assertTrue(st["ok"], st)
        self.assertEqual(car_patch._PROFILE, "fsd-cn")
        g = st["groups"]["summon"]
        self.assertEqual(g["state"], "off")
        self.assertEqual(g["patches"], 3)
        self.assertEqual(g["total_patches"], 3)
        self.assertIsNone(g.get("skipped"))
        # 无副本时也命中原厂库尺寸（回退 stat 原路径）
        self.assertTrue(any(car_patch.FILES["CG"]["path"] in c for c in cmds))

    def test_apply_lib_all_skipped_returns_before_copy_and_xpin(self):
        with mock.patch.object(car_patch, "_refresh_profile", return_value="fsd-cn"), \
                mock.patch.object(car_patch, "_eff_patches", return_value=[]), \
                mock.patch.object(car_patch, "_skipped_entries",
                                  return_value=[{"sub": "x", "reason": "r"}]), \
                mock.patch.object(car_patch, "_layout", return_value={}), \
                mock.patch.object(car_patch, "ssh_ok") as ms, \
                mock.patch.object(car_patch.mcu_mod, "xpin_off") as mx:
            res = car_patch.apply_lib("summon")
        self.assertFalse(res["ok"])
        self.assertTrue(res.get("all_skipped"))
        self.assertEqual(len(res.get("skipped") or []), 1)
        ms.assert_not_called()
        mx.assert_not_called()

    def test_lib_patches_in_use_refreshes_profile_before_probe(self):
        order = []

        def fake_refresh(vars_):
            order.append(("refresh", list(vars_)))
            car_patch._PROFILE = "fsd-cn"
            return "fsd-cn"

        def fake_probe(ids, profile=None):
            order.append(("probe", car_patch._PROFILE))
            bt = {}
            for gid in ids:
                for i, p in enumerate(car_patch._eff_patches(gid)):
                    bt["%s_%d" % (gid, i)] = (p["new"].lower()
                                              if (gid == "vent" and i == 0)
                                              else p["old"].lower())
            return {"bt": bt}, ""

        car_patch._PROFILE = "default"
        with mock.patch.object(car_patch, "_refresh_profile", side_effect=fake_refresh), \
                mock.patch.object(car_patch, "_probe", side_effect=fake_probe), \
                mock.patch.object(car_patch, "_layout", return_value={}):
            inuse = mcu_mod._lib_patches_in_use("CG")
        self.assertTrue(inuse)
        self.assertEqual(order[0][0], "refresh")
        self.assertEqual(order[1], ("probe", "fsd-cn"))

    def test_reloc_if_unknown_triggers_for_per_build_syms(self):
        self.assertEqual(tesla_groups.BY_ID["otahide"]["patches"][0].get("sym"),
                         "_ZN20SoftwareInstallPopup9canUpdateEv")
        for gid, sz in (("drivemodes", {"CG": "79864856", "CV": "13733768"}),
                        ("otahide", {"CG": "79864856"})):
            eff = car_patch._eff_patches(gid, "fsd-cn")
            self.assertTrue(any(p.get("sym") for p in eff), gid)
            d = {"bt": {"%s_%d" % (gid, i): "" for i in range(len(eff))}, "sz": sz}
            with mock.patch.object(car_patch, "_layout", return_value={}), \
                    mock.patch.object(car_patch, "_ensure_layout", return_value=(1, [])) as me, \
                    mock.patch.object(car_patch, "_probe", return_value=(d, "")):
                _d, notes = car_patch._reloc_if_unknown([gid], d)
            self.assertTrue(me.called, gid)
            self.assertEqual(me.call_args.args[0], gid)
            self.assertTrue(notes)

    def test_apply_lib_relocation_uses_effective_syms(self):
        for gid in ("drivemodes", "otahide"):
            eff = car_patch._eff_patches(gid, "fsd-cn")
            bad = {"bt": {"%s_%d" % (gid, i): "deadbeef" for i in range(len(eff))}}
            with mock.patch.object(car_patch, "_refresh_profile", return_value="fsd-cn"), \
                    mock.patch.object(car_patch, "_layout", return_value={}), \
                    mock.patch.object(car_patch, "_probe", return_value=(bad, "")), \
                    mock.patch.object(car_patch, "_ensure_layout", return_value=(0, ["x"])) as me, \
                    mock.patch.object(car_patch, "ssh_ok", return_value=(True, "ok", "")), \
                    mock.patch.object(car_patch.mcu_mod, "xpin_off", return_value=(True, "ok", [])):
                res = car_patch.apply_lib(gid)
            self.assertTrue(me.called, gid)
            self.assertFalse(res["ok"], gid)
            self.assertTrue(any("按 .dynsym 重定位" in s["step"] for s in res["steps"]), (gid, res))

    @staticmethod
    def _refresh_to(profile):
        def f(_vars=None):
            car_patch._PROFILE = profile
            return profile
        return f

    def _revert_ctx(self, dev):
        return [
            mock.patch.object(car_patch, "_layout", return_value={}),
            mock.patch.object(car_patch, "_probe", side_effect=dev.probe),
            mock.patch.object(car_patch, "ssh_ok", side_effect=dev.ssh),
            mock.patch.object(car_patch, "_enabled_groups_state", side_effect=dev.state),
            mock.patch.object(car_patch, "_refresh_profile",
                              side_effect=self._refresh_to(dev.profile)),
            mock.patch.object(car_patch.mcu_mod, "gui_guard_active", return_value=False),
            mock.patch.object(car_patch.mcu_mod, "webcam_full_active", return_value=False),
            mock.patch.object(car_patch.mcu_mod, "_umount_all", side_effect=dev.umount),
            mock.patch.object(car_patch, "_note_group", side_effect=dev.note),
        ]

    def _lib_ctx(self, dev):
        return self._revert_ctx(dev) + [
            mock.patch.object(car_patch.mcu_mod, "xpin_off", return_value=(True, "ok", [])),
        ]

    def _with_ctx(self, ctxs, fn):
        from contextlib import ExitStack
        with ExitStack() as stack:
            for c in ctxs:
                stack.enter_context(c)
            return fn()

    def test_single_group_revert_unmounts_and_cleans_copy(self):
        for gid in ("vent", "theater", "drivemodes", "otahide", "fsd", "summon"):
            dev = _FakeLibDevice(applied=[gid])
            res = self._with_ctx(self._revert_ctx(dev), lambda: car_patch.revert_lib(gid))
            self.assertTrue(res["ok"], (gid, res))
            eff = car_patch._eff_patches(gid, "fsd-cn")
            for p in eff:
                self.assertEqual(dev.overlay[(p["var"], int(p["off"]))],
                                 p["old"].lower(), (gid, p))
            vars_ = car_patch._group_vars(gid)
            self.assertEqual(sorted(dev.umount_calls),
                             sorted(car_patch.FILES[v]["path"] for v in vars_), gid)
            for v in vars_:
                self.assertTrue(any(("rm -f %s" % car_patch.FILES[v]["copy"]) in c
                                    for c in dev.cmds), (gid, v))
            self.assertNotIn(gid, dev.enabled)

    def test_theater_otahide_dual_enable_reverts_cleanly(self):
        dev = _FakeLibDevice()
        ctx1 = self._lib_ctx(dev)
        a1 = self._with_ctx(ctx1, lambda: car_patch.apply_lib("theater"))
        self.assertTrue(a1["ok"], a1)
        ctx2 = self._lib_ctx(dev)
        a2 = self._with_ctx(ctx2, lambda: car_patch.apply_lib("otahide"))
        self.assertTrue(a2["ok"], a2)
        r1 = self._with_ctx(self._revert_ctx(dev), lambda: car_patch.revert_lib("theater"))
        self.assertTrue(r1["ok"], r1)
        for p in car_patch._eff_patches("theater", "fsd-cn"):
            self.assertEqual(dev.overlay[(p["var"], int(p["off"]))], p["old"].lower())
        self.assertEqual(dev.umount_calls, [])
        for p in car_patch._eff_patches("otahide", "fsd-cn"):
            self.assertEqual(dev.overlay[(p["var"], int(p["off"]))], p["new"].lower())
        r2 = self._with_ctx(self._revert_ctx(dev), lambda: car_patch.revert_lib("otahide"))
        self.assertTrue(r2["ok"], r2)
        for gid in ("theater", "otahide"):
            for p in car_patch._eff_patches(gid, "fsd-cn"):
                self.assertEqual(dev.overlay[(p["var"], int(p["off"]))],
                                 p["old"].lower(), (gid, p))
        self.assertEqual(dev.umount_calls, [car_patch.FILES["CG"]["path"]])
        self.assertTrue(any(("rm -f %s" % car_patch.FILES["CG"]["copy"]) in c
                            for c in dev.cmds))

    def test_apply_then_revert_roundtrip_fsd_cn_groups(self):
        for gid in ("vent", "theater", "drivemodes", "otahide", "fsd", "summon"):
            dev = _FakeLibDevice()
            res = self._with_ctx(self._lib_ctx(dev), lambda: car_patch.apply_lib(gid))
            self.assertTrue(res["ok"], (gid, res))
            eff = car_patch._eff_patches(gid, "fsd-cn")
            for p in eff:
                self.assertEqual(dev.overlay[(p["var"], int(p["off"]))],
                                 p["new"].lower(), (gid, p))
            self.assertIn(gid, dev.enabled)
            rev = self._with_ctx(self._revert_ctx(dev), lambda: car_patch.revert_lib(gid))
            self.assertTrue(rev["ok"], (gid, rev))
            for p in eff:
                self.assertEqual(dev.overlay[(p["var"], int(p["off"]))],
                                 p["old"].lower(), (gid, p))
            self.assertNotIn(gid, dev.enabled)
            self.assertTrue(dev.umount_calls, gid)

    def _assert_group_pair_matrix(self, profile):
        groups = ["vent", "theater", "drivemodes", "otahide", "fsd", "summon"]
        for g1 in groups:
            for g2 in groups:
                if g1 == g2:
                    continue
                dev = _FakeLibDevice(profile=profile)
                a1 = self._with_ctx(self._lib_ctx(dev), lambda: car_patch.apply_lib(g1))
                self.assertTrue(a1["ok"], (profile, g1, g2, a1))
                a2 = self._with_ctx(self._lib_ctx(dev), lambda: car_patch.apply_lib(g2))
                self.assertTrue(a2["ok"], (profile, g1, g2, a2))
                r1 = self._with_ctx(self._revert_ctx(dev), lambda: car_patch.revert_lib(g1))
                self.assertTrue(r1["ok"], (profile, g1, g2, r1))
                r2 = self._with_ctx(self._revert_ctx(dev), lambda: car_patch.revert_lib(g2))
                self.assertTrue(r2["ok"], (profile, g1, g2, r2))
                for gid in (g1, g2):
                    for p in car_patch._eff_patches(gid, profile):
                        self.assertEqual(dev.overlay[(p["var"], int(p["off"]))],
                                         p["old"].lower(), (profile, g1, g2, gid, p))
                self.assertEqual(dev.enabled, set(), (profile, g1, g2))
                vars_ = sorted(set(car_patch._group_vars(g1, profile))
                               | set(car_patch._group_vars(g2, profile)))
                self.assertEqual(sorted(set(dev.umount_calls)),
                                 sorted(car_patch.FILES[v]["path"] for v in vars_),
                                 (profile, g1, g2))
                for v in vars_:
                    self.assertTrue(any(("rm -f %s" % car_patch.FILES[v]["copy"]) in c
                                        for c in dev.cmds), (profile, g1, g2, v))

    def test_all_group_pairs_apply_revert_no_deadlock(self):
        self._assert_group_pair_matrix("fsd-cn")

    def test_all_group_pairs_apply_revert_default_build(self):
        # B1 回归：原版（非 fsd-cn）构建全组两两组合 apply/revert，不能被异长冲突破坏
        self._assert_group_pair_matrix("default")

    def test_skipped_summary_dedups_repeated_subs(self):
        items = [{"sub": "Boombox", "reason": "r"}, {"sub": "Boombox", "reason": "r"},
                 {"sub": "Other", "reason": "s"}]
        self.assertEqual(car_patch._skipped_summary(items, with_reason=True, limit=300),
                         "Boombox ×2（r）；Other（s）")
        self.assertEqual(car_patch._skipped_summary(items), "Boombox ×2；Other")
        st = car_patch._skipped_entries("vent", "fsd-cn")
        self.assertEqual(len(st), 1)
        summary = car_patch._skipped_summary(st)
        self.assertEqual(summary.count("supportsVehicleIntro"), 1)

    def test_ui_copy_and_platform_parity(self):
        with open(os.path.join(MAC_DIR, "app", "RootSSH", "main.swift"), encoding="utf-8") as f:
            sw = f.read()
        self.assertIn('junc_supported', sw)
        self.assertIn("本构建跳过", sw)
        self.assertIn("本构建无此键", sw)
        self.assertIn("六组共用", sw)
        self.assertIn('.disabled(!(srFlags["junc_supported"] as? Bool ?? true))', sw)
        self.assertNotIn("当前构建（fsd-cn）不支持路口鸟瞰", sw)
        self.assertIn('g["skipped"]', sw)
        self.assertIn("×\\(n)", sw)
        with open(os.path.join(ROOT, "win", "PageMcu.cs"), encoding="utf-8") as f:
            cs = f.read()
        self.assertIn("junc_supported", cs)
        self.assertIn("路口鸟瞰（本构建跳过）", cs)
        self.assertIn("六组共用", cs)
        self.assertIn('TryGetValue("junc_supported", out var js) || js', cs)
        self.assertNotIn("当前构建（fsd-cn）不支持路口鸟瞰", cs)
        self.assertNotIn("八组", cs)
        self.assertNotIn("八组", sw)
        self.assertIn("PreferredHeight", cs)
        self.assertIn('TryGetProperty("skipped"', cs)
        self.assertIn('s + " ×"', cs)
        for gid in car_patch.ALL_IDS:
            self.assertIn(car_patch.TITLES[gid], cs, gid)
            self.assertIn(car_patch.DESCS[gid], cs, gid)
        with open(os.path.join(ROOT, "win", "PageConfig.cs"), encoding="utf-8") as f:
            pc = f.read()
        self.assertIn("live_missing", pc)
        self.assertIn("本构建无此键", pc)
        self.assertIn("车机是否有此键", pc)
        self.assertIn("offlineMode", pc)
        self.assertIn('(offlineMode ? "-" : "是")', pc)
        # 除 car_config 平台差异外共享 Python 文件逐字节一致
        for fn in ("tesla_groups.py", "car_patch.py", "mcu_mod.py", "qtcarserver.py", "restore.py"):
            with open(os.path.join(MAC_DIR, fn), "rb") as f:
                a = f.read()
            with open(os.path.join(WIN_DIR, fn), "rb") as f:
                b = f.read()
            self.assertEqual(a, b, fn)


class TestRestoreSkipped(unittest.TestCase):
    def test_restore_treats_all_skipped_group_as_warning_not_failure(self):
        import restore
        calls = []

        def fake_apply(gid, **kw):
            calls.append(gid)
            if gid == "summon":
                return {"ok": False, "all_skipped": True,
                        "msg": "本构建下本组没有可应用的补丁条目（全部安全跳过），已中止"}
            return {"ok": True, "msg": "已启用 theater", "steps": [],
                    "skipped": [{"sub": "重复项", "reason": "r"},
                                {"sub": "重复项", "reason": "r"}]}

        with mock.patch.object(restore.trs_state, "get",
                               return_value={"groups": ["summon", "theater"]}), \
                mock.patch.object(restore.mcu_mod, "tunnel_up", return_value=True), \
                mock.patch.object(restore.car_patch, "apply_lib", side_effect=fake_apply):
            res = restore.restore()
        self.assertTrue(res["ok"], res)
        self.assertEqual(calls, ["summon", "theater"])
        self.assertTrue(any("安全跳过" in w for w in res["warnings"]))
        self.assertTrue(any("重复项 ×2" in w for w in res["warnings"]))
        summon_step = [s for s in res["steps"] if "禁用后台服务" in s["step"] or "召唤" in s["step"]]
        self.assertTrue(summon_step and summon_step[0]["ok"])


if __name__ == "__main__":
    unittest.main()
