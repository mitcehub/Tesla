# ZZctines/carplay-qca-tesla · 整理索引

> 统一命名：每个仓库根目录内均为 `README-整理.md`，工作区根目录为 `README.md`。本文件为本地整理新增，未改动上游源码。

## 1. 基本信息

| 项目 | 内容 |
|---|---|
| 源地址 | https://github.com/ZZctines/carplay-qca-tesla |
| 本地路径 | `C:/Users/Ming/Desktop/特斯拉/ZZctines/carplay-qca-tesla` |
| 定位 | CarPlay v8.2.1 QCA 实车完整包（固件 2026.26.200.11 INFOZ，无 TCU / 前排 BTQC6595） |
| 语言 / 许可 | Rust / GPL-3.0 |
| 规模 | 39 个文件（约 55 MB） |
| 最近提交 | `727ddac 2026-12-28`（CarPlay 8.2.1: fix no audio when audiod pre-enables ringTone/emergency） |

## 2. 目录速查

```
carplay-qca-tesla/
   README.md / README-v8.2-qca-user.md / README-v8.1-qca-full.md / README.txt / CHANGES.txt / LICENSE / NOTICE / SHA256SUMS
   bt-type / carplay-d / check.sh
   firewall.d/carplay.iptables
   docs/（演示 gif + CarPlay-8.2.1-实车操作.txt）
   source/（Rust 源码：main.rs、media_ws.rs、cabin.rs、cabin/focus.rs、cabin/media_route.rs、
            vehicle_sap.rs、crates/cars-airplay/*、cars-build.tar.gz、v8.2-vs-v8.1.diff）
   tests/（RESULTS.txt、test-web.cjs、window 截图）
   web/（http/index.html、config、webapp.json、websocket.json、icon.png）
```

## 3. 关键要点

1. 采用 /var 布局 + bind，不改动只读根分区；升级到 8.2 只需替换 `carplay-d`。
2. 8.2 新增**原车声道**：识别原厂 audiod 路由，复用通往 `SINK_CABIN` 的 mediaserver；无可用路由时按进程号申请并核实归属；新增**原车音乐暂停**确认与播放期间复查。
3. 8.2.1 修复 `audiod` 预启用 `ringTone`/`emergency` 时无音频的问题；`webapp.json` 设 `allowInDrive=true`。
4. 含 v8.2 QCA 全套接收端、应用防火墙规则、MFi 身份与本车所需修补；`SHA256SUMS` 与 `check.sh` 做产物校验（`carplay-d` SHA-256 `d6bb6742...573d6c2f`）。

## 4. 注意事项

1. 仅适用「无 TCU、前排 BTQC6595」的实车配置与固件 `2026.26.200.11 INFOZ`。
2. GPL-3.0 许可，二次分发需遵守对应义务。
3. `carplay-d` 为编译产物，替换前先用 `sha256sum -c SHA256SUMS` / `check.sh` 核对校验值。
4. 全部改动在 `/var` 布局与 bind 挂载中，OTA / 重启后挂载失效，需按文档重新执行；`docs/CarPlay-8.2.1-实车操作.txt` 提供实车操作步骤。

## 5. 关联文档

- 工作区总览：`../../README.md`
- 上游说明：`README.md`、`README-v8.2-qca-user.md`
