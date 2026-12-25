# ZZctines/tesla-infoz-drive-modes-tlssc · 整理索引

> 统一命名：每个仓库根目录内均为 `README-整理.md`，工作区根目录为 `README-总览.md`。本文件为本地整理新增，未改动上游源码。

## 1. 基本信息

| 项目 | 内容 |
|---|---|
| 源地址 | https://github.com/ZZctines/tesla-infoz-drive-modes-tlssc |
| 本地路径 | `C:/Users/Ming/Desktop/特斯拉/ZZctines/tesla-infoz-drive-modes-tlssc` |
| 定位 | 加速模式 / 牵引力滑块 / TLSSC / 自动换挡 / AP 速度限制 / USS 十区 |
| 语言 / 许可 | 补丁脚本 / 未标注 |
| 规模 | 2 个文件 |
| 最近提交 | `11083f5 2026-12-25` |

## 2. 目录速查

```
tesla-infoz-drive-modes-tlssc/
   README.md（功能说明与适用固件）
   patches.txt（117 行 shell 替换脚本）
```

## 3. 关键要点

1. 适用固件 Tesla INFOZ 2026.26.200.11（x86_64）
2. 同时修改 libQtCarGUI.so.1.0.0 与 libQtCarVAPI.so.1.0.0
3. 覆盖 GUI 与 VAPI 两侧共多项驾驶模式能力

## 4. 注意事项

1. 与另外 6 个 INFOZ 补丁共用 /var/car-menu/libGUI.patch，组合执行会冲突
2. 脚本以原厂基线 87861240 字节为前提
3. 未附 LICENSE 文件

## 5. 关联文档

- 工作区总览：`../../README-总览.md`
