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
└─ ZZctines/                           作者文件夹
   ├─ carplay-qca-tesla/               CarPlay v8.1 QCA 实车完整包
   ├─ lane-smooth-tesla/               车道平滑 + SR 显示增强
   ├─ tesla-infoz-drive-modes-tlssc/   加速模式 / 牵引力 / TLSSC
   ├─ tesla-infoz-fsd-control/         FSD 控制权
   ├─ tesla-infoz-no-elon-odin/        禁用后台服务 / 封堵 odin
   ├─ tesla-infoz-ota-hide/            关闭 OTA 门控
   ├─ tesla-infoz-smart-summon-utils/  智能召唤距离 / GUI 重启
   ├─ tesla-infoz-theater-video/       剧场 / 全档视频 / Boombox
   └─ tesla-infoz-vent-intro/          副驾出风 / 欢迎动画
└─ SZK01010101010101/                  作者文件夹
   └─ tesla-rootssh/                   车机一键 Root + 反向 SSH 通道（Win / macOS）
      ├─ README-整理.md                完整详述版
      └─ release-v1.0.0/               v1.0.0 发行包（Win zip / macOS dmg + SHA256SUMS）
   （每个仓库内均含 README-整理.md）
```

共 **11 个收藏项目**，分属 3 个作者文件夹，全部为 Tesla 车机相关。目录层级与 GitHub 的 `<OWNER>/<REPO>` 一一对应；本仓库以**完整源码快照**方式归档，每个项目旁保留整理索引，表内「仓库」列链接指向原始项目。

---

## 1. 汇总表（仓库名可点击跳转至原始项目）

| 作者 | 原始仓库（点击跳转） | 本地路径 | 主题 | 语言 | 受跟踪文件 | 许可 | 归档时提交 |
|---|---|---|---|---|---|---|---|
| ytwddtt | [`Tesla-drug-private`](https://github.com/ytwddtt/Tesla-drug-private) | `ytwddtt/Tesla-drug-private/` | FSD 配置拦截环境（含自加附件 `FSD 下发参数总表.docx`） | Python | 40 + 1 本地附件 | MIT | `5495479` 2026-11-21 |
| ZZctines | [`carplay-qca-tesla`](https://github.com/ZZctines/carplay-qca-tesla) | `ZZctines/carplay-qca-tesla/` | CarPlay v8.1 QCA 实车完整包（无 TCU / BTQC6595） | Rust | 32 | GPL-3.0 | `39eb063` 2026-12-24 |
| ZZctines | [`lane-smooth-tesla`](https://github.com/ZZctines/lane-smooth-tesla) | `ZZctines/lane-smooth-tesla/` | 车道平滑 + SR 显示增强（`libApVizGodot`） | C | 14 | 未标注 | `fec9fe3` 2026-12-25 |
| ZZctines | [`tesla-infoz-fsd-control`](https://github.com/ZZctines/tesla-infoz-fsd-control) | `ZZctines/tesla-infoz-fsd-control/` | 放开 FSD 控制权（GUI + VAPI 各 12 处，共 24 处） | 补丁脚本 | 2 | 未标注 | `a95fd29` 2026-12-25 |
| ZZctines | [`tesla-infoz-drive-modes-tlssc`](https://github.com/ZZctines/tesla-infoz-drive-modes-tlssc) | `ZZctines/tesla-infoz-drive-modes-tlssc/` | 加速模式 / 牵引力滑块 / TLSSC / 自动换挡 / AP 限速 / USS 十区 | 补丁脚本 | 2 | 未标注 | `11083f5` 2026-12-25 |
| ZZctines | [`tesla-infoz-theater-video`](https://github.com/ZZctines/tesla-infoz-theater-video) | `ZZctines/tesla-infoz-theater-video/` | 剧场 / 全档视频 / 全屏按钮 / Boombox | 补丁脚本 | 2 | 未标注 | `0ead1e7` 2026-12-25 |
| ZZctines | [`tesla-infoz-vent-intro`](https://github.com/ZZctines/tesla-infoz-vent-intro) | `ZZctines/tesla-infoz-vent-intro/` | 副驾出风关闭 / 欢迎动画 | 补丁脚本 | 2 | 未标注 | `249a3a2` 2026-12-25 |
| ZZctines | [`tesla-infoz-smart-summon-utils`](https://github.com/ZZctines/tesla-infoz-smart-summon-utils) | `ZZctines/tesla-infoz-smart-summon-utils/` | 智能召唤 1000m 距离限值 / 配置变化不自动重启 | 补丁脚本 | 2 | 未标注 | `40d2ff1` 2026-12-25 |
| ZZctines | [`tesla-infoz-ota-hide`](https://github.com/ZZctines/tesla-infoz-ota-hide) | `ZZctines/tesla-infoz-ota-hide/` | 关闭 OTA 安装门控 / 屏蔽更新弹窗与图标 | 补丁脚本 | 2 | 未标注 | `15231cc` 2026-12-25 |
| ZZctines | [`tesla-infoz-no-elon-odin`](https://github.com/ZZctines/tesla-infoz-no-elon-odin) | `ZZctines/tesla-infoz-no-elon-odin/` | 禁用 17 个后台服务 / 封堵 odin 远程执行面 | 补丁脚本 | 2 | 未标注 | `349332d` 2026-12-25 |
| SZK01010101010101 | [`tesla-rootssh`](https://github.com/SZK01010101010101/tesla-rootssh) | `SZK01010101010101/tesla-rootssh/` | 车机一键 Root + 反向 SSH 通道（Windows / macOS 双平台，已移除卡密激活，含 v1.0.0 发行包） | C# / Swift / Python | 52 源码 + 2 产物 | 未标注 | `19a8b78` 2026-12-24 |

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

- **`carplay-qca-tesla`**（44 MB，最大）：CarPlay v8.1 QCA 实车完整包，面向固件 `2026.26.200.11 INFOZ`、无 TCU 且前排 `BTQC6595` 的实车；`/var` 布局 + bind，不动只读根分区。含 Rust 源码、防火墙规则、`SHA256SUMS` 与 `check.sh`。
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

完整整理在 `SZK01010101010101/tesla-rootssh/README-整理.md`（52 个文件、双平台目录速查、udev `REMOVE_CMD` 触发链、五个功能页、写盘 / 编码 / 端口转发等已知坑）。

核心机制：特制 U 盘末尾第 N-2 扇区写 512 字节 `E:REMOVE_CMD` 载荷 → 插车机 USB 等 3~5 秒拔出 → 车机以 root `curl http://<PC_IP>:8000/fixip.sh | sh` → 装独立 sshd `:2222` 与 `revwatch.sh` → `ssh -R` 将车机 2222 反向映射到 PC `127.0.0.1:2200` → PC 用 `id_tesla` 拿 root shell。Windows 版为 .NET 10 WinForms，macOS 版为 SwiftUI，业务 Python 脚本与密钥逐字节一致；卡密 / 联网激活已移除。

另归档 [v1.0.0 Release](https://github.com/SZK01010101010101/tesla-rootssh/releases/tag/v1.0.0) 的两份二进制产物于 `release-v1.0.0/`（`TeslaRootSSH-win-x64.zip` 70.45 MB、`Tesla-Root-SSH.dmg` 5.51 MB），附 `SHA256SUMS.txt`。注意 Release tag 指向 `231cc1a`（2026-12-23），源码快照为 `main` HEAD `19a8b78`，多出 1 个 U 盘写扇区修复提交，二进制产物不含该修复。

---

## 3. 共性注意事项

1. **补丁叠加冲突**：7 个 INFOZ 补丁中有 6 个共用同一份工作副本 `/var/car-menu/libGUI.patch`，且都以「原厂基线校验 87861240 字节」为前提。按仓库分别执行会互相覆盖或破坏校验；若需组合功能，应先合并补丁清单再一次性校验执行。`tesla-infoz-no-elon-odin` 是例外，不依赖 `libGUI.patch`。
2. **版本绑定**：除 `carplay-qca-tesla` 与 `lane-smooth-tesla` 外，其余 7 个补丁均绑定固件 `2026.26.200.11`，升级固件后字节偏移会失效。
3. **证书私钥**：`ytwddtt/Tesla-drug-private/app/certs2/mitmproxy-ca.pem` 含公开 CA 私钥，正式使用前须重新生成替换。
4. **路径写死**：拦截环境约 70+ 处 `fsd-mitm` 字面量，安装目录锁死 `C:\fsd-mitm`；不要移动或重命名 `ytwddtt/Tesla-drug-private/app/` 下文件。
5. **许可**：`carplay-qca-tesla` 为 GPL-3.0，拦截环境为 MIT，其余 9 个仓库未附 LICENSE 文件；二次分发前需确认授权。
6. **校验文件**：`carplay-qca-tesla/SHA256SUMS`、`lane-smooth-tesla/SHA256SUMS.txt`、`SZK01010101010101/tesla-rootssh/release-v1.0.0/SHA256SUMS.txt` 可用于核对二进制产物完整性。
7. **服务常驻**：拦截环境安装器写 `HKCU\Run\fsd-mitm-supervisor` 并放行 443/53 防火墙，停止脚本不清除这两项。
8. **内置测试私钥**：`SZK01010101010101/tesla-rootssh/` 的 `mac/ssh/` 与 `win/scripts/ssh/` 含仓库自带的 `id_rev`、`id_tesla`、`host_rev_key` 私钥，属公开密钥，实车使用前须重新生成替换。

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
