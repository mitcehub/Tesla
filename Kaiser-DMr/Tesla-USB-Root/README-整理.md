# Kaiser-DMr/Tesla-USB-Root · 整理索引

> 统一命名：每个仓库根目录内均为 `README-整理.md`，工作区根目录为 `README.md`。本文件为本地整理新增，未改动上游源码。

## 1. 基本信息

| 项目 | 内容 |
|---|---|
| 源地址 | https://github.com/Kaiser-DMr/Tesla-USB-Root |
| 本地路径 | `C:/Users/Ming/Desktop/特斯拉/Kaiser-DMr/Tesla-USB-Root` |
| 定位 | 基于 Tesla-CMD 思路的跨平台一键 U 盘 Root 工具（带本地 Web UI、Tailscale 入口与 Root SSH 通道） |
| 语言 / 许可 | Python + HTML/JS / MIT + NO CLAUDE License（LicenseRef-MITNC-1.0） |
| 规模 | 40 个源码文件（约 6 MB）+ v1.0.2 五个发布资产（约 44 MB） |
| 最近提交 | `761ee48 2026-12-27`（docs: add remote camera patch references） |
| 发布产物 | [v1.0.2](https://github.com/Kaiser-DMr/Tesla-USB-Root/releases/tag/v1.0.2)（2026-12-26 发布），归档于 `release-v1.0.2/` |

## 2. 目录速查

```
Tesla-USB-Root/
├── README.md                      原理、功能、三平台启动与快速开始
├── LICENSE                        MITNC-1.0（含 Excluded Party 限制）
├── app.py                         本地 Web UI 服务（仅监听 127.0.0.1:8686，端口占用自动顺延）
├── usb_core.py                    设备枚举、四项预检、512 字节负载构造、N-2 扇区写入与恢复
├── helper.py / car_kit.py / rootssh_kit.py / rootssh_ops.py   业务模块
├── ui/index.html                  三标签页界面（U 盘 Root / 车机 Tailscale / 车机 Root SSH）
├── car/                           install.sh、prepare-command.sh、offline-bundle.sh
├── rootssh/                       catalog.tsv（320 项）、fixip.template.sh、README.md
├── docs/                          ios-hermes-camera-patch.md、remote-camera-p12-r211.md、webcam-locale-patch.md、screenshots/
├── tests/                         11 个 Python 单元测试
├── 启动 Tesla USB Root.bat / .command    Windows / macOS 双击启动器
├── .github/workflows/ci.yml
└── release-v1.0.2/                v1.0.2 Release 归档（本地新增）
    ├── Tesla-USB-Root-v1.0.2.zip / .tar.gz   完整工具包
    ├── tailscale-kit-offline-1.106.6-amd64.tar.gz   Tailscale 离线安装包（39 MB）
    ├── tailscale-kit-scripts-1.106.6.tar.gz         仅脚本包（15 KB）
    └── SHA256SUMS.txt             上游自带校验清单（4 个文件均校验 OK）
```

## 3. 关键要点

1. **触发原理**：`/etc/udev/rules.d/20-mounterd-blkid-import.rules` 用 `/lib/libblkid.so.1.1.0` 解析 U 盘 Intel ISM 属性，`50-udev-default.rules` 在 USB remove 时以 UID 0 执行 `$env{REMOVE_CMD}`；工具写 512 字节载荷到整盘 `N-2` 扇区（24 B 签名 `Intel Raid ISM Cfg Sig. ` + `0x0A` + `E:REMOVE_CMD=` + ≤474 B 命令 + 补零）。
2. **安全设计**：四项设备预检（512 字节扇区 / MBR / 尾部未分配 / 外置 USB）、写入前自动备份原扇区、关闭句柄重新打开逐字节回读、未恢复的盘拒绝二次写入；提权经系统弹窗（macOS `osascript` / Windows UAC / Linux `pkexec`）。
3. **三页签功能**：「U 盘 Root 写入」预览十六进制/ASCII/SHA-256 与一键恢复；「车机 Tailscale 入口」生成 ≤474 B stage-1 命令与离线包；「车机 Root SSH」整合 HTTP:8000 + 反向 SSH:2222，隧道通后提供配置开关（320 项）、自定义命令、文件管理与 AI 帮改。
4. **跨平台**：macOS（`diskutil` / `/dev/rdiskN`）、Windows 10/11（`Get-Disk` / `\\.\PhysicalDriveN` + `FILE_FLAG_WRITE_THROUGH`）、Linux（`lsblk` / `pkexec`）；Python 3.9+，核心功能仅用标准库，反向 SSH 的可选依赖 `asyncssh` 可在界面一键装到 `rootssh_runtime/pydeps`。
5. **适用范围**：该命令执行路径在 `2026.38.5.13` 已修复；仓库仅在原厂 `2026.26.6.5` 用户空间的隔离虚拟机中验证固定标记命令以 UID 0 执行，不代表所有实车可直接 root。

## 4. 注意事项

1. **许可特殊**：`LICENSE` 为 MIT + NO CLAUDE License（MITNC-1.0），对 Excluded Party 有明确排除条款，二次分发前需确认。
2. **U 盘准备**：Windows 下需用 `diskpart` 做 MBR + 4096 MB FAT32 分区，尾部保持未分配；准备过程会清空整块 U 盘，务必先备份。
3. **恢复优先**：验证完成后应回本页点「立即恢复原扇区」；同一块盘存在未恢复写入记录时工具会拒绝再次写入。
4. **版本对应**：v1.0.2 tag 指向 `main`，本目录源码快照 `761ee48`（2026-12-27）晚于 Release 发布日 1 天，新增了远程摄像头补丁参考文档，二进制包不含这部分文档更新。
5. **仅授权研究**：仅限自有车辆与授权安全研究使用。

## 5. 关联文档

- 工作区总览：`../../README.md`
- 上游说明：`README.md`
- 同类项目：`../../SZK01010101010101/tesla-rootssh/README-整理.md`
