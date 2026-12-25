# ZZctines/tesla-infoz-fsd-control · 整理索引

> 统一命名：每个仓库根目录内均为 `README-整理.md`，工作区根目录为 `README-总览.md`。本文件为本地整理新增，未改动上游源码。

## 1. 基本信息

| 项目 | 内容 |
|---|---|
| 源地址 | https://github.com/ZZctines/tesla-infoz-fsd-control |
| 本地路径 | `C:/Users/Ming/Desktop/特斯拉/ZZctines/tesla-infoz-fsd-control` |
| 定位 | 放开 FSD 控制权与相关能力（GUI + VAPI 各 12 处，共 24 处） |
| 语言 / 许可 | 补丁脚本 / 未标注 |
| 规模 | 2 个文件 |
| 最近提交 | `a95fd29 2026-12-25` |

## 2. 目录速查

```
tesla-infoz-fsd-control/
   README.md（功能说明与适用固件）
   patches.txt（shell 替换脚本）
```

## 3. 关键要点

1. 适用固件 Tesla INFOZ 2026.26.200.11（x86_64）
2. 目标库 libQtCarGUI.so.1.0.0 与 libQtCarVAPI.so.1.0.0
3. 工作副本 /var/car-menu/libGUI.patch、libVAPI.patch

## 4. 注意事项

1. 与另外 6 个 INFOZ 补丁共用 /var/car-menu/libGUI.patch，组合执行会冲突
2. 脚本以原厂基线 87861240 字节为前提
3. 未附 LICENSE 文件

## 5. 关联文档

- 工作区总览：`../../README-总览.md`
