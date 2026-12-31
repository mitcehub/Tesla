#!/usr/bin/env python3
"""QtCarServer 补丁定位器（跨固件版本）。

按符号名定位两个函数的「国家码 == CN」判断跳转，以及 mobileDashcamViewerEnabled
的入口，换算成**文件偏移**后输出 JSON。偏移不写死，换固件重新跑一遍即可。

用法：
  python3 qtcarserver.py --bin /tmp/QtCarServer            # 输出 JSON
  python3 qtcarserver.py --bin /tmp/QtCarServer --human    # 人读

依赖 capstone + pyelftools；缺失时**只在文件确实符合内置偏移表的原字节（或已打补丁字节）时**
才退回内置偏移表（仅 2026.26.200.11 非 fsd-cn 构建有效）；否则明确报错并提示本构建
需安装依赖或用符号自动定位，绝不把非 fsd-cn 的硬编码偏移当作当前文件偏移输出。
"""
import sys
import json
import argparse
import hashlib

# 已知固件的内置偏移（vaddr -> 文件偏移由 program header 换算，这里直接给文件偏移）
KNOWN = {
    "2026.26.200.11": {
        "firmware": "2026.26.200.11",
        "source": "builtin",
        "build": "2026.26.200.11 非 fsd-cn",
        "patches": [
            {"id": 1, "what": "hasMobileDashcamViewer 的 CN 判断", "offset": 0xC183F7,
             "old": "75", "new": "eb", "kind": "jcc"},
            {"id": 2, "what": "mobileDashcamViewerEnabled 的 CN 判断", "offset": 0xC1852C,
             "old": "75", "new": "eb", "kind": "jcc"},
            {"id": 3, "what": "mobileDashcamViewerEnabled 入口", "offset": 0xC184F0,
             "old": "5553488d35c7", "new": "b801000000c3", "kind": "entry"},
        ],
    }
}

def _sha256(data):
    return hashlib.sha256(data).hexdigest()


def _matches_known(data, entry):
    """内置偏移表是否是这份文件的偏移：逐处必须命中已知原字节或补丁字节。"""
    for p in entry["patches"]:
        off = p["offset"]
        old = bytes.fromhex(p["old"])
        new = bytes.fromhex(p["new"])
        cur = data[off:off + max(len(old), len(new))]
        if not (cur.startswith(old) or cur.startswith(new)):
            return False, p
    return True, None


def _load_deps():
    """加载反汇编依赖；返回 (ELFFile, Cs, CS_ARCH_X86, CS_MODE_64) 或抛异常。"""
    from elftools.elf.elffile import ELFFile
    from capstone import Cs, CS_ARCH_X86, CS_MODE_64
    return ELFFile, Cs, CS_ARCH_X86, CS_MODE_64

SYM_VIEWER = "hasMobileDashcamViewer"
SYM_ENABLED = "mobileDashcamViewerEnabled"
CN_LITTLE = 0x434E  # "CN" 小端


def _vaddr_to_off(elf, addr):
    """把虚拟地址换算成文件偏移。

    优先走 PT_LOAD 段表（可执行文件）；没有段表（ET_REL 目标文件）时，
    退回到「地址落在哪个节区」的算法。
    """
    found = False
    for seg in elf.iter_segments():
        if seg["p_type"] != "PT_LOAD":
            continue
        found = True
        v, sz, off = seg["p_vaddr"], seg["p_filesz"], seg["p_offset"]
        if v <= addr < v + sz:
            return off + (addr - v)
    if found:
        return None
    for sec in elf.iter_sections():
        try:
            a, sz, off = sec["sh_addr"], sec["sh_size"], sec["sh_offset"]
        except Exception:
            continue
        if a == 0 or sz == 0:
            continue
        if a <= addr < a + sz:
            return off + (addr - a)
    return None


def _find_syms(elf):
    """在 .dynsym / .symtab 里找两个目标函数（C++ 名字含函数名即可）。

    额外记下符号所在节区，便于 ET_REL 目标文件按「节区偏移 + 符号偏移」换算。
    """
    out = {}
    for secname in (".dynsym", ".symtab"):
        try:
            sec = elf.get_section_by_name(secname)
        except Exception:
            sec = None
        if sec is None:
            continue
        for s in sec.iter_symbols():
            n = s.name
            if not n or s["st_value"] == 0:
                continue
            for key in (SYM_VIEWER, SYM_ENABLED):
                if key in n and key not in out:
                    out[key] = {"name": n, "addr": s["st_value"], "size": s["st_size"],
                                "shndx": s["st_shndx"]}
    return out


def _sym_to_off(elf, sym):
    """符号 -> 文件偏移。

    可执行文件：vaddr 经 PT_LOAD 换算；ET_REL：st_value 是节区内偏移，
    文件偏移 = 节区 sh_offset + st_value。
    """
    off = _vaddr_to_off(elf, sym["addr"])
    if off is not None:
        return off
    idx = sym.get("shndx")
    if not isinstance(idx, int):
        return None
    try:
        sec = elf.get_section(idx)
    except Exception:
        return None
    if sec is None or not sec["sh_size"]:
        return None
    return sec["sh_offset"] + sym["addr"]


def _jcc_after_cn(md, data, start, size):
    """在函数体里找 `cmp reg, 0x434e` 紧跟的条件跳转。

    start/size 都是**文件偏移**；capstone 以 start 为基准地址反汇编，
    因此 ins.address 与文件偏移的换算为 start + (ins.address - start)。
    兼容 2 字节 jcc（0x70..0x7f，改 0xEB 无条件跳）和 6 字节 jcc
    （0f 80..8f，改 E9 + rel32）。
    """
    hits = []
    prev_cn = False
    for ins in md.disasm(data[start:start + size], start):
        if prev_cn and ins.mnemonic.startswith("j"):
            off = ins.address
            if ins.size == 2 and 0x70 <= data[off] <= 0x7F:
                hits.append({"offset": off, "old": data[off:off + 2].hex(),
                             "new": "eb" + data[off + 1:off + 2].hex(),
                             "kind": "jcc", "at": hex(ins.address)})
            elif ins.size == 6 and data[off] == 0x0F:
                hits.append({"offset": off, "old": data[off:off + 6].hex(),
                             "new": "e9" + data[off + 2:off + 6].hex(),
                             "kind": "jcc", "at": hex(ins.address)})
            prev_cn = False
            continue
        prev_cn = False
        if ins.mnemonic == "cmp" and len(ins.operands) == 2:
            try:
                prev_cn = (ins.operands[1].imm == CN_LITTLE)
            except Exception:
                prev_cn = False
    return hits


def locate(path):
    """定位三处补丁。返回 dict（含 patches / source / 错误信息）。"""
    try:
        with open(path, "rb") as f:
            data = f.read()
    except Exception as e:
        return {"ok": False, "msg": "读不到二进制：%s" % e}
    sha = _sha256(data)

    try:
        ELFFile, Cs, CS_ARCH_X86, CS_MODE_64 = _load_deps()
    except Exception as e:
        # 无依赖：只有在文件确实匹配内置表的原/新字节时才回退，绝不把别的构建
        # （如 fsd-cn）按内置偏移误报
        k = KNOWN.get("2026.26.200.11")
        if k:
            okk, badp = _matches_known(data, k)
            if okk:
                r = dict(k)
                r.update({"ok": True, "sha256": sha,
                          "note": "未安装 capstone/pyelftools，使用内置偏移（仅适用 %s）" % k.get("build", "2026.26.200.11")})
                return r
            return {"ok": False, "sha256": sha,
                    "msg": ("缺少 capstone/pyelftools（%s），且此文件（sha256=%s）在内置偏移 @0x%X 处"
                            "既不是已知原字节（%s）也不是已知补丁字节（%s），不能套用非 fsd-cn 内置偏移；"
                            "请先 pip install capstone pyelftools 后重试（fsd-cn 等新构建请用符号自动定位）"
                            % (e, sha[:16], badp["offset"], badp["old"], badp["new"]))}
        return {"ok": False, "msg": "缺少 capstone/pyelftools，且无内置偏移表：%s" % e}

    try:
        import io
        with io.BytesIO(data) as f:
            elf = ELFFile(f)
            syms = _find_syms(elf)
            if SYM_VIEWER not in syms or SYM_ENABLED not in syms:
                return {"ok": False,
                        "msg": "符号表里没找到目标函数（固件可能改了名字或已 strip）",
                        "found": sorted(syms.keys())}

            md = Cs(CS_ARCH_X86, CS_MODE_64)
            md.detail = True

            patches = []
            for key, what in ((SYM_VIEWER, "hasMobileDashcamViewer 的 CN 判断"),
                              (SYM_ENABLED, "mobileDashcamViewerEnabled 的 CN 判断")):
                s = syms[key]
                sz = s["size"] or 0x800
                off = _sym_to_off(elf, s)
                if off is None:
                    return {"ok": False, "msg": "%s 的地址无法换算到文件偏移" % key}
                hits = _jcc_after_cn(md, data, off, sz)
                if not hits:
                    return {"ok": False,
                            "msg": "%s 里没找到 cmp ...,0x434e 后的条件跳转（该固件可能已重构）" % key,
                            "func": s["name"], "vaddr": hex(s["addr"])}
                h = hits[0]
                h.update({"what": what, "func": s["name"], "id": len(patches) + 1})
                patches.append(h)

            # ③ 函数入口直接 ret true
            s = syms[SYM_ENABLED]
            off = _sym_to_off(elf, s)
            if off is None:
                return {"ok": False, "msg": "%s 入口地址无法换算到文件偏移" % SYM_ENABLED}
            old = data[off:off + 6].hex()
            patches.append({"id": 3, "what": "mobileDashcamViewerEnabled 入口（直接返回 true）",
                            "func": s["name"], "offset": off, "old": old,
                            "new": "b801000000c3", "kind": "entry",
                            "at": hex(s["addr"])})

        return {"ok": True, "source": "disasm", "bin_size": len(data), "sha256": sha,
                "patches": patches}
    except Exception as e:
        return {"ok": False, "msg": "%s" % e}


def human(r):
    if not r.get("ok"):
        return "定位失败：" + str(r.get("msg"))
    note = r.get("note", "")
    lines = ["来源：%s %s" % (r.get("source"), note)]
    for p in r["patches"]:
        lines.append("  #%d %-42s off=0x%X  %s -> %s"
                     % (p["id"], p["what"], p["offset"], p["old"], p["new"]))
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bin", required=True, help="QtCarServer 本地路径")
    ap.add_argument("--human", action="store_true")
    ap.add_argument("--json", action="store_true", help="强制 JSON 输出（默认）")
    a = ap.parse_args()
    r = locate(a.bin)
    if a.human:
        print(human(r))
    else:
        print(json.dumps(r, ensure_ascii=False))


if __name__ == "__main__":
    main()
