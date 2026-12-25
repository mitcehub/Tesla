# ZZctines/carplay-qca-tesla · 整理索引

> 统一命名：每个仓库根目录内均为 `README-整理.md`，工作区根目录为 `README-总览.md`。本文件为本地整理新增，未改动上游源码。

## 1. 基本信息

| 项目 | 内容 |
|---|---|
| 源地址 | https://github.com/ZZctines/carplay-qca-tesla |
| 本地路径 | `C:/Users/Ming/Desktop/特斯拉/ZZctines/carplay-qca-tesla` |
| 定位 | CarPlay v8.1 QCA 实车完整包（固件 2026.26.200.11 INFOZ，无 TCU / 前排 BTQC6595） |
| 语言 / 许可 | Rust / GPL-3.0 |
| 规模 | 32 个文件 |
| 最近提交 | `39eb063 2026-12-24` |

## 2. 目录速查

```
carplay-qca-tesla/
   README.md / README-v8.1-qca-full.md / README.txt / CHANGES.txt / LICENSE / NOTICE / SHA256SUMS
   bt-type / carplay-d / check.sh
   firewall.d/carplay.iptables
   docs/（2 张演示 gif）
   source/（Rust 源码：main.rs、media_ws.rs、crates/cars-airplay/*、cars-build.tar.gz）
```

## 3. 关键要点

1. 采用 /var 布局 + bind，不改动只读根分区
2. 含 v8.1 QCA 全套接收端、应用防火墙规则、MFi 身份与本车所需修补
3. 提供 SHA256SUMS 与 check.sh 做产物校验

## 4. 注意事项

1. 仅适用「无 TCU、前排 BTQC6595」的实车配置
2. GPL-3.0 许可，二次分发需遵守对应义务
3. carplay-d 为编译产物，替换前先核对校验值

## 5. 关联文档

- 工作区总览：`../../README-总览.md`
