#!/usr/bin/env python3
"""远程哨兵录像回放（mcu-mods）后端。

根因：QtCarServer 里 hasMobileDashcamViewer() / mobileDashcamViewerEnabled()
硬编码「国家码 CN → 返回 false」，车机于是不上报 mobile_dashcam_viewer_*，
中国区 App 就不显示「行车记录仪查看器」入口。

做法：patch 三处字节 → bind-mount 覆盖 → 重启 qtcar-carserver → 建标志文件。
另有 libQtCarGUI 守卫：GUI 里还有一份 mobileDashcamViewerEnabled()，
DashCamManager::remoteFeaturesChanged() 判它 false 时会 clearSentinel 把
/tmp/dashcam/remote_dashcam_enabled 删掉（标志文件过一会儿就变灰）。
所以同一个副本（/home/tesla/car-menu/libGUI.patch）上再给 GUI 的两个函数入口打
「恒 true」，GUI 改走 writeSentinel 只写不删。
全部在反向 SSH 隧道上执行，车机重启后失效需重跑（配置开关 sdv 持久）。

子命令：
  --status              车机侧现状（补丁/mount/xpin/标志文件/开关）
  --apply               一键启用
  --revert              回滚
  --locate --bin PATH   本地二进制定位偏移（跨固件版本）
"""
import os
import sys
import json
import base64
import struct
import subprocess
import tempfile
import argparse
from datetime import datetime

ROOT = os.path.dirname(os.path.abspath(__file__))
SSH_KEY = os.path.join(ROOT, "ssh", "id_tesla")
SSH_PORT = "2200"
TARGET = "root@127.0.0.1"

# Windows 的 OpenSSH 没有 /dev/null，用 NUL
KNOWN_HOSTS = "NUL" if os.name == "nt" else "/dev/null"


def _ssh_exe():
    """Windows 自带 OpenSSH 在 System32\\OpenSSH；macOS/Linux 直接用 PATH 里的 ssh。"""
    if os.name == "nt":
        p = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"),
                         "System32", "OpenSSH", "ssh.exe")
        if os.path.exists(p):
            return p
    return "ssh"


def _scp_exe():
    if os.name == "nt":
        p = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"),
                         "System32", "OpenSSH", "scp.exe")
        if os.path.exists(p):
            return p
    return "scp"

BINPATH = "/usr/tesla/UI/bin/QtCarServer"
PATCHED = "/tmp/QtCarServer.patched"
XPIN = "/sys/kernel/security/xpin/enforce"
FLAG = "/tmp/dashcam/remote_dashcam_enabled"
SVC = "qtcar-carserver"

# 2026.26.200.11 实测偏移；换固件先用 --locate 重新定位再改这里
DEFAULT_PATCHES = [
    {"id": 1, "what": "hasMobileDashcamViewer 的 CN 判断",
     "offset": 0xC183F7, "old": "75", "new": "eb"},
    {"id": 2, "what": "mobileDashcamViewerEnabled 的 CN 判断",
     "offset": 0xC1852C, "old": "75", "new": "eb"},
    {"id": 3, "what": "mobileDashcamViewerEnabled 入口",
     "offset": 0xC184F0, "old": "5553488d35c7", "new": "b801000000c3"},
]

# GUI 守卫：libQtCarGUI 里有第三份 VehicleUtils::hasMobileDashcamViewer /
# mobileDashcamViewerEnabled（和 QtCarServer 里那份同源码、不同编译产物）。
# DashCamManager::remoteFeaturesChanged() 判它 false 时调 clearSentinel()
# 把 /tmp/dashcam/remote_dashcam_enabled 删掉 —— 标志文件过一会儿就变灰。
# 同一份共享副本 /home/tesla/car-menu/libGUI.patch（与 B 区库补丁组共用）上再打两处
# 恒 true，让 GUI 走 writeSentinel 只写不删。
GUI_LIB = "/usr/tesla/UI/lib/libQtCarGUI.so.1.0.0"
GUI_COPY = "/home/tesla/car-menu/libGUI.patch"
GUI_SVC = "qtcar"
GUI_GUARD = "/home/tesla/car-menu/gui_guard.json"   # 守卫状态（偏移/原字节），跟副本放一起（重启后仍可用于还原）
SYM_GUI_HAS = "_ZN12VehicleUtils22hasMobileDashcamViewerEv"
SYM_GUI_EN = "_ZN12VehicleUtils26mobileDashcamViewerEnabledEv"
SYM_GUI_WS = "_ZN12WebcamSwitch12updateSwitchEv"   # 实时画面：premium 门控把开关禁用/清零
SYM_BIN_WEBCAM = "_ZN12VehicleUtils16hasWebcamFeatureEv"   # QtCarServer 上报 webcam_supported
GUI_ENTRY_NEW = "b801000000c3"   # mov eax,1; ret

# 实时画面（Live Camera / 哨兵实时查看）另两件事：
#   1) hermes-livestream 的 run 里有 `is-factory-gated` 门控（eom fuse 未烧的车会被挡下，
#      服务直接 exit → 云端推流指令没人接）。把那段 if...fi 去掉，bind-mount 覆盖 run 再 sv up。
#   2) GUI_mobileCameraAccessEnabled 这个 DataValue 得是 true（WebcamSwitch 打开的那个开关）。
HERMES_SVC = "hermes-livestream"
HERMES_RUN = "/etc/sv/hermes-livestream/run"
HL_ORIG = "/tmp/hl_run.orig"
HL_PATCHED = "/tmp/hl_run.patched"
CAM_DV = "GUI_mobileCameraAccessEnabled"

# ── 摄像头全能力放开（参考 ZZctines/tesla-infoz-webcam-unlock）──
# 三个库各有一份独立的摄像头能力判定，互不共用：
#   QtCarServer  = 手机请求放行（WebcamCommandHandler::checkWebcamAllowed）
#   libQtCarGUI  = 车机界面开关/文案/哨兵预览
#   libQtCarVAPI = 上报给手机的能力值（webcam_supported 等）——只改前两个，手机端仍显示「车辆禁用了远程摄像头访问」
# 全部按「符号名」动态定位（别的固件也能用，不写死偏移）。入口恒真：
#   b0 01 c3 90 90 = mov al,1; ret; nop;nop
#   b0 00 c3 90 90 = mov al,0; ret; nop;nop（webcamInteriorOnlyMode 必须 false，否则退化成「只准看车内」）
VAPI_LIB = "/usr/tesla/UI/lib/libQtCarVAPI.so.1.0.0"
VAPI_COPY = "/home/tesla/car-menu/libVAPI.patch"
VAPI_SVC = "qtcar-vehicle"
FLAG_PHOTO = "/tmp/dashcam/remote_photobooth_enabled"
ENTRY_TRUE5 = "b001c39090"
ENTRY_FALSE5 = "b000c39090"

# QtCarServer 的遥测录像回放三处（A 区一键启用），按符号名定位：
QCS_SYMS = [
    ("hasMobileDashcamViewer", "_ZN12VehicleUtils22hasMobileDashcamViewerEv"),
    ("mobileDashcamViewerEnabled", "_ZN12VehicleUtils26mobileDashcamViewerEnabledEv"),
    ("hasWebcamFeature", "_ZN12VehicleUtils16hasWebcamFeatureEv"),
]
# 全能力放开：三库共有的 10 个 VehicleUtils::* 布尔能力函数（入口恒真）
WEBCAM_SYMS = [
    ("hasWebcamCapabilities", "_ZN12VehicleUtils21hasWebcamCapabilitiesEv"),
    ("hasWebcamFeature", "_ZN12VehicleUtils16hasWebcamFeatureEv"),
    ("hasMobileDashcamViewer", "_ZN12VehicleUtils22hasMobileDashcamViewerEv"),
    ("mobileDashcamViewerEnabled", "_ZN12VehicleUtils26mobileDashcamViewerEnabledEv"),
    ("webcamSupportsSummon", "_ZN12VehicleUtils20webcamSupportsSummonEv"),
    ("hasSentryPreviewsFeature", "_ZN12VehicleUtils24hasSentryPreviewsFeatureEv"),
    ("hasSentryPreviewsEnabled", "_ZN12VehicleUtils24hasSentryPreviewsEnabledEv"),
    ("webcamSupportsSelfie", "_ZN12VehicleUtils20webcamSupportsSelfieEv"),
    ("isCabinCameraEnabled", "_ZN12VehicleUtils20isCabinCameraEnabledEv"),
    ("remotePhotoboothEnabled", "_ZN12VehicleUtils23remotePhotoboothEnabledEv"),
]
# 仅 GUI 有的设置页可用性判断
GUI_EXTRA_SYMS = [("WebCamSettings::isAvailable", "_ZN14WebCamSettings11isAvailableEv")]


def emit(o):
    print(json.dumps(o, ensure_ascii=False))


def note_state(key, on=True):
    """记录「已启用过的模块」，供车机重启后 restore.py 一键重放。失败不挡主流程。"""
    try:
        import trs_state
        trs_state.set_flag(key, on)
    except Exception:
        pass


def _state_flag(key):
    """读 trs_state 里某个模块是否已启用（读不到按 False）。"""
    try:
        import trs_state
        return bool(trs_state.get().get(key))
    except Exception:
        return False


# 非交互 SSH 的 PATH 是 /bin:/sbin:/usr/bin:/usr/sbin，不含 /usr/local/bin ——
# 直接 `sdv` / `lv` / `ldvs` 会 command not found（2026.26.200.11 fsd-cn 实测）。
# 给每条 ssh 命令前置 PATH 修正，所有模块（mcu/car_patch/eap/restore）都受益。
_PATH_PREFIX = "export PATH=/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin:$PATH; "


def ssh(cmd, timeout=90):
    args = [_ssh_exe(), "-i", SSH_KEY, "-p", SSH_PORT,
            "-o", "StrictHostKeyChecking=no", "-o", "UserKnownHostsFile=" + KNOWN_HOSTS,
            "-o", "ConnectTimeout=8", "-o", "BatchMode=yes",
            TARGET, _PATH_PREFIX + cmd]
    try:
        p = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
        return p.returncode, p.stdout, p.stderr
    except subprocess.TimeoutExpired:
        return 124, "", "timeout %ss" % timeout
    except Exception as e:
        return 1, "", str(e)


def ssh_ok(cmd, timeout=90):
    """执行并要求返回码 0，返回 (ok, out, err)。"""
    rc, o, e = ssh(cmd, timeout)
    return rc == 0, o, (e.strip() or "rc=%d" % rc)


def tunnel_up():
    ok, o, _ = ssh_ok("echo __TRS_OK__", timeout=10)
    return ok and "__TRS_OK__" in o


def xpin_off():
    """关 xpin；没有 xpin 模块（/sys/kernel/security/xpin/enforce 不存在，
    如 2026.26.200.11 fsd-cn）时直接算成功（无 xpin 也能正常 bind-mount）。
    返回 (ok, detail, skipped)。"""
    ok, o, e = ssh_ok(
        "if [ -e %s ]; then echo 0 > %s && cat %s; else echo __NO_XPIN__; fi"
        % (XPIN, XPIN, XPIN), timeout=20)
    if not ok:
        return False, (e or "").strip(), False
    if "__NO_XPIN__" in (o or ""):
        return True, "无 xpin 模块，跳过（SKIP_NO_XPIN）", True
    return True, (o or "").strip(), False


def xpin_on():
    """回滚时恢复 xpin；没有模块就跳过（不报错）。"""
    ok, o, e = ssh_ok(
        "if [ -e %s ]; then echo 1 > %s; cat %s; else echo __NO_XPIN__; fi"
        % (XPIN, XPIN, XPIN), timeout=20)
    return ok, (o or e).strip()


def hexdd(offset, hexbytes):
    """在车机侧用 dd 写字节，偏移为十进制文件偏移。"""
    esc = "".join("\\x" + hexbytes[i:i + 2] for i in range(0, len(hexbytes), 2))
    return "printf '%s' | dd of=%s bs=1 seek=%d conv=notrunc 2>/dev/null" % (esc, PATCHED, offset)


def hexdd_at(path, offset, hexbytes):
    """同 hexdd，但写到指定文件（GUI 副本用）。"""
    esc = "".join("\\x" + hexbytes[i:i + 2] for i in range(0, len(hexbytes), 2))
    return "printf '%s' | dd of=%s bs=1 seek=%d conv=notrunc 2>/dev/null" % (esc, path, offset)


# ---------------------------------------------------------------- GUI 守卫
#
# 为什么还要改 GUI：GUI 里也有第三份 VehicleUtils::mobileDashcamViewerEnabled()，
# DashCamManager::remoteFeaturesChanged() 拿到 false 时会 clearSentinel() 把
# /tmp/dashcam/remote_dashcam_enabled 删掉（true 走 writeSentinel 只写不删）。
# 只 patch QtCarServer 的话，过一会儿 GUI 收到某个信号就把它删了 —— 标志文件变灰。
#
# 车机上没有 readelf/python，只能用 dd/od/grep/awk/fold 在车机侧按符号名现算：
#   1. 读 ELF 头 / 段表 / 节表（几条 dd|base64）
#   2. grep -aboF 找 mangled 符号名在 .dynstr 里的偏移 → st_name
#   3. od|tr|fold 把 .dynsym 每 24 字节一条排成 48 hex 一行，awk 找首字段 == st_name
#   4. 该记录里的 st_value 经 PT_LOAD 换算成文件偏移 → 函数入口
#   5. hasMobileDashcamViewer：函数体里 `cmp …, 0x434e` 紧跟的 jcc 改成 jmp（同上游 r211）
#      mobileDashcamViewerEnabled：入口 6 字节 → b801000000c3（mov eax,1; ret）

def _rd(path, off, n, timeout=90):
    """读车机上 path 的 [off, off+n) 字节（tail -c +N | head -c M | base64）。"""
    cmd = "tail -c +%d %s 2>/dev/null | head -c %d | base64 | tr -d '\\n'" % (off + 1, path, n)
    ok, o, e = ssh_ok(cmd, timeout=timeout)
    if not ok:
        return None
    try:
        return base64.b64decode((o or "").strip() or b"")
    except Exception:
        return None


def _elf_layout(path=None):
    """ELF 头 / 段表 / 节表 → dict；读不到返回 None。"""
    path = path or GUI_LIB
    h = _rd(path, 0, 64)
    if not h or len(h) < 64 or h[:4] != b"\x7fELF" or h[4] != 2:
        return None
    try:
        phoff = struct.unpack_from("<Q", h, 0x20)[0]
        shoff = struct.unpack_from("<Q", h, 0x28)[0]
        phentsize = struct.unpack_from("<H", h, 0x36)[0]
        phnum = struct.unpack_from("<H", h, 0x38)[0]
        shentsize = struct.unpack_from("<H", h, 0x3A)[0]
        shnum = struct.unpack_from("<H", h, 0x3C)[0]
        shstrndx = struct.unpack_from("<H", h, 0x3E)[0]
    except Exception:
        return None
    if not (0 < phentsize <= 128 and 0 < shentsize <= 128 and shnum):
        return None
    ph = _rd(path, phoff, phentsize * phnum) or b""
    segs = []
    for i in range(phnum):
        b = ph[i * phentsize:(i + 1) * phentsize]
        if len(b) < 56:
            continue
        if struct.unpack_from("<I", b, 0)[0] != 1:   # PT_LOAD
            continue
        p_offset, p_vaddr, _p, p_filesz = struct.unpack_from("<QQQQ", b, 8)
        if p_filesz:
            segs.append((p_vaddr, p_offset, p_filesz))
    sh = _rd(path, shoff, shentsize * shnum) or b""
    secs = []
    for i in range(shnum):
        b = sh[i * shentsize:(i + 1) * shentsize]
        if len(b) < 64:
            continue
        nm = struct.unpack_from("<I", b, 0)[0]
        addr, off, size = struct.unpack_from("<QQQ", b, 16)
        secs.append({"nameoff": nm, "addr": addr, "off": off, "size": size})
    if not (0 <= shstrndx < len(secs)):
        return None
    st = secs[shstrndx]
    names = _rd(path, st["off"], st["size"]) or b""
    byname = {}
    for s in secs:
        i = s["nameoff"]
        j = names.find(b"\0", i) if i < len(names) else -1
        if 0 <= i < len(names) and j > i:
            s["name"] = names[i:j].decode("utf-8", "replace")
            byname[s["name"]] = s
    return {"segs": segs, "secs": byname}


def _v2f(layout, va):
    for vaddr, off, filesz in layout["segs"]:
        if vaddr <= va < vaddr + filesz:
            return off + (va - vaddr)
    return None


def _sym_stname(path, dynstr, sym):
    """在 .dynstr 里找符号名的偏移（st_name）。

    车机 PATH 里 /bin/grep 是 busybox：没有 -b（GNU grep 才有）。所以顺序是：
      1. /usr/bin/grep（GNU grep，有 -a -b -o -F -m1）→ 直接拿字节偏移
      2. 车机 busybox strings -t d -n N，awk 按名字精确匹配取偏移
      3. od 全段 hex + awk index 找名字的 hex（最后兜底，慢但一定行）
    返回 (st_name, err)。
    """
    q = sym
    ok, o, _ = ssh_ok("if [ -x /usr/bin/grep ] && /usr/bin/grep --version 2>/dev/null | grep -q GNU; "
                      "then /usr/bin/grep -a -b -o -F -m1 '%s' %s 2>/dev/null | head -1; fi"
                      % (q, path), timeout=120)
    line = (o or "").strip()
    if line and ":" in line:
        try:
            hit = int(line.split(":", 1)[0])
            if dynstr["off"] <= hit < dynstr["off"] + dynstr["size"]:
                return hit - dynstr["off"], None
        except ValueError:
            pass
    # busybox strings：在 .dynstr 里扫（名字长度 = len(sym)+1，能漏掉别处更长的同名串）
    n = max(len(q), 8)
    cmd = ("tail -c +%d %s 2>/dev/null | head -c %d | LC_ALL=C strings -t d -n %d "
           "| awk -v s='%s' '$2==s{print $1; exit}'"
           % (dynstr["off"] + 1, path, dynstr["size"], n, q))
    ok, o, _ = ssh_ok(cmd, timeout=180)
    s = (o or "").strip()
    if s.isdigit() and int(s) < dynstr["size"]:
        return int(s), None
    # 最后兜底：od 全段 hex → 找符号名 ASCII 的 hex
    hexpat = q.encode().hex()
    cmd = ("tail -c +%d %s 2>/dev/null | head -c %d | od -An -v -tx1 | tr -d ' \\n' "
           "| awk -v p=%s '{i=index($0,p); if(i>0){print int((i-1)/2); exit}}'"
           % (dynstr["off"] + 1, path, dynstr["size"], hexpat))
    ok, o, _ = ssh_ok(cmd, timeout=180)
    s = (o or "").strip()
    if s.isdigit() and int(s) < dynstr["size"]:
        return int(s), None
    return None, "在 %s 的 .dynstr 里找不到符号名 %s" % (path, sym)


_DYN_CACHE = {}


def _dynsym_blob(path, lay):
    """把 .dynsym 一次拉回本地（base64），进程内缓存。

    以前每查一个符号就在车机上跑一遍 `od .dynsym | tr | fold | awk`——
    一个库 10 个符号就是 10 遍几 MB 的文本管道，MCU2 上要几十秒。
    现在 .dynsym 只取一次（~3MB），之后每个符号的索引查找都在本地做。
    返回 (bytes, err)。
    """
    dynsym = lay["secs"].get(".dynsym")
    if not dynsym:
        return None, "%s 缺 .dynsym（被 strip 过？）" % path
    key = (path, dynsym["off"], dynsym["size"])
    hit = _DYN_CACHE.get(key)
    if hit is not None:
        return hit, None
    cmd = ("tail -c +%d %s 2>/dev/null | head -c %d | base64 | tr -d '\\n'"
           % (dynsym["off"] + 1, path, dynsym["size"]))
    ok, o, _ = ssh_ok(cmd, timeout=300)
    if not ok:
        return None, "%s 读取 .dynsym 失败" % path
    try:
        ds = base64.b64decode((o or "").strip() or b"")
    except Exception:
        return None, "%s 的 .dynsym base64 解码失败" % path
    if len(ds) < 24:
        return None, "%s 的 .dynsym 为空" % path
    _DYN_CACHE[key] = ds
    return ds, None


def _sym_index(ds, st_name):
    """在 .dynsym 里找 st_name 下标（按 24 字节记录首 4 字节比对）。找不到返回 None。"""
    pat = struct.pack("<I", st_name)
    i = ds.find(pat, 0)
    while i >= 0:
        if i % 24 == 0:
            return i // 24
        i = ds.find(pat, i + 1)
    return None


def _sym_off(path, lay, sym, n=32):
    """符号名 → 文件偏移的入口地址 + 入口前 n 字节（默认 32 字节）。

    以前固定只读 6 字节，导致 12 字节 old（如 theater[0]）永远无法重定位；
    现在按需读取足够长度，调用方按自己补丁的 old 长度截取。
    返回 (dict, err)。dict = {"off", "old", "size", "vaddr", "sym"}，old 为实际读到的
    hex 字符串（可能短于 n，调用方需自行校验长度）。
    """
    dynstr = lay["secs"].get(".dynstr")
    dynsym = lay["secs"].get(".dynsym")
    if not dynstr or not dynsym:
        return None, "%s 缺 .dynstr / .dynsym（被 strip 过？）" % path
    st_name, err = _sym_stname(path, dynstr, sym)
    if st_name is None:
        return None, err
    ds, derr = _dynsym_blob(path, lay)
    if ds is not None:
        i = _sym_index(ds, st_name)
        if i is None:
            return None, "%s 在 %s 的 .dynsym 里找不到对应的符号记录" % (sym, path)
        rec = ds[i * 24:(i + 1) * 24]
    else:
        # .dynsym 拉不回来（超时/内存）→ 退回在车机上 grep 的旧路径
        pat = struct.pack("<I", st_name).hex()
        cmd = ("tail -c +%d %s 2>/dev/null | head -c %d | od -An -v -tx1 "
               "| tr -d ' \\n' | fold -w 48 "
               "| awk -v p=%s 'index($0,p)==1{print NR-1; exit}'"
               % (dynsym["off"] + 1, path, dynsym["size"], pat))
        ok, o, _ = ssh_ok(cmd, timeout=180)
        idx_s = (o or "").strip()
        if not idx_s.isdigit():
            return None, "%s 在 %s 的 .dynsym 里找不到对应的符号记录" % (sym, path)
        rec = _rd(path, dynsym["off"] + int(idx_s) * 24, 24)
    if not rec or len(rec) < 24:
        return None, "读 .dynsym 记录失败（%s）" % sym
    st_shndx = struct.unpack_from("<H", rec, 6)[0]
    st_value, st_size = struct.unpack_from("<QQ", rec, 8)
    if st_shndx == 0 or not st_value:
        return None, "%s 是未定义符号（不是本文件定义的）" % sym
    off = _v2f(lay, st_value)
    if off is None:
        return None, "%s 的地址 0x%X 不在任何 PT_LOAD 段内" % (sym, st_value)
    try:
        n = int(n)
    except Exception:
        n = 32
    n = max(1, n)
    old = _rd(path, off, n)
    if old is None or len(old) < 1:
        return None, "读 %s 入口字节失败" % sym
    return {"off": off, "old": old.hex(), "size": st_size, "vaddr": st_value,
            "sym": sym}, None


def _gui_locate(syms=None, path=None):
    """按动态符号名定位函数入口（文件偏移）。

    默认定位 GUI 里的 has / enabled / webs（WebcamSwitch::updateSwitch）；
    syms 是 [(key, mangled)]，path 可改成别的二进制（QtCarServer 等）。
    """
    path = path or GUI_LIB
    lay = _elf_layout(path)
    if lay is None:
        return {"ok": False, "msg": "读取 %s 的 ELF 头/节表失败（文件不在或格式不对）" % path}
    syms = syms or [("has", SYM_GUI_HAS), ("en", SYM_GUI_EN), ("webs", SYM_GUI_WS)]
    out = {}
    for key, sym in syms:
        r, err = _sym_off(path, lay, sym)
        if r is None:
            return {"ok": False, "msg": err}
        if len(r.get("old") or "") < 12:
            return {"ok": False,
                    "msg": "%s 入口字节读取不足 6 字节（实得 %d 位 hex）"
                           % (sym, len(r.get("old") or ""))}
        r = dict(r)
        r["old"] = (r.get("old") or "")[:12]   # 保持旧契约：入口 6 字节
        out[key] = r
    return dict(ok=True, **out)


def _locate_qcs_patches():
    """按符号名定位 QtCarServer 的三处（has/enabled/webcamFeature）入口，
    统一把入口写成 ENTRY_TRUE5（mov al,1;ret）。取代以前写死的 DEFAULT_PATCHES 偏移
    —— 硬偏移换固件就会打错函数，而且旧「回读校验」只核对写入不发现问题。
    返回 (patches, err)。patches 里每项 {id,what,offset,old,new,sym}。
    """
    lay = _elf_layout(BINPATH)
    if lay is None:
        return None, "读取 QtCarServer 的 ELF 头/节表失败（文件不在或格式不对）"
    out = []
    for i, (what, sym) in enumerate(QCS_SYMS, start=1):
        r, err = _sym_off(BINPATH, lay, sym)
        if r is None:
            return None, "%s：%s" % (what, err)
        if len(r.get("old") or "") < 12:
            return None, ("%s：%s 入口字节读取不足 6 字节（实得 %d 位 hex）"
                          % (what, sym, len(r.get("old") or "")))
        out.append({"id": i, "what": what, "offset": r["off"],
                    "old": (r["old"] or "")[:12], "new": ENTRY_TRUE5, "sym": sym})
    return out, None


def _patch_sym_entries(path, targets, skip_names=frozenset(), false_names=frozenset()):
    """在 path（已备好的副本）上按符号名把各函数入口打成恒真（或 false_names 里的恒假）。

    - skip_names：这些函数跳过（GUI 上与 A 区 GUI 守卫重叠的两处，避免覆盖守卫字节）。
    - 幂等：入口已是目标 5 字节就跳过。
    - 返回 (dict, err)：dict = {ok, written:[{name,off,ok,bytes}], skipped:[{name,status}]}。
    """
    lay = _elf_layout(path)
    if lay is None:
        return None, "读取 %s 的 ELF 表失败" % path
    plan = []
    missing = []
    for name, sym in targets:
        if name in skip_names:
            plan.append((name, None, None, "skip(guard)"))
            continue
        r, err = _sym_off(path, lay, sym)
        if r is None:
            plan.append((name, None, None, "miss: " + err))
            missing.append({"name": name, "sym": sym, "error": err})
            continue
        if len(r.get("old") or "") < 10:
            err = "%s 入口字节读取不足 5 字节（实得 %d 位 hex）" % (sym, len(r.get("old") or ""))
            plan.append((name, None, None, "miss: " + err))
            missing.append({"name": name, "sym": sym, "error": err})
            continue
        tgt = ENTRY_FALSE5 if name in false_names else ENTRY_TRUE5
        cur5 = (r["old"] or "")[:10]
        if cur5 == tgt:
            plan.append((name, r["off"], tgt, "already"))
        else:
            plan.append((name, r["off"], tgt, "write"))

    skipped = [{"name": n, "status": st} for (n, off, tgt, st) in plan if st == "skip(guard)" or st.startswith("miss")]
    if missing:
        # 有符号缺失：整份文件一处都不写，避免把半成品挂到车机
        return {"ok": False, "written": [], "skipped": skipped, "missing": missing,
                "aborted": "符号缺失，未写入任何补丁"}, None

    cmds = [hexdd_at(path, off, tgt) for (n, off, tgt, st) in plan if st == "write"]
    if cmds:
        ok, o, e = ssh_ok(" && ".join(cmds), timeout=120)
        if not ok:
            return None, "写补丁失败：%s" % (e or o)

    todo = [(n, off, tgt) for (n, off, tgt, st) in plan if st in ("write", "already")]
    parts = []
    for i, (n, off, tgt) in enumerate(todo):
        parts.append("echo P%d $(od -An -v -tx1 -j %d -N %d %s 2>/dev/null | tr -d ' \\n')"
                     % (i, off, len(tgt) // 2, path))
    got = {}
    if parts:
        ok, o, _ = ssh_ok("; ".join(parts), timeout=60)
        for line in (o or "").splitlines():
            p = line.split()
            if len(p) == 2 and p[0].startswith("P") and p[0][1:].isdigit():
                got[int(p[0][1:])] = p[1].lower()
    written = [{"name": n, "off": off, "ok": got.get(i) == tgt, "bytes": got.get(i)}
               for i, (n, off, tgt) in enumerate(todo)]
    # 缺失符号不能被静默跳过而误报成功：记录进 missing，并让 ok=False（调用方据此明确失败）
    return {"ok": all(x["ok"] for x in written) and not missing,
            "written": written, "skipped": skipped, "missing": missing}, None


def _gui_meta():
    """读 /home/tesla/car-menu/gui_guard.json（两处补丁的偏移 + 原/新字节）。"""
    ok, o, _ = ssh_ok("cat %s 2>/dev/null" % GUI_GUARD, timeout=30)
    s = (o or "").strip()
    if not ok or not s:
        return None
    try:
        m = json.loads(s)
    except Exception:
        return None
    if not isinstance(m, dict) or "has_off" not in m or "en_off" not in m:
        return None
    return m


def _gui_cn_jcc(off, fsize):
    """在函数体里找 `cmp …, 0x434e`（CN）紧跟的条件跳转 → 改无条件跳。

    同上游 r211 的改法，只是不依赖 capstone：
    直接按字节模板匹配（81 /7 imm32 = cmp r/m32, imm32；3d imm32 = cmp eax, imm32）。
    """
    n = min((fsize or 0x100) + 32, 512)
    b = _rd(GUI_LIB, off, n)
    if not b:
        return None
    for i in range(len(b) - 8):
        if b[i] == 0x81 and (b[i + 1] & 0x38) == 0x38 and b[i + 2:i + 6] == b"\x4e\x43\x00\x00":
            j = i + 6
        elif b[i] == 0x3D and b[i + 1:i + 5] == b"\x4e\x43\x00\x00":
            j = i + 5
        else:
            continue
        if j + 1 < len(b) and 0x70 <= b[j] <= 0x7F:
            return {"off": off + j, "old": b[j:j + 2].hex(),
                    "new": "eb" + b[j + 1:j + 2].hex()}
        if j + 5 < len(b) and b[j] == 0x0F and 0x80 <= b[j + 1] <= 0x8F:
            return {"off": off + j, "old": b[j:j + 6].hex(),
                    "new": "e9" + b[j + 2:j + 6].hex()}
    return None


def gui_guard_active():
    """副本上是否还留着 A 区 GUI 守卫的补丁字节（car_patch 回滚时据此保留副本/挂载）。

    兼容旧版只记了 has/en 两处的 gui_guard.json。
    """
    ents = _gui_entries(_gui_meta())
    if not ents:
        return False
    cur = _gui_bytes_any(ents)
    return all(cur[i] == ents[i][2] for i in range(len(ents)))


def _lib_patches_in_use(var):
    """B 区库补丁组是否还有指定库（CG / CV / CU）补丁字节在生效（决定能不能卸挂载）。"""
    try:
        import car_patch
    except Exception:
        return True
    # 跨进程调用时 _PROFILE 可能还是默认值：先按车机当前库尺寸刷新，避免 _probe
    # 按 default 取 BT 而 _eff_patches 按 fsd-cn 解释导致读写错位
    try:
        car_patch._refresh_profile(sorted(car_patch.FILES))
    except Exception:
        pass
    ids = [g for g in car_patch.ALL_IDS if car_patch.KINDS[g] == "lib"]
    d, _err = car_patch._probe(ids)
    if d is None:
        return True
    for gid in ids:
        # 用 _eff_patches：换构建（fsd-cn）时补丁偏移是符号重定位后的，不能看内置偏移
        for i, p in enumerate(car_patch._eff_patches(gid)):
            if p["var"] != var:
                continue
            cur = (d["bt"].get("%s_%d" % (gid, i)) or "").lower()
            if cur == p["new"].lower():
                return True
    return False


def _cg_patches_in_use():
    """B 区库补丁组是否还有 CG（libQtCarGUI）补丁字节在生效（决定能不能卸挂载）。"""
    return _lib_patches_in_use("CG")


def _cv_patches_in_use():
    """B 区库补丁组是否还有 CV（libQtCarVAPI）补丁字节在生效（决定能不能卸挂载）。"""
    return _lib_patches_in_use("CV")


GUI_PATCHES = 3   # has 跳转 / enabled 入口 / WebcamSwitch premium 跳转


def _gui_three(meta):
    """从 gui_guard.json 记录取三处（off, old, new）；旧 2 处记录 / 缺字段返回 None。"""
    if not meta:
        return None
    try:
        offs = [int(meta["has_off"]), int(meta["en_off"]), int(meta["ws_off"])]
        news = [(meta.get("has_new") or "").lower(), (meta.get("en_new") or "").lower(),
                (meta.get("ws_new") or "").lower()]
        olds = [(meta.get("has_old") or "").lower(), (meta.get("en_old") or "").lower(),
                (meta.get("ws_old") or "").lower()]
    except Exception:
        return None
    for i in range(3):
        if not news[i] or not olds[i] or len(news[i]) != len(olds[i]):
            return None
    return offs, news, olds


def _gui_entries(meta):
    """从记录里取「存在的」补丁项 [(off, old, new)]（兼容旧版只记 has/en 两处的记录）。"""
    if not meta:
        return []
    out = []
    for k in ("has", "en", "ws"):
        try:
            off = int(meta[k + "_off"])
        except Exception:
            continue
        new = (meta.get(k + "_new") or "").lower()
        old = (meta.get(k + "_old") or "").lower()
        if new and old and len(new) == len(old):
            out.append((off, old, new))
    return out


def _gui_bytes_any(entries):
    """读若干 (off, new) 处字节 → 同长度 hex 列表。"""
    parts = []
    for i, (off, _old, new) in enumerate(entries):
        parts.append("echo G%d $(od -An -v -tx1 -j %d -N %d %s 2>/dev/null | tr -d ' \\n')"
                     % (i, off, len(new) // 2, GUI_COPY))
    ok, o, _ = ssh_ok("; ".join(parts), timeout=40)
    got = [None] * len(entries)
    if not ok:
        return got
    for line in (o or "").splitlines():
        p = line.split()
        if len(p) == 2 and p[0].startswith("G") and p[0][1:].isdigit():
            i = int(p[0][1:])
            if i < len(got):
                got[i] = p[1].lower()
    return got


def _gui_bytes3(offs, news):
    """一次 ssh 读三处字节 → [hex, hex, hex]；读不到返回 None 列表。"""
    parts = []
    for i in range(3):
        parts.append("echo G%d $(od -An -v -tx1 -j %d -N %d %s 2>/dev/null | tr -d ' \\n')"
                     % (i, offs[i], len(news[i]) // 2, GUI_COPY))
    ok, o, _ = ssh_ok("; ".join(parts), timeout=40)
    if not ok:
        return [None, None, None]
    got = [None, None, None]
    for line in (o or "").splitlines():
        p = line.split()
        if len(p) == 2 and p[0] in ("G0", "G1", "G2"):
            got[int(p[0][1])] = p[1].lower()
    return got


def _gui_ws_jcc(off, fsize):
    """WebcamSwitch::updateSwitch 里「没 premium 就禁用开关」的那条 je。

    同上游 r211 的改法：抹成 nop（74 xx → 90 90）。
    不反汇编，按字节模板：
      首选  call …; test al,al; je xx  （call 的就是 hasPremiumConnectivity）
      兜底  test r,r; je（向后跳，跨度 ≥ 0x10）
    """
    n = min((fsize or 0x100) + 16, 256)
    b = _rd(GUI_LIB, off, n)
    if not b:
        return None
    # 首选：e8 rel32 84 c0 74 xx
    for i in range(5, len(b) - 4):
        if b[i] == 0x84 and b[i + 1] == 0xC0 and b[i + 2] == 0x74 and b[i - 5] == 0xE8:
            return {"off": off + i + 2, "old": b[i + 2:i + 4].hex(), "new": "9090"}
    # 兜底：test reg,reg + 向后 je
    for i in range(len(b) - 4):
        if b[i] in (0x84, 0x85) and b[i + 1] >= 0xC0 and b[i + 2] == 0x74:
            rel = b[i + 3] if b[i + 3] < 0x80 else b[i + 3] - 0x100
            if rel <= -0x10:
                return {"off": off + i + 2, "old": b[i + 2:i + 4].hex(), "new": "9090"}
    return None


def apply_gui(do_restart=True):
    """GUI 守卫（3 处）：hasMobile 的 CN 跳转改无条件 + enabled 入口恒 true +
    WebcamSwitch 跳过 premium（实时画面开关不被禁用）。挂载并重启 qtcar。"""
    steps, checks = [], []
    meta = _gui_meta() or {}
    toffs = tnew = told = None

    # 0a) 清旧 /var/car-menu + 校验共享副本与当前 /usr 固件同源（OTA 陈旧副本不能复用）
    lg, sc = ensure_persist_copies()
    if lg.get("mounts") or lg.get("removed") or not lg.get("ok"):
        steps.append({"step": "清理旧路径 /var/car-menu", "ok": bool(lg.get("ok")),
                      "detail": lg.get("detail") or ""})
        if not lg.get("ok"):
            return steps, checks, False
    if sc.get("stale"):
        steps.append({"step": "清理陈旧的 libQtCarGUI 副本（固件已变，按当前原厂库重建）",
                      "ok": bool(sc.get("ok")), "detail": sc.get("detail") or ""})
        if not sc.get("ok"):
            return steps, checks, False
        meta = {}   # 旧固件的 gui_guard.json 已随陈旧副本一起清掉

    # 0) 读共享副本（与 B 区库补丁组共用的 /home/tesla/car-menu/libGUI.patch）
    ok, o, e = ssh_ok(
        "mkdir -p /home/tesla/car-menu; if [ ! -f %s ]; then cp -f %s %s && chmod 644 %s; fi; echo ok"
        % (GUI_COPY, GUI_LIB, GUI_COPY, GUI_COPY), timeout=180)
    steps.append({"step": "准备 libQtCarGUI 副本", "ok": ok, "detail": (o or e).strip()[:200]})
    if not ok:
        return steps, checks, False
    record_copy_meta(sc)

    # 先看上次记录（重复 apply 时 GUI_LIB 已是挂载后的副本，重定位会读成 eb 而误判）
    prev = _gui_three(meta)
    if prev:
        moff, mnew, mold = prev
        cur = _gui_bytes3(moff, mnew)
        if all(cur[i] in (mold[i], mnew[i]) for i in range(3)):
            toffs, tnew, told = moff, mnew, mold
            steps.append({"step": "定位 libQtCarGUI 三处入口（用上次记录）", "ok": True,
                          "detail": "has@0x%X / enabled@0x%X / webs@0x%X"
                                    % (toffs[0], toffs[1], toffs[2])})

    if toffs is None and meta.get("has_off") and meta.get("en_off") and meta.get("ws_off") is None:
        # 旧版只记了 2 处（has/en）：沿用旧记录，只补定位 WebcamSwitch
        loc = _gui_locate([("webs", SYM_GUI_WS)])
        steps.append({"step": "定位 WebcamSwitch 入口（按符号名）", "ok": bool(loc.get("ok")),
                      "detail": ("webs@0x%X" % loc["webs"]["off"]) if loc.get("ok")
                                else loc.get("msg", "")})
        if not loc.get("ok"):
            return steps, checks, False
        wj = _gui_ws_jcc(loc["webs"]["off"], loc["webs"]["size"])
        if wj is None:
            steps.append({"step": "定位 WebcamSwitch 的 premium 跳转", "ok": False,
                          "detail": "函数体里没找到 call+test+je 模板（固件重构？）"})
            return steps, checks, False
        toffs = [int(meta["has_off"]), int(meta["en_off"]), wj["off"]]
        tnew = [(meta.get("has_new") or "").lower(), (meta.get("en_new") or "").lower(), wj["new"]]
        told = [(meta.get("has_old") or "").lower(), (meta.get("en_old") or "").lower(), wj["old"]]
        steps.append({"step": "沿用上次记录的 has/en 两处", "ok": True,
                      "detail": "has@0x%X / enabled@0x%X" % (toffs[0], toffs[1])})

    if toffs is None:
        # 首次（或记录不符）：按动态符号名定位
        loc = _gui_locate()
        steps.append({"step": "定位 libQtCarGUI 三处入口（按符号名）",
                      "ok": bool(loc.get("ok")),
                      "detail": ("has@0x%X / enabled@0x%X / webs@0x%X"
                                 % (loc["has"]["off"], loc["en"]["off"], loc["webs"]["off"]))
                                if loc.get("ok") else loc.get("msg", "")})
        if not loc.get("ok"):
            return steps, checks, False
        # hasMobileDashcamViewer：函数体里 CN 比较后的 jcc → jmp（保留非 CN 分支）；
        # 找不到 CN 比较（固件重构）才退回入口恒 true。
        hj = _gui_cn_jcc(loc["has"]["off"], loc["has"]["size"])
        if hj is None:
            hj = {"off": loc["has"]["off"], "old": loc["has"]["old"], "new": GUI_ENTRY_NEW}
        ep = {"off": loc["en"]["off"], "old": loc["en"]["old"], "new": GUI_ENTRY_NEW}
        wj = _gui_ws_jcc(loc["webs"]["off"], loc["webs"]["size"])
        if wj is None:
            steps.append({"step": "定位 WebcamSwitch 的 premium 跳转", "ok": False,
                          "detail": "函数体里没找到 call+test+je 模板（固件重构？）"})
            return steps, checks, False
        toffs = [hj["off"], ep["off"], wj["off"]]
        tnew = [hj["new"], ep["new"], wj["new"]]
        told = [hj["old"], ep["old"], wj["old"]]

    # 1) 核对副本字节：只允许「原版」或「已打过」
    cur = _gui_bytes3(toffs, tnew)
    bad = []
    names = ("has 跳转", "enabled 入口", "webs 跳转")
    for i in range(3):
        if cur[i] != told[i] and cur[i] != tnew[i]:
            bad.append("%s @0x%X 实得 %s（期望 %s 或 %s）"
                       % (names[i], toffs[i], cur[i], told[i], tnew[i]))
    if not bad:
        n_new = sum(1 for i in range(3) if cur[i] == tnew[i])
        n_old = sum(1 for i in range(3) if cur[i] == told[i])
        det = "已打过" if n_new == 3 else ("原版" if n_old == 3 else "原版/已打过混合")
    else:
        det = "；".join(bad)
    steps.append({"step": "核对副本字节", "ok": not bad, "detail": det})
    if bad:
        return steps, checks, False

    # 3) 打补丁 + 回读
    cmds = [hexdd_at(GUI_COPY, toffs[i], tnew[i]) for i in range(3)]
    ok, o, e = ssh_ok(" && ".join(cmds), timeout=60)
    steps.append({"step": "写入 GUI 补丁（3 处）", "ok": ok, "detail": (o or e).strip()[-200:]})
    if not ok:
        return steps, checks, False
    got = _gui_bytes3(toffs, tnew)
    checks = [
        {"id": 4, "expect": tnew[0], "got": got[0] or "", "ok": got[0] == tnew[0]},
        {"id": 5, "expect": tnew[1], "got": got[1] or "", "ok": got[1] == tnew[1]},
        {"id": 6, "expect": tnew[2], "got": got[2] or "", "ok": got[2] == tnew[2]},
    ]
    okc = all(x["ok"] for x in checks)
    steps.append({"step": "回读校验 GUI 补丁字节", "ok": okc,
                  "detail": "has %s / enabled %s / webs %s"
                            % tuple("ok" if c["ok"] else "BAD" for c in checks)})
    if not okc:
        return steps, checks, False

    # 4) bind-mount（同源 inode 就不叠第二层；挂着别的来源先卸再挂，回滚见 mount_copy_cmd）
    ok, o, e = ssh_ok(mount_copy_cmd(GUI_LIB, GUI_COPY), timeout=90)
    steps.append({"step": "bind-mount libQtCarGUI", "ok": ok and "mounted" in (o or ""),
                  "detail": (o or e).strip()})
    if not (ok and "mounted" in (o or "")):
        return steps, checks, False

    # 5) 重启 qtcar（GUI），已映射旧库的进程要重启才生效
    if do_restart:
        ok, o, e = ssh_ok("sv restart %s 2>/dev/null || sv start %s 2>/dev/null; "
                          "sleep 8; sv status %s 2>/dev/null | head -1"
                          % (GUI_SVC, GUI_SVC, GUI_SVC), timeout=90)
        steps.append({"step": "重启 qtcar（GUI）", "ok": ok, "detail": (o or e).strip()})

    # 6) 记录偏移 + 原/新字节（回滚时用）
    m = json.dumps({"has_off": toffs[0], "has_old": told[0], "has_new": tnew[0],
                    "en_off": toffs[1], "en_old": told[1], "en_new": tnew[1],
                    "ws_off": toffs[2], "ws_old": told[2], "ws_new": tnew[2]},
                   separators=(",", ":"))
    ok, o, e = ssh_ok("printf '%%s' '%s' > %s; echo ok" % (m, GUI_GUARD), timeout=30)
    steps.append({"step": "记录 GUI 守卫偏移", "ok": ok, "detail": (o or e).strip()})
    return steps, checks, ok


def _umount_all(target, tries=8):
    """把 target 上的 bind-mount 逐层卸干净。

    真机上 umount 报 EBUSY 的根因：库/二进制还被进程映射着（服务没停）。
    所以调用方要先停服务，再进来逐层卸；每轮失败就 umount -l 兜底 + sleep 1 重试。
    返回 (ok, detail)。
    """
    cmd = ("i=0; while [ $i -lt %d ]; do "
           "n=$(awk -v t=%s '$2==t' /proc/mounts | wc -l | tr -d ' '); "
           "[ \"$n\" = 0 ] && break; "
           "umount %s 2>/dev/null || { umount -l %s 2>/dev/null; sleep 1; }; "
           "i=$((i+1)); done; "
           "n=$(awk -v t=%s '$2==t' /proc/mounts | wc -l | tr -d ' '); echo \"left=$n\""
           % (tries, target, target, target, target))
    ok, o, e = ssh_ok(cmd, timeout=120)
    left = ""
    for line in (o or "").splitlines():
        line = line.strip()
        if line.startswith("left="):
            left = line[5:].strip()
    return (left == "0"), ((o or e).strip()[-200:] or "left=?")


def revert_gui(stop_svc=True):
    """还原 GUI 三处补丁字节；副本没人用了就停 qtcar → 卸挂载 → 删副本 → 起 qtcar。
    没有 gui_guard.json（比如只启用过「能力全放开」，没跑过 A 区守卫）但 GUI 副本
    仍被挂载时，也要走卸载清理，否则 /home/tesla/car-menu/libGUI.patch 会残留。"""
    steps = []
    m = _gui_meta()
    ents = _gui_entries(m)
    if not ents:
        if _is_mounted(GUI_LIB) and not _cg_patches_in_use():
            steps.append({"step": "还原 GUI 侧补丁", "ok": True,
                          "detail": "无 GUI 守卫记录，但 libQtCarGUI 已挂载且 B 区未占用，执行卸载清理"})
            if stop_svc:
                ssh_ok("sv stop %s 2>/dev/null; sleep 2; echo stopped" % GUI_SVC, timeout=30)
            uok, udet = _umount_all(GUI_LIB)
            ok, o, e = ssh_ok("rm -f %s %s; echo cleaned" % (GUI_COPY, GUI_GUARD), timeout=60)
            steps.append({"step": "卸载并清理 libQtCarGUI 副本", "ok": uok and ok,
                          "detail": "%s；%s" % (udet, (o or e).strip()[:120])})
            ok, o, e = ssh_ok("sv start %s 2>/dev/null || sv restart %s 2>/dev/null; sleep 6; "
                              "sv status %s 2>/dev/null | head -1"
                              % (GUI_SVC, GUI_SVC, GUI_SVC), timeout=90)
            steps.append({"step": "重启 qtcar（GUI）", "ok": ok, "detail": (o or e).strip()})
            return steps
        steps.append({"step": "还原 GUI 侧补丁", "ok": True, "detail": "无 GUI 守卫记录，跳过"})
        return steps
    cur = _gui_bytes_any(ents)
    cmds = []
    for i, (off, old, new) in enumerate(ents):
        if cur[i] == new and old:
            cmds.append(hexdd_at(GUI_COPY, off, old))
    if cmds:
        ok, o, e = ssh_ok(" && ".join(cmds), timeout=60)
        steps.append({"step": "还原 GUI 原字节（%d 处）" % len(cmds), "ok": ok,
                      "detail": (o or e).strip()[-200:]})
    else:
        steps.append({"step": "还原 GUI 原字节", "ok": True, "detail": "已无守卫字节"})

    if _cg_patches_in_use():
        steps.append({"step": "保留 libQtCarGUI 副本", "ok": True,
                      "detail": "B 区库补丁组还在用这份副本/挂载"})
    else:
        if stop_svc:
            ssh_ok("sv stop %s 2>/dev/null; sleep 2; echo stopped" % GUI_SVC, timeout=30)
        uok, udet = _umount_all(GUI_LIB)
        ok, o, e = ssh_ok("rm -f %s %s; echo cleaned" % (GUI_COPY, GUI_GUARD), timeout=60)
        steps.append({"step": "卸载并清理 libQtCarGUI 副本", "ok": uok and ok,
                      "detail": "%s；%s" % (udet, (o or e).strip()[:120])})

    ok, o, e = ssh_ok("sv restart %s 2>/dev/null || sv start %s 2>/dev/null; sleep 6; "
                      "sv status %s 2>/dev/null | head -1"
                      % (GUI_SVC, GUI_SVC, GUI_SVC), timeout=90)
    steps.append({"step": "重启 qtcar（GUI）", "ok": ok, "detail": (o or e).strip()})
    return steps


# ---------------------------------------------------------------- 实时画面（Live Camera）

# 参考 981773252/tesla-cn-live-camera-mod：实时画面还差两步（车机侧）
#   1) hermes-livestream 的 run 里有 `if is-factory-gated ... fi` 门控 —— eom fuse 未烧的
#      车会被挡下（服务直接 exit），云端推流指令没人接。去掉这一段 → bind-mount 覆盖 run → sv up。
#   2) DataValue GUI_mobileCameraAccessEnabled 得是 true（WebcamSwitch 那个开关）。
# 加上 QtCarServer 的 hasWebcamFeature 恒 true（上报 webcam_supported / webcam_available）。
_AWK_STRIP_FACTORY = (
    r"'BEGIN{st=0} "
    r"/^if \/usr\/bin\/is-factory-gated/ {st=1; next} "
    r"st==1 && /^fi$/ {st=2; next} "
    r"st==1 {next} "
    r"st==2 && /^[[:space:]]*$/ {st=0; next} "
    r"st==2 {st=0} "
    r"{print}'"
)


def apply_live(do_restart=True, defer_restart=False):
    """实时画面：hermes-livestream 去 factory 门控 + bind-mount + sv up + 打开摄像头 DataValue。

    defer_restart=True（restore.py 统一重启流程）：不重启服务，也不写需要服务在线的
    DataValue，全部延后到统一重启之后由 _restore_post_restart 补写。
    """
    deferred = bool(defer_restart and not do_restart)
    steps = []

    # 1) 备份原 run（只在第一次），生成去掉 factory 门控的副本
    cmd = ("if [ ! -f %s ]; then cp -f %s %s; fi; "
           "awk %s %s > %s 2>/dev/null && chmod 755 %s; "
           "n=$(awk '$2==\"%s\"' /proc/mounts | wc -l); "
           "echo \"orig=$([ -f %s ] && echo yes || echo no) left=$n\""
           % (HL_ORIG, HERMES_RUN, HL_ORIG, _AWK_STRIP_FACTORY, HL_ORIG,
              HL_PATCHED, HL_PATCHED, HERMES_RUN, HL_ORIG))
    ok, o, e = ssh_ok(cmd, timeout=60)
    steps.append({"step": "生成 hermes-livestream run 补丁副本", "ok": ok and "orig=yes" in (o or ""),
                  "detail": (o or e).strip()[-200:]})
    if not (ok and "orig=yes" in (o or "")):
        return steps, False

    # 2) 确认副本确实没有门控了（去掉后不应再有 is-factory-gated 行）
    ok, o, e = ssh_ok("LC_ALL=C grep -c 'is-factory-gated' %s 2>/dev/null; "
                      "grep -c 'RunSandbox' %s 2>/dev/null" % (HL_PATCHED, HL_PATCHED), timeout=30)
    nums = [x for x in (o or "").split() if x.isdigit()]
    gate_left = int(nums[0]) if len(nums) > 0 else -1
    has_run = int(nums[1]) if len(nums) > 1 else 0
    okp = gate_left == 0 and has_run >= 1
    steps.append({"step": "核对 hermes-livestream 副本", "ok": okp,
                  "detail": "门控残留 %s 行 / RunSandbox %s 行" % (gate_left, has_run)})
    if not okp:
        return steps, False

    # 3) bind-mount（已挂着就不叠层）
    ok, o, e = ssh_ok(
        "if awk -v t=%s '$2==t' /proc/mounts | grep -q .; then echo mounted; "
        "else mount --bind %s %s && awk -v t=%s '$2==t{print \"mounted\"}' /proc/mounts; fi"
        % (HERMES_RUN, HL_PATCHED, HERMES_RUN, HERMES_RUN), timeout=60)
    steps.append({"step": "bind-mount hermes-livestream run", "ok": ok and "mounted" in (o or ""),
                  "detail": (o or e).strip()})
    if not (ok and "mounted" in (o or "")):
        return steps, False

    # 4) 拉起服务
    if do_restart:
        ok, o, e = ssh_ok("sv up %s 2>/dev/null; sv restart %s 2>/dev/null; sleep 3; "
                          "sv status %s 2>/dev/null | head -1"
                          % (HERMES_SVC, HERMES_SVC, HERMES_SVC), timeout=60)
        steps.append({"step": "启动 hermes-livestream", "ok": ok, "detail": (o or e).strip()})

    # 5) 打开摄像头的 DataValue（Debug 服务可能刚起，带重试）
    # defer_restart（restore 统一重启）时服务尚未重启，这个值延后到统一重启后再写。
    if deferred:
        steps.append({"step": "打开 %s（延后到统一重启后）" % CAM_DV, "ok": True,
                      "detail": "deferred"})
        return steps, True
    cmd = ("i=0; ok=0; while [ $i -lt 10 ]; do "
           "/usr/local/bin/sdv %s true >/dev/null 2>&1; sleep 1; "
           "v=$(/usr/local/bin/lv %s 2>/dev/null); case \"$v\" in *true*) ok=1; break;; esac; "
           "i=$((i+1)); done; echo \"cam=$ok\"" % (CAM_DV, CAM_DV))
    ok, o, e = ssh_ok(cmd, timeout=60)
    steps.append({"step": "打开 %s" % CAM_DV, "ok": "cam=1" in (o or ""),
                  "detail": (o or e).strip()[-120:]})
    if "cam=1" in (o or ""):
        note_state("live", True)
    return steps, "cam=1" in (o or "")


def revert_live():
    """回滚实时画面：停 hermes-livestream → 卸 run 的挂载 → 删临时副本 → 关摄像头开关。"""
    steps = []
    ok, o, e = ssh_ok("sv down %s 2>/dev/null; sleep 1; echo done" % HERMES_SVC, timeout=30)
    steps.append({"step": "停止 hermes-livestream", "ok": ok, "detail": (o or e).strip()})
    if _is_mounted(HERMES_RUN):
        uok, udet = _umount_all(HERMES_RUN)
        steps.append({"step": "卸载 hermes-livestream run", "ok": uok, "detail": udet})
    ok, o, e = ssh_ok("rm -f %s %s; echo cleaned" % (HL_PATCHED, HL_ORIG), timeout=30)
    steps.append({"step": "清理 hermes-livestream 副本", "ok": ok, "detail": (o or e).strip()})
    ok, o, e = ssh_ok("/usr/local/bin/sdv %s false; echo done" % CAM_DV, timeout=30)
    steps.append({"step": "关闭 %s" % CAM_DV, "ok": ok, "detail": (o or e).strip()})
    note_state("live", False)
    return steps


# ---------------------------------------------------------------- 摄像头能力全放开

def apply_webcam_full(do_restart=True, defer_restart=False):
    """摄像头全能力放开（参考 ZZctines/tesla-infoz-webcam-unlock）。

    对 QtCarServer / libQtCarGUI / libQtCarVAPI 三个库，按符号名把 10 个 VehicleUtils 能力
    函数入口打成恒真（b001c39090），webcamInteriorOnlyMode 有符号则恒假（b000c39090，取消
    「仅内舱」）；建 dashcam/photobooth 两个标志文件；bind-mount 并重启三服务。
    全部幂等、缺符号自动跳过、GUI 上与 A 区守卫重叠的两处不碰。

    defer_restart=True（restore.py 统一重启流程）：不重启服务，也不写需要服务在线的
    sdv 开关，延后到统一重启之后由 _restore_post_restart 补写。
    """
    deferred = bool(defer_restart and not do_restart)
    touched = set()

    def _done(res):
        res.setdefault("services", sorted(touched))
        return res

    if not tunnel_up():
        return _done({"ok": False, "msg": "SSH 隧道未连通"})
    steps = []

    ok, det, _skipped = xpin_off()
    steps.append({"step": "关闭 xpin", "ok": ok, "detail": det})
    if not ok:
        return _done({"ok": False, "msg": "关闭 xpin 失败：%s" % det, "steps": steps})

    # 0) 清旧 /var/car-menu + 校验 GUI/VAPI 持久副本与当前固件同源（OTA 陈旧副本不能复用）
    lg, sc = ensure_persist_copies()
    if lg.get("mounts") or lg.get("removed") or not lg.get("ok"):
        steps.append({"step": "清理旧路径 /var/car-menu", "ok": bool(lg.get("ok")),
                      "detail": lg.get("detail") or ""})
        if not lg.get("ok"):
            return _done({"ok": False, "msg": "清理旧路径 /var/car-menu 失败：%s"
                          % (lg.get("detail") or ""), "steps": steps})
    if sc.get("stale"):
        steps.append({"step": "清理陈旧的 libQtCarGUI / libQtCarVAPI 副本"
                              "（固件已变，按当前原厂库重建）",
                      "ok": bool(sc.get("ok")), "detail": sc.get("detail") or ""})
        if not sc.get("ok"):
            return _done({"ok": False, "msg": "清理陈旧副本失败：%s"
                          % (sc.get("detail") or ""), "steps": steps})

    files = [
        ("QtCarServer", BINPATH, PATCHED, SVC, WEBCAM_SYMS, frozenset(), frozenset()),
        ("libQtCarGUI", GUI_LIB, GUI_COPY, GUI_SVC, WEBCAM_SYMS + GUI_EXTRA_SYMS,
         frozenset({"hasMobileDashcamViewer", "mobileDashcamViewerEnabled"}), frozenset()),
        ("libQtCarVAPI", VAPI_LIB, VAPI_COPY, VAPI_SVC, WEBCAM_SYMS, frozenset(),
         frozenset({"webcamInteriorOnlyMode"})),
    ]
    overall = True
    stopped_bins = []
    for label, orig, copy, svc, syms, skip, falses in files:
        exok, exo, _ = ssh_ok("test -f %s && echo ok" % orig, timeout=20)
        if not (exok and "ok" in (exo or "")):
            steps.append({"step": "%s：原文件不存在，跳过" % label, "ok": True, "detail": orig})
            continue

        # 可执行文件副本必须保留 +x（否则 bind-mount 后 qtcar-carserver 起不来）；.so 用 644。
        # 共享副本已存在就复用（可能已打上 A 区守卫 / B 区补丁，不能重 cp 覆盖）。
        mode = "755" if orig == BINPATH else "644"
        stopped_bin = False
        if orig == BINPATH:
            # 副本可能正被运行中的 qtcar-carserver 映射（A 区启用过时）→ 先停再改，否则 dd 会 ETXTBSY
            ssh_ok("sv stop %s 2>/dev/null; sleep 1; echo stopped" % svc, timeout=30)
            stopped_bin = True
            stopped_bins.append(svc)
            touched.add(svc)
        cpok, cpo, cpe = ssh_ok(
            "mkdir -p /home/tesla/car-menu; if [ ! -f %s ]; then cp -f %s %s && chmod %s %s && echo copied; "
            "else echo exists; fi" % (copy, orig, copy, mode, copy), timeout=180)
        if not (cpok and ("copied" in (cpo or "") or "exists" in (cpo or ""))):
            steps.append({"step": "%s 准备副本" % label, "ok": False,
                          "detail": (cpo or cpe or "").strip()[-200:]})
            overall = False
            if stopped_bin:
                rk, ro, re_ = ssh_ok("sv start %s 2>/dev/null || sv restart %s 2>/dev/null; sleep 3; "
                                     "sv status %s 2>/dev/null | head -1" % (svc, svc, svc), timeout=90)
                steps.append({"step": "启动 %s" % svc, "ok": rk, "detail": (ro or re_).strip()})
                if svc in stopped_bins:
                    stopped_bins.remove(svc)
            break

        pr, err = _patch_sym_entries(copy, syms, skip_names=skip, false_names=falses)
        if pr is None:
            steps.append({"step": "%s 打补丁" % label, "ok": False, "detail": err})
            overall = False
            if stopped_bin:
                rk, ro, re_ = ssh_ok("sv start %s 2>/dev/null || sv restart %s 2>/dev/null; sleep 3; "
                                     "sv status %s 2>/dev/null | head -1" % (svc, svc, svc), timeout=90)
                steps.append({"step": "启动 %s" % svc, "ok": rk, "detail": (ro or re_).strip()})
                if svc in stopped_bins:
                    stopped_bins.remove(svc)
            break
        n_ok = sum(1 for x in pr["written"] if x["ok"])
        misslist = pr.get("missing") or []
        if not misslist:
            misslist = [{"name": s["name"]} for s in pr["skipped"] if s["status"].startswith("miss")]
        n_miss = len(misslist)
        guardnames = ",".join(s["name"] for s in pr["skipped"] if s["status"] == "skip(guard)")
        detail = "定位+写入 %d 处通过" % n_ok
        if guardnames:
            detail += "；守卫已覆盖跳过：" + guardnames
        if n_miss:
            detail += "；%d 个符号缺失：%s" % (n_miss, ", ".join(
                (x.get("name") or "?") for x in misslist))
        steps.append({"step": "%s 能力函数打补丁" % label, "ok": pr["ok"], "detail": detail})
        overall = overall and pr["ok"]
        if not pr["ok"]:
            # 符号缺失 / 打补丁校验失败：不挂载半成品，只把停过的服务拉回来
            if stopped_bin:
                rk, ro, re_ = ssh_ok("sv start %s 2>/dev/null || sv restart %s 2>/dev/null; sleep 3; "
                                     "sv status %s 2>/dev/null | head -1" % (svc, svc, svc), timeout=90)
                steps.append({"step": "启动 %s" % svc, "ok": rk, "detail": (ro or re_).strip()})
                if svc in stopped_bins:
                    stopped_bins.remove(svc)
            break

        touched.add(svc)

        # 已挂着同一份副本才跳过；若挂着别处（如旧路径 /var/car-menu）先卸掉再切新副本
        mk, mo2, me = ssh_ok(mount_copy_cmd(orig, copy), timeout=90)
        steps.append({"step": "%s bind-mount" % label, "ok": mk and "mounted" in (mo2 or ""),
                      "detail": (mo2 or me).strip()})
        overall = overall and mk and ("mounted" in (mo2 or ""))
        if do_restart:
            rk, ro, re_ = ssh_ok("sv restart %s 2>/dev/null || sv start %s 2>/dev/null; sleep 3; "
                                 "sv status %s 2>/dev/null | head -1" % (svc, svc, svc), timeout=90)
            steps.append({"step": "重启 %s" % svc, "ok": rk, "detail": (ro or re_).strip()})
            if stopped_bin and svc in stopped_bins:
                stopped_bins.remove(svc)

    # 副本准备/挂载完成后再记录未挂载库的原厂指纹（已挂载库在 sync_copies 已跳过）
    record_copy_meta(sc)

    # do_restart=False 且不是 restore 的延迟模式（独立 CLI --no-restart）：
    # 不重启在跑的服务，但被本函数停掉的服务必须拉回来，不能留在停止态。
    if not do_restart and not deferred:
        for svc in list(stopped_bins):
            rk, ro, re_ = ssh_ok("sv start %s 2>/dev/null || sv restart %s 2>/dev/null; sleep 3; "
                                 "sv status %s 2>/dev/null | head -1" % (svc, svc, svc), timeout=90)
            steps.append({"step": "启动 %s（--no-restart 不留在停止态）" % svc, "ok": rk,
                          "detail": (ro or re_).strip()})
            stopped_bins.remove(svc)

    if not overall:
        bad = [s for s in steps if not s["ok"]]
        return _done({"ok": False,
                      "msg": ("有步骤失败：%s" % ", ".join(s["step"] for s in bad)) if bad else "有步骤失败",
                      "steps": steps})

    ok, o, e = ssh_ok(
        "mkdir -p /tmp/dashcam; printf '\\n' > %s; printf '\\n' > %s; "
        "chown tesla:tesla %s %s 2>/dev/null; chmod 770 %s %s; echo created"
        % (FLAG, FLAG_PHOTO, FLAG, FLAG_PHOTO, FLAG, FLAG_PHOTO), timeout=30)
    steps.append({"step": "建 dashcam / photobooth 标志文件", "ok": ok and "created" in (o or ""),
                  "detail": "remote_dashcam_enabled + remote_photobooth_enabled"})
    if deferred:
        steps.append({"step": "持久开关（sdv，延后到统一重启后）", "ok": True, "detail": "deferred"})
    else:
        ok, o, e = ssh_ok("/usr/local/bin/sdv FEATURE_CamViewerServiceEnabled true && "
                          "/usr/local/bin/sdv GUI_CamViewerServiceEnabled true && echo sdv_ok", timeout=40)
        steps.append({"step": "持久开关（sdv）", "ok": ok and "sdv_ok" in (o or ""),
                      "detail": (o or e).strip()[-200:]})

    bad = [s for s in steps if not s["ok"]]
    if not bad:
        note_state("webcam_full", True)
    return _done({"ok": not bad,
                  "msg": ("摄像头能力已全放开（实时/自拍/拍照/哨兵预览）。手机端仍需 App 侧补丁；"
                          "实时画面需开哨兵模式 + LSPosed 模块") if not bad
                         else "有步骤失败：%s" % ", ".join(s["step"] for s in bad),
                  "steps": steps})


def _lib_in_use_by_groups(var):
    """B 区库补丁组是否仍在用这个库副本（有组 state==on）。用于决定回滚全放开时
    能不能直接把共享副本卸掉/删掉。"""
    try:
        st = car_patch_status_all()
        if not st.get("ok"):
            return False
        for gid, g in (st.get("groups") or {}).items():
            if gid == "noelon":
                continue
            if g.get("state") == "on" and var in (g.get("vars") or []):
                return True
    except Exception:
        pass
    return False


def revert_webcam_full():
    """回滚全能力放开：先处理 VAPI（revert() 不管它），再走完整回滚。
    最后必须把 qtcar-vehicle 拉起来（revert() 只重启 qtcar-carserver/qtcar）。
    B 区库补丁组还在用 CV 副本时，保留挂载与副本，不能卸不能删。"""
    if not tunnel_up():
        return {"ok": False, "msg": "SSH 隧道未连通"}
    steps = []
    cv_in_use = _cv_patches_in_use() or _lib_in_use_by_groups("CV")
    if cv_in_use:
        steps.append({"step": "保留 libQtCarVAPI 挂载与副本", "ok": True,
                      "detail": "B 区库补丁组仍在使用 libQtCarVAPI（CV）"})
    else:
        ok, o, e = ssh_ok("sv stop %s 2>/dev/null; sleep 2; echo stopped" % VAPI_SVC, timeout=30)
        steps.append({"step": "停止 qtcar-vehicle", "ok": ok, "detail": (o or e).strip()})
        if _is_mounted(VAPI_LIB):
            uok, udet = _umount_all(VAPI_LIB)
            steps.append({"step": "卸载 libQtCarVAPI", "ok": uok, "detail": udet})
        ok, o, e = ssh_ok("rm -f %s; echo cleaned" % VAPI_COPY, timeout=30)
        steps.append({"step": "清理 libQtCarVAPI 副本", "ok": ok, "detail": (o or e).strip()})
    rv = revert()
    steps.extend(rv.get("steps", []))
    # 停过 qtcar-vehicle（或 revert 后它可能已停）都得拉起来；B 区还在用 VAPI 时更要保证它继续跑
    ok, o, e = ssh_ok("sv start %s 2>/dev/null || sv restart %s 2>/dev/null; sleep 3; "
                      "sv status %s 2>/dev/null | head -1" % (VAPI_SVC, VAPI_SVC, VAPI_SVC), timeout=90)
    steps.append({"step": "重启 qtcar-vehicle", "ok": ok, "detail": (o or e).strip()})
    allok = all(s["ok"] for s in steps)
    if allok:
        note_state("webcam_full", False)
    return {"ok": allok, "steps": steps,
            "msg": "已回滚摄像头全放开" if allok else "回滚有未完成步骤"}


def car_patch_status_all():
    """跨模块调用 car_patch.status(ALL_IDS)（延迟 import，避免循环依赖）。"""
    try:
        import car_patch
        return car_patch.status(car_patch.ALL_IDS)
    except Exception:
        return {"ok": False}


def webcam_full_active():
    """「能力全放开」是否处于启用状态（trs_state 里记了 webcam_full）。
    给 car_patch.revert_lib 用：还在用共享 CG/CV 副本时不要把它卸掉删掉。"""
    try:
        import trs_state
        return bool(trs_state.get().get("webcam_full"))
    except Exception:
        return False


# ---------------------------------------------------------------- 开摄像头不闪灯
#
# 现象：手机 / 车机打开实时摄像头（哨兵实时预览 / 车内摄像头）时，车头大灯闪一下。
# 根因：WebcamCommandHandler::headlightTimerTick() 是个定时器 tick，摄像头会话激活期间
#       把 DataValue GUI_headLightFlashRequest 写成 1（"请求闪灯"），闪 N 下就停。
#       不是补光，是一次主动的灯光请求；startWebcam 里没有灯光代码，切断点必须在 tick 本体。
# 做法：函数入口 3 字节换成 31 c0 c3（xor eax,eax; ret）→ tick 空转，不写任何 DataValue。
#       原厂入口 41 57 41（push r15; push r14 首字节），整段 3 字节一起换才栈平衡
#       （没压栈就 ret → 栈指针跟进入时一致；后面的 pop r15/r14 根本执行不到）。
#       只关「开摄像头那一下」，视频/音频/WebRTC、接近灯、回家照明、远光、转向灯全不动。
# 按符号名定位（偏移随固件变，不能写死）。与 A 区 / 能力全放开共用 PATCHED 这份副本。
SYM_HEADLIGHT = "_ZN20WebcamCommandHandler18headlightTimerTickEv"
HEADLIGHT_OLD = "415741"
HEADLIGHT_NEW = "31c0c3"
NOFLASH_OFF = "/home/tesla/car-menu/noflash.off"   # 记录的入口偏移（status 便宜地回读字节用）


def _hl_locate(path):
    """在 QtCarServer（或共享副本）里按符号名找 headlightTimerTick 入口。

    返回 (dict, err)；dict = {"off", "old3", "size"}，old3 是入口 3 字节 hex。
    """
    lay = _elf_layout(path)
    if lay is None:
        return None, "读取 %s 的 ELF 头/节表失败（文件不在或格式不对）" % path
    r, err = _sym_off(path, lay, SYM_HEADLIGHT)
    if r is None:
        return None, err
    return {"off": r["off"], "old3": (r["old"] or "")[:6].lower(), "size": r["size"]}, None


def _qtc_shared_other_active():
    """QtCarServer 共享副本上还有别的补丁在用（A 区哨兵回放 / 能力全放开）。
    noflash 回滚时据此决定能不能卸挂载 + 删副本（同 webcam_full_active 的做法读 trs_state）。"""
    try:
        import trs_state
        d = trs_state.get()
        return bool(d.get("mcu") or d.get("webcam_full"))
    except Exception:
        return False


def apply_noflash(do_restart=True, defer_restart=False):
    """开摄像头不闪灯：headlightTimerTick 入口短路（31 c0 c3）。

    共用 /tmp/QtCarServer.patched：没有副本才从原版 cp（chmod 755，/tmp 是 noexec）；
    已有就复用 —— 不整份覆写，否则会把 A 区 / 能力全放开的字节冲掉。

    defer_restart=True（restore.py 统一重启流程）：被停掉的 QtCarServer 留给统一重启
    拉回；独立 CLI --no-restart（defer_restart=False）会在退出前把它拉回来。
    """
    deferred = bool(defer_restart and not do_restart)
    touched = set()

    def _done(res):
        res.setdefault("services", sorted(touched))
        return res

    if not tunnel_up():
        return _done({"ok": False, "msg": "SSH 隧道未连通"})
    steps = []

    ok, det, _skipped = xpin_off()
    steps.append({"step": "关闭 xpin", "ok": ok, "detail": det})
    if not ok:
        return _done({"ok": False, "msg": "关闭 xpin 失败：%s" % det, "steps": steps})

    # 0) 清旧 /var/car-menu（释放 /var 空间，避免旧挂载错位）
    lg = legacy_cleanup()
    if lg.get("mounts") or lg.get("removed") or not lg.get("ok"):
        steps.append({"step": "清理旧路径 /var/car-menu", "ok": bool(lg.get("ok")),
                      "detail": lg.get("detail") or ""})
        if not lg.get("ok"):
            return _done({"ok": False, "msg": "清理旧路径 /var/car-menu 失败：%s"
                          % (lg.get("detail") or ""), "steps": steps})

    # 1) 准备共享副本（缺了才建；可执行文件副本必须 755，否则 bind-mount 后起不来）
    ok, o, e = ssh_ok(
        "mkdir -p /home/tesla/car-menu; if [ ! -f %s ]; then cp -f %s %s && chmod 755 %s && echo copied; "
        "else echo exists; fi" % (PATCHED, BINPATH, PATCHED, PATCHED), timeout=180)
    steps.append({"step": "准备 QtCarServer 共享副本", "ok": ok and ("copied" in (o or "") or "exists" in (o or "")),
                  "detail": (o or e).strip()[:200]})
    if not (ok and ("copied" in (o or "") or "exists" in (o or ""))):
        return _done({"ok": False, "msg": "准备 QtCarServer 副本失败", "steps": steps})

    # 2) 停服务再改副本（进程映射着 → dd 会 ETXTBSY）
    ok, o, e = ssh_ok("sv stop %s 2>/dev/null; sleep 1; echo stopped" % SVC, timeout=30)
    touched.add(SVC)

    def _resume():
        """任何提前退出都要把刚停掉的服务拉回来，不管 do_restart。"""
        ssh_ok("sv start %s 2>/dev/null || sv restart %s 2>/dev/null; echo up" % (SVC, SVC), timeout=60)

    # 3) 按符号名定位（不写死偏移）
    loc, lerr = _hl_locate(PATCHED)
    if loc is None:
        _resume()
        steps.append({"step": "定位 headlightTimerTick（按符号名）", "ok": False, "detail": lerr})
        return _done({"ok": False, "msg": "定位 headlightTimerTick 失败：" + lerr, "steps": steps})
    steps.append({"step": "定位 headlightTimerTick（按符号名）", "ok": True,
                  "detail": "0x%X，函数 %d B，入口 %s" % (loc["off"], loc["size"], loc["old3"])})

    # 4) 核对入口原字节：只认「原厂 41 57 41」或「已打过 31 c0 c3」
    if loc["old3"] not in (HEADLIGHT_OLD, HEADLIGHT_NEW):
        _resume()
        steps.append({"step": "核对入口原字节", "ok": False,
                      "detail": "入口是 %s，既不是 %s（push r15; push r14）也不是 %s（已打）—— 固件换了？"
                                % (loc["old3"], HEADLIGHT_OLD, HEADLIGHT_NEW)})
        return _done({"ok": False,
                      "msg": "headlightTimerTick 入口不是预期（先别硬套，确认新入口指令序列）",
                      "steps": steps})
    steps.append({"step": "核对入口原字节", "ok": True,
                  "detail": "%s（%s）" % (loc["old3"],
                                        "本包已打" if loc["old3"] == HEADLIGHT_NEW else "原厂 push r15/r14")})

    # 5) 写 3 字节 + 回读（幂等：已打过也照写）
    okw, ow, ew = ssh_ok(hexdd_at(PATCHED, loc["off"], HEADLIGHT_NEW), timeout=40)
    got = ""
    if okw:
        _ok, og, _ = ssh_ok("od -An -v -tx1 -j %d -N 3 %s 2>/dev/null | tr -d ' \\n'"
                            % (loc["off"], PATCHED), timeout=30)
        got = (og or "").strip().lower()
    steps.append({"step": "写入入口短路字节（%s → %s）" % (HEADLIGHT_OLD, HEADLIGHT_NEW),
                  "ok": okw and got == HEADLIGHT_NEW,
                  "detail": "回读 %s" % (got or (ew or ow or "").strip()[:120])})
    if not (okw and got == HEADLIGHT_NEW):
        _resume()
        return _done({"ok": False, "msg": "写入口字节失败", "steps": steps})

    # 6) bind-mount（同源 inode 就不叠层；挂着别的来源先卸再挂，回滚见 mount_copy_cmd）
    ok, o, e = ssh_ok(mount_copy_cmd(BINPATH, PATCHED), timeout=90)
    steps.append({"step": "bind-mount QtCarServer", "ok": ok and "mounted" in (o or ""),
                  "detail": (o or e).strip()})
    if not (ok and "mounted" in (o or "")):
        _resume()
        return _done({"ok": False, "msg": "bind-mount 失败（xpin 未关闭或文件系统只读）",
                      "steps": steps})

    # 7) 记下入口偏移（status 回读字节用；/home 持久保留，重启后挂载失效不影响补丁本身）
    ssh_ok("mkdir -p /home/tesla/car-menu; printf '%%s' '%d' > %s; echo ok" % (loc["off"], NOFLASH_OFF),
           timeout=30)

    # 8) 重启服务（已映射旧映像的进程不重启不生效）
    if do_restart:
        ok, o, e = ssh_ok("sv restart %s 2>/dev/null || sv start %s 2>/dev/null; sleep 8; "
                          "sv status %s 2>/dev/null | head -1" % (SVC, SVC, SVC), timeout=90)
        steps.append({"step": "重启 QtCarServer", "ok": ok, "detail": (o or e).strip()})
    elif not deferred:
        _resume()   # 独立 CLI --no-restart：不把刚停掉的服务留在停止态
    bad = [s for s in steps if not s["ok"]]
    if not bad:
        note_state("noflash", True)
    return _done({"ok": not bad,
                  "msg": "开摄像头不再闪灯（只短路口 headlightTimerTick，视频/音频与其它灯光逻辑原厂未动）"
                         if not bad else "有步骤失败：%s" % ", ".join(s["step"] for s in bad),
                  "steps": steps})


def revert_noflash():
    """回滚不闪灯：入口 3 字节写回 41 57 41；没别的补丁在用这份副本就卸挂载 + 删副本。"""
    if not tunnel_up():
        return {"ok": False, "msg": "SSH 隧道未连通"}
    steps = []

    ok, o, _ = ssh_ok("test -f %s && echo ok" % PATCHED, timeout=20)
    if not (ok and "ok" in (o or "")):
        note_state("noflash", False)
        steps.append({"step": "还原 headlightTimerTick 入口", "ok": True, "detail": "无补丁副本，跳过"})
        return {"ok": True, "steps": steps, "msg": "没有不闪灯补丁副本，无需回滚"}

    loc, lerr = _hl_locate(PATCHED)
    if loc is None:
        return {"ok": False, "msg": "定位 headlightTimerTick 失败：" + lerr, "steps": steps}
    steps.append({"step": "定位 headlightTimerTick（按符号名）", "ok": True,
                  "detail": "0x%X，入口 %s" % (loc["off"], loc["old3"])})

    stopped = False
    if loc["old3"] == HEADLIGHT_NEW:
        ok, o, e = ssh_ok("sv stop %s 2>/dev/null; sleep 1; echo stopped" % SVC, timeout=30)
        stopped = True
        okw, ow, ew = ssh_ok(hexdd_at(PATCHED, loc["off"], HEADLIGHT_OLD), timeout=40)
        got = ""
        if okw:
            _ok, og, _ = ssh_ok("od -An -v -tx1 -j %d -N 3 %s 2>/dev/null | tr -d ' \\n'"
                                % (loc["off"], PATCHED), timeout=30)
            got = (og or "").strip().lower()
        steps.append({"step": "还原入口原字节（%s → %s）" % (HEADLIGHT_NEW, HEADLIGHT_OLD),
                      "ok": okw and got == HEADLIGHT_OLD,
                      "detail": "回读 %s" % (got or (ew or ow or "").strip()[:120])})
        if not (okw and got == HEADLIGHT_OLD):
            if stopped:
                ssh_ok("sv start %s 2>/dev/null || sv restart %s 2>/dev/null; echo up" % (SVC, SVC),
                       timeout=60)
            return {"ok": False, "msg": "还原入口字节失败", "steps": steps}
    else:
        steps.append({"step": "还原入口原字节", "ok": True, "detail": "入口已是原厂字节，无需还原"})

    # 副本还有人在用（A 区 / 能力全放开）→ 只还原字节，不卸挂载不删副本
    if _is_mounted(BINPATH) and _qtc_shared_other_active():
        steps.append({"step": "保留 QtCarServer 共享副本", "ok": True,
                      "detail": "A 区 / 能力全放开 仍在使用这份副本与挂载"})
    else:
        if not stopped:
            ok, o, e = ssh_ok("sv stop %s 2>/dev/null; sleep 1; echo stopped" % SVC, timeout=30)
            stopped = True
        if _is_mounted(BINPATH):
            uok, udet = _umount_all(BINPATH)
            steps.append({"step": "卸载 QtCarServer bind-mount", "ok": uok, "detail": udet})
        ok, o, e = ssh_ok("rm -f %s %s; echo cleaned" % (PATCHED, NOFLASH_OFF), timeout=60)
        steps.append({"step": "清理 QtCarServer 副本", "ok": ok, "detail": (o or e).strip()})

    ok, o, e = ssh_ok("sv restart %s 2>/dev/null || sv start %s 2>/dev/null; sleep 6; "
                      "sv status %s 2>/dev/null | head -1" % (SVC, SVC, SVC), timeout=90)
    steps.append({"step": "重启 QtCarServer", "ok": ok, "detail": (o or e).strip()})

    bad = [s for s in steps if not s["ok"]]
    if not bad:
        note_state("noflash", False)
    return {"ok": not bad, "steps": steps,
            "msg": "已回滚不闪灯" if not bad else "回滚有未完成步骤：%s" % ", ".join(s["step"] for s in bad)}


def _noflash_ready():
    """「开摄像头不闪灯」是否生效：QtCarServer 副本已挂载 且 headlightTimerTick 入口 == 31 c0 c3。

    偏移读 /home/tesla/car-menu/noflash.off（apply 时记下，/home 持久保留）。没这个文件
    就不认（免得每次刷新状态都在 25 MB 的副本上重跑一遍符号定位）；车机重启后挂载层
    没了，本就是 False。
    """
    if not _is_mounted(BINPATH):
        return False
    ok, o, _ = ssh_ok("test -f %s && echo ok" % PATCHED, timeout=20)
    if not (ok and "ok" in (o or "")):
        return False
    ok, o, _ = ssh_ok("cat %s 2>/dev/null" % NOFLASH_OFF, timeout=20)
    s = (o or "").strip()
    if not s.isdigit():
        return False
    off = int(s)
    ok, o, _ = ssh_ok("od -An -v -tx1 -j %d -N 3 %s 2>/dev/null | tr -d ' \\n'" % (off, PATCHED),
                      timeout=30)
    return (o or "").strip().lower() == HEADLIGHT_NEW


def _is_mounted(target):
    ok, o, _ = ssh_ok("awk -v t=%s '$2==t{print 1}' /proc/mounts 2>/dev/null" % target, timeout=30)
    return bool((o or "").strip())


# ---------------------------------------------------------------- 持久副本 / 旧路径清理
#
# 补丁副本从 /var/car-menu（易失）迁到 /home/tesla/car-menu（持久）后，车机 OTA
# 升级固件时旧固件的 libGUI.patch / libVAPI.patch / layout.json / gui_guard.json
# 还会留在 /home，若不校验指纹就会被直接复用到新固件库上（ABI 不匹配 → QtCar 崩溃）。
# 所以在原厂库未挂载时比对其 size:mtime 指纹（记录在 orig_meta.json）：
#   1) 指纹不符（或没有记录）→ 删除陈旧副本与 layout/gui_guard/noflash.off，
#      立即按当前 /usr 原厂库重建副本并记录新指纹；
#   2) 目标库已挂载 → 不动（正被运行中的进程使用）。
# 同时清理旧版本遗留的 /var/car-menu 及来自该路径的挂载（升级未重启时的挂载错位）。

CAR_MENU = "/home/tesla/car-menu"
ORIG_META = CAR_MENU + "/orig_meta.json"
LEGACY_CM = "/var/car-menu"


def _shq(s):
    """单引号包裹（内嵌单引号转义），用于把 JSON 安全写进车机文件。"""
    return "'" + str(s).replace("'", "'\\''") + "'"


def _parse_orig_meta(text):
    s = (text or "").strip()
    if not s:
        return {}
    # 容忍标记行前后残留（如 mock/回显里的 "echo "）
    i, j = s.find("{"), s.rfind("}")
    if i >= 0 and j > i:
        s = s[i:j + 1]
    try:
        m = json.loads(s)
        return m if isinstance(m, dict) else {}
    except Exception:
        return {}


def _orig_meta():
    ok, o, _ = ssh_ok("cat %s 2>/dev/null" % ORIG_META, timeout=30)
    if not ok:
        return {}
    return _parse_orig_meta(o)


def stale_copies(infos, meta):
    """按原厂指纹挑出陈旧副本（纯函数，便于单测）。

    infos: [{"orig", "copy", "fp", "exists": bool, "mounted": bool}]
    规则：已挂载的不动；副本不存在的不动；未挂载且副本存在，但记录的原厂指纹
    （orig_meta.json）缺失或与当前 /usr 原厂库指纹不同 → 陈旧。
    """
    out = []
    for x in (infos or []):
        orig = x.get("orig")
        copy = x.get("copy")
        if not orig or not copy:
            continue
        if x.get("mounted"):
            continue
        if not x.get("exists"):
            continue
        fp = x.get("fp") or ""
        if not fp:
            continue
        rec = (meta or {}).get(orig)
        rec_fp = rec.get("fp") if isinstance(rec, dict) else None
        if rec_fp != fp:
            out.append((orig, copy))
    return out


def cleanup_stale_copies(stale_info, meta, clean_extra=()):
    """删除陈旧副本 → 按当前原厂库重建 → 更新 orig_meta.json（一条 ssh）。

    stale_info: [{"orig", "copy", "fp"}]
    clean_extra: 一并删除的辅助文件（layout.json / gui_guard.json / noflash.off）；
      noflash.off 仅在 QtCarServer 未挂载时删（挂着说明不闪灯补丁仍在生效）。
    """
    if not stale_info:
        return {"ok": True, "detail": "无陈旧副本", "meta": meta or {}}
    merged = dict(meta or {})
    extra = [x for x in (clean_extra or ()) if x]
    rm = [x["copy"] for x in stale_info] + [x for x in extra if x != NOFLASH_OFF]
    steps = ["mkdir -p %s" % CAR_MENU]
    if rm:
        steps.append("rm -f %s" % " ".join(rm))
    if NOFLASH_OFF in extra:
        steps.append("if ! awk -v t=%s '$2==t' /proc/mounts 2>/dev/null | grep -q .; "
                     "then rm -f %s; fi" % (BINPATH, NOFLASH_OFF))
    for x in stale_info:
        steps.append("cp -f %s %s && chmod 644 %s" % (x["orig"], x["copy"], x["copy"]))
        if x.get("fp"):
            merged[x["orig"]] = {"fp": x["fp"]}
    steps.append("printf '%%s' %s > %s" % (_shq(json.dumps(merged, ensure_ascii=False)), ORIG_META))
    cmd = " && ".join(steps) + " && echo cleaned"
    ok, o, e = ssh_ok(cmd, timeout=180)
    good = bool(ok and "cleaned" in (o or ""))
    return {"ok": good, "detail": (o or e or "").strip()[-200:],
            "meta": merged if good else (meta or {})}


def _copy_probe_cmd(pairs):
    lines = ["echo __CM__"]
    for i, (orig, copy) in enumerate(pairs):
        lines.append("printf 'FP %d %%s\\n' \"$(stat -c '%%s:%%Y' %s 2>/dev/null)\"" % (i, orig))
        lines.append("printf 'EX %d %%s\\n' \"$([ -f %s ] && echo 1 || echo 0)\"" % (i, copy))
        lines.append("printf 'MT %d %%s\\n' \"$(awk -v t=%s '$2==t{print 1}' /proc/mounts "
                     "2>/dev/null)\"" % (i, orig))
    lines.append("echo __MB__")
    lines.append("cat %s 2>/dev/null" % ORIG_META)
    lines.append("echo")
    lines.append("echo __ME__")
    lines.append("echo __CE__")
    return "; ".join(lines)


def _parse_copy_probe(out):
    s = out or ""
    if "__CM__" not in s or "__CE__" not in s:
        return None
    body = s.split("__CM__", 1)[1].split("__CE__", 1)[0]
    meta_txt, main = "", body
    if "__MB__" in body and "__ME__" in body:
        meta_txt = body.split("__MB__", 1)[1].split("__ME__", 1)[0]
        main = body.split("__MB__", 1)[0]
    infos = {}
    for line in main.splitlines():
        p = line.split()
        if len(p) < 3 or not p[1].isdigit():
            continue
        i = int(p[1])
        rec = infos.setdefault(i, {})
        if p[0] == "FP":
            rec["fp"] = p[2]
        elif p[0] == "EX":
            rec["exists"] = p[2] == "1"
        elif p[0] == "MT":
            rec["mounted"] = bool(p[2])
    ordered = [infos.get(i, {}) for i in range(max(infos.keys()) + 1)] if infos else []
    return ordered, _parse_orig_meta(meta_txt)


def sync_copies(pairs, clean_extra=()):
    """校验持久副本与当前 /usr 原厂库是否同源（OTA 陈旧副本清理 + 重建）。

    pairs: [(orig_path, copy_path), ...]
    返回 {"ok", "stale": [copy...], "mounted": [orig...], "fp": {orig: fp},
          "meta": {...}, "detail"}。
    ssh 输出无法识别（如离线 mock）时不做任何删除。
    """
    res = {"ok": True, "stale": [], "mounted": [], "fp": {}, "meta": {}, "detail": ""}
    pairs = [(o, c) for (o, c) in (pairs or []) if o and c]
    if not pairs:
        return res
    ok, out, _e = ssh_ok(_copy_probe_cmd(pairs), timeout=60)
    parsed = _parse_copy_probe(out) if ok else None
    if parsed is None:
        return res
    ordered, meta = parsed
    res["meta"] = meta
    infos = []
    for i, (orig, copy) in enumerate(pairs):
        rec = ordered[i] if i < len(ordered) and isinstance(ordered[i], dict) else {}
        info = {"orig": orig, "copy": copy, "fp": rec.get("fp") or "",
                "exists": bool(rec.get("exists")), "mounted": bool(rec.get("mounted"))}
        infos.append(info)
        if info["mounted"]:
            res["mounted"].append(orig)
        # 已挂载时 stat /usr 路径看到的是补丁副本的新 mtime，绝不能当作原厂指纹记录，
        # 否则正常重启（挂载消失、原厂 mtime 恢复）后会被误判为跨固件 OTA 陈旧。
        elif info["fp"]:
            res["fp"][orig] = info["fp"]
    stale = stale_copies(infos, meta)
    if not stale:
        return res
    res["stale"] = [c for _o, c in stale]
    stale_info = [{"orig": o, "copy": c,
                   "fp": next((x["fp"] for x in infos if x["orig"] == o), "")}
                  for o, c in stale]
    r = cleanup_stale_copies(stale_info, meta, clean_extra)
    res["ok"] = r["ok"]
    res["detail"] = r["detail"]
    res["meta"] = r["meta"]
    return res


def record_copy_meta(sync_res):
    """副本刚建好后记录当前原厂指纹（已一致时不发 ssh）。

    已挂载的库防御性跳过：挂载中 stat 原厂路径拿到的是补丁副本 mtime。
    """
    if not sync_res:
        return True
    mounted = set(sync_res.get("mounted") or ())
    fp = sync_res.get("fp") or {}
    if not fp:
        return True
    meta = dict(sync_res.get("meta") or {})
    changed = {}
    for orig, v in fp.items():
        if orig in mounted:
            continue
        cur = meta.get(orig) if isinstance(meta.get(orig), dict) else {}
        if cur.get("fp") != v:
            changed[orig] = {"fp": v}
    if not changed:
        return True
    meta.update(changed)
    ok, _o, _e = ssh_ok("mkdir -p %s && printf '%%s' %s > %s && echo ok"
                        % (CAR_MENU, _shq(json.dumps(meta, ensure_ascii=False)), ORIG_META),
                        timeout=30)
    if ok:
        sync_res["meta"] = meta
    return ok


def _marker_text(text, start, end):
    """取标记 start/end 之间的文本；缺标记返回 None。"""
    s = text or ""
    if start not in s or end not in s:
        return None
    return s.split(start, 1)[1].split(end, 1)[0]


def _ld_flag(text):
    """解析输出里的 `LD 0/1` 行（/var/car-menu 目录是否存在）。"""
    for line in (text or "").splitlines():
        p = line.split()
        if len(p) == 2 and p[0] == "LD":
            return p[1] == "1"
    return False


def legacy_mount_targets(mountinfo):
    """从 /proc/self/mountinfo 文本找出源在旧路径 /var/car-menu 下的 bind-mount。

    Linux /proc/mounts 第 1 列是底层设备名，不是 bind 源路径；bind 源只在
    /proc/self/mountinfo 第 4 列 root（相对文件系统挂载点根目录）：
      - /var 独立分区：root 形如 /car-menu/libGUI.patch，设备号 = /var 的设备号；
      - /var 在根分区：root 形如 /var/car-menu/libGUI.patch，设备号 = / 的设备号。
    返回 [(root, mountpoint)]；挂载点本身是 /var/car-menu 的条目跳过。
    """
    rows = []
    for line in (mountinfo or "").splitlines():
        p = line.split()
        if len(p) < 7 or "-" not in p:
            continue
        if p.index("-") < 6:
            continue
        rows.append((p[2], p[3], p[4]))
    var_dev = None
    root_dev = None
    for dev, _root, mp in rows:
        if mp == "/var":
            var_dev = dev
        elif mp == "/":
            root_dev = dev
    if var_dev is None:
        var_dev = root_dev
    if not var_dev:
        return []
    out = []
    for dev, root, mp in rows:
        if dev != var_dev:
            continue
        if mp == LEGACY_CM:
            continue
        if (root == "/car-menu" or root.startswith("/car-menu/")
                or root == LEGACY_CM or root.startswith(LEGACY_CM + "/")):
            out.append((root, mp))
    return out


def mount_copy_cmd(orig, copy):
    """把 copy bind-mount 覆盖 orig 的 shell 命令（同源 inode 判断 + 失败回滚）。

    - 目标已挂载且与 copy 是同一 inode（stat -c '%d:%i' 相等）→ echo mounted，不叠层；
    - 目标挂着别的来源（旧 /var/car-menu 或已重建的副本）→ 先逐层卸载再挂新副本；
    - remount,bind,exec 失败回滚刚挂上的层并输出 remount_failed。
    """
    return (
        "I=$(stat -c '%%d:%%i' %s 2>/dev/null); J=$(stat -c '%%d:%%i' %s 2>/dev/null); "
        "if awk -v t=%s '$2==t' /proc/mounts 2>/dev/null | grep -q . && "
        "[ -n \"$I\" ] && [ \"$I\" = \"$J\" ]; then echo mounted; "
        "else "
        "if awk -v t=%s '$2==t' /proc/mounts 2>/dev/null | grep -q .; then "
        "i=0; while [ $i -lt 8 ] && "
        "[ \"$(awk -v t=%s '$2==t' /proc/mounts 2>/dev/null | wc -l | tr -d ' ')\" != 0 ]; do "
        "umount %s 2>/dev/null || umount -l %s 2>/dev/null; sleep 1; i=$((i+1)); done; "
        "fi; "
        "if mount --bind %s %s; then "
        "if mount -o remount,bind,exec,nosuid,nodev %s; then "
        "awk -v t=%s '$2==t{print \"mounted\"}' /proc/mounts 2>/dev/null; "
        "else umount %s 2>/dev/null; echo remount_failed; fi; fi; fi"
        % (orig, copy, orig, orig, orig, orig, orig, copy, orig, orig, orig, orig)
    )


def legacy_cleanup():
    """清理旧路径 /var/car-menu 与来自旧路径的挂载。

    老版本把补丁副本放在 /var/car-menu，升级后新版本只操作 /home/tesla/car-menu：
    - 先按 /proc/self/mountinfo 找出源在旧路径的 bind-mount 并卸载（-l 兜底），
      确认没有残留旧挂载后才删目录（避免删除仍被挂载的旧副本，或空间根本不释放）；
    - 删除后复查目录是否真的消失，失败明确返回 ok=False。
    返回 {"ok", "skipped", "mounts": [(root, mountpoint)], "remaining": [...],
          "removed": bool, "exists_after": bool, "detail"}。
    """
    cmd0 = ("echo __MI0__; cat /proc/self/mountinfo 2>/dev/null; echo __MI0E__; "
            "printf 'LD %s\\n' \"$([ -e /var/car-menu ] && echo 1 || echo 0)\"")
    ok, o, e = ssh_ok(cmd0, timeout=60)
    mi_txt = _marker_text(o, "__MI0__", "__MI0E__")
    if not ok or mi_txt is None:
        # 无法识别输出（离线 mock 等）：不做任何事
        return {"ok": True, "skipped": True, "mounts": [], "remaining": [],
                "removed": False, "exists_after": False, "detail": ""}
    targets = legacy_mount_targets(mi_txt)
    has_dir = _ld_flag(o)
    if not targets and not has_dir:
        return {"ok": True, "skipped": False, "mounts": [], "remaining": [],
                "removed": False, "exists_after": False, "detail": "无旧路径残留"}
    remaining = list(targets)
    exists_after = has_dir
    if targets:
        tgt = " ".join(t for _r, t in targets)
        cmd1 = ("for t in %s; do umount \"$t\" 2>/dev/null || umount -l \"$t\" 2>/dev/null; done; "
                "echo __MI1__; cat /proc/self/mountinfo 2>/dev/null; echo __MI1E__; "
                "printf 'LD %%s\\n' \"$([ -e /var/car-menu ] && echo 1 || echo 0)\"") % tgt
        ok1, o1, e1 = ssh_ok(cmd1, timeout=90)
        mi1 = _marker_text(o1, "__MI1__", "__MI1E__")
        remaining = legacy_mount_targets(mi1) if mi1 is not None else list(targets)
        exists_after = _ld_flag(o1)
        if not ok1 or remaining:
            detail = ("旧路径挂载未清干净：%s"
                      % "; ".join("%s→%s" % m for m in remaining)[:160] if remaining
                      else "卸载旧路径挂载命令失败：%s" % (e1 or o1 or "").strip()[:160])
            return {"ok": False, "skipped": False, "mounts": targets, "remaining": remaining,
                    "removed": False, "exists_after": exists_after, "detail": detail}
    rem = False
    if exists_after:
        cmd2 = ("R=0; if [ -e /var/car-menu ]; then rm -rf /var/car-menu 2>/dev/null; "
                "if [ -e /var/car-menu ]; then R=0; else R=1; fi; fi; echo \"AFTER rem=$R\"")
        ok2, o2, e2 = ssh_ok(cmd2, timeout=90)
        rem = bool(ok2 and "AFTER rem=1" in (o2 or ""))
        exists_after = not rem
        if not rem:
            return {"ok": False, "skipped": False, "mounts": targets, "remaining": [],
                    "removed": False, "exists_after": exists_after,
                    "detail": "删除 /var/car-menu 失败：%s" % (e2 or o2 or "").strip()[:160]}
    if targets:
        detail = ("已卸载旧路径挂载 %d 个%s"
                  % (len(targets), "，并删除 /var/car-menu" if rem else ""))
    elif rem:
        detail = "已删除 /var/car-menu"
    else:
        detail = "无旧路径残留"
    return {"ok": True, "skipped": False, "mounts": targets, "remaining": [],
            "removed": rem, "exists_after": exists_after, "detail": detail}


def ensure_persist_copies():
    """安全时机：清旧 /var/car-menu + 校验 GUI/VAPI 持久副本（跨固件 OTA 防陈旧）。"""
    lg = legacy_cleanup()
    pairs = [(GUI_LIB, GUI_COPY), (VAPI_LIB, VAPI_COPY)]
    sc = sync_copies(pairs, (CAR_MENU + "/layout.json", GUI_GUARD, NOFLASH_OFF))
    if sc.get("stale"):
        _DYN_CACHE.clear()
    return lg, sc


# ---------------------------------------------------------------- 状态

def status():
    if not tunnel_up():
        return {"ok": False, "msg": "SSH 隧道未连通（先做① U 盘 Root，再启动服务）"}

    cmd = (
        "echo '__BEGIN__';"
        "echo \"xpin=$(cat %s 2>/dev/null || echo NA)\";"
        "echo \"bin=$(ls -l %s 2>/dev/null | awk '{print $5}')\";"
        "echo \"patched=$(ls -l %s 2>/dev/null | awk '{print $5}')\";"
        "echo \"mounted=$(awk '$2==\"%s\"{print \"yes\"}' /proc/mounts)\";"
        "echo \"flag=$([ -e %s ] && echo yes || echo no)\";"
        "echo \"svc=$(sv status %s 2>/dev/null | head -1)\";"
        "echo \"sv=$(sv list 2>/dev/null | grep -c . )\";"
        "echo \"hlmount=$(awk '$2==\"%s\"{print \"yes\"}' /proc/mounts)\";"
        "echo \"hlrun=$(sv status %s 2>/dev/null | head -1)\";"
        "echo \"camdv=$(/usr/local/bin/lv %s 2>/dev/null || echo NA)\";"
        "echo \"vapim=$(awk '$2==\"%s\"{print \"yes\"}' /proc/mounts)\";"
        "/usr/local/bin/ldvs 2>/dev/null | grep -E 'CamViewerServiceEnabled' || true;"
        "echo '__END__'"
    ) % (XPIN, BINPATH, PATCHED, BINPATH, FLAG, SVC, HERMES_RUN, HERMES_SVC, CAM_DV, VAPI_LIB)

    ok, o, e = ssh_ok(cmd, timeout=40)
    if not ok or "__BEGIN__" not in o:
        return {"ok": False, "msg": "读取车机状态失败：%s" % (e or "无输出")}

    body = o.split("__BEGIN__", 1)[1].split("__END__", 1)[0]
    d = {}
    flags = {}
    for line in body.splitlines():
        line = line.strip()
        if not line:
            continue
        if "=" in line:
            k, _, v = line.partition("=")
            d[k.strip()] = v.strip()
    flags["xpin_off"] = d.get("xpin") in ("0", "NA")   # NA = 无 xpin 模块（fsd-cn），等同已关
    flags["bind_mounted"] = bool(d.get("mounted"))
    flags["flag_file"] = d.get("flag") == "yes"
    flags["patched_bin"] = bool(d.get("patched"))

    # GUI 守卫状态：副本两处补丁字节在，且已挂到原库上
    m = _gui_meta()
    gui_ok = gui_guard_active()
    okg, og, _ = ssh_ok("awk -v t=%s '$2==t{print 1}' /proc/mounts 2>/dev/null" % GUI_LIB,
                        timeout=30)
    flags["gui_mounted"] = bool((og or "").strip())
    flags["gui_guarded"] = gui_ok and flags["gui_mounted"]
    d["gui"] = "yes" if gui_ok else "no"
    d["guimount"] = "yes" if flags["gui_mounted"] else "no"

    # 实时画面：hermes-livestream 门控副本已挂上 + 摄像头 DataValue 为 true
    flags["live_gated_off"] = bool(d.get("hlmount"))
    cam = (d.get("camdv") or "").strip().strip('"').strip("'").lower()
    flags["live_cam_dv"] = cam == "true"
    flags["live_ready"] = flags["live_gated_off"] and flags["live_cam_dv"]

    # 摄像头能力全放开：三库副本都挂载（VAPI 只有「能力全放开」才会挂 → 用它当判据）
    flags["webcam_full_ready"] = (flags.get("bind_mounted") and flags.get("gui_mounted")
                                  and (d.get("vapim") == "yes"))

    # 开摄像头不闪灯：QtCarServer 副本 headlightTimerTick 入口 3 字节 == 31 c0 c3 且已挂上
    flags["noflash_ready"] = _noflash_ready()

    missing = []
    if d.get("bin") in (None, "", "0"):
        missing.append("找不到 %s（这台车机可能不是 Ryzen MCU3）" % BINPATH)

    return {"ok": True, "raw": d, "flags": flags, "missing": missing,
            "firmware_note": "偏移与固件版本强相关；升级后需用「定位偏移」重新核对"}


# ---------------------------------------------------------------- 启用

def apply(patches=None, do_restart=True, defer_restart=False):
    deferred = bool(defer_restart and not do_restart)
    touched = set()

    def _done(res):
        res.setdefault("services", sorted(touched))
        return res

    if not tunnel_up():
        return _done({"ok": False, "msg": "SSH 隧道未连通"})
    steps = []

    # 0a) 清旧 /var/car-menu 与来自旧路径的挂载（升级未重启时避免挂载错位 / /var 继续满）
    lg = legacy_cleanup()
    if lg.get("mounts") or lg.get("removed") or not lg.get("ok"):
        steps.append({"step": "清理旧路径 /var/car-menu", "ok": bool(lg.get("ok")),
                      "detail": lg.get("detail") or ""})
        if not lg.get("ok"):
            return _done({"ok": False, "msg": "清理旧路径 /var/car-menu 失败：%s"
                          % (lg.get("detail") or ""), "steps": steps})

    # 0) 按符号名定位 QtCarServer 三处（不再用写死的偏移：偏移随固件变，写死会打错函数，
    #    而旧「回读校验」只核对写入、不会发现打错位置 → 假绿）。
    if patches is None:
        patches, lerr = _locate_qcs_patches()
        if patches is None:
            return _done({"ok": False, "msg": "定位 QtCarServer 补丁点失败：" + lerr, "steps": steps})
        steps.append({"step": "定位 QtCarServer 三处入口（按符号名）", "ok": True,
                      "detail": " / ".join("%s@0x%X" % (p["what"], p["offset"]) for p in patches)})
    else:
        patches = list(patches)
        steps.append({"step": "使用自定义补丁表", "ok": True, "detail": "%d 处" % len(patches)})

    # 1) 关 xpin：bind-mount 覆盖可执行文件会被 xpin 拒（buried_kind="verity"）；
    #    无 xpin 模块的固件（fsd-cn）跳过即可。
    ok, det, _skipped = xpin_off()
    steps.append({"step": "关闭 xpin", "ok": ok, "detail": det})
    if not ok:
        return _done({"ok": False, "msg": "关闭 xpin 失败：%s" % det, "steps": steps})

    # 2) 停服务再复制，避免 "Text file busy"
    ok, o, e = ssh_ok("sv stop %s 2>/dev/null; echo stopped" % SVC, timeout=30)
    steps.append({"step": "停止 QtCarServer", "ok": ok, "detail": (o or e).strip()})
    touched.add(SVC)

    # 2b) 之前挂过的层先卸干净（否则 cp 读到的是旧补丁副本，而且还会叠层）
    if _is_mounted(BINPATH):
        uok, udet = _umount_all(BINPATH)
        steps.append({"step": "卸掉 QtCarServer 旧挂载层", "ok": uok, "detail": udet})

    # 3) 复制 + patch
    cmds = ["cp %s %s" % (BINPATH, PATCHED), "chmod 755 %s" % PATCHED]
    for p in patches:
        cmds.append(hexdd(p["offset"], p["new"]))
    ok, o, e = ssh_ok(" && ".join(cmds), timeout=60)
    steps.append({"step": "复制并打补丁（%d 处）" % len(patches), "ok": ok,
                  "detail": (o or e).strip()[-400:]})
    if not ok:
        return _done({"ok": False, "msg": "打补丁失败：%s" % e, "steps": steps})

    # 4) 回读校验：确认每处字节都真的变了
    checks = []
    for p in patches:
        c = "dd if=%s bs=1 skip=%d count=%d 2>/dev/null | od -An -tx1 | tr -d ' \\n'" % (
            PATCHED, p["offset"], len(p["new"]) // 2)
        ok2, o2, _ = ssh_ok(c, timeout=20)
        got = (o2 or "").strip().lower()
        checks.append({"id": p["id"], "expect": p["new"].lower(), "got": got,
                       "ok": got == p["new"].lower()})
    steps.append({"step": "回读校验补丁字节", "ok": all(x["ok"] for x in checks),
                  "detail": "; ".join("#%d %s" % (x["id"], "ok" if x["ok"] else
                                                  "期望%s得%s" % (x["expect"], x["got"]))
                                      for x in checks)})

    # 4b) 共享副本刚被整份 cp 重置过 → 之前打过的「不闪灯」入口短路会丢，按记录补回
    if _state_flag("noflash"):
        loc, _lerr = _hl_locate(PATCHED)
        if loc is not None and loc["old3"] == HEADLIGHT_OLD:
            ssh_ok(hexdd_at(PATCHED, loc["off"], HEADLIGHT_NEW), timeout=40)
            _ok, og, _ = ssh_ok("od -An -v -tx1 -j %d -N 3 %s 2>/dev/null | tr -d ' \\n'"
                                % (loc["off"], PATCHED), timeout=30)
            gotn = (og or "").strip().lower()
            if gotn == HEADLIGHT_NEW:
                # 记下入口偏移：重启后 restore.py 只跑 apply()（4b 步补回字节），
                # status 的 _noflash_ready() 要靠这个文件回读 3 字节
                ssh_ok("mkdir -p /home/tesla/car-menu && printf '%%s' '%d' > %s"
                       % (loc["off"], NOFLASH_OFF), timeout=30)
            checks.append({"id": 7, "expect": HEADLIGHT_NEW, "got": gotn, "ok": gotn == HEADLIGHT_NEW})
            steps.append({"step": "补回不闪灯入口短路（共享副本被重置）", "ok": gotn == HEADLIGHT_NEW,
                          "detail": "headlightTimerTick@0x%X → %s" % (loc["off"], gotn or "?")})

    # 5) bind-mount（挂之前再确认没有残留层）
    ok, o, e = ssh_ok("mount --bind %s %s && awk '$2==\"%s\"{print \"mounted\"}' /proc/mounts"
                      % (PATCHED, BINPATH, BINPATH), timeout=40)
    steps.append({"step": "bind-mount 覆盖", "ok": ok and "mounted" in o,
                  "detail": (o or e).strip()})
    if not (ok and "mounted" in o):
        return _done({"ok": False, "msg": "bind-mount 失败（xpin 未关闭或文件系统只读）：%s" % e,
                      "steps": steps})

    # 6) 起服务
    if do_restart:
        ok, o, e = ssh_ok("sv start %s 2>/dev/null || sv restart %s 2>/dev/null; "
                          "sleep 8; sv status %s 2>/dev/null | head -1"
                          % (SVC, SVC, SVC), timeout=60)
        steps.append({"step": "重启 QtCarServer", "ok": ok, "detail": (o or e).strip()})
    elif not deferred:
        # 独立 CLI --no-restart：第 2 步停掉的服务要拉回来，不能留在停止态
        ok, o, e = ssh_ok("sv start %s 2>/dev/null || sv restart %s 2>/dev/null; "
                          "sleep 3; sv status %s 2>/dev/null | head -1"
                          % (SVC, SVC, SVC), timeout=60)
        steps.append({"step": "启动 QtCarServer（--no-restart 不留在停止态）", "ok": ok,
                      "detail": (o or e).strip()})

    # 6b) GUI 守卫：GUI 里第三份 mobileDashcamViewerEnabled 也打恒 true，
    #     否则 remoteFeaturesChanged 会把标志文件 clearSentinel 删掉（标志文件变灰）
    gsteps, gchecks, gok = apply_gui(do_restart=do_restart)
    touched.add(GUI_SVC)
    steps.extend(gsteps)
    checks.extend(gchecks)
    if not gok:
        return _done({"ok": False,
                      "msg": "GUI 守卫失败（QtCarServer 部分已打上）：%s"
                             % ", ".join(s["step"] for s in gsteps if not s["ok"]),
                      "steps": steps, "checks": checks})

    # 7) 标志文件必须在服务起来之后建，否则被重启清掉
    ok, o, e = ssh_ok(
        "mkdir -p /tmp/dashcam && printf '\\n' > %s && chown tesla:tesla %s "
        "&& chmod 770 %s && echo created" % (FLAG, FLAG, FLAG), timeout=30)
    steps.append({"step": "创建远程录像标志文件", "ok": ok and "created" in o,
                  "detail": (o or e).strip()})

    # 8) 持久开关（defer_restart 时车机服务还没起来，延后到统一重启后再写）
    if not deferred:
        ok, o, e = ssh_ok("/usr/local/bin/sdv FEATURE_CamViewerServiceEnabled true && "
                          "/usr/local/bin/sdv GUI_CamViewerServiceEnabled true && echo sdv_ok", timeout=40)
        steps.append({"step": "持久开关（sdv）", "ok": ok and "sdv_ok" in (o or ""),
                      "detail": (o or e).strip()[-300:]})
    else:
        steps.append({"step": "持久开关（sdv，延后到统一重启后）", "ok": True, "detail": "deferred"})

    # 9) 实时画面（Live Camera）：hermes-livestream 去 factory 门控 + GUI_mobileCameraAccessEnabled
    lsteps, lok = apply_live(do_restart=do_restart, defer_restart=defer_restart)
    touched.add(HERMES_SVC)
    steps.extend(lsteps)
    if not lok:
        return _done({"ok": False,
                      "msg": "实时画面部分失败（哨兵回放已打上）：%s"
                             % ", ".join(s["step"] for s in lsteps if not s["ok"]),
                      "steps": steps, "checks": checks})

    bad = [s for s in steps if not s["ok"]]
    if not bad:
        note_state("mcu", True)
    return _done({"ok": not bad,
                  "msg": "已启用。请在手机上完全退出 Tesla App 再重开 → 安全页 → 行车记录仪查看器；"
                         "实时画面需开哨兵模式 + 手机端 LSPosed 模块"
                         if not bad else "有步骤失败：%s" % ", ".join(s["step"] for s in bad),
                  "steps": steps, "checks": checks})


# ---------------------------------------------------------------- 回滚

def revert():
    if not tunnel_up():
        return {"ok": False, "msg": "SSH 隧道未连通"}
    steps = []
    # 先还原 GUI 侧（要在删标志文件之前；不然 qtcar 重启后可能又把它删了）
    steps.extend(revert_gui())
    steps.extend(revert_live())
    # 「不闪灯」跟 A 区 / 能力全放开 共用同一份 QtCarServer 副本，下面整份删掉时它也跟着没了
    had_noflash = _state_flag("noflash")

    # 卸载 QtCarServer 的 bind-mount：先停服务（进程映射着 → EBUSY），再逐层卸 + -l 兜底
    ok, o, e = ssh_ok("sv stop %s 2>/dev/null; sleep 2; echo stopped" % SVC, timeout=30)
    steps.append({"step": "停止 QtCarServer", "ok": ok, "detail": (o or e).strip()})
    uok, udet = _umount_all(BINPATH)
    steps.append({"step": "卸载 QtCarServer bind-mount", "ok": uok, "detail": udet})

    cmds = [
        ("删除补丁文件", "rm -f %s %s; echo removed" % (PATCHED, NOFLASH_OFF)),
        ("删除标志文件", "rm -f %s %s; echo removed" % (FLAG, FLAG_PHOTO)),
        ("恢复 xpin", None),  # 用 xpin_on()：无模块时跳过
        ("重启用原版", "sv start %s 2>/dev/null || sv restart %s 2>/dev/null; sleep 6; "
                   "sv status %s 2>/dev/null | head -1" % (SVC, SVC, SVC)),
        ("还原配置开关", "/usr/local/bin/sdv FEATURE_CamViewerServiceEnabled false; "
                    "/usr/local/bin/sdv GUI_CamViewerServiceEnabled false; echo done"),  # 还原走 best-effort，不因缺失失败
    ]
    for name, c in cmds:
        if c is None:
            okx, detx = xpin_on()
            steps.append({"step": name, "ok": okx, "detail": detx[-300:]})
            continue
        ok, o, e = ssh_ok(c, timeout=60)
        steps.append({"step": name, "ok": ok, "detail": (o or e).strip()[-300:]})
    bad = [s for s in steps if not s["ok"]]
    if not bad:
        note_state("mcu", False)
        note_state("live", False)
        if had_noflash:
            note_state("noflash", False)   # 副本已被整份删掉，记录一起清
    return {"ok": not bad,
            "msg": "已回滚，车机恢复原版 QtCarServer / libQtCarGUI" if not bad
                   else "回滚有未完成步骤：%s" % ", ".join(s["step"] for s in bad),
            "steps": steps}


# ---------------------------------------------------------------- 定位

def locate(binpath):
    """调用 qtcarserver.py 做本地定位。"""
    py = sys.executable or "python"
    tool = os.path.join(ROOT, "qtcarserver.py")
    try:
        p = subprocess.run([py, tool, "--bin", binpath],
                           capture_output=True, text=True, timeout=120)
        out = (p.stdout or "").strip()
        if p.returncode != 0:
            err = (p.stderr or out).strip()[-600:]
            if "capstone" in err or "elftools" in err:
                err += "\n提示：定位需要 capstone + pyelftools，执行 pip install capstone pyelftools"
            return {"ok": False, "msg": err}
        return json.loads(out)
    except json.JSONDecodeError:
        return {"ok": False, "msg": "定位工具输出无法解析：%s" % (p.stdout or "")[:300]}
    except Exception as e:
        return {"ok": False, "msg": "定位工具执行失败：%s" % e}


def pull_bin():
    """从车机拉 QtCarServer 到本机临时目录。"""
    if not tunnel_up():
        return {"ok": False, "msg": "SSH 隧道未连通"}
    dst = os.path.join(tempfile.gettempdir(), "QtCarServer")
    args = [_scp_exe(), "-i", SSH_KEY, "-P", SSH_PORT,
            "-o", "StrictHostKeyChecking=no", "-o", "UserKnownHostsFile=" + KNOWN_HOSTS,
            "-o", "ConnectTimeout=8", "-o", "BatchMode=yes",
            "%s:%s" % (TARGET, BINPATH), dst]
    try:
        p = subprocess.run(args, capture_output=True, text=True, timeout=180)
        if p.returncode != 0:
            return {"ok": False, "msg": "拉取失败：%s" % (p.stderr or "").strip()[-300:]}
        sz = os.path.getsize(dst)
        return {"ok": True, "path": dst, "size": sz}
    except Exception as e:
        return {"ok": False, "msg": "拉取失败：%s" % e}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--revert", action="store_true")
    ap.add_argument("--live", action="store_true", help="只做实时画面（hermes-livestream + 摄像头 DV）")
    ap.add_argument("--live-revert", action="store_true", help="回滚实时画面")
    ap.add_argument("--webcam-full", action="store_true", help="摄像头全能力放开（三库，按符号名）")
    ap.add_argument("--webcam-full-revert", action="store_true", help="回滚摄像头全放开")
    ap.add_argument("--noflash", action="store_true", help="开摄像头不闪灯（短路 headlightTimerTick）")
    ap.add_argument("--noflash-revert", action="store_true", help="回滚不闪灯")
    ap.add_argument("--no-restart", action="store_true")
    ap.add_argument("--locate", action="store_true", help="拉取车机二进制并定位偏移")
    ap.add_argument("--bin", help="已在本地的 QtCarServer 路径")
    ap.add_argument("--patches", help="JSON 数组，自定义补丁表")
    a = ap.parse_args()

    if a.status:
        emit(status())
    elif a.live:
        st, ok = apply_live(do_restart=not a.no_restart)
        emit({"ok": ok, "steps": st,
              "msg": "实时画面已启用（需开哨兵模式；手机端要 LSPosed 模块 + patched.bundle）" if ok
                     else "实时画面有步骤失败：%s" % ", ".join(s["step"] for s in st if not s["ok"])})
    elif a.live_revert:
        emit({"ok": True, "steps": revert_live(), "msg": "已回滚实时画面"})
    elif a.webcam_full:
        emit(apply_webcam_full(do_restart=not a.no_restart))
    elif a.webcam_full_revert:
        emit(revert_webcam_full())
    elif a.noflash:
        emit(apply_noflash(do_restart=not a.no_restart))
    elif a.noflash_revert:
        emit(revert_noflash())
    elif a.revert:
        emit(revert())
    elif a.locate:
        if a.bin:
            r = locate(a.bin)
            r["local_bin"] = a.bin
            emit(r)
        else:
            pr = pull_bin()
            if not pr.get("ok"):
                emit(pr); return
            r = locate(pr["path"])
            r["local_bin"] = pr["path"]
            emit(r)
    elif a.apply:
        patches = json.loads(a.patches) if a.patches else None
        emit(apply(patches, do_restart=not a.no_restart))
    else:
        emit({"ok": False, "msg": "需要 --status / --apply / --revert / --locate 之一"})


if __name__ == "__main__":
    main()
