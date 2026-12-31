#!/usr/bin/env python3
"""车机库补丁组引擎（Tesla INFOZ 2026.26.200.11）。

vent / theater / drivemodes / otahide / summon / fsd 六组共用 /home/tesla/car-menu 下同一份
副本 + bind-mount 覆盖 /usr 原件，所以不能各自独占文件：本引擎每组只改自己那
几处字节（绝对目标值），启用 / 回退互不影响，也不动 /usr 原件。

noelon 是另一类：17 个后台服务换成 sleep 桩 + odin 三个网络脚本改名（非二进制）。

子命令：
  --list                 组清单（id / title / desc / kind）
  --status [--id ID]     查状态（不给 --id 就一次查全部）
  --apply  --id ID       启用一组
  --revert --id ID       回滚一组
"""
import os
import sys
import json
import argparse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mcu_mod  # noqa: E402  复用同一套 SSH 隧道
from tesla_groups import GROUPS, BY_ID, FILES, XPIN  # noqa: E402

# ---------------------------------------------------------------- no-elon 常量
NOELON_SVCS = [
    "hermes-teleforce", "service-shell", "screenshare", "hermes-grablogs",
    "hermes-eventlogs", "hermes-historylogs", "hermes-livestream",
    "hermes-dynamic-triggers", "data-upload-manager", "canlogs",
    "urgent-canlogs", "gtw-logger", "drmlognotify", "paniclognotify",
    "crashlognotify", "shell-history-monitor", "bwlogger",
]
NE_STUB = "/var/lib/mcu-root-utils/no_elon/disabled.run"
NE_MARK = "#__no_elon_stub__"
ODIN_W = "/home/tesla/car-menu/odin"
ODIN_FILES = [
    ("/opt/odin/odin_bundle/odin_bundle/networks/Common/lib/ICE_INFO_EXECUTE-SCRIPT.py",
     "ICE_INFO_EXECUTE-SCRIPT.py", "inputScript.value", "inputScriptX.value"),
    ("/opt/odin/odin_bundle/odin_bundle/networks/Common/lib/ICE_INFO_SV-COMMAND.py",
     "ICE_INFO_SV-COMMAND.py", "inputAction.value", "inputActionX.value"),
    ("/opt/odin/odin_bundle/odin_bundle/networks/Gen3/lib/CID_EXEC.py",
     "CID_EXEC.py", "path.value", "pathX.value"),
]

ALL_IDS = [g["id"] for g in GROUPS] + ["noelon"]
TITLES = dict([(g["id"], g["title"]) for g in GROUPS])
TITLES["noelon"] = "禁用后台服务 / 封堵远程执行面"
DESCS = dict([(g["id"], g["desc"]) for g in GROUPS])
DESCS["noelon"] = ("把车机上实际存在的后台 / 日志 / 直播服务（原版 17 个，fsd-cn 16 个，"
                   "缺 data-upload-manager）的 run 换成 sleep 桩，并改写 odin 三个网络脚本的参数名，"
                   "让远程执行链失效。")
KINDS = dict([(g["id"], "lib") for g in GROUPS])
KINDS["noelon"] = "noelon"

# 构建识别：按共享库大小区分已知构建（原厂 2026.26.200.11 fsd-cn vs 其它/原版构建）。
# 只用于选择构建感知的补丁表/跳过条目；具体字节仍逐处 old/new/符号校验。
PROFILE_FSD_CN = "fsd-cn"
PROFILE_DEFAULT = "default"
BUILD_SIZES = {
    PROFILE_FSD_CN: {"CG": 79864856, "CV": 13733768, "CU": 5391480},
}
_PROFILE = PROFILE_DEFAULT


def detect_profile(sizes):
    """按副本文件大小判断构建；匹配 fsd-cn 全部已知尺寸才认定 fsd-cn。"""
    sz = {}
    for k, v in (sizes or {}).items():
        try:
            sz[k] = int(str(v).strip())
        except Exception:
            pass
    if not sz:
        return PROFILE_DEFAULT
    known = BUILD_SIZES[PROFILE_FSD_CN]
    hit = [k for k in sz if k in known and sz[k] == known[k]]
    if hit and all(k not in known or sz[k] == known[k] for k in sz):
        return PROFILE_FSD_CN
    return PROFILE_DEFAULT


def _refresh_profile(vars_):
    """读副本尺寸并刷新当前构建 profile；读不到时保持现有值。"""
    global _PROFILE
    try:
        sizes = _file_sizes(vars_)
    except Exception:
        sizes = {}
    if sizes:
        _PROFILE = detect_profile(sizes)
    return _PROFILE


def _entry_for_build(p, profile=None):
    """按构建解析条目：返回 (生效条目, 跳过原因)；跳过时条目为 None。"""
    prof = profile or _PROFILE
    e = dict(p)
    pb = e.pop("per_build", None) or {}
    ov = pb.get(prof)
    if ov is None and prof != PROFILE_DEFAULT and PROFILE_DEFAULT in pb:
        ov = pb.get(PROFILE_DEFAULT)
    if ov:
        e.update(ov)
    if e.get("skip"):
        return None, e.get("skip_reason") or ("构建 %s 安全跳过" % prof)
    if prof in (p.get("skip_builds") or []):
        return None, p.get("skip_reason") or ("构建 %s 安全跳过" % prof)
    only = p.get("only_builds")
    if only and prof not in only:
        return None, p.get("skip_reason") or ("仅适用构建 %s，当前构建跳过" % ",".join(only))
    # 清理仅用于调度说明的字段
    e.pop("per_build", None)
    return e, None


def emit(o):
    print(json.dumps(o, ensure_ascii=False))


def _note_group(gid, on):
    """记录已启用的组，供车机重启后 restore.py 一键重放（失败不挡主流程）。"""
    try:
        import trs_state
        trs_state.group(gid, on)
    except Exception:
        pass


def tunnel_up():
    return mcu_mod.tunnel_up()


def ssh_ok(cmd, timeout=90):
    return mcu_mod.ssh_ok(cmd, timeout)


def _hexdd(copy_path, off, hexs):
    esc = "".join("\\x" + hexs[i:i + 2] for i in range(0, len(hexs), 2))
    return "printf '%s' | dd of=%s bs=1 seek=%d conv=notrunc 2>/dev/null" % (esc, copy_path, off)


# ---------------------------------------------------------------- 换构建的符号重定位

LAYOUT = "/home/tesla/car-menu/layout.json"   # 车机上缓存：{gid: {"sz": {...}, "n": int, "map": {key: {"off","old"}}}}
_LAYOUT = None                         # 本进程缓存


def _load_layout():
    ok, o, _ = ssh_ok("cat %s 2>/dev/null" % LAYOUT, timeout=30)
    s = (o or "").strip()
    if not ok or not s:
        return {}
    try:
        v = json.loads(s)
        return v if isinstance(v, dict) else {}
    except Exception:
        return {}


def _layout():
    global _LAYOUT
    if _LAYOUT is None:
        _LAYOUT = _load_layout()
    return _LAYOUT


def _save_layout(lay):
    global _LAYOUT
    ok, o, e = ssh_ok("mkdir -p %s && printf '%%s' %s > %s && echo ok"
                      % (os.path.dirname(LAYOUT), _q(json.dumps(lay, ensure_ascii=False)), LAYOUT),
                      timeout=30)
    _LAYOUT = lay if ok else None
    return ok


def _invalidate_layout():
    global _LAYOUT
    _LAYOUT = None


def _persist_pairs():
    """持久副本校验用的 (原厂库, 副本) 列表（CG/CV/CU 三份共享副本）。"""
    return [(f["path"], f["copy"]) for f in FILES.values()]


def _pkey(p):
    return "%s|%d|%s" % (p["var"], p["off"], p["old"].lower())


def _bytes_match_target(old, target):
    """缓存的 old 是否其实是某个目标补丁字节（相同，或为更长目标的完整前缀）。

    同符号条目若在旧构建上长度不同（如 4B b001c390 vs 5B b001c39090），
    较短目标读到的 old 可能只是较长目标的前缀，单看自身 new 发现不了。
    """
    old = (old or "").lower()
    target = (target or "").lower()
    if not old or not target:
        return False
    if old == target:
        return True
    n = min(len(old), len(target))
    return n >= 8 and old[:n] == target[:n]


def _entry_same_site(a, b):
    """两条补丁是否指向同一函数/同一段地址（同 var 且同符号或地址区间重叠）。"""
    if a.get("var") != b.get("var"):
        return False
    if a.get("sym") and b.get("sym") and a["sym"] == b["sym"]:
        return True
    a0, b0 = int(a["off"]), int(b["off"])
    al = max(len(a.get("old") or ""), len(a.get("new") or "")) // 2
    bl = max(len(b.get("old") or ""), len(b.get("new") or "")) // 2
    return a0 < b0 + max(1, bl) and b0 < a0 + max(1, al)


def _entry_conflict(a, b):
    """同站点但目标字节不同（含不等长/异字节）→ 冲突，不能叠加或互相覆盖。"""
    if not _entry_same_site(a, b):
        return False
    return (a.get("new") or "").lower() != (b.get("new") or "").lower()


def _site_other_entries(gid, p, profile=None):
    """其它库补丁组里与 p 同站点的生效条目（含 layout 入口改写后的目标）。"""
    lay = _layout()
    for other in GROUPS:
        oid = other["id"]
        if oid == gid or KINDS.get(oid) != "lib":
            continue
        m = ((lay.get(oid) or {}).get("map") or {})
        for q in other["patches"]:
            qe, _why = _entry_for_build(q, profile)
            if qe is None:
                continue
            hit = m.get(_pkey(q))
            if hit and hit.get("new"):
                qe = dict(qe)
                qe["off"] = int(hit["off"])
                qe["new"] = hit["new"]
            if _entry_same_site(p, qe):
                yield oid, qe


def _conflicting_other_entry(gid, p, profile=None):
    """返回 (other_gid, other_entry) 若 p 与其它组同站点且目标字节不同。"""
    for oid, q in _site_other_entries(gid, p, profile):
        if _entry_conflict(p, q):
            return oid, q
    return None


def _old_is_patched(gid, p, old, profile=None):
    """读到的字节是否已是本条目或其它同站点条目的目标补丁字节。"""
    if _bytes_match_target(old, p.get("new")):
        return True
    for _oid, q in _site_other_entries(gid, p, profile):
        if _bytes_match_target(old, q.get("new")):
            return True
    return False


def _hit_poisoned(p, hit, profile=None, gid=None):
    """layout.json 里记的旧字节是否其实是补丁目标字节（被本组或其它组先打过）。"""
    old = (hit.get("old") or "").lower()
    if not old:
        return True
    target = hit.get("new")
    if not target:
        e, _why = _entry_for_build(p, profile)
        target = ((e or p).get("new") or "")
    if _bytes_match_target(old, target):
        return True
    # 同符号/同地址的其它组目标（包括长度/字节不同的冲突目标）也视为毒化
    for _oid, q in _site_other_entries(gid, p, profile):
        if _bytes_match_target(old, q.get("new")):
            return True
    return False


def _layout_poisoned(gid, entry, profile=None):
    """本组缓存是否有 old == 目标 new 的条目（被本组或其它组先打补丁时可能毒化）。"""
    m = (entry or {}).get("map") or {}
    for p in BY_ID[gid]["patches"]:
        hit = m.get(_pkey(p))
        if hit and _hit_poisoned(p, hit, profile, gid):
            return True
    return False


def _known_old_for(gid, all_lay, var, off, target, want_len, profile=None, sym=None):
    """从其它组已知条目找回原厂 old 字节，防止把已打补丁的副本字节当成 old 落盘。

    除「同偏移同目标」外，也覆盖同符号但目标字节/长度不同的冲突场景：
    同函数上的另一组条目仍能给出该入口的原厂旧字节。
    """
    target = (target or "").lower()
    for other in GROUPS:
        oid = other["id"]
        if oid == gid or KINDS.get(oid) != "lib":
            continue
        kmap = ((all_lay.get(oid) or {}).get("map") or {})
        for q in other["patches"]:
            qe, _why = _entry_for_build(q, profile)
            if qe is None:
                continue
            hit = kmap.get(_pkey(q))
            if hit and _hit_poisoned(q, hit, profile, oid):
                hit = None
            qoff = int(hit["off"]) if hit else int(qe["off"])
            qold = (hit.get("old") if hit else qe.get("old")) or ""
            qnew = (hit.get("new") if hit and hit.get("new") else qe.get("new")) or ""
            if qe.get("var") != var:
                continue
            same_site = qoff == int(off) or (sym and qe.get("sym") == sym)
            if not same_site:
                continue
            qo = qold.lower()
            if len(qo) == want_len and qo != target and not _bytes_match_target(qo, target):
                return qo
    return None


def _eff_patches(gid, profile=None):
    """本组当前构建实际生效的补丁表。

    - 先按构建 profile 应用 per_build 覆盖 / 跳过条目；
    - 再用 layout.json 里记的符号重定位结果（换构建时按 .dynsym 定位的函数入口）。
    """
    g = BY_ID[gid]
    m = ((_layout().get(gid) or {}).get("map") or {})
    out = []
    for p in g["patches"]:
        e, _why = _entry_for_build(p, profile)
        if e is None:
            continue
        hit = m.get(_pkey(p))
        if hit and not _hit_poisoned(p, hit, profile, gid):
            e["off"] = int(hit["off"])
            e["old"] = hit["old"]
            if hit.get("new"):
                # 入口式重定位（原条目是函数体内的指令补丁，换构建后改成「函数入口直接 ret」）
                e["new"] = hit["new"]
            e["reloc"] = True
        out.append(e)
    return out


def _skipped_entries(gid, profile=None):
    """本组在当前构建下安全跳过的条目列表。

    only_builds 未覆盖当前构建的条目属于「本构建不存在该补充项」，不计入安全跳过。
    """
    g = BY_ID[gid]
    prof = profile or _PROFILE
    out = []
    for p in g["patches"]:
        e, why = _entry_for_build(p, prof)
        if e is None:
            only = p.get("only_builds")
            if only and prof not in only:
                continue
            out.append({"sub": p.get("sub", ""), "var": p.get("var", ""),
                        "reason": why})
    return out


def _total_for_build(g, profile=None):
    """本构建下本组条目总数（扣除 only_builds 不含当前构建的条目）。"""
    prof = profile or _PROFILE
    return sum(1 for p in g["patches"]
               if not (p.get("only_builds") and prof not in p["only_builds"]))


def _skipped_summary(skipped, with_reason=False, limit=0):
    """按首次出现顺序合并同 sub 的跳过项（重复项附 ×N），避免长文案重复并被截断。"""
    order = []
    counts = {}
    reasons = {}
    for x in skipped:
        sub = x.get("sub", "")
        if sub not in counts:
            order.append(sub)
            counts[sub] = 0
            reasons[sub] = x.get("reason", "")
        counts[sub] += 1
        if not reasons[sub] and x.get("reason"):
            reasons[sub] = x.get("reason", "")
    parts = []
    for sub in order:
        label = sub + (" ×%d" % counts[sub] if counts[sub] > 1 else "")
        if with_reason:
            parts.append("%s（%s）" % (label, reasons[sub]))
        else:
            parts.append(label)
    s = "；".join(parts)
    return s[:limit] if limit else s


def _entry_shared(a, b):
    """两条补丁是否指向同一处、同一目标字节（跨组共用，可幂等叠加）。

    同一导出符号的条目即使还没重定位（偏移不同）也视为共用；无符号条目按
    var + off + 长度 + old/new 判定。
    """
    if a["var"] != b["var"]:
        return False
    an, bn = (a.get("new") or "").lower(), (b.get("new") or "").lower()
    if an != bn:
        return False
    if a.get("sym") and b.get("sym") and a["sym"] == b["sym"]:
        return True
    if int(a["off"]) != int(b["off"]):
        return False
    return (a.get("old") or "").lower() == (b.get("old") or "").lower()


def _entry_shared_with_other(gid, p, exclude_off=False):
    """本组条目是否与其它库补丁组共用（同位置同目标字节）。"""
    for other in GROUPS:
        oid = other["id"]
        if oid == gid or KINDS.get(oid) != "lib":
            continue
        for q in _eff_patches(oid):
            if _entry_shared(p, q):
                return True
    return False


def _group_vars(gid, profile=None):
    """本组在指定构建下可能涉及的库（基础条目 + 该构建 per_build 覆盖里出现的 var）。

    profile="*" 返回所有构建的并集（用于换构建时识别 profile）。
    """
    prof = _PROFILE if profile is None else profile
    out = set()
    for p in BY_ID[gid]["patches"]:
        if prof != "*" and p.get("only_builds") and prof not in p["only_builds"]:
            continue
        if p.get("var"):
            out.add(p["var"])
        for pk, ov in (p.get("per_build") or {}).items():
            if not isinstance(ov, dict) or not ov.get("var"):
                continue
            if prof == "*" or pk == prof:
                out.add(ov["var"])
    return sorted(out)


def _enabled_groups_state():
    """读取 /home/tesla/.trs_state.json 里记录的已启用组（失败返回空集）。"""
    try:
        import trs_state
        g = trs_state.get().get("groups") or []
        if isinstance(g, list):
            return set(x for x in g if isinstance(x, str))
    except Exception:
        pass
    return set()


def _unique_entry_indices(gid, eff=None):
    """该组不与任何其它组共享的独有条目下标。"""
    eff = eff if eff is not None else _eff_patches(gid)
    return [i for i, q in enumerate(eff) if not _entry_shared_with_other(gid, q)]


def _other_engaged(other_gid, d):
    """其它组是否有自己的独有条目处于已打补丁状态（与 _classify 语义一致）。

    跨组共享字节无法区分是谁打的，不能当作该组自身已启用的证据；
    只有独有条目为 new 才能证明该组正在生效。
    """
    eff = _eff_patches(other_gid)
    for i in _unique_entry_indices(other_gid, eff):
        q = eff[i]
        cur = (d.get("bt", {}).get("%s_%d" % (other_gid, i)) or "").lower()
        if cur == (q.get("new") or "").lower():
            return True
    return False


def _all_entries_new(gid, d):
    eff = _eff_patches(gid)
    if not eff:
        return False
    for i, q in enumerate(eff):
        cur = (d.get("bt", {}).get("%s_%d" % (gid, i)) or "").lower()
        if cur != (q.get("new") or "").lower():
            return False
    return True


def _other_uses_shared(other_gid, d, enabled_groups):
    """其它组是否仍需要与本次回滚共用的一处字节。

    - 一般组（有独有条目）：只看它自己的独有条目是否已打补丁（new），
      不会被第三组写入的跨组共享字节误触发；
    - 纯并集组（有效条目全部与其它组共用，例如历史重复组）：
      字节层面无法区分是谁打的，必须 trs_state 明确记录该组已启用且磁盘上
      该组全部有效条目均为 new 才认为它在用，防止过期 .trs_state.json 误拦回滚。
    """
    eff = _eff_patches(other_gid)
    if not eff:
        return False
    if _unique_entry_indices(other_gid, eff):
        return _other_engaged(other_gid, d)
    return bool(enabled_groups) and other_gid in enabled_groups and _all_entries_new(other_gid, d)


def _file_sizes(vars_):
    # 原厂库优先：未挂载时以原厂库尺寸为准（/home 持久副本可能是旧固件留下的陈旧副本，
    # 不能拿它的尺寸识别构建）；已挂载时 stat 原路径同样看到挂载后的副本。
    # 原厂文件读不到时才退回副本尺寸（副本还没建时也能识别构建）。
    cmd = "; ".join("printf '%%s %%s\\n' %s \"$(stat -c %%s %s 2>/dev/null || stat -c %%s %s 2>/dev/null)\""
                    % (v, FILES[v]["path"], FILES[v]["copy"])
                    for v in vars_)
    ok, o, _ = ssh_ok(cmd, timeout=30)
    out = {}
    for line in (o or "").splitlines():
        part = line.split()
        if len(part) == 2:
            out[part[0]] = part[1]
    return out


def _ensure_layout(gid, vars_, force=False):
    """内置偏移对不上时，按 `.dynsym` 重定位带 sym 的条目并把结果缓存到 layout.json。

    返回 (relocated_count, notes)。不动文件内容（只定位），真正的核对在 _probe 之后。
    force=True：忽略 layout.json 里的旧缓存重算（缓存过期，如固件又换回去了）。
    """
    global _PROFILE
    g = BY_ID[gid]
    all_lay = dict(_layout())
    cur = all_lay.get(gid) or {}
    sizes = _file_sizes(vars_)
    if sizes:
        _PROFILE = detect_profile(sizes)
    prof = _PROFILE
    if cur and cur.get("sz") == sizes and not force:
        return int(cur.get("n") or 0), []
    m = {}
    notes = []
    layc = {}
    for p in g["patches"]:
        e, _why = _entry_for_build(p, prof)
        if e is None:
            continue
        sym = e.get("sym")
        if not sym:
            continue
        var = e["var"]
        copy = FILES[var]["copy"]
        if var not in layc:
            layc[var] = mcu_mod._elf_layout(copy)
        lay = layc[var]
        if lay is None:
            continue
        need = max(32, (len(e["old"]) + 1) // 2)
        r, err = mcu_mod._sym_off(copy, lay, sym, n=need)
        if r is None:
            notes.append("%s: %s" % (sym, err))
            continue
        if r["off"] == e["off"]:
            continue
        entry_new = e.get("entry_new")
        if entry_new:
            # 函数体内的指令补丁（如 otahide 的 3 处状态表达式）在新构建上按原偏移找不到；
            # 但函数本身有导出符号 → 改到函数入口直接 ret（等价于「这个更新就永远不发生」）。
            # 内置偏移本来就能对上时仍用内置的指令级补丁，别改行为。
            aoff = mcu_mod._rd(copy, e["off"], len(e["old"]) // 2)
            if aoff is not None and aoff.hex() in (e["old"].lower(), e["new"].lower()):
                continue
            n = len(entry_new) // 2
            old = (r["old"] or "")[:n * 2]
            if len(old) != n * 2:
                notes.append("%s: 入口字节不够长" % sym)
                continue
            tmp_e = dict(e)
            tmp_e["new"] = entry_new
            if _old_is_patched(gid, tmp_e, old, prof):
                rec = _known_old_for(gid, all_lay, var, r["off"], entry_new, n * 2, prof, sym=sym)
                if not rec:
                    notes.append("%s: 副本已是目标/冲突补丁字节（可能被其它组打过），未缓存该入口旧字节" % sym)
                    continue
                old = rec
            m[_pkey(p)] = {"off": r["off"], "old": old, "new": entry_new}
            continue
        raw_old = (r["old"] or "")
        # 只接受入口字节足够覆盖本条的 old（_probe 只读 len(new) 字节做比对，
        # 读短了会永不匹配；同组不同条目 old 长度不同，按本条需要校验）
        if len(raw_old) < len(e["old"]):
            notes.append("%s: 入口字节不够长（需 %d 字节，实得 %d）"
                         % (sym, len(e["old"]) // 2, len(raw_old) // 2))
            continue
        old = raw_old[:len(e["old"])]
        if _old_is_patched(gid, e, old, prof):
            rec = _known_old_for(gid, all_lay, var, r["off"], e["new"], len(e["old"]), prof, sym=sym)
            if not rec:
                notes.append("%s: 副本已是目标/冲突补丁字节（可能被其它组打过），未缓存旧字节" % sym)
                continue
            old = rec
        m[_pkey(p)] = {"off": r["off"], "old": old}
    all_lay[gid] = {"sz": sizes, "n": len(m), "map": m}
    _save_layout(all_lay)
    return len(m), notes


def _reloc_if_unknown(ids, d):
    """内置偏移对不上（换构建）且 layout 缓存丢失时，按 .dynsym 补算重定位。

    layout.json 在车机 /home/tesla/car-menu（/home 持久分区）。丢了以后
    `_eff_patches` 只剩内置偏移 → status 全显示 unknown、revert 认不出已打过的
    字节。所以看到 unknown 就对带 sym 的组强制重算（.dynsym 有进程内缓存，很快），
    然后重探一次。返回 (d, notes)。
    """
    lay = _layout()
    todo = []
    for gid in ids:
        if KINDS[gid] != "lib":
            continue
        g = BY_ID[gid]
        # 用 _eff_patches：per_build（fsd-cn）里的 sym 也要能触发重定位
        if not any(p.get("sym") for p in _eff_patches(gid)):
            continue
        cur = lay.get(gid) or {}
        poisoned = _layout_poisoned(gid, cur)
        if _classify(g, d) != "unknown" and not poisoned:
            continue
        vars_ = _group_vars(gid)
        cur_sz = {v: d["sz"][v] for v in vars_ if d["sz"].get(v)}
        # 副本还没建齐（stat 读不到尺寸）时不重定位：否则 _ensure_layout 会落一个
        # sz 为空的缓存，把后续真正的重定位锁死
        if len(cur_sz) != len(vars_):
            continue
        # 只有「缓存缺失」或「本组各库尺寸和现在对不上（换了构建）」才重算；
        # 缓存有效时 unknown 说明真的是别的构建/被改过，别每次 status 都重算拖时间
        if not cur or cur.get("sz") != cur_sz or poisoned:
            todo.append(gid)
    if not todo:
        return d, []
    notes = []
    for gid in todo:
        vars_ = _group_vars(gid)
        n, nt = _ensure_layout(gid, vars_, force=True)
        notes.append("%s: 重定位 %d 处%s" % (gid, n, ("；" + "；".join(nt[:2])) if nt else ""))
    d2, _ = _probe(ids)
    return (d2 if d2 is not None else d), notes


# ---------------------------------------------------------------- 探测（一次 ssh 拿全）

def _probe(ids, _cleanup_rounds=0, profile=None):
    """一次 ssh 取回所有组需要的字节与挂载状态。返回 (dict, err)。

    同时带回归一化校验所需的信息（原厂库 size:mtime 指纹、orig_meta.json、
    旧路径 /var/car-menu 残留/挂载）：发现陈旧副本（跨固件 OTA）或旧路径残留时
    先清理/重建再重探一次，避免在旧固件副本字节上误报状态。
    另外按尺寸识别构建 profile（原版 / fsd-cn）：识别结果与本次取 BT 字节时用的
    不同时按新 profile 重探一次，避免 d["bt"] 与 _PROFILE 错位。
    """
    global _LAYOUT
    global _PROFILE
    prof = profile or _PROFILE
    lib_ids = [i for i in ids if KINDS[i] == "lib"]
    vars_ = sorted({v for i in lib_ids for v in _group_vars(i, prof)})
    lines = ["echo __B__"]
    for var in vars_:
        f = FILES[var]
        lines.append("printf 'SZ %%s %%s\\n' %s \"$(stat -c %%s %s 2>/dev/null)\""
                     % (var, f["copy"]))
        lines.append("printf 'OG %%s %%s\\n' %s \"$(stat -c %%s %s 2>/dev/null)\""
                     % (var, f["path"]))
        lines.append("printf 'OM %%s %%s\\n' %s \"$(stat -c %%Y %s 2>/dev/null)\""
                     % (var, f["path"]))
        lines.append("printf 'MT %%s %%s\\n' %s \"$(awk -v t=%s '$2==t{print 1}' /proc/mounts "
                     "2>/dev/null)\"" % (var, f["path"]))
    if lib_ids:
        lines.append("printf 'XP %%s\\n' \"$(cat %s 2>/dev/null || echo NA)\"" % XPIN)
    for gid in lib_ids:
        for i, p in enumerate(_eff_patches(gid, prof)):
            n = len(p["new"]) // 2
            lines.append("printf 'BT %%s %%s %%s\\n' %s %d \"$(od -An -tx1 -j %d -N %d %s "
                         "2>/dev/null | tr -d ' \\n')\""
                         % (gid, i, p["off"], n, FILES[p["var"]]["copy"]))
    if "noelon" in ids:
        lines.append("printf 'NS %%s\\n' \"$(grep -l '%s' /etc/sv/*/run 2>/dev/null | wc -l "
                     "| tr -d ' ')\"" % NE_MARK)
        lines.append("printf 'NT %%s\\n' \"$(for s in %s; do [ -f /etc/sv/$s/run ] "
                     "&& echo x; done | wc -l | tr -d ' ')\"" % " ".join(NOELON_SVCS))
        lines.append("printf 'NK %%s\\n' \"$([ -f %s ] && echo 1)\"" % NE_STUB)
        for _, base, _o, new in ODIN_FILES:
            lines.append("printf 'NO %%s %%s %%s\\n' %s \"$(grep -c '%s' %s/%s 2>/dev/null)\" "
                         "\"$(grep -c '%s' %s 2>/dev/null)\""
                         % (base, new, ODIN_W, base, new,
                            [x[0] for x in ODIN_FILES if x[1] == base][0]))
    lines.append("echo __MI0__")
    lines.append("cat /proc/self/mountinfo 2>/dev/null")
    lines.append("echo __MI0E__")
    lines.append("printf 'LD %s\\n' \"$([ -e /var/car-menu ] && echo 1 || echo 0)\"")
    lines.append("echo __MB__")
    lines.append("cat %s 2>/dev/null" % mcu_mod.ORIG_META)
    lines.append("echo")
    lines.append("echo __ME__")
    lines.append("echo __E__")
    ok, o, e = ssh_ok("; ".join(lines), timeout=120)
    if not ok or "__B__" not in o:
        return None, (e or "无输出")
    body = o.split("__B__", 1)[1].split("__E__", 1)[0]
    meta_txt = ""
    if "__MB__" in body and "__ME__" in body:
        meta_txt = body.split("__MB__", 1)[1].split("__ME__", 1)[0]
        body = body.split("__MB__", 1)[0]
    mi_txt = mcu_mod._marker_text(body, "__MI0__", "__MI0E__")
    if mi_txt is not None:
        body = body.split("__MI0__", 1)[0] + body.split("__MI0E__", 1)[1]

    d = {"sz": {}, "og": {}, "om": {}, "mt": {}, "bt": {}, "no": {},
         "meta": mcu_mod._parse_orig_meta(meta_txt),
         "legacy_mounts": (mcu_mod.legacy_mount_targets(mi_txt)
                           if mi_txt is not None else []),
         "legacy_dir": False}
    for line in body.splitlines():
        p = line.split()
        if not p:
            continue
        tag = p[0]
        if tag == "SZ" and len(p) >= 3:
            d["sz"][p[1]] = p[2]
        elif tag == "OG" and len(p) >= 3:
            d["og"][p[1]] = p[2]
        elif tag == "OM" and len(p) >= 3:
            d["om"][p[1]] = p[2]
        elif tag == "MT" and len(p) >= 3:
            d["mt"][p[1]] = p[2]
        elif tag == "BT" and len(p) >= 4:
            d["bt"]["%s_%s" % (p[1], p[2])] = p[3] if p[3] != "-" else ""
        elif tag == "XP" and len(p) >= 2:
            d["xpin"] = p[1]
        elif tag == "NS" and len(p) >= 2:
            d["n_stub"] = p[1]
        elif tag == "NT" and len(p) >= 2:
            d["n_target"] = p[1]
        elif tag == "NK" and len(p) >= 2:
            d["stub_file"] = p[1]
        elif tag == "NO" and len(p) >= 4:
            d["no"][p[1]] = (p[2], p[3])
        elif tag == "LD" and len(p) >= 2:
            d["legacy_dir"] = p[1] == "1"
    if _cleanup_rounds < 2:
        stale_info = []
        if vars_:
            infos = []
            for var in vars_:
                f = FILES[var]
                og = d["og"].get(var) or ""
                om = d["om"].get(var) or ""
                fp = ("%s:%s" % (og, om)) if (og and om) else ""
                infos.append({"orig": f["path"], "copy": f["copy"], "fp": fp,
                              "exists": bool(d["sz"].get(var)),
                              "mounted": bool(d["mt"].get(var))})
            for orig, copy in mcu_mod.stale_copies(infos, d["meta"]):
                fp = next((x["fp"] for x in infos if x["orig"] == orig), "")
                stale_info.append({"orig": orig, "copy": copy, "fp": fp})
        legacy_need = bool(d["legacy_mounts"]) or bool(d["legacy_dir"])
        if stale_info or legacy_need:
            if legacy_need:
                mcu_mod.legacy_cleanup()
            if stale_info:
                mcu_mod.cleanup_stale_copies(
                    stale_info, d["meta"], (LAYOUT, mcu_mod.GUI_GUARD, mcu_mod.NOFLASH_OFF))
                _LAYOUT = None
                mcu_mod._DYN_CACHE.clear()
            # 清理后重新探测（旧挂载/陈旧副本已清掉）
            return _probe(ids, _cleanup_rounds=_cleanup_rounds + 1)

    # 构建识别：原厂库优先、副本还没建时用原厂库尺寸；若识别出的 profile 与本次
    # 取 BT 字节时用的不同（例如刚重启、调用方没先 _refresh_profile），BT 的偏移/索引
    # 已按旧 profile 生成，必须按新 profile 重探一次，避免 d["bt"] 与 _PROFILE 错位
    sizes = {}
    for var in vars_:
        # 原厂库尺寸优先（/home 副本可能是旧固件留下的陈旧副本，不能拿它的尺寸认构建）
        val = d["og"].get(var) or d["sz"].get(var) or ""
        if val:
            sizes[var] = val
    if sizes:
        detected = detect_profile(sizes)
        _PROFILE = detected
        if profile is None and detected != prof:
            return _probe(ids, profile=detected)
    return d, ""


def _classify(g, d, enabled_groups=None):
    """off / on / staged / partial / unknown

    跨组共享同一条目时，磁盘字节不能单独证明本组已应用：
    - 有独有条目的组：独有条目全 old 即 off（共享字节是别的组打的，不误报）；
      独有条目全 new 且共享条目也全 new 才算 on；
    - 纯并集组（全部条目与其它组共享）：必须
      trs_state 记录本组已启用且全部条目为 new 才算 on/partial，否则按 off 处理。
    """
    gid = g["id"]
    pats = _eff_patches(gid)
    if not pats:
        return "off"
    uniq, shared = [], []
    for i, p in enumerate(pats):
        cur = (d["bt"].get("%s_%d" % (gid, i)) or "").lower()
        if cur == p["new"].lower():
            st = "new"
        elif cur == p["old"].lower():
            st = "old"
        else:
            st = "unknown"
        (shared if _entry_shared_with_other(gid, p) else uniq).append(st)
    if "unknown" in uniq or "unknown" in shared:
        return "unknown"
    if not uniq:
        if enabled_groups is not None and gid not in enabled_groups:
            return "off"
        if shared and all(x == "new" for x in shared):
            return "on"
        if shared and all(x == "old" for x in shared):
            return "off"
        return "partial"
    if all(x == "new" for x in uniq):
        if shared and not all(x == "new" for x in shared):
            return "partial"
        return "on"
    if any(x == "new" for x in uniq):
        return "partial"
    return "off"


def _state_lib(gid, d, enabled_groups=None):
    g = BY_ID[gid]
    st = _classify(g, d, enabled_groups)
    eff = _eff_patches(gid)
    skipped = _skipped_entries(gid)
    vars_ = sorted({p["var"] for p in eff}) if eff else sorted({p["var"] for p in g["patches"]})
    mounted = all(bool(d["mt"].get(v)) for v in vars_)
    if st == "on" and not mounted:
        st = "staged"
    out = {"state": st, "patches": len(eff), "total_patches": _total_for_build(g),
           "vars": vars_, "mounted": mounted,
           "xpin_off": d.get("xpin") in ("0", "NA")}  # NA = 无 xpin 模块，等同已关
    if skipped:
        out["skipped"] = skipped
    return out


def _state_noelon(d):
    n = int(d.get("n_stub") or 0)
    total = int(d.get("n_target") or 0)
    odin_done = True
    for _, base, _o, _n in ODIN_FILES:
        cur, orig = d["no"].get(base, ("0", "0"))
        if (cur or "0") in ("0", ""):
            odin_done = False
    if total > 0 and n >= total and odin_done:
        st = "on"
    elif n == 0 and not odin_done:
        st = "off"
    else:
        st = "partial"
    return {"state": st, "patches": total + len(ODIN_FILES), "svc_stubbed": n,
            "svc_total": total, "odin_patched": odin_done, "mounted": st == "on"}


def status(ids):
    if not tunnel_up():
        return {"ok": False, "msg": "SSH 隧道未连通（先做① U 盘 Root，再启动服务）"}
    lib_vars = sorted({v for i in ids if KINDS[i] == "lib" for v in _group_vars(i, "*")})
    if lib_vars:
        _refresh_profile(lib_vars)
    d, err = _probe(ids)
    if d is None:
        return {"ok": False, "msg": "读取车机状态失败：%s" % err}
    d, rnotes = _reloc_if_unknown(ids, d)   # layout 缓存丢了（换构建）→ 补算
    lib_ids = [i for i in ids if KINDS[i] == "lib"]
    miss = []
    for var in sorted({v for i in lib_ids for v in _group_vars(i)}):
        if d["og"].get(var) in (None, "", "0"):
            miss.append("找不到 %s" % FILES[var]["path"])
    out = {"ok": True, "xpin_off": d.get("xpin") in ("0", "NA"), "missing": miss, "groups": {}}
    enabled_groups = None
    for gid in lib_ids:
        eff = _eff_patches(gid)
        if eff and not _unique_entry_indices(gid, eff):
            enabled_groups = _enabled_groups_state()
            break
    for gid in ids:
        out["groups"][gid] = (_state_lib(gid, d, enabled_groups)
                              if KINDS[gid] == "lib" else _state_noelon(d))
    reloc = {}
    for gid in lib_ids:
        n = int(((_layout().get(gid) or {}).get("n")) or 0)
        if n:
            reloc[gid] = n
    if reloc:
        out["relocated"] = reloc  # 换构建：本组按 .dynsym 重定位过的条目数
    if rnotes:
        out["reloc_notes"] = rnotes
    return out


# ---------------------------------------------------------------- 启用（库组）

def apply_lib(gid, restart=True):
    g = BY_ID[gid]
    steps = []
    vars_ = sorted({p["var"] for p in g["patches"]})
    mounted_vars = []

    def _svcs():
        return sorted({FILES[v]["svc"] for v in mounted_vars})

    # 先刷新构建 profile 并核对是否有可应用条目：整组安全跳过（如 fsd-cn 的 summon）
    # 时立即返回，不关 xpin、不复制几十 MB 副本，避免留下孤儿 lib*.patch
    _refresh_profile(_group_vars(gid, "*"))
    vars_ = _group_vars(gid)
    pats = _eff_patches(gid)
    skipped = _skipped_entries(gid)
    if not pats:
        if skipped:
            steps.append({"step": "本构建安全跳过 %d 项" % len(skipped), "ok": True,
                          "detail": _skipped_summary(skipped, with_reason=True, limit=300)})
        return {"ok": False, "all_skipped": True, "steps": steps, "skipped": skipped,
                "msg": "本构建下本组没有可应用的补丁条目（全部安全跳过），已中止"}

    ok, det, _skipped = mcu_mod.xpin_off()
    steps.append({"step": "关闭 xpin", "ok": ok, "detail": det})
    if not ok:
        return {"ok": False, "msg": "关闭 xpin 失败：%s" % det, "steps": steps, "services": []}

    # 安全时机：清旧 /var/car-menu + 校验 /home 持久副本与当前 /usr 固件同源
    # （OTA 升级后旧固件副本不能复用，否则会把旧 .so 覆盖到新固件上）
    lg = mcu_mod.legacy_cleanup()
    if lg.get("mounts") or lg.get("removed") or not lg.get("ok"):
        steps.append({"step": "清理旧路径 /var/car-menu", "ok": bool(lg.get("ok")),
                      "detail": lg.get("detail") or ""})
        if not lg.get("ok"):
            return {"ok": False, "msg": "清理旧路径 /var/car-menu 失败：%s"
                    % (lg.get("detail") or ""), "steps": steps, "services": []}
    sc = mcu_mod.sync_copies(_persist_pairs(),
                             (LAYOUT, mcu_mod.GUI_GUARD, mcu_mod.NOFLASH_OFF))
    if sc.get("stale"):
        steps.append({"step": "清理陈旧的库补丁副本（固件已变，按当前原厂库重建）",
                      "ok": bool(sc.get("ok")), "detail": sc.get("detail") or ""})
        if not sc.get("ok"):
            return {"ok": False, "msg": "清理陈旧副本失败：%s"
                    % (sc.get("detail") or ""), "steps": steps, "services": []}
        _invalidate_layout()
        mcu_mod._DYN_CACHE.clear()

    # 副本不存在才从原版复制（之后一直复用同一份，六组叠加）
    ens = ["mkdir -p /home/tesla/car-menu"]
    for var in vars_:
        f = FILES[var]
        ens.append("[ -f %s ] || { cp -f %s %s && chmod 644 %s; }"
                   % (f["copy"], f["path"], f["copy"], f["copy"]))
    ok, o, e = ssh_ok("; ".join(ens), timeout=180)
    steps.append({"step": "准备副本（%s）" % " / ".join(vars_), "ok": ok,
                  "detail": (o or e).strip()[:200]})
    if not ok:
        return {"ok": False, "msg": "复制副本失败：%s" % e, "steps": steps, "services": []}
    mcu_mod.record_copy_meta(sc)

    # 逐处核对：必须是「原版」或「已打过」之一；对不上说明换构建 → 按 .dynsym 重定位后再核对
    d, err = _probe([gid])
    if d is None:
        return {"ok": False, "msg": "读取副本失败：%s" % err, "steps": steps, "services": []}
    pats = _eff_patches(gid)
    skipped = _skipped_entries(gid)

    def _bad(ps):
        out = []
        for i, p in enumerate(ps):
            cur = (d["bt"].get("%s_%d" % (gid, i)) or "").lower()
            if cur != p["old"].lower() and cur != p["new"].lower():
                out.append("%s@%d 期望 %s 或 %s，实得 %s"
                           % (p["var"], p["off"], p["old"], p["new"], cur or "空"))
        return out

    bad = _bad(pats)
    if bad and any(p.get("sym") for p in pats):
        # 内置偏移对不上：可能换构建（fsd-cn），也可能上次的重定位缓存已过期
        # （车机刷回原构建）→ 一律强制重算（.dynsym 已缓存，纯本地查询，很快）
        nrel, notes = _ensure_layout(gid, vars_, force=True)
        pats = _eff_patches(gid)
        skipped = _skipped_entries(gid)
        d_new, _ = _probe([gid])
        if d_new is not None:
            d = d_new
        bad = _bad(pats)
        steps.append({"step": "按 .dynsym 重定位（换构建）", "ok": not bad,
                      "detail": "重定位 %d 处%s" % (nrel, ("；" + "；".join(notes[:2])) if notes else "")})
    if bad:
        nosym = sum(1 for p in pats if not p.get("sym"))
        return {"ok": False, "steps": steps,
                "msg": ("有 %d 处字节与预期不符（固件版本不同）。本组 %d 处里 %d 处没有导出符号、"
                        "无法按 .dynsym 重定位，这个构建仍需适配，已中止" % (len(bad), len(pats), nosym))
                       if nosym else
                       ("有 %d 处字节与预期不符，按 .dynsym 重定位后仍对不上，已中止" % len(bad)),
                "services": [],
                "checks": [{"id": k + 1, "expect": b, "got": "", "ok": False}
                           for k, b in enumerate(bad[:8])]}

    if not pats:
        return {"ok": False, "all_skipped": True, "steps": steps, "skipped": skipped,
                "msg": "本构建下本组没有可应用的补丁条目（全部安全跳过），已中止"}
    if skipped:
        steps.append({"step": "本构建安全跳过 %d 项" % len(skipped), "ok": True,
                      "detail": _skipped_summary(skipped, with_reason=True, limit=300)})
    conflicts = []
    for p in pats:
        hit = _conflicting_other_entry(gid, p, _PROFILE)
        if hit:
            oid, q = hit
            conflicts.append("%s@%d（本组 %s vs %s 组 %s）"
                             % (p["var"], p["off"], p["new"], oid, q.get("new")))
    if conflicts:
        return {"ok": False, "steps": steps,
                "msg": "本组补丁与其它库补丁组存在同站点冲突（目标字节不同），为避免破坏指令流已中止："
                       + "；".join(conflicts[:3])}
    cmds = [_hexdd(FILES[p["var"]]["copy"], p["off"], p["new"]) for p in pats]
    ok, o, e = ssh_ok(" && ".join(cmds), timeout=90)
    steps.append({"step": "写入补丁（%d 处）" % len(pats), "ok": ok,
                  "detail": (o or e).strip()[-200:]})
    if not ok:
        return {"ok": False, "msg": "写补丁失败：%s" % e, "steps": steps, "services": []}

    d2, err2 = _probe([gid])
    checks = []
    if d2 is not None:
        for i, p in enumerate(pats):
            got = (d2["bt"].get("%s_%d" % (gid, i)) or "").lower()
            checks.append({"id": i + 1, "expect": p["new"].lower(), "got": got,
                           "ok": got == p["new"].lower()})
    allok = bool(checks) and all(x["ok"] for x in checks)
    steps.append({"step": "回读校验", "ok": allok,
                  "detail": "%d/%d 处一致" % (sum(1 for x in checks if x["ok"]), len(checks))})
    if not allok:
        return {"ok": False, "msg": "回读字节不符，已中止（未挂载）", "steps": steps,
                "checks": checks, "services": []}

    for var in vars_:
        f = FILES[var]
        # 同一份副本（同 inode）已挂着就不叠层；挂着别的来源（旧 /var/car-menu / 已重建副本）
        # 先卸掉再切新副本；remount,bind,exec 失败回滚刚挂上的层（见 mcu_mod.mount_copy_cmd）
        ok, o, e = ssh_ok(mcu_mod.mount_copy_cmd(f["path"], f["copy"]), timeout=90)
        steps.append({"step": "bind-mount %s" % var, "ok": ok and "mounted" in o,
                      "detail": (o or e).strip()})
        if not (ok and "mounted" in o):
            return {"ok": False, "msg": "bind-mount 失败（xpin 未关或只读）：%s" % e,
                    "steps": steps, "services": _svcs()}
        mounted_vars.append(var)

    if restart:
        for svc in sorted({FILES[v]["svc"] for v in vars_}):
            ok, o, e = ssh_ok("sv restart %s 2>/dev/null || sv start %s 2>/dev/null; sleep 6; "
                              "sv status %s 2>/dev/null | head -1" % (svc, svc, svc), timeout=90)
            steps.append({"step": "重启 %s" % svc, "ok": ok, "detail": (o or e).strip()})

    _note_group(gid, True)
    msg = "已启用「%s」。车机重启后挂载失效，需回本页重跑。" % TITLES[gid]
    if skipped:
        msg += " 本构建安全跳过 %d 项：%s" % (
            len(skipped), _skipped_summary(skipped))
    return {"ok": True, "msg": msg,
            "steps": steps, "checks": checks, "skipped": skipped,
            "services": _svcs()}


# ---------------------------------------------------------------- 回滚（库组）

def revert_lib(gid):
    g = BY_ID[gid]
    steps = []
    _refresh_profile(_group_vars(gid, "*"))
    vars_ = _group_vars(gid)
    d, err = _probe([gid])
    if d is None:
        return {"ok": False, "msg": "读取副本失败：%s" % err, "steps": steps}
    d, rnotes = _reloc_if_unknown([gid], d)   # 换构建 + 缓存丢失 → 补算后再认字节
    if rnotes:
        steps.append({"step": "按 .dynsym 重定位（换构建）", "ok": True, "detail": "；".join(rnotes)[:200]})
    skipped = _skipped_entries(gid)
    if skipped:
        steps.append({"step": "本构建安全跳过 %d 项" % len(skipped), "ok": True,
                      "detail": _skipped_summary(skipped, limit=200)})

    # 其它组的状态先探测（用于判断共享字节是否仍被别的组需要）
    others = [x for x in ALL_IDS if KINDS[x] == "lib" and x != gid]
    d2, _ = _probe(others) if others else ({"bt": {}}, "")
    if d2 is None:
        d2 = {"bt": {}}
    enabled_groups = _enabled_groups_state()

    cmds = []
    kept = 0
    pats = _eff_patches(gid)
    for i, p in enumerate(pats):
        cur = (d["bt"].get("%s_%d" % (gid, i)) or "").lower()
        if cur != p["new"].lower():
            continue
        # 跨组共用条目：只有「也共用这一处字节」的其它组才可能依赖它；
        # 若该组还有自己的已打条目（它仍需要这处字节），保留不还原，
        # 避免回滚 A 组时把 B 组的补丁一起抹掉
        shared_others = [oid for oid in others
                         if any(_entry_shared(p, q) for q in _eff_patches(oid))]
        if shared_others and any(_other_uses_shared(oid, d2, enabled_groups)
                                 for oid in shared_others):
            kept += 1
            continue
        cmds.append(_hexdd(FILES[p["var"]]["copy"], p["off"], p["old"]))
    if cmds:
        ok, o, e = ssh_ok(" && ".join(cmds), timeout=90)
        steps.append({"step": "还原原版字节（%d 处）" % len(cmds), "ok": ok,
                      "detail": (o or e).strip()[-200:]})
        if not ok:
            return {"ok": False, "msg": "还原原版字节失败：%s" % (e or o), "steps": steps}
    else:
        steps.append({"step": "还原原版字节", "ok": True,
                      "detail": "已无本组独立补丁字节" if not kept else "无"})
    if kept:
        steps.append({"step": "保留共用补丁字节（%d 处）" % kept, "ok": True,
                      "detail": "仍被其它库补丁组使用，未还原"})

    # 还原写入后重新探测其它组：还原前的 d2 是旧字节，直接用来判 still 会恒为真，
    # 导致仅启用本组时回滚后永远保留挂载、永不清理副本
    d_after = d2
    if cmds and others:
        d_after2, _ = _probe(others)
        if d_after2 is not None:
            d_after = d_after2

    # 还有别的组在用这份副本 → 保留挂载；没有 → 卸挂载 + 删副本
    gui_guard = mcu_mod.gui_guard_active()   # A 区哨兵回放的 GUI 守卫也在用 CG 副本
    wf = mcu_mod.webcam_full_active()        # 「能力全放开」也在用 CG/CV 副本
    for var in vars_:
        still = (var == "CG" and gui_guard) or (wf and var in ("CG", "CV"))
        for gid2 in others:
            # 换构建（fsd-cn）时用 _eff_patches 取符号重定位后的真实偏移
            for i, p in enumerate(_eff_patches(gid2)):
                if p["var"] != var:
                    continue
                cur = (d_after["bt"].get("%s_%d" % (gid2, i)) or "").lower()
                if cur == p["new"].lower():
                    still = True
        f = FILES[var]
        if still:
            steps.append({"step": "保留 %s 挂载" % var, "ok": True,
                          "detail": "还有其它组、A 区 GUI 守卫或摄像头全放开在用这份副本"})
            continue
        # 先停用这份库的服务（进程还映射着 → umount EBUSY），再逐层卸（含 -l 兜底）
        svcs_using = sorted({FILES[v]["svc"] for v in vars_})
        for _sv in svcs_using:
            ssh_ok("sv stop %s 2>/dev/null; sleep 1; echo stopped" % _sv, timeout=30)
        uok, udet = mcu_mod._umount_all(f["path"])
        ok, o, e = ssh_ok("rm -f %s; echo cleaned" % f["copy"], timeout=60)
        steps.append({"step": "卸载并清理 %s" % var, "ok": uok and ok,
                      "detail": ("%s；%s" % (udet, (o or e).strip()))[:200]})

    for svc in sorted({FILES[v]["svc"] for v in vars_}):
        ok, o, e = ssh_ok("sv restart %s 2>/dev/null || sv start %s 2>/dev/null; sleep 5; sv status %s 2>/dev/null | head -1"
                          % (svc, svc, svc), timeout=90)
        steps.append({"step": "重启 %s" % svc, "ok": ok, "detail": (o or e).strip()})

    _note_group(gid, False)
    return {"ok": True, "msg": "已回滚「%s」" % TITLES[gid], "steps": steps}


# ---------------------------------------------------------------- no-elon

def apply_noelon():
    steps = []
    # 顺手清理老版本遗留的 /var/car-menu（释放 /var 空间；失败不挡 noelon 本身）
    lg = mcu_mod.legacy_cleanup()
    if lg.get("mounts") or lg.get("removed") or not lg.get("ok"):
        steps.append({"step": "清理旧路径 /var/car-menu", "ok": bool(lg.get("ok")),
                      "detail": lg.get("detail") or ""})
    # 桩脚本：与上游同样四行（echo 提示 + sleep 2147483647 挂住不退出）
    stub_lines = [
        "#!/bin/sh",
        NE_MARK,
        "exec 2>&1",
        'echo "no_elon: this service is disabled"',
        "exec /bin/sleep 2147483647",
    ]
    svcs = " ".join(NOELON_SVCS)
    # printf '%s\n' 'line' ... 逐行写，避免 %s 没参数 → 空文件
    write_stub = ("printf '%s\\n' "
                  + " ".join(_q(x) for x in stub_lines)
                  + " > " + NE_STUB)
    script = (
        "mkdir -p /var/lib/mcu-root-utils/no_elon; "
        + write_stub + "; chmod 755 " + NE_STUB + "; "
        "for s in " + svcs + "; do [ -f /etc/sv/$s/run ] && ( grep -q '" + NE_MARK +
        "' /etc/sv/$s/run || { mount --bind " + NE_STUB + " /etc/sv/$s/run && "
        "mount -o remount,bind,exec /etc/sv/$s/run; } ); done; "
        "for s in " + svcs + "; do sv restart $s 2>/dev/null; done; "
        "exp=$(for s in " + svcs + "; do [ -f /etc/sv/$s/run ] && echo x; done | wc -l | tr -d ' '); "
        "stub=$(grep -l '" + NE_MARK + "' /etc/sv/*/run 2>/dev/null | wc -l | tr -d ' '); "
        "echo __NE__ $exp $stub"
    )
    ok, o, e = ssh_ok("sh -c " + _q(script), timeout=180)
    exp = stub = 0
    if ok and o:
        for line in reversed((o or "").strip().splitlines()):
            parts = line.split()
            if len(parts) >= 3 and parts[0] == "__NE__" and parts[1].isdigit() and parts[2].isdigit():
                exp, stub = int(parts[1]), int(parts[2])
                break
    # 17 个目标服务里 fsd-cn 没有 data-upload-manager → 以实际存在的 /etc/sv/$s/run 数为准
    ok_stub = bool(ok) and exp > 0 and stub == exp
    steps.append({"step": "禁用后台服务（桩脚本）", "ok": ok_stub,
                  "detail": "已桩化 %d/%d 个实际存在的目标服务" % (stub, exp)})

    ens = ["mkdir -p %s" % ODIN_W]
    for orig, base, old, new in ODIN_FILES:
        copy = "%s/%s" % (ODIN_W, base)
        ens.append("cp -f %s %s && chmod 644 %s" % (orig, copy, copy))
        ens.append("sed -i 's/%s/%s/' %s" % (old.replace(".", "\\."), new, copy))
        ens.append("grep -c '%s' %s" % (new, copy))
    ok, o, e = ssh_ok("; ".join(ens), timeout=120)
    steps.append({"step": "改写 odin 三个网络脚本", "ok": ok,
                  "detail": (o or e).strip().splitlines()[-1][:80] if ok else (e or "")[:120]})

    if ok:
        mounts = " && ".join("mount --bind %s/%s %s" % (ODIN_W, b, orig)
                             for orig, b, _o, _n in ODIN_FILES)
        ok2, o2, e2 = ssh_ok(mounts + "; sv restart odin-engine 2>/dev/null; echo ok", timeout=90)
        steps.append({"step": "bind-mount odin 脚本并重启 odin-engine", "ok": ok2,
                      "detail": (o2 or e2).strip()[-120:]})

    st = status(["noelon"])
    good = bool(st.get("ok")) and st["groups"]["noelon"]["state"] == "on"
    if good:
        _note_group("noelon", True)
    return {"ok": good,
            "msg": ("已禁用 %d 个后台服务并封堵 odin 远程执行面" % exp) if good
                   else "部分步骤未完成，请看明细",
            "steps": steps}


def revert_noelon():
    steps = []
    svcs = " ".join(NOELON_SVCS)
    ok, o, e = ssh_ok("sh -c " + _q(
        "for s in %s; do umount /etc/sv/$s/run 2>/dev/null; sv restart $s 2>/dev/null; done; echo done"
        % svcs), timeout=180)
    steps.append({"step": "恢复后台服务（卸桩并重启）", "ok": ok, "detail": (o or e).strip()[-80:]})
    cmds = ["umount %s 2>/dev/null" % orig for orig, _b, _o, _n in ODIN_FILES]
    cmds += ["rm -f %s/%s" % (ODIN_W, b) for _o2, b, _o, _n in ODIN_FILES]
    ok, o, e = ssh_ok("; ".join(cmds) + "; sv restart odin-engine 2>/dev/null; echo done",
                      timeout=120)
    steps.append({"step": "恢复 odin 三个脚本", "ok": ok, "detail": (o or e).strip()[-80:]})
    _note_group("noelon", False)
    return {"ok": True, "msg": "已恢复后台服务与 odin 脚本", "steps": steps}


def _q(s):
    """单引号包裹（内嵌单引号转义）。"""
    return "'" + s.replace("'", "'\\''") + "'"


# ---------------------------------------------------------------- 入口

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--revert", action="store_true")
    ap.add_argument("--id")
    a = ap.parse_args()

    if a.list:
        emit({"ok": True, "groups": [
            {"id": i, "title": TITLES[i], "desc": DESCS[i], "kind": KINDS[i]}
            for i in ALL_IDS]})
        return

    if a.id and a.id not in KINDS:
        emit({"ok": False, "msg": "未知的组：%s（可用：%s）" % (a.id, ", ".join(ALL_IDS))})
        return

    if a.status:
        emit(status([a.id] if a.id else ALL_IDS))
        return

    if a.apply:
        if not a.id:
            emit({"ok": False, "msg": "需要 --id"})
            return
        if not tunnel_up():
            emit({"ok": False, "msg": "SSH 隧道未连通"})
            return
        emit(apply_noelon() if KINDS[a.id] == "noelon" else apply_lib(a.id))
        return

    if a.revert:
        if not a.id:
            emit({"ok": False, "msg": "需要 --id"})
            return
        if not tunnel_up():
            emit({"ok": False, "msg": "SSH 隧道未连通"})
            return
        emit(revert_noelon() if KINDS[a.id] == "noelon" else revert_lib(a.id))
        return

    emit({"ok": False, "msg": "需要 --list / --status / --apply / --revert 之一"})


if __name__ == "__main__":
    main()
