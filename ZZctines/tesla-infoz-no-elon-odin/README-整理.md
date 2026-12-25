# ZZctines/tesla-infoz-no-elon-odin · 整理索引

> 统一命名：每个仓库根目录内均为 `README-整理.md`，工作区根目录为 `README-总览.md`。本文件为本地整理新增，未改动上游源码。

## 1. 基本信息

| 项目 | 内容 |
|---|---|
| 源地址 | https://github.com/ZZctines/tesla-infoz-no-elon-odin |
| 本地路径 | `C:/Users/Ming/Desktop/特斯拉/ZZctines/tesla-infoz-no-elon-odin` |
| 定位 | 禁用 17 个后台/日志/直播服务，封堵 odin 远程执行面 |
| 语言 / 许可 | 补丁脚本 / 未标注 |
| 规模 | 2 个文件 |
| 最近提交 | `349332d 2026-12-25` |

## 2. 目录速查

```
tesla-infoz-no-elon-odin/
   README.md（功能说明与适用固件）
   patches.txt（43 行 shell 脚本）
```

## 3. 关键要点

1. 适用固件 Tesla INFOZ 2026.26.200.11（x86_64）
2. 写入 /var/lib/mcu-root-utils/no_elon/disabled.run 禁用 17 个服务
3. 改动 /var/car-menu/odin 与 /opt/odin/... 三个网络脚本参数名，使原远程命令调用链失效

## 4. 注意事项

1. 与其他 6 个 INFOZ 补丁不同，不依赖 libGUI.patch
2. 改动涉及 odin 远程执行面，操作前确认可回滚
3. 未附 LICENSE 文件

## 5. 关联文档

- 工作区总览：`../../README-总览.md`
