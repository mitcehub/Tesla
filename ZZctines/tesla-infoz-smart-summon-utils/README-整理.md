# ZZctines/tesla-infoz-smart-summon-utils · 整理索引

> 统一命名：每个仓库根目录内均为 `README-整理.md`，工作区根目录为 `README-总览.md`。本文件为本地整理新增，未改动上游源码。

## 1. 基本信息

| 项目 | 内容 |
|---|---|
| 源地址 | https://github.com/ZZctines/tesla-infoz-smart-summon-utils |
| 本地路径 | `C:/Users/Ming/Desktop/特斯拉/ZZctines/tesla-infoz-smart-summon-utils` |
| 定位 | 智能召唤 Travel/Proximity 距离限值固定 1000m；配置变化不自动重启 GUI |
| 语言 / 许可 | 补丁脚本 / 未标注 |
| 规模 | 2 个文件 |
| 最近提交 | `40d2ff1 2026-12-25` |

## 2. 目录速查

```
tesla-infoz-smart-summon-utils/
   README.md（功能说明与适用固件）
   patches.txt（35 行 shell 替换脚本）
```

## 3. 关键要点

1. 适用固件 Tesla INFOZ 2026.26.200.11（x86_64）
2. 目标库 libQtCarGUI.so.1.0.0 → /var/car-menu/libGUI.patch
3. GUI/Utils 侧两处行为修改

## 4. 注意事项

1. 与其他 6 个 INFOZ 补丁共用 /var/car-menu/libGUI.patch，组合执行会冲突
2. 脚本以原厂基线 87861240 字节为前提
3. 未附 LICENSE 文件

## 5. 关联文档

- 工作区总览：`../../README-总览.md`
