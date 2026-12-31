# Tesla-USB-Root 审查报告

- 审查对象：https://github.com/Kaiser-DMr/Tesla-USB-Root
- 审查基准：`main` @ `ceff435`（本地 `/Users/k/WorkBuddy/2026-12-24-13-59-53/tesla-usb-root`，与 `origin/main` 一致，工作区干净）
- 已跑：`python3 -m unittest discover -s tests` → **125 通过，1 skipped**（asyncssh 实机隧道用例）；6 个 Python 模块 `py_compile` 通过；`app.build_state()` 冒烟正常；下载并解包 v1.0.0 的 zip / tar.gz 与 main 逐文件对比。
- 总体：主流程代码结构清楚，安全设计（N-2 独立复核、先备份后写、回读校验）做得不差。但本地 HTTP 层和局域网服务有 2 个高危信任边界问题，另有一个失败状态记录漏洞和一个发布包过期问题，建议先处理。

## 先处理

### 1. [高] 127.0.0.1:8686 的本地 HTTP API 没有 Origin / Host / CSRF 防线

- `app.py:716-726` 的 `_read_json()` 只看 `Content-Length`，不检查 `Content-Type`；`app.py:761-772` 的 `do_POST()` 不验 `Origin` / `Referer` / `Sec-Fetch-Site`，全文件也没有 `Host` 白名单。只 bind `127.0.0.1` 挡不住浏览器（也不挡 DNS rebinding）。
- 实测：`Origin: http://evil.example` + `Host: evil.example` + `Content-Type: text/plain` 的 `POST /api/preview` 返回 200（普通网页用 no-CORS `fetch(..., {headers:{'Content-Type':'text/plain'}})` 即可发出，无预检）。
- 可被盲打的端点包括 `/api/write`（配合猜 `disk2`/`sda` 这类 device id）、`/api/rootssh/exec`（隧道通时 = 车机 root 命令）、`files/save`、`config/write`、`install-deps`、`rootssh/stop` 等；存在 DNS rebinding 时还能读 `/api/state`、`files/download`。
- 修：校验 `Host` 必须为 `127.0.0.1:<port>` / `localhost:<port>`；校验 `Origin`/`Sec-Fetch-Site` 同源；服务端生成每进程随机 token 注入页面并要求请求头带上；POST 必须 `application/json`。

### 2. [高] `0.0.0.0:8000` 无鉴权分发的 fixip.sh 里含 `id_rev` 私钥

- `rootssh_kit.py:489-493` 把 `rev` 私钥（`__REV_PRIVATE_KEY__`）替换进 fixip.sh；`rootssh_kit.py:600` 把 HTTP 服务绑 `0.0.0.0:8000`；`rootssh_kit.py:561-576` 任何人 `GET /fixip.sh` 都直接返回。同网段 `curl http://<PC-IP>:8000/fixip.sh | grep 'PRIVATE KEY'` 即可拿走。
- 拿到后用 `rev` 用户连 `0.0.0.0:2222`（`rootssh_kit.py:801`），并按 `792-795` 的白名单请求 `127.0.0.1:2200` 的 remote forward —— 可以抢在车机之前占住这个监听口（用户 `ssh -p 2200` 的入口）做 MITM。README:228 还把「2222 只认 id_rev 公钥」当作安全设计，但其实公钥对应的私钥是公开广播的。
- 修：HTTP 只绑所选网卡 IP（不要 `0.0.0.0`）；用一次性随机路径/token（写进 USB 的 stage-1 命令里），取一次后停掉；不要分发长期私钥（per-session 生成并轮换）。

### 3. [中] 失败的写入记录被 `load_backups` 隐藏 → 重试会把负载当原扇区备份

- `usb_core.py:539-540` 只返回 `written` / `restored`，`find_active_backup()`（`usb_core.py:554-564`）看不到 `failed`；`app.py:166-197` 在回读不一致或拿不到 result.json（超时）时把 `status` 记成 `failed`。
- 若 helper 已经把 N-2 写了但回读失败/超时：N-2 已经是负载，但「未恢复写入」检查看不到它 → 再点一次写入，`cmd_write` 会把当前 N-2（负载）当 `original_sector.bin` 备份，原扇区永久丢失。
- 修：只要 `original_sha256` 存在（或 op 目录里有 backup 文件）就按 needs_restore 阻止再写；至少 `find_active_backup` 不能把 failed 排除在「这块盘可能已被写」之外。

### 4. [中] v1.0.0 发布包落后 main 两个 commit

- `v1.0.0` tag → `63cf765`；`main` → `ceff435`（其后还有 `8f5a6d7` 和 `ceff435`）。下载 zip/tar.gz 对比：**没有 LICENSE**（`ceff435` 才加），README 里还留着 `8f5a6d7` 已删的「参考 tesla-rootssh」字样，release 说明还写 123 个测试（main 是 125）。
- 但 main 的 README:242/289 已列出 LICENSE 并声明 MITNC-1.0。发布包与仓库声明不一致，别人下载后也拿不到 LICENSE 文件。
- 修：用 HEAD 重打资产、更新 SHA256SUMS，发 v1.0.1（或替换 v1.0.0 资产）。

## 其它值得顺手修的

- `car_kit.py:108` `stage1_command()` 对非 ASCII URL（如 `https://例子.com/install.sh`）会抛 `UnicodeEncodeError`（URL 正则 `car_kit.py:34-35` 放行中文域名），`app.py:332-339` 只 catch `KitError` → 500「内部错误」。先 `url.isascii()` 检查并抛 KitError。
- `app.py:489-500` `api_rootssh_make_usb` 先 `rsk.service_start()` 再 `api_write()`；写 U 盘失败时没有回滚，HTTP/rev 服务继续开着。失败分支补 `rsk.service_stop()`。
- 文档：`rootssh/README.md:115` 写 `/api/rootssh/config/{dump,...}`，实际只有 `GET /api/rootssh/config`；README:15 说脚本包「约 15 KB」而 :178 说「约 20 KB」（实测 15,159 B）。
- 没有 `.github` / CI。125 个测试只能手跑，建议加一条 workflow（ubuntu + macos，`unittest` + `py_compile`）。现有测试都直接调 `api_*` 函数，`Handler`/`do_POST`/`_read_json` 的路由层是 0 覆盖，值得补端口级 Host/Origin 用例。
- `app.py:235` `api_restore` 只比 `total_sectors` / `sector`，没比 `name`（同容量另一块盘也能被当成目标）；`app.py:270` 的 `OPS_LOCK.locked()` 只是看一眼没持锁，Darwin 分支根本没拿锁（TOCTOU）。
- `rootssh_kit.py:910-911` 的 `StrictHostKeyChecking=no` + `UserKnownHostsFile=/dev/null` 放弃主机校验（本地隧道场景可接受，知道即可）。

## 已确认没问题的

- 125 个 unittest 全过（1 skipped）；`py_compile` 无告警（pyflakes 仅两条 unused import，在测试里）。
- `SHA256SUMS.txt` 与 v1.0.0 现有资产一致；v1.0.0 的 zip / tar 都 39 个文件、可执行位保留。
- README 相对链接全部可解析；`app.build_state()` 可在 macOS 启动，devices 0 正常。
- N-2 独立复核链（`helper.py prepare_target`：512B 扇区、N-2、MBR 0x55AA、拒 GPT 0xEE、拒落在分区内）逻辑正确。
