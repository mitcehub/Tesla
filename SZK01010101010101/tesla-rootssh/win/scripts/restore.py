#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""车机重启后一键恢复已安装的补丁（bind-mount / xpin / 标志文件全丢）。

读 /home/tesla/.trs_state.json（/home 重启保留），把记录里启用过的模块按序重放：
  0) 清理旧路径 /var/car-menu（旧版本副本与旧挂载源）
  1) B 区 库补丁组（groups 里的每个 lib 组）——先只写补丁/挂载，不重启
  2) A 区 哨兵回放（mcu 或 live）、摄像头能力全放开（webcam_full）、
     不闪灯（noflash；A 区 apply 已在共享副本上补回，只有单开它时才单跑）
  3) C 区 SR 增强（sr 门限值）
  4) 所有 QtCar 补丁写完后，统一重启本轮实际写入/挂载涉及的服务一次（不再每组重启）
  5) 重建录像标志文件 / 刷新摄像头开关（服务重启后）
  6) EAP 无模块（eap）
  7) B 区 noelon（必须放在 A 区之后：避免 sleep 桩污染 /tmp/hl_run.orig 原版备份）
"""
import os
import sys
import argparse
import json

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mcu_mod  # noqa: E402
import car_patch  # noqa: E402
import sr_enhance  # noqa: E402
import eap_mod  # noqa: E402
import trs_state  # noqa: E402

STEP_TIMEOUT_MS = None
SERVICE_ORDER = ["qtcar-carserver", "qtcar-vehicle", "qtcar", "hermes-livestream"]


def emit(o):
    print(json.dumps(o, ensure_ascii=False))


def _flat_steps(res):
    return [{"step": s.get("step", ""), "ok": bool(s.get("ok"))} for s in (res.get("steps") or [])]


def _tail(out, err, n=180):
    s = (out or err or "").strip()
    return s[-n:] if s else ""


def _ordered_services(services):
    s = set(services)
    return [x for x in SERVICE_ORDER if x in s] + sorted(s - set(SERVICE_ORDER))


def _restart_services_once(services):
    """所有补丁写入/挂载完成后，统一重启 QtCar 相关服务一次。"""
    svcs = _ordered_services(services)
    if not svcs:
        return {"ok": True, "msg": "无需重启", "steps": []}
    slist = " ".join(svcs)
    cmd = (
        "for s in %s; do sv restart $s 2>/dev/null || sv start $s 2>/dev/null; sleep 1; done; "
        "sleep 8; "
        "for s in %s; do printf 'SR %%s ' $s; sv status $s 2>/dev/null | head -1; done"
    ) % (slist, slist)
    _rc, out, err = mcu_mod.ssh(cmd, timeout=120)
    by = {}
    for line in (out or "").splitlines():
        if line.startswith("SR "):
            parts = line.split(None, 2)
            if len(parts) >= 3:
                by[parts[1]] = parts[2].strip()
    ok = True
    details = []
    for s in svcs:
        line = by.get(s, "")
        ok = ok and line.startswith("run:")
        details.append("%s=%s" % (s, line[:80] or "无状态"))
    steps = [{"step": "统一重启 QtCar 服务（仅一次）", "ok": ok, "detail": "; ".join(details)[:400]}]
    if ok and "qtcar" in svcs:
        ready, det = _wait_qtcar_ready(45)
        steps.append({"step": "等待 QtCar 显示就绪", "ok": ready, "detail": det})
        ok = ok and ready
    return {"ok": ok, "msg": "服务已统一重启并恢复" if ok else "统一重启后服务状态异常：" + "; ".join(details)[:300],
            "steps": steps}


def _post_restart_cmd(has_mcu, has_live, webcam_full):
    """拼 _restore_post_restart 的车机命令。返回 (命令段列表, {期望输出标记: 含义})。"""
    flags = []
    if has_mcu or webcam_full:
        flags.append(mcu_mod.FLAG)
    if webcam_full:
        flags.append(mcu_mod.FLAG_PHOTO)
    parts = []
    wants = []
    if flags:
        fl = " ".join(flags)
        # 标志文件写失败就短路到不了 FLAGS_OK；chown/chmod 用 || true 不短路后续开关写入
        mk = ["mkdir -p /tmp/dashcam"] + ["printf '\\n' > %s" % f for f in flags]
        parts.append(" && ".join(mk) + " && echo FLAGS_OK")
        parts.append("chown tesla:tesla %s 2>/dev/null || true" % fl)
        parts.append("chmod 770 %s 2>/dev/null || true" % fl)
        wants.append(("FLAGS_OK", "标志文件"))
    if has_mcu or webcam_full:
        parts.append("i=0; m=0; while [ $i -lt 5 ]; do "
                     "/usr/local/bin/sdv FEATURE_CamViewerServiceEnabled true >/dev/null 2>&1 && "
                     "/usr/local/bin/sdv GUI_CamViewerServiceEnabled true >/dev/null 2>&1 "
                     "&& { m=1; break; }; sleep 1; i=$((i+1)); done; echo \"MSG=$m\"")
        wants.append(("MSG=1", "sdv 持久开关"))
    if has_mcu or has_live:
        # CAM_DV 复用 mcu_mod.apply_live 的重试 + lv 回读逻辑（Debug 服务可能刚起）
        parts.append("i=0; c=0; while [ $i -lt 10 ]; do "
                     "/usr/local/bin/sdv %s true >/dev/null 2>&1; sleep 1; "
                     "v=$(/usr/local/bin/lv %s 2>/dev/null); "
                     "case \"$v\" in *true*) c=1; break;; esac; i=$((i+1)); done; "
                     "echo \"CAM=$c\"" % (mcu_mod.CAM_DV, mcu_mod.CAM_DV))
        wants.append(("CAM=1", "CAM_DV 回读"))
    return parts, wants


def _restore_post_restart(has_mcu, has_live, webcam_full):
    """服务重启后再写一次录像标志文件与摄像头 DataValue，避免被重启清理。

    - sdv（含 CAM_DV）带重试 + lv 回读校验；
    - chown/chmod 不短路后续开关写入（|| true）；
    - 各段都跑完，缺任一期望标记都算失败并指明缺哪一项。
    """
    parts, wants = _post_restart_cmd(has_mcu, has_live, webcam_full)
    if not parts:
        return {"ok": True, "msg": "无需刷新摄像头标志", "steps": []}
    cmd = "; ".join(parts + ["echo POST_OK"])
    ok, out, err = mcu_mod.ssh_ok(cmd, timeout=150)
    text = out or ""
    missing = [label for tag, label in wants if tag not in text]
    good = bool(ok and "POST_OK" in text and not missing)
    detail = _tail(out, err)
    if missing:
        detail = ("未通过：%s；" % "、".join(missing) + detail)[-200:]
    steps = [{"step": "刷新摄像头标志/开关（含重试与回读）", "ok": good, "detail": detail}]
    return {"ok": good,
            "msg": "摄像头标志文件与开关已刷新（含回读校验）" if good
                   else "刷新摄像头标志/开关失败：" + detail,
            "steps": steps}


def _wait_qtcar_ready(timeout=60):
    """等 QtCar 的 X 显示真正可用且 PID 连续 2 秒稳定，再进入模型/全屏恢复。

    - 按真实耗时（date +%s）计时，避免每次 xwininfo 变慢时 60 轮超出 ssh 超时；
    - 缺 xwininfo 时退化为 pidof QtCar + /tmp/.X11-unix/X0 socket 检测；
    - 兼容 BusyBox `timeout` 需要 `-t` 的写法，缺 timeout 时直接 xwininfo。
    """
    cmd = r'''
end=$(( $(date +%%s) + %d ))
last=""; stable=0
HAVE_X=0; command -v xwininfo >/dev/null 2>&1 && HAVE_X=1
TO=""
if command -v timeout >/dev/null 2>&1; then
  if timeout 1 true >/dev/null 2>&1; then TO="timeout 1";
  elif timeout -t 1 true >/dev/null 2>&1; then TO="timeout -t 1"; fi
fi
while [ "$(date +%%s)" -lt "$end" ]; do
  p=$(pidof QtCar 2>/dev/null | awk '{print $1}')
  if [ -n "$p" ] && [ "$p" = "$last" ] && [ -S /tmp/.X11-unix/X0 ]; then
    if [ "$HAVE_X" = 1 ]; then
      if DISPLAY=:0.0 $TO xwininfo -root >/dev/null 2>&1; then
        stable=$((stable+1))
      else
        stable=0
      fi
    else
      stable=$((stable+1))
    fi
  else
    stable=0
  fi
  if [ "$stable" -ge 2 ]; then echo "QTCAR_READY pid=$p"; exit 0; fi
  last=$p
  sleep 1
done
echo QTCAR_TIMEOUT
exit 1
''' % int(timeout)
    rc, out, err = mcu_mod.ssh(cmd, timeout=int(timeout) + 20)
    return (rc == 0 and "QTCAR_READY" in (out or "")), _tail(out, err)


def restore():
    st = trs_state.get()
    steps = []
    if not st:
        return {"ok": False, "msg": "没有已安装记录（/home/tesla/.trs_state.json 不存在）", "steps": steps}
    if not mcu_mod.tunnel_up():
        return {"ok": False, "msg": "SSH 隧道未连通（先做 U 盘 Root + 启动服务）"}

    groups = st.get("groups") or []
    has_mcu = bool(st.get("mcu"))
    has_live = bool(st.get("live"))
    has_noelon = ("noelon" in groups) or bool(st.get("noelon"))

    # 清理旧路径 /var/car-menu（老版本副本 + 旧挂载源），释放 /var 空间并避免挂载错位
    try:
        lg = mcu_mod.legacy_cleanup()
    except Exception as e:  # noqa: BLE001
        lg = {"ok": False, "mounts": [], "removed": False, "detail": str(e)}
    if lg.get("mounts") or lg.get("removed") or not lg.get("ok"):
        steps.append({"step": "清理旧路径 /var/car-menu", "ok": bool(lg.get("ok")),
                      "detail": (lg.get("detail") or "")[:200]})

    warnings = []
    if has_noelon and (has_mcu or has_live):
        warn = ("冲突提示：状态同时记录了 noelon（会禁用 hermes-livestream）与 "
                "哨兵回放/实时哨兵，实时画面可能被 noelon 桩脚本挡住，建议二选一。")
        warnings.append(warn)
        steps.append({"step": "冲突检查（noelon 与实时哨兵）", "ok": True, "detail": warn})

    results = []
    modules = []
    need_services = set()

    def run_step(name, fn):
        try:
            r = fn()
        except Exception as e:  # noqa: BLE001
            r = {"ok": False, "msg": str(e)}
        ok = bool(r.get("ok"))
        d = r.get("msg") or ""
        # 构建下整组安全跳过（例如 fsd-cn 的 summon 全部条目未适配）不算恢复失败
        if not ok and r.get("all_skipped"):
            steps.append({"step": name, "ok": True, "detail": ("本构建安全跳过：" + d)[:200]})
            warnings.append("%s 在当前构建安全跳过（未写入）" % name)
            results.append(r)
            return r
        if r.get("skipped"):
            subs = car_patch._skipped_summary(r["skipped"])
            warnings.append("%s 安全跳过 %d 项：%s" % (name, len(r["skipped"]), subs))
        modules.append(name)
        # 按实际写入/挂载的模块动态收集受影响服务（未挂载/未停服的不触发重启）
        for s in (r.get("services") or []):
            if s:
                need_services.add(s)
        steps.append({"step": name, "ok": ok, "detail": d[:200]})
        results.append(r)
        return r

    # 1) B 区库补丁组（批处理：先只写/挂载，不重启，整轮统一重启一次）
    for gid in groups:
        if gid == "noelon" or gid not in car_patch.KINDS:
            continue
        run_step("B区 " + (_title(gid)), (lambda g=gid: car_patch.apply_lib(g, restart=False)))
    # 2) A 区（defer_restart 让 sdv / CAM_DV 等延后到统一重启后再写，避免服务未起误报）
    if has_mcu:
        # mcu_mod.apply() 第 9 步已经调 apply_live()，live 不用再单独跑一遍
        run_step("A区 哨兵回放",
                 lambda: mcu_mod.apply(do_restart=False, defer_restart=True))
    elif has_live:
        run_step("A区 实时哨兵", lambda: _live(do_restart=False, defer_restart=True))
    if st.get("webcam_full"):
        run_step("摄像头能力全放开",
                 lambda: mcu_mod.apply_webcam_full(do_restart=False, defer_restart=True))
    if st.get("noflash") and not has_mcu:
        # A 区 apply() 共享副本被重置时会自己补回不闪灯字节（第 4b 步），所以 mcu 在就不用单跑；
        # 单开「能力全放开」/ 只单开不闪灯时，共享副本是新建的，得单独打一次。
        run_step("不闪灯",
                 lambda: mcu_mod.apply_noflash(do_restart=False, defer_restart=True))
    if st.get("sr"):
        run_step("C区 SR 增强", lambda: sr_enhance.apply(side=int(st["sr"])))
    # 3) 统一重启一次：只重启本轮确实有模块写入/挂载的服务
    if need_services:
        run_step("统一重启 QtCar 服务", lambda: _restart_services_once(need_services))
    # 4) 服务重启后再写一次录像标志与摄像头开关（延后的 sdv / CAM_DV）
    post_needed = has_mcu or has_live or bool(st.get("webcam_full"))
    if post_needed:
        run_step("刷新摄像头标志/开关",
                 lambda: _restore_post_restart(has_mcu, has_live, bool(st.get("webcam_full"))))
    if st.get("eap"):
        run_step("EAP 无模块", lambda: eap_mod.apply())
    # 5) noelon 必须在 A 区（mcu/live）之后：apply_live 首次会把
    #    /etc/sv/hermes-livestream/run 备份到 /tmp/hl_run.orig，noelon 先挂 sleep 桩
    #    会被当成原版备份，导致 A 区 RunSandbox 校验失败。
    if has_noelon:
        run_step("B区 禁用后台服务", lambda: car_patch.apply_noelon())

    bad = [s["step"] for s in steps if not s["ok"]]
    msg = ("已恢复 %d 个模块" % len(modules) if not bad
           else "有 %d 个模块失败：%s" % (len(bad), ", ".join(bad)))
    if warnings:
        msg += "；" + " ".join(warnings)
    return {"ok": not bad, "steps": steps, "msg": msg,
            "modules": modules, "warnings": warnings}


def _live(do_restart=True, defer_restart=False):
    st, ok = mcu_mod.apply_live(do_restart=do_restart, defer_restart=defer_restart)
    return {"ok": ok, "steps": st, "msg": "实时哨兵已恢复" if ok else "实时哨兵恢复失败",
            "services": [mcu_mod.HERMES_SVC] if ok else []}


def _title(gid):
    return car_patch.TITLES.get(gid, gid)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--restore", action="store_true")
    a = ap.parse_args()
    if a.status:
        emit({"ok": True, "state": trs_state.summary(), "raw": trs_state.get()})
    elif a.restore:
        emit(restore())
    else:
        emit({"ok": False, "msg": "需要 --status / --restore 之一"})


if __name__ == "__main__":
    main()
