# ytwddtt/Tesla-drug-private · 整理索引

> 统一命名：每个仓库根目录内均为 `README-整理.md`，工作区根目录为 `README-总览.md`。本文件为本地整理新增，未改动任何源码。

**本地结构说明**：工作区内仅保留这一份 FSD 拦截环境克隆 `ytwddtt/Tesla-drug-private/`，不再保留第二份重复克隆；本目录整理成果同步发布到 `https://github.com/mitcehub/Tesla`。仓库自带 40 个受跟踪文件；`FSD 下发参数总表.docx` 为你自行添加的附件，`CLEAN-2026.zip` 属于仓库原本自带文件，不是后加附件。

---

# Tesla-drug-private 项目整理

## 1. 基本信息

| 项目 | 内容 |
|---|---|
| 仓库 | https://github.com/ytwddtt/Tesla-drug-private |
| 本地克隆 | `C:/Users/Ming/Desktop/特斯拉/ytwddtt/Tesla-drug-private` |
| 定位 | Windows 本地 Tesla 车机 FSD 功能配置拦截与测试环境 |
| 许可 / 语言 | MIT / Python（辅以 PowerShell、CMD、Flask） |
| 规模 | 40 个受跟踪文件（1 次提交 `5495479`，2026-11-21）+ 本地附件 `FSD 下发参数总表.docx`（未跟踪）+ 本整理索引 |
| 依赖 | `mitmproxy==12.3.1`、`Flask==3.1.3`、`scapy==2.8.0`、`cryptography==50.0.2` 等 44 项（见 `app/requirements.txt`） |
| 适用范围 | 仅自己的车辆与隔离测试网络；默认链路为「手机 USB 供网 → PC 开热点 → 车机连热点」 |

> **核心作用**：车机向 `api-prd.vn.cloud.tesla.cn` 拉取 `/feature_configuration` 时，本机 DNS + 443 反向代理把请求拦下，由 `fsd_mock.py` 返回项目内 JSON 配置（含 `full_self_driving` 等开关），并按 body 重算 `X-Checksum: md5(body)`；同时记录车机原始请求与 TLS 握手证据到 `logs\`。

---

## 2. 两套运行链路对比（互斥，不可同时启用）

| 维度 | 热点模式（默认，README 前三步） | 路由器模式（原方案 FSD-SCORE，附录 A） |
|---|---|---|
| 网络拓扑 | 手机 USB 共享网络给 PC → PC 开 `FSD-PC` 热点 → 车机连热点 | 车机与 PC 连同一台路由器 |
| 车机网段 | `192.168.137.0/24`，网关/DNS = `192.168.137.1` | 车机 `192.168.199.95`，网关 `192.168.199.1`，PC `192.168.199.148` |
| 引流方式 | PC 本身就是网关，无需 ARP 投毒 | `tools/arp_mitm.py` 每秒向车机发 ARP 应答冒充当网关，并做二层转发 |
| DNS 劫持 | `dns_sink.py` 监听 UDP 53，劫持 `api-prd.vn.cloud.tesla.cn` → 本机 | `arp_mitm.py` 内置 DNS 处理，劫持 3 个域名 + `mothership.*` 前缀 |
| 443 拦截 | `mitmdump -s fsd_mock.py --mode reverse:https://api-prd.vn.cloud.tesla.cn@443` | 同上 |
| 常驻栈 | 不启用 | `svc/stack.py`（DNS 53 + reverse 4567 + proxy 8080 + web 8899，单实例锁 45799） |
| 看板 | `web/fsd_panel.py` :8900 | :8900 + 旧看板 `web/server.py` :8899 |
| 看门狗 | 无（登录自启直接指向 `start_hotspot.ps1`） | `tools/supervise_all.py` 每 30 秒巡检并拉起 |
| 一键启动 | `一键安装.cmd` → `start_hotspot.cmd`（桌面「FSD一键启动」） | `start_all.cmd` |
| 一键停止 | `stop_hotspot.cmd`（可加 `-StopHotspot`） | `stop_fsd_all.ps1`、`stop_api_intercept.ps1` |

**热点模式数据流**：

```
手机 USB 共享网络 ──► PC(192.168.137.1) 开热点 FSD-PC ──► 车机(192.168.137.x)
                              │
        ┌─────────────────────┼──────────────────────┐
        ▼                     ▼                      ▼
 dns_sink.py (UDP 53)   mitmdump (TCP 443)     fsd_panel.py (127.0.0.1:8900)
 api-prd.vn.cloud.      reverse:https://       读 logs\ 渲染看板
 tesla.cn → 本机        api-prd.vn.cloud.      /config、/payload 改配置
 其余转发 223.5.5.5     tesla.cn + certs2 CA
                              │
                              ▼
                       fsd_mock.py 插件
       匹配 /feature_configuration ──► 抓原始请求 logs\requests\*.bin
          ├─ mode=reply   → 200 + payload.json(compact) + X-Checksum，不访问上游
          └─ mode=observe → 只记录 OBSERVE，请求照常转发上游
                              │
                              ▼
             logs\hits.jsonl / handshake.log / dns.jsonl
```

---

## 3. 文件清单与职责（按仓库实际目录）

### 根目录

| 文件 | 职责 |
|---|---|
| `一键安装.cmd` | 双击入口，调 `install.ps1`，安装目标固定 `C:\fsd-mitm` |
| `install.ps1` | 安装器主体（480 行）：体检 → robocopy 复制 `app\` → 补 `.ps1` UTF-8 BOM → 建 venv 装依赖 → 建桌面快捷方式 → 写 `HKCU\Run\fsd-mitm-supervisor` → 启动；支持 `-Check / -Force / -SkipVenv / -NoStart / -UseMirror / -NoShortcut / -NoAutostart / -AutoInstallPython / -PythonExe` |
| `README.md` | 快速开始、FAQ Q1–Q8、常用改动、附录 A/B/C |
| `LICENSE` | MIT |
| `.gitignore` | 忽略 `venv/`、`logs/`、`__pycache__/`、`*.pyc`、`.DS_Store` |
| `CLEAN-2026.zip` | 历史干净包（165 KB / 78 项），含旧版 `README.md`、`app/README.md`、`HANDOFF.md`、`HANDOVER-2026-11-14.md`、`CAR-ENDPOINTS-2026-11-13.md`、`CHANGELOG-2026-11-13.md`、`certs/`、`certs2/`、`certs3/` 及若干旧工具脚本（`ca.ps1`、`fix-once.ps1`、`fw.ps1`、`hosts.ps1`、`run.ps1`、`test.ps1`、`tools/lan_scan.py`、`tools/tesl_probe.py` 等） |
| `FSD 下发参数总表.docx` | 参数合集文档：载荷版本对照、推荐版 36 字段 / 扩展版 44 字段 / 合集 119 字段的变更清单与实测说明 |

> **注意目录映射差异**：README「目录速查」给的是**安装后** `C:\fsd-mitm\` 的平铺结构；仓库里 `app\` 是安装源目录，`install.ps1` 用 `robocopy app C:\fsd-mitm /E` 把 `app\` 下内容复制到根。因此修改源码必须改 `ytwddtt/Tesla-drug-private/app/...`，而不是仓库根下的同名文件（仓库根并不存在这些文件）。

### `app/` 核心服务与脚本

| 文件 | 职责 |
|---|---|
| `fsd_mock.py` | mitmproxy addon（334 行）：命中 `/feature_configuration/?($|[?#])` 后抓请求（含 VIN 提取、`logs/requests/*.bin` 落盘）、按 mtime 热加载 `payload.json` 与 `mode.json`、重算 `X-Checksum`、记录 `handshake.log` / `hits.jsonl`；环境变量 `FSD_MOCK / FSD_MOCK_JSON / FSD_MOCK_HOSTS / FSD_MOCK_METHOD / FSD_MOCK_LOG_DIR / FSD_MOCK_VERBOSE / FSD_MOCK_LOG_ALL / FSD_MOCK_MODE_FILE` |
| `dns_sink.py` | 极简 DNS 服务（179 行）：UDP 53（或 `--port`），命中 `--redirect` 域名按对端 IP 反查本机出口 IP 回 A 记录，AAAA 回空包，其余转发 `223.5.5.5,1.1.1.1`；写 `logs/dns.jsonl` |
| `payload.json` | **当前下发载荷**：20 字段 / 602 B / MD5 `241cb01b81a2b9c8b9f389a471bcbc94` |
| `payload-16f.json` | 回滚样本：16 字段 / 476 B / MD5 `b61035d9dea38e737fbf8195ccb39f2c` |
| `payload-282b.json` | 回滚样本（官方 282B 原版）：9 字段 / 282 B / MD5 `c212a75ca858750ac302093c138991f2` |
| `mode.json` | `{"mode": "reply"}`；改为 `observe` 即只看不回包 |
| `requirements.txt` | 44 项固定版本依赖 |
| `start_hotspot.cmd` / `start_hotspot.ps1` | 热点模式一键启动与 `-Status` 五项状态表（443 / DNS 53 / 看板 8900 / 热点 IP / 车机在线） |
| `stop_hotspot.cmd` / `stop_hotspot.ps1` | 停热点模式三组件；`-StopHotspot` 连热点一起关，`-DryRun` 预演 |
| `route-b.ps1` / `hotspot.ps1` | WinRT `NetworkOperatorTetheringManager` 开关移动热点；默认 SSID `FSD-PC`（`hotspot.ps1` 默认 `FSD-SCORE`）、密码 `fsd2026!!` |
| `start_all.cmd` / `start_all.ps1` | 路由器模式一键启动（防火墙 5 条、常驻栈、ARP 引流、443 拦截、看板 8900、看门狗、登录自启），含写死的 `192.168.199.*` 与 `52.81.9.181` |
| `stop_fsd_all.ps1` | 路由器模式全停（先停看门狗再停各组件与常驻栈） |
| `stop_api_intercept.ps1` | 只撤 `api-prd` 拦截：以 `--no-api` 重启 ARP 引流、停 443、删防火墙规则；支持 `-DryRun` |
| `Clear-FSD-Records.ps1` | 清空 `C:\fsd-mitm\logs` 下所有记录以清空看板；默认预演，`-Force` 真删 |

### `app/certs2/`（443 拦截证书链）

| 文件 | 说明 |
|---|---|
| `mitmproxy-ca.pem` | **含私钥（PRIVATE KEY）**，公开仓库中任何人可获取 |
| `mitmproxy-ca.p12` / `mitmproxy-ca-cert.p12` | PKCS#12 证书包（二进制，含证书/密钥材料） |
| `mitmproxy-ca-cert.pem` / `mitmproxy-ca-cert.cer` | 证书本体（1.2 KB） |
| `mitmproxy-dhparam.pem` | DH 参数 |

### `app/svc/`（路由器模式常驻栈）

| 文件 | 职责 |
|---|---|
| `stack.py` | 8 秒一轮守护：DNS 53 + reverse 4567 + proxy 8080 + web 8899；单实例锁 TCP 45799；IP 变化时重启 dns；写 `logs/stack.log` 与 `logs/stack_state.json` |
| `stack_start.cmd` | 纯 ASCII 自启启动器，硬编码 `ROOT=C:\fsd-mitm`，支持 `/check` |
| `stop_stack.ps1` | 按路径 `C:\fsd-mitm\venv*` 结束 python/pythonw/mitmdump 进程 |

### `app/tools/`

| 文件 | 职责 |
|---|---|
| `arp_mitm.py` | 路由器模式 ARP 引流（332 行）：ARP 应答 + DNS 拦截/转发 + 二层转发 + TLS SNI 只读观测 + `--rst-dst` 发 RST + 退出恢复 ARP；硬编码 `REDIRECT` 集合与 `UPSTREAM=223.5.5.5` |
| `supervise_all.py` | 看门狗：30 秒一轮巡检 4567 / 443 / `arp_mitm.log` 新鲜度 / 8900 并重启；`ROOT = r"C:\fsd-mitm"` |
| `keep_hotspot.ps1` | 热点保活（默认 240 分钟，每 90 秒检查 `192.168.137.1`），掉了自动重开 `FSD-PC` |

### `app/web/`

| 文件 | 职责 |
|---|---|
| `fsd_panel.py` | 新看板（747 行，默认 `127.0.0.1:8900`，无 JS、2 秒 meta refresh）：`/`、`/config`（表单编辑）、`/payload`（JSON 编辑）、`/api/state`；默认 `CAR_IP=192.168.199.95`、`CAR_MAC=4C:FC:AA:00:00:00`、`LOCAL_IPS` 三地址 |
| `server.py` | 旧看板（635 行，默认 `127.0.0.1:8899`）：`/api/state`、`/api/proxy/`、`/api/hotspot/`、`/api/payload`、`/api/payload/reset`、`/api/mode`、`/api/selftest`、`/api/logs/clear`，静态资源在 `static/` |
| `hotspot_probe.ps1` | 只读热点探针，输出单行 JSON（state / ssid / clients）供看板调用 |
| `static/index.html` | 旧看板前端页面 |

---

## 4. 端口 / 地址 / 域名 / 硬编码常量速查

| 类别 | 值 | 出现位置 |
|---|---|---|
| TCP 端口 | `443`（443 拦截）、`8900`（新看板）、`8899`（旧看板）、`8080`（regular 代理）、`4567`（reverse）、`45799`（单实例锁） | `start_hotspot.ps1`、`start_all.ps1`、`stack.py`、`fsd_panel.py`、`server.py` |
| UDP 端口 | `53`（DNS） | `dns_sink.py`、`arp_mitm.py`、防火墙规则 |
| 热点 | SSID `FSD-PC`，密码 `fsd2026!!`，网关 `192.168.137.1`，网段 `192.168.137.0/24` | `route-b.ps1`、`hotspot.ps1`、`keep_hotspot.ps1`、`start_hotspot.ps1` |
| 路由器模式地址 | 车机 `192.168.199.95`、PC `192.168.199.148`、网关 `192.168.199.1`、旧上游 `52.81.9.181` | `start_all.ps1` L91–95、`stop_api_intercept.ps1`、`supervise_all.py`、`fsd_panel.py` |
| 目标域名 | `api-prd.vn.cloud.tesla.cn`（热点模式 DNS + 443 reverse）；`mothership.vn.teslamotors.com`、`mothership.vn.cloud.tesla.cn`、`mothership.*`（路由器模式 ARP 模式 DNS） | `start_hotspot.ps1`、`start_all.ps1`、`dns_sink.py`、`arp_mitm.py`、`stack.py` |
| 上游 DNS | `223.5.5.5`、`1.1.1.1` | `dns_sink.py`、`arp_mitm.py` |
| 安装路径 | `C:\fsd-mitm`（全仓库共 **73 处** `fsd-mitm` 字面量，分布在 `install.ps1` 10、`start_all.ps1` 12、`stop_api_intercept.ps1` 8、`README.md` 22 等） | 全仓库 |
| 自启项 | `HKCU:\Software\Microsoft\Windows\CurrentVersion\Run\fsd-mitm-supervisor` | `install.ps1`、`start_all.ps1` |
| 防火墙规则 | `fsd-mitm-api443`、`fsd-mitm-dns-53`、`fsd-mitm-reverse-4567`、`fsd-mitm-proxy-8080`、`fsd-mitm-web-8899` | `start_hotspot.ps1`、`start_all.ps1` |

---

## 5. 运维命令速查（以已安装到 `C:\fsd-mitm` 为准）

```powershell
# 安装 / 体检
.\一键安装.cmd
powershell -File C:\fsd-mitm\install.ps1 -Check
powershell -File C:\fsd-mitm\install.ps1 -UseMirror -NoStart

# 热点模式：开热点 → 启动 → 状态 → 停止
C:\fsd-mitm\route-b.ps1 -Ssid FSD-PC -Key fsd2026!!
C:\fsd-mitm\start_hotspot.cmd
powershell -File C:\fsd-mitm\start_hotspot.ps1 -Status
C:\fsd-mitm\stop_hotspot.cmd
C:\fsd-mitm\stop_hotspot.cmd -StopHotspot
C:\fsd-mitm\tools\keep_hotspot.ps1           # 长跑时另开窗口保活

# 路由器模式：启动 → 状态 → 停止
C:\fsd-mitm\start_all.cmd
powershell -File C:\fsd-mitm\start_all.ps1 -Status
powershell -File C:\fsd-mitm\stop_fsd_all.ps1
powershell -File C:\fsd-mitm\stop_api_intercept.ps1

# 看证据 / 清记录
Get-Content C:\fsd-mitm\logs\hits.jsonl -Tail 5
C:\fsd-mitm\Clear-FSD-Records.ps1            # 预演
C:\fsd-mitm\Clear-FSD-Records.ps1 -Force     # 真删
```

**成功判据**：`hits.jsonl` 中出现 `{"kind":"HIT","client":"192.168.137.x", ...}`，`bytes` 等于 `payload.json` 的 602 字节；`client` 为 `127.0.0.1` 仅代表本机自测。车机约 12 小时 ± 2 小时请求一次，重启车机可催发一次（等 5–10 分钟）。

---

## 6. 风险清单与整理建议（按优先级）

1. **公开 CA 私钥（高）**：`app/certs2/mitmproxy-ca.pem` 明确包含 `PRIVATE KEY`，`mitmproxy-ca.p12` 亦含密钥材料。任何拿到该仓库的人都能用同一 CA 签发证书做中间人。
   - 处理：正式/长期测试前重新生成整套 CA 并替换 `app/certs2/`；仓库设为私有或移除私钥文件；不要把新私钥再提交。生成示例：`mitmdump --set confdir=<新目录>` 首次运行会自动生成 CA，或 `openssl req -x509 -newkey rsa:4096 -nodes -keyout mitmproxy-ca.pem -out mitmproxy-ca-cert.pem -days 365 -subj "/CN=FSD-Lab-CA"` 后转成 p12。
2. **路径与网络参数大面积写死（高）**：73 处 `fsd-mitm`、路由器模式 6 个 IP/MAC/网卡参数在 `start_all.ps1` 与 `stop_api_intercept.ps1` 中各存一份，改网段必须两处同步改。
   - 建议：抽一份 `config.json` / 环境变量集中管理；在参数化完成前，**不要移动或重命名 `app/` 下任何文件**，否则安装器与脚本路径失效。
3. **常驻与自启（中）**：安装器默认写 `HKCU\Run\fsd-mitm-supervisor`、放行 443/53 入站防火墙、拉起看门狗。`stop_hotspot.cmd` 只停三个组件，**不会删除自启与防火墙规则**。
   - 建议：不使用时删除 `HKCU\Run\fsd-mitm-supervisor` 与 `fsd-mitm-*` 防火墙规则，并停掉 `supervise_all.py`。
4. **硬编码凭据（中）**：热点密码 `fsd2026!!`、车机 MAC `4C:FC:AA:00:00:00` 写死在多个脚本里，应改为首次运行生成或环境变量。
5. **日志隐私（中）**：`logs/hits.jsonl`、`logs/handshake.log`、`logs/requests/*.bin` 含 VIN、SNI、TLS 指纹与原始请求体；对外分享日志前先脱敏，用 `Clear-FSD-Records.ps1 -Force` 清理。
6. **历史包袱（低）**：`CLEAN-2026.zip` 内含 `certs/`、`certs2/`、`certs3/` 多套旧证书与 HANDOFF 文档，与当前代码重复且同样可能含私钥；建议归档到独立 `archive/`，不要放进 `app/`（会被 `install.ps1` 一并复制到 `C:\fsd-mitm`）。
7. **文档不一致（低）**：README 的「目录速查」描述安装后结构而非仓库结构；`FSD 下发参数总表.docx` 中的推荐版（36 字段 / 1151 B）、扩展版（44 字段 / 1402 B）、合集版（119 字段 / 4030 B）在仓库中并无对应 JSON 文件，若要使用需按总表自行生成。
8. **模式互斥（低）**：桌面快捷方式固定指向热点模式，路由器模式只能命令行启动；切换模式前须先停另一套，避免 443/53 端口与 ARP 引流冲突。

---

## 7. 已完成的本地整理

- 已将 `https://github.com/ytwddtt/Tesla-drug-private.git` 克隆至 `C:/Users/Ming/Desktop/特斯拉/ytwddtt/Tesla-drug-private`，不再保留第二份重复克隆；整理成果推送到 `https://github.com/mitcehub/Tesla`（未改动任何源码，可直接安装）。
- 本文件（`ytwddtt/Tesla-drug-private/README-整理.md`）覆盖目录职责、双链路、配置载荷、端口常量、运维命令与风险加固清单；统一命名规范见工作区根 `../../README-总览.md`。
- 自行添加的附件 `FSD 下发参数总表.docx` 已纳入本次推送；其余 40 个受跟踪文件与仓库提交 `5495479` 一致。
- 原有 `新建 文本文档.txt` 保持原样未动。
