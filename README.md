# GitHub 仓库集合总览

工作区根目录：`C:/Users/Ming/Desktop/特斯拉`

> **统一命名规范**：按「作者文件夹 / 子项目」组织，作者目录下每个已克隆仓库的根目录内统一放置一份 `README-整理.md`，结构固定为「基本信息 → 目录速查 → 关键要点 → 注意事项 → 关联文档」。所有整理文件均为本地新增，未改动任何上游源码。
>
> **结构说明**：`mitcehub/Tesla` 已在 GitHub 侧通过「退出分叉网络」彻底断开与原上游的 fork 关联，成为独立集合仓库；本地仅保留与本目录对应的 `ytwddtt/Tesla-drug-private/` 一份克隆，你自行添加的附件 `FSD 下发参数总表.docx` 保留在该目录中。
>
> **集合仓库**：本目录的完整快照（作者 / 子项目层级 + 全部索引文档）同步发布在 https://github.com/mitcehub/Tesla ，作为特斯拉相关项目的汇总仓库。

```
特斯拉/
├─ README.md                      本文件（集合索引）
├─ 新建 文本文档.txt                   原始记录（保留未动）
├─ ytwddtt/                            作者文件夹
│  └─ Tesla-drug-private/              FSD 配置拦截环境（含自加附件）
│     └─ README-整理.md                完整详述版
├─ ZZctines/                           作者文件夹
│  ├─ carplay-qca-tesla/               CarPlay v8.1 QCA 实车完整包
│  ├─ lane-smooth-tesla/               车道平滑 + SR 显示增强
│  ├─ tesla-infoz-drive-modes-tlssc/   加速模式 / 牵引力 / TLSSC
│  ├─ tesla-infoz-fsd-control/         FSD 控制权
│  ├─ tesla-infoz-no-elon-odin/        禁用后台服务 / 封堵 odin
│  ├─ tesla-infoz-ota-hide/            关闭 OTA 门控
│  ├─ tesla-infoz-smart-summon-utils/  智能召唤距离 / GUI 重启
│  ├─ tesla-infoz-theater-video/       剧场 / 全档视频 / Boombox
│  └─ tesla-infoz-vent-intro/          副驾出风 / 欢迎动画
├─ SZK01010101010101/                  作者文件夹
│  └─ tesla-rootssh/                   车机一键 Root + 反向 SSH 通道（Win / macOS）
│     ├─ README-整理.md                完整详述版
│     ├─ release-v1.1.7/               v1.1.7 发行包（Win zip / macOS dmg + SHA256SUMS）
│     └─ release-v1.0.0/               历史 v1.0.0 发行包
├─ Kaiser-DMr/                         作者文件夹
│  └─ Tesla-USB-Root/                  跨平台一键 U 盘 Root（Web UI / Tailscale / Root SSH）
│     ├─ README-整理.md                完整详述版
│     ├─ release-v1.0.5/               v1.0.5 完整主包 + SHA256SUMS
│     └─ release-v1.0.2/               历史 v1.0.2 发行包 + Tailscale 离线包 + SHA256SUMS
├─ 981773252/                          作者文件夹
│  └─ tesla-root-ios-live-camera-ipa/  iOS 4.63.5 中国区实时摄像头入口补丁与钥匙串修复
│     └─ README-整理.md                完整详述版
└─ XiaoMiku01/                         作者文件夹
   └─ allplay-tesla/                   车机原生无线 CarPlay + AirPlay/DLNA + OTA 屏蔽
      └─ README-整理.md                完整详述版
（每个仓库内均含 README-整理.md）
```

共 **14 个收藏项目**，分属 6 个作者文件夹，覆盖 Tesla 车机与 iOS App 端。目录层级与 GitHub 的 `<OWNER>/<REPO>` 一一对应；本仓库以**完整源码快照**方式归档，每个项目旁保留整理索引，表内「仓库」列链接指向原始项目。

---

## 1. 汇总表（仓库名可点击跳转至原始项目）

| 作者 | 原始仓库（点击跳转） | 本地路径 | 主题 | 语言 | 受跟踪文件 | 许可 | 归档时提交 |
|---|---|---|---|---|---|---|---|
| ytwddtt | [`Tesla-drug-private`](https://github.com/ytwddtt/Tesla-drug-private) | `ytwddtt/Tesla-drug-private/` | FSD 配置拦截环境（含自加附件 `FSD 下发参数总表.docx`） | Python | 40 + 1 本地附件 | MIT | `5495479` 2026-11-21 |
| ZZctines | [`carplay-qca-tesla`](https://github.com/ZZctines/carplay-qca-tesla) | `ZZctines/carplay-qca-tesla/` | CarPlay v8.2.1 QCA 实车完整包（无 TCU / BTQC6595，原车声道与音乐暂停） | Rust | 39 | GPL-3.0 | `727ddac` 2026-12-28 |
| ZZctines | [`lane-smooth-tesla`](https://github.com/ZZctines/lane-smooth-tesla) | `ZZctines/lane-smooth-tesla/` | 车道平滑 + SR 显示增强（`libApVizGodot`） | C | 14 | 未标注 | `fec9fe3` 2026-12-25 |
| ZZctines | [`tesla-infoz-fsd-control`](https://github.com/ZZctines/tesla-infoz-fsd-control) | `ZZctines/tesla-infoz-fsd-control/` | 放开 FSD 控制权（GUI + VAPI 各 12 处，共 24 处） | 补丁脚本 | 2 | 未标注 | `a95fd29` 2026-12-25 |
| ZZctines | [`tesla-infoz-drive-modes-tlssc`](https://github.com/ZZctines/tesla-infoz-drive-modes-tlssc) | `ZZctines/tesla-infoz-drive-modes-tlssc/` | 加速模式 / 牵引力滑块 / TLSSC / 自动换挡 / AP 限速 / USS 十区 | 补丁脚本 | 2 | 未标注 | `11083f5` 2026-12-25 |
| ZZctines | [`tesla-infoz-theater-video`](https://github.com/ZZctines/tesla-infoz-theater-video) | `ZZctines/tesla-infoz-theater-video/` | 剧场 / 全档视频 / 全屏按钮 / Boombox | 补丁脚本 | 2 | 未标注 | `0ead1e7` 2026-12-25 |
| ZZctines | [`tesla-infoz-vent-intro`](https://github.com/ZZctines/tesla-infoz-vent-intro) | `ZZctines/tesla-infoz-vent-intro/` | 副驾出风关闭 / 欢迎动画 | 补丁脚本 | 2 | 未标注 | `249a3a2` 2026-12-25 |
| ZZctines | [`tesla-infoz-smart-summon-utils`](https://github.com/ZZctines/tesla-infoz-smart-summon-utils) | `ZZctines/tesla-infoz-smart-summon-utils/` | 智能召唤 1000m 距离限值 / 配置变化不自动重启 | 补丁脚本 | 2 | 未标注 | `40d2ff1` 2026-12-25 |
| ZZctines | [`tesla-infoz-ota-hide`](https://github.com/ZZctines/tesla-infoz-ota-hide) | `ZZctines/tesla-infoz-ota-hide/` | 关闭 OTA 安装门控 / 屏蔽更新弹窗与图标 | 补丁脚本 | 2 | 未标注 | `15231cc` 2026-12-25 |
| ZZctines | [`tesla-infoz-no-elon-odin`](https://github.com/ZZctines/tesla-infoz-no-elon-odin) | `ZZctines/tesla-infoz-no-elon-odin/` | 禁用 17 个后台服务 / 封堵 odin 远程执行面 | 补丁脚本 | 2 | 未标注 | `349332d` 2026-12-25 |
| SZK01010101010101 | [`tesla-rootssh`](https://github.com/SZK01010101010101/tesla-rootssh) | `SZK01010101010101/tesla-rootssh/` | 车机一键 Root + 反向 SSH 通道（双平台，含 300.12 LVM 链、A/B 区补丁、v1.1.7 与历史 v1.0.0 发行包） | C# / Swift / Python | 91 源码 + 4 产物 | 未标注 | `f32882b` 2026-12-31 |
| Kaiser-DMr | [`Tesla-USB-Root`](https://github.com/Kaiser-DMr/Tesla-USB-Root) | `Kaiser-DMr/Tesla-USB-Root/` | 跨平台一键 U 盘 Root 工具（Web UI、Tailscale 入口、Root SSH，含 v1.0.5 主包与历史 v1.0.2 资产） | Python / HTML | 47 源码 + 6 产物 | MITNC-1.0 | `c1b4c1b` 2026-12-30 |
| 981773252 | [`tesla-root-ios-live-camera-ipa`](https://github.com/981773252/tesla-root-ios-live-camera-ipa) | `981773252/tesla-root-ios-live-camera-ipa/` | 中国区 Tesla App iOS 4.63.5 实时摄像头入口补丁与钥匙串修复 dylib（IPA 见 Release） | C / Python | 18 | 未标注 | `2932d64` 2026-12-28 |
| XiaoMiku01 | [`allplay-tesla`](https://github.com/XiaoMiku01/allplay-tesla) | `XiaoMiku01/allplay-tesla/` | 车机原生无线 CarPlay + 驻车 AirPlay/DLNA + OTA 屏蔽 / 服务模式地理围栏解除 | C++ | 465 | GPL-3.0 | `37a2c25` 2026-12-31 |

> 每个仓库内另有本地新增的 `README-整理.md`，上述文件数仅统计归档时项目的受跟踪文件。
>
> **为什么采用全量源码快照（而非 Submodule）**：Submodule 只保存指向原仓库的指针，原作者删库或转私有后子目录即失效。本仓库把全部源码直接归档，即使上游消失也能完整取得；表内链接与「归档时提交」用于追溯来源与比对版本。原仓库有更新时，可在本地对应克隆 `git pull --ff-only` 后刷新本集合仓库中该子目录并推送。

---

## 2. 分组说明

### A. FSD 配置拦截环境 — `ytwddtt/Tesla-drug-private/`

完整整理在 `ytwddtt/Tesla-drug-private/README-整理.md`（逐文件职责、热点/路由器双链路、三份载荷实测字段数与 MD5、端口与 73 处写死路径、运维命令、8 项风险清单）。

核心机制：手机 USB 供网 → PC 开 `FSD-PC` 热点 → `dns_sink.py` 劫持 `api-prd.vn.cloud.tesla.cn` 到本机 → `mitmdump` 在 443 反向拦截 → `fsd_mock.py` 替换 `/feature_configuration` 响应并重算 `X-Checksum` → 证据写入 `logs\` 并在 `127.0.0.1:8900` 看板查看。

本地附件 `FSD 下发参数总表.docx` 记录载荷版本对照、推荐版 36 字段 / 扩展版 44 字段 / 合集 119 字段的变更清单与实测说明；`CLEAN-2026.zip` 为仓库原本自带的历史包。

### B. 实车完整包与视觉增强 — `ZZctines/carplay-qca-tesla/`、`ZZctines/lane-smooth-tesla/`

- **`carplay-qca-tesla`**（约 55 MB）：CarPlay v8.2.1 QCA 实车完整包，面向固件 `2026.26.200.11 INFOZ`、无 TCU 且前排 `BTQC6595` 的实车；`/var` 布局 + bind，不动只读根分区。8.2 新增原车声道（`SINK_CABIN` mediaserver 复用）与原车音乐暂停，8.2.1 修复 `audiod` 预启用 `ringTone`/`emergency` 时无音频；含 Rust 源码、v8.2-vs-v8.1 diff、防火墙规则、`SHA256SUMS` 与 `check.sh`。
- **`lane-smooth-tesla`**（3.7 MB）：车道平滑 + SR 显示增强，产物 `libApVizGodot.so.1.0.0`；含 C/Python 源码、路口鸟瞰摄像头与 Type4 水平线 shader、QEMU 测试与 `SHA256SUMS.txt`。

### C. INFOZ 功能补丁集 — 7 个 `tesla-infoz-*` 仓库

统一适用固件 **Tesla INFOZ 2026.26.200.11（x86_64）**，每个仓库仅 `README.md` + `patches.txt`，以 shell 脚本替换车机库。各自的目标库与要点见对应 `README-整理.md`，对照表如下：

| 仓库 | 主要作用 | 目标库 / 路径 |
|---|---|---|
| `tesla-infoz-fsd-control` | FSD 控制权与相关能力，GUI/VAPI 各 12 处 | `libQtCarGUI.so.1.0.0`、`libQtCarVAPI.so.1.0.0` → `/var/car-menu/libGUI.patch`、`libVAPI.patch` |
| `tesla-infoz-drive-modes-tlssc` | 加速模式多档位、牵引力控制滑块、TLSSC、自动换挡、AP 速度限制、USS 十区 | 同上 GUI + VAPI |
| `tesla-infoz-theater-video` | 剧场可点、全档位视频、剧场全屏按钮、Boombox 限制放开 | `/var/car-menu/libGUI.patch` |
| `tesla-infoz-vent-intro` | 副驾出风关闭、欢迎动画 | `/var/car-menu/libGUI.patch` |
| `tesla-infoz-smart-summon-utils` | 智能召唤距离限值 1000m、配置变化不自动重启 GUI | `/var/car-menu/libGUI.patch` |
| `tesla-infoz-ota-hide` | `canUpdate` 返回 0 阻止 OTA 安装、屏蔽更新弹窗与状态栏图标 | `/var/car-menu/libGUI.patch` |
| `tesla-infoz-no-elon-odin` | 禁用 17 个后台/日志/直播服务、封堵 odin 三个网络脚本的远程执行参数 | `/var/lib/mcu-root-utils/no_elon/disabled.run`、`/var/car-menu/odin`、`/opt/odin/...` |

### D. 车机 Root + 反向 SSH 通道 — `SZK01010101010101/tesla-rootssh/`

完整整理在 `SZK01010101010101/tesla-rootssh/README-整理.md`（91 个源码文件、双平台目录速查、udev `REMOVE_CMD` 与 300.12 LVM 触发链、A/B 区补丁、写盘 / 编码 / 端口转发等已知坑）。

核心机制：特制 U 盘末尾第 N-2 扇区写 512 字节 `E:REMOVE_CMD` 载荷 → 插车机 USB 等 3~5 秒拔出 → 车机以 root `curl http://<PC_IP>:8000/fixip.sh | sh` → 装独立 sshd `:2222` 与 `revwatch.sh` → `ssh -R` 将车机 2222 反向映射到 PC `127.0.0.1:2200` → PC 用 `id_tesla` 拿 root shell。Windows 版为 .NET 10 WinForms，macOS 版为 SwiftUI；卡密 / 联网激活已移除。v1.1.x 新增 300.12 车机 LVM 触发链（AMD/Atom 双 blob + ESP32-S3 gadget）、实时哨兵 / 能力全放开 / EAP 无模块 / 不闪灯 / M3 车道平滑等车机补丁，以及 `/home/tesla/.trs_state.json` 重启后一键恢复。

另归档最新 [v1.1.7 Release](https://github.com/SZK01010101010101/tesla-rootssh/releases/tag/v1.1.7) 于 `release-v1.1.7/`（`TeslaRootSSH-win-x64.zip` 70.4 MB、`Tesla-Root-SSH.dmg` 6.32 MB + `SHA256SUMS.txt`）及历史 [v1.0.0](https://github.com/SZK01010101010101/tesla-rootssh/releases/tag/v1.0.0) 于 `release-v1.0.0/`。源码快照 `f32882b`（2026-12-31）晚于 v1.1.7 tag `c926305`，新增 ESP32-S3 gadget 与 inspect 地标，二进制不含该提交。

### E. 跨平台 U 盘 Root 工具集 — `Kaiser-DMr/Tesla-USB-Root/`

完整整理在 `Kaiser-DMr/Tesla-USB-Root/README-整理.md`（47 个源码文件、Web UI 三标签页、只读进度页、三平台提权与启动方式、Intel ISM 512 字节负载结构）。

同样基于 `E:REMOVE_CMD` 的 `N-2` 扇区触发链，但以 Python 标准库实现本地 Web UI（`127.0.0.1:8686`），含四项设备预检、备份与回读、一键恢复，并把 Tailscale 车机安装与 Root SSH 通道整合进界面。源码快照 `c1b4c1b` 与最新 [v1.0.5 Release](https://github.com/Kaiser-DMr/Tesla-USB-Root/releases/tag/v1.0.5) 一致，归档主包 `Tesla-USB-Root-v1.0.5.zip`（41.6 MB，含 Tailscale 离线/脚本包）于 `release-v1.0.5/`；历史 [v1.0.2](https://github.com/Kaiser-DMr/Tesla-USB-Root/releases/tag/v1.0.2) 的 5 个资产保留于 `release-v1.0.2/`。v1.0.3–v1.0.5 修复了车机 CRLF 脚本不执行、SSH 密钥对/ldvs CSV/Tailscale 状态、macOS 27 磁盘几何与授权提示等问题。许可为 MIT + NO CLAUDE License（MITNC-1.0），含 Excluded Party 排除条款。

### F. iOS App 端实时摄像头补丁 — `981773252/tesla-root-ios-live-camera-ipa/`

完整整理在 `981773252/tesla-root-ios-live-camera-ipa/README-整理.md`（18 个文件、Hermes v96 `main.jsbundle` 偏移与 md5 基线、钥匙串修复 dylib、三种签名安装方式）。

中国区 Tesla App iOS 4.63.5 (4961) 解锁「实时摄像头」入口，必须**先刷车机侧** `tesla-cn-live-camera-mod`，再签名安装 IPA；成品 IPA / zip 各约 649 MB，超出 GitHub 仓库单文件 100 MB 上限，仅保留 [v5 Release](https://github.com/981773252/tesla-root-ios-live-camera-ipa/releases/tag/v5) 下载链接，集合仓库内归档全部源码、dylib、图解与发布脚本。

### G. 车机原生无线 CarPlay — `XiaoMiku01/allplay-tesla/`

完整整理在 `XiaoMiku01/allplay-tesla/README-整理.md`（465 个文件、C++ 目录速查、编译打包部署流程、高级功能与风险）。

直接运行在车机上的无线 CarPlay（无需外接盒子），支持全屏/分屏、方向盘按键、驻车 AirPlay / DLNA 投屏；当前偏移绑定 **AMD 车型 CN 构建版 2026.26.200.11**（ATOM 未适配），需自备 Qt 4.8.7 头文件与合法 MFi 身份，部署到 `/tmp/allplay-tesla` 后重启失效。最新提交新增 `cmake/2026.26.300.12/` 构建配置与 `rootd_service.c/.h`；OTA 屏蔽可拦截云端 `Rboot` / `PROC_ICE_X_REBOOT` 强制重启任务。GPL-3.0 许可。

---

## 3. 共性注意事项

1. **补丁叠加冲突**：7 个 INFOZ 补丁中有 6 个共用同一份工作副本 `/var/car-menu/libGUI.patch`，且都以「原厂基线校验 87861240 字节」为前提。按仓库分别执行会互相覆盖或破坏校验；若需组合功能，应先合并补丁清单再一次性校验执行。`tesla-infoz-no-elon-odin` 是例外，不依赖 `libGUI.patch`。
2. **版本绑定**：7 个 INFOZ 补丁与 `XiaoMiku01/allplay-tesla` 均绑定固件 `2026.26.200.11`（`allplay-tesla` 另限 AMD 车型 CN 构建版），升级固件后字节偏移会失效；`981773252/tesla-root-ios-live-camera-ipa` 绑定 Tesla App iOS 4.63.5 (4961) 与 Hermes v96。
3. **证书私钥**：`ytwddtt/Tesla-drug-private/app/certs2/mitmproxy-ca.pem` 含公开 CA 私钥，正式使用前须重新生成替换；`XiaoMiku01/allplay-tesla` 打包产物若含 MFi 私钥（`identity.pk8`）切勿分享。
4. **路径写死**：拦截环境约 70+ 处 `fsd-mitm` 字面量，安装目录锁死 `C:\fsd-mitm`；不要移动或重命名 `ytwddtt/Tesla-drug-private/app/` 下文件。`allplay-tesla` 部署目录锁死 `/tmp/allplay-tesla`。
5. **许可**：`carplay-qca-tesla`、`allplay-tesla` 为 GPL-3.0，拦截环境为 MIT，`Kaiser-DMr/Tesla-USB-Root` 为 MIT + NO CLAUDE License（MITNC-1.0，含 Excluded Party 排除条款），其余 10 个仓库未附 LICENSE 文件；二次分发前需确认授权。
6. **校验文件**：`carplay-qca-tesla/SHA256SUMS`、`lane-smooth-tesla/SHA256SUMS.txt`、`SZK01010101010101/tesla-rootssh/release-v1.1.7/SHA256SUMS.txt`、`SZK01010101010101/tesla-rootssh/release-v1.0.0/SHA256SUMS.txt`、`Kaiser-DMr/Tesla-USB-Root/release-v1.0.2/SHA256SUMS.txt`、`Kaiser-DMr/Tesla-USB-Root/release-v1.0.5/SHA256SUMS.txt`（后者含打包机临时路径，需按哈希值本身比对）可用于核对二进制产物完整性。
7. **服务常驻**：拦截环境安装器写 `HKCU\Run\fsd-mitm-supervisor` 并放行 443/53 防火墙，停止脚本不清除这两项。
8. **内置测试私钥**：`SZK01010101010101/tesla-rootssh/` 的 `mac/ssh/` 与 `win/scripts/ssh/` 含仓库自带的 `id_rev`、`id_tesla`、`host_rev_key` 私钥，属公开密钥，实车使用前须重新生成替换。
9. **超大二进制不入库**：`981773252/tesla-root-ios-live-camera-ipa` 的 v5 IPA / zip 各约 649 MB，超过 GitHub 单文件 100 MB 限制，仅保留 Release 下载链接，源码与 dylib 已完整归档。
10. **OTA / 重启会不会冲掉 root 与补丁**：**会，且分层不同**——详见下表。

| 层面 | 重启后 | OTA 升级后 | 依据 / 应对 |
|---|---|---|---|
| Root 触发漏洞（udev `REMOVE_CMD`） | 漏洞仍在则可重新插 U 盘触发 | **可能被官方修复**（`2026.38.5.13` 已修复该执行路径）；300.12 另需 LVM 触发链 | `Kaiser-DMr/Tesla-USB-Root/README.md`；`tesla-rootssh` v1.1.6/v1.1.7 新增 300.12 LVM 与 ESP32-S3 |
| `/home/tesla` 落地文件（`fixip.sh`、`revwatch.sh`、`.ssh`） | 保留（`/home` 分区持久化） | 可能保留，但触发链或二进制不兼容时需重做 | `tesla-rootssh/README.md`；`car/README.md` 提示 OTA 可能清除安装目录或修复漏洞，升级后跑 `status.sh` |
| 车机补丁副本（`/var/car-menu/*`、`/home/tesla/car-menu`） | `mount --bind` 挂载消失，需重挂 | `/var/car-menu` 会被 OTA 清理轮次删掉；v1.1.7 已迁到 `/home/tesla/car-menu` 并加 SHA 指纹校验，旧副本失效不误挂 | `tesla-rootssh` v1.1.7 Release Notes；INFOZ 补丁集与 `carplay-qca-tesla` 均在 `/var` 布局 |
| `/tmp` 下进程与文件（`sshd`、`revwatch`、`allplay-tesla`、`TeslaKeychainFix` 车机侧 bind） | **全部清空**，需重新触发 / 部署 / 刷入 | 同上，且需按新固件重打 | `allplay-tesla/README.md`、`tesla-root-ios-live-camera-ipa/README.md`、`Tesla-USB-Root/rootssh/README.md` |
| 固件偏移依赖（INFOZ 补丁集、CarPlay、AllPlay、iOS 补丁） | 不变 | **偏移失效**，必须按新构建重新适配 | 7 个 INFOZ 补丁与 `carplay-qca-tesla`/`allplay-tesla` 绑定 `2026.26.200.11`；iOS 补丁绑定 App 4.63.5 / Hermes v96 |
| OTA 屏蔽开关（`tesla-infoz-ota-hide`、`allplay-tesla`） | 随服务重启恢复生效 | 只能拦截安装弹窗与 `PROC_ICE_X_REBOOT` / `Rboot` 重启任务，**后台仍可能收到更新、已有预约不取消** | 两项目 README；屏蔽 OTA 可能影响车辆安全更新 |

11. **放行 OTA、只保 SSH 与「将来还能再 root」的实操配置**：不靠屏蔽升级，而靠持久分区 + 双触发链。
    - **SSH 存活**：`tesla-rootssh` 的 `fixip.sh` / `revwatch.sh` / `.ssh/` 均落 `/home/tesla`（`/home` 分区跨重启保留）；把 `sh /home/tesla/fixip.sh` 挂进开机路径（`a.sh` 写 `/etc/rc.local` 与 `/etc/sv/tcmd/run` → `/home/tesla/tcmd.sh`），`revwatch.sh` 为 `while true` 守护并已迁出 udevd 200 MiB cgroup。`Tesla-USB-Root/car/` 建议用 `TS_DIR=/home/tesla/tailscale-kit` 把 Tailscale 装进 `/home`，避免默认 `/var/lib/tailscale-kit` 被 OTA 清理；自启结果看 `autostart.method`。OTA 必然重启并清 `/tmp`，因此目标是「升级后能自动或手动拉回 SSH」，而非会话不断。
    - **再 root 保底**：同时备两条触发链 —— 200.x 的 `REMOVE_CMD` U 盘（只写末 512 字节，不动 U 盘数据）与 300.12 的 LVM 整盘镜像（≥128 MiB 专用盘，启动自动触发，AMD/Atom 双 blob + ESP32-S3 gadget，`--inspect` 可查 `ran` / `has_agent`）。`2026.38.5.13` 已修 `REMOVE_CMD` 执行路径，升级到该版本后须改走 LVM 链或跟进上游新链。
    - **OTA 前后核对**：升级前备份 `/home/tesla/.ssh`、`fixip.sh`、`revwatch.sh`、`.trs_state.json`、`/home/tesla/car-menu`，并确认已替换仓库自带的公开测试私钥；升级后查 `ss -lnt | grep ':2222 '`、`cat /home/tesla/revwatch.log`、`autostart.method`，必要时手动 `sh /home/tesla/fixip.sh` 或重跑 `enable-autostart.sh`，再用 `restore.py` 按 `.trs_state.json` 重放补丁，并跑 `status.sh` 确认车机侧组件状态。

---

## 4. 来源查询与批量同步（作者 / 子项目结构）

```bash
# 一键列出全部目录的作者、来源与当前提交
for d in "C:/Users/Ming/Desktop/特斯拉"/*/*/; do
  [ -d "$d/.git" ] || continue
  printf '%-28s %-62s %s\n' "${d#*特斯拉/}" \
    "$(git -C "$d" remote get-url origin)" \
    "$(git -C "$d" log -1 --format='%h %ad' --date=short)"
done

# 批量拉取更新（--ff-only 只做快进，不会覆盖本地文件）
for d in "C:/Users/Ming/Desktop/特斯拉"/*/*/; do
  [ -d "$d/.git" ] && git -C "$d" pull --ff-only
done

# 新增单个仓库
git clone "https://github.com/<OWNER>/<REPO>.git" "C:/Users/Ming/Desktop/特斯拉/<OWNER>/<REPO>"
```
