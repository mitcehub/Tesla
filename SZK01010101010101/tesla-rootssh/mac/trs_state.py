#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""记录「已经启用过哪些补丁/模块」，供车机重启后一键恢复使用。

车机重启后 bind-mount / xpin / 标志文件全丢，但 /home 会保留（fixip.sh 就在这）。
所以状态文件放 /home/tesla/.trs_state.json，重启后还能读回来照单重放。

结构：
  {"mcu": 1, "webcam_full": 1, "live": 1, "noflash": 1,
   "groups": ["vent","fsd"], "noelon": 0, "sr": 2, "eap": 1}
"""
import os
import sys
import json
import base64

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mcu_mod  # noqa: E402

STATE = "/home/tesla/.trs_state.json"


def _ssh_ok(cmd, timeout=40):
    return mcu_mod.ssh_ok(cmd, timeout)


def get():
    ok, o, _ = _ssh_ok("cat %s 2>/dev/null" % STATE)
    if not ok or not (o or "").strip():
        return {}
    try:
        d = json.loads(o)
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def put(d):
    s = json.dumps(d, ensure_ascii=False, separators=(",", ":"))
    b = base64.b64encode(s.encode("utf-8")).decode("ascii")
    ok, o, e = _ssh_ok("mkdir -p /home/tesla && printf '%%s' '%s' | base64 -d > %s && echo ok"
                       % (b, STATE), timeout=30)
    return ok and "ok" in (o or "")


def set_flag(name, on):
    d = get()
    if on:
        d[name] = 1
    else:
        d.pop(name, None)
    return put(d)


def group(gid, on):
    d = get()
    g = d.get("groups") or []
    if not isinstance(g, list):
        g = []
    if on and gid not in g:
        g.append(gid)
    if not on and gid in g:
        g = [x for x in g if x != gid]
    d["groups"] = g
    return put(d)


def set_sr(side):
    d = get()
    if side:
        d["sr"] = int(side)
    else:
        d.pop("sr", None)
    return put(d)


def summary():
    d = get()
    return {
        "mcu": bool(d.get("mcu")), "webcam_full": bool(d.get("webcam_full")),
        "live": bool(d.get("live")), "eap": bool(d.get("eap")),
        "noflash": bool(d.get("noflash")),
        "groups": d.get("groups") or [], "sr": int(d.get("sr") or 0),
    }
