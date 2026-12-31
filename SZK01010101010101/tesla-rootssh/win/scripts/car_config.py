#!/usr/bin/env python3
"""车机配置开关后端（第②页）。

- 内置配置目录 catalog.tsv（键名\t类别\t模块\t中文说明\t默认值\t...）
- 读车机当前值：走反向 SSH 隧道执行 `ldvs`
- 写值：执行 `sdv <key> <value>`，随后 ldvs 回读校验
- 初读值备份首次读取时写入 ~/Library/Application Support/TeslaRootSSH/backups/initial_config.json
- 每次改动记 backups/config_changes.csv

被 SwiftUI app 通过子进程调用，输出 JSON。
"""
import os
import sys
import re
import json
import csv
import subprocess
import argparse
from datetime import datetime

ROOT = os.path.dirname(os.path.abspath(__file__))
CATALOG = os.path.join(ROOT, "catalog.tsv")
if os.name == "nt":
    # Windows：备份放 %APPDATA%，别在用户目录里造出 ~/Library
    BACKUP = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "TeslaRootSSH", "backups")
    # 子进程输出默认按 ANSI(CP936) 编码，中文会变 ????；强制 UTF-8
    for _s in (sys.stdout, sys.stderr):
        try:
            _s.reconfigure(encoding="utf-8")
        except Exception:
            pass
else:
    BACKUP = os.path.expanduser("~/Library/Application Support/TeslaRootSSH/backups")
SSH_KEY = os.path.join(ROOT, "ssh", "id_tesla")
SSH_PORT = "2200"


def ensure_backup():
    os.makedirs(BACKUP, exist_ok=True)


def shq(s):
    return "'" + str(s).replace("'", "'\\''") + "'"


def ssh_run(cmd, timeout=25):
    null = "NUL" if os.name == "nt" else "/dev/null"
    ssh = "ssh"
    if os.name == "nt":
        cand = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "OpenSSH", "ssh.exe")
        if os.path.exists(cand):
            ssh = cand
    args = [ssh, "-i", SSH_KEY, "-p", SSH_PORT,
            "-o", "StrictHostKeyChecking=no", "-o", "UserKnownHostsFile=" + null,
            "-o", "ConnectTimeout=6", "-o", "BatchMode=yes",
            "root@127.0.0.1", cmd]
    try:
        p = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
        return p.returncode, p.stdout, p.stderr
    except subprocess.TimeoutExpired:
        return 124, "", "timeout"
    except Exception as e:
        return 1, "", str(e)


def tunnel_up():
    rc, o, _ = ssh_run("echo __OK__", timeout=6)
    return rc == 0 and "__OK__" in o


def load_catalog():
    items = []
    if not os.path.exists(CATALOG):
        return items
    with open(CATALOG, encoding="utf-8") as f:
        for line in f:
            line = line.rstrip("\n")
            if not line:
                continue
            p = line.split("\t")
            while len(p) < 7:
                p.append("")
            items.append(dict(key=p[0].strip(), kind=p[1].strip(), module=p[2].strip(),
                              desc=p[3].strip(), default=p[4].strip()))
    return items


def parse_ldvs(text):
    """ldvs 输出解析：兼容两种格式 —— CSV（`Name,Value` 表头 + `key,value` 每行）
    与旧的 key=value。2026.26.200.11 fsd-cn 构建的 ldvs 输出是 CSV（6036 行），
    旧实现只认 `=` 会把绝大多数键丢掉、回落到 catalog 默认值。
    """
    vals = {}
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        # 新版车机的 ldvs 会先输出 Name,Value 表头；数据行以首个逗号
        # 分隔键和值（值自身可能包含逗号、等号或空格），key 含空白/等号
        # 视为噪声行跳过。旧版本仍可能只输出 key=value，保留兼容分支。
        if re.fullmatch(r"Name\s*,\s*Value", line, flags=re.IGNORECASE):
            continue
        if "," in line:
            k, _, v = line.partition(",")
            k, v = k.strip(), v.strip()
            if k and not any(ch.isspace() for ch in k) and "=" not in k:
                vals[k] = v
                continue
        if "=" in line:
            k, _, v = line.partition("=")
            k, v = k.strip(), v.strip()
            if k and not any(ch.isspace() for ch in k):
                vals[k] = v
    return vals


def read_live():
    rc, o, e = ssh_run(
        "printf '__TRS_BEGIN__\\n'; /usr/local/bin/ldvs; printf '\\n__TRS_END__\\n'",
        timeout=30)
    if rc != 0 or "__TRS_BEGIN__" not in o:
        return None, (e or "隧道未连通或 ldvs 执行失败")
    body = o.split("__TRS_BEGIN__", 1)[1].split("__TRS_END__", 1)[0]
    return parse_ldvs(body), None


def initial_path():
    return os.path.join(BACKUP, "initial_config.json")


def changes_csv():
    return os.path.join(BACKUP, "config_changes.csv")


def load_initial():
    p = initial_path()
    if os.path.exists(p):
        try:
            return json.load(open(p, encoding="utf-8")).get("vals", {})
        except Exception:
            return {}
    return {}


def save_initial(vals):
    ensure_backup()
    p = initial_path()
    if not os.path.exists(p):
        json.dump({"ts": datetime.now().isoformat(), "vals": vals},
                  open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return p


def log_change(key, old, new, ok, note=""):
    ensure_backup()
    p = changes_csv()
    newfile = not os.path.exists(p)
    with open(p, "a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if newfile:
            w.writerow(["time", "key", "old", "new", "result", "note"])
        w.writerow([datetime.now().isoformat(timespec="seconds"),
                    key, old, new, "ok" if ok else "fail", note])


_BOOL_TRUE = frozenset(("true", "1", "on", "yes", "开"))
_BOOL_FALSE = frozenset(("false", "0", "off", "no", "关"))


def _bool_same(a, b):
    sa = str(a).strip().lower()
    sb = str(b).strip().lower()
    a_bool = sa in _BOOL_TRUE or sa in _BOOL_FALSE
    b_bool = sb in _BOOL_TRUE or sb in _BOOL_FALSE
    if a_bool and b_bool:
        return (sa in _BOOL_TRUE) == (sb in _BOOL_TRUE)
    return str(a).strip() == str(b).strip()


def write_item(key, value):
    """写单项：sdv 写入 → 回读校验 → 记日志。返回 dict。"""
    live, err = read_live()
    if live is None:
        return dict(ok=False, msg="离线不可写：" + (err or ""))
    old = live.get(key, "")
    cmd = ("printf '__TRS_SDV_BEGIN__\\n'; /usr/local/bin/sdv %s %s; "
           "echo \"__TRS_RC=$?\"; printf '__TRS_SDV_END__\\n'" % (shq(key), shq(value)))
    rc, o, e = ssh_run(cmd, timeout=25)
    m = None
    for tok in o.split():
        if tok.startswith("__TRS_RC="):
            m = tok
    sdv_rc = None
    if m:
        try:
            sdv_rc = int(m.split("=", 1)[1])
        except Exception:
            sdv_rc = None
    # 回读校验
    live2, _ = read_live()
    now = live2.get(key, "") if live2 else ""
    ok = (sdv_rc == 0) and (now != "" or value == "") and (
        _bool_same(now, value) or str(now).strip() == str(value).strip())
    log_change(key, old, value, ok,
               "sdv_rc=%s readback=%s" % (sdv_rc, now))
    return dict(ok=ok, sdv_rc=sdv_rc, old=old, now=now, raw=o.strip()[:400])


def dump():
    items = load_catalog()
    up = tunnel_up()
    live = None
    err = None
    if up:
        live, err = read_live()
    if live is not None:
        save_initial(live)
    initial = load_initial()
    out = []
    editable = 0
    changed = 0
    live_missing = 0
    for it in items:
        k = it["key"]
        missing = False
        if live is not None and k in live:
            cur = live[k]
            src = "live"
        else:
            cur = it["default"]
            if live is not None:
                # 车机 ldvs 里没有这个键（如 fsd-cn 缺 20 个 catalog 键）：
                # current 回落为 catalog 默认值，但必须明确标记，不伪装成车机实测值
                missing = True
                src = "default"
                live_missing += 1
            else:
                src = "offline"
        ini = initial.get(k, None)
        is_changed = (ini is not None and not missing and cur != "" and not _bool_same(cur, ini)
                      and str(cur).strip() != str(ini).strip())
        if is_changed:
            changed += 1
        editable += 1
        out.append(dict(key=k, kind=it["kind"], module=it["module"], desc=it["desc"],
                        default=it["default"], current=cur, initial=ini,
                        changed=is_changed, editable=True,
                        live_missing=missing, source=src))
    return dict(tunnel=up, offline=(live is None), error=err,
                total=len(items), editable=editable, changed=changed,
                live_missing=live_missing, items=out)


def export_csv(path):
    d = dump()
    ensure_backup()
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["可改", "原始键名", "当前值", "初读值", "中文说明", "模块", "类别", "车机是否有此键"])
        for it in d["items"]:
            w.writerow(["是" if it["editable"] else "否", it["key"], it["current"],
                        it["initial"] if it["initial"] is not None else "",
                        it["desc"], it["module"], it["kind"],
                        "含默认值（本构建无此键）" if it.get("live_missing")
                        else ("-" if it.get("source") == "offline" else "是")])
    return dict(ok=True, path=path, count=len(d["items"]))


def probe():
    """真机探测 sdv/ldvs 用法（帮助确定语法）。"""
    cmds = {
        "file": "file /usr/local/bin/sdv /usr/local/bin/ldvs 2>&1",
        "sdv_head": "head -c 400 /usr/local/bin/sdv 2>&1",
        "sdv_usage": "/usr/local/bin/sdv 2>&1 | head -40",
        "sdv_strings": "strings /usr/local/bin/sdv 2>/dev/null | grep -iE 'usage|set|value|das|config|vehicle' | head -30",
        "ldvs_head": "/usr/local/bin/ldvs 2>&1 | head -20",
    }
    res = {}
    for name, c in cmds.items():
        rc, o, e = ssh_run(c, timeout=20)
        res[name] = (o or e).strip()[:1500]
    return dict(tunnel=tunnel_up(), result=res)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dump", action="store_true")
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--write", nargs=2, metavar=("KEY", "VALUE"))
    ap.add_argument("--restore", metavar="KEY")
    ap.add_argument("--export", metavar="PATH")
    ap.add_argument("--probe", action="store_true")
    a = ap.parse_args()

    if a.probe:
        print(json.dumps(probe(), ensure_ascii=False))
    elif a.dump:
        print(json.dumps(dump(), ensure_ascii=False))
    elif a.status:
        d = dump()
        print(json.dumps({k: d[k] for k in ("tunnel", "offline", "total", "editable", "changed")},
                         ensure_ascii=False))
    elif a.write:
        print(json.dumps(write_item(a.write[0], a.write[1]), ensure_ascii=False))
    elif a.restore:
        ini = load_initial()
        if a.restore not in ini:
            print(json.dumps(dict(ok=False, msg="无初读值"), ensure_ascii=False))
        else:
            print(json.dumps(write_item(a.restore, ini[a.restore]), ensure_ascii=False))
    elif a.export:
        print(json.dumps(export_csv(os.path.expanduser(a.export)), ensure_ascii=False))
    else:
        ap.print_help()


if __name__ == "__main__":
    main()
