# ZZctines/lane-smooth-tesla · 整理索引

> 统一命名：每个仓库根目录内均为 `README-整理.md`，工作区根目录为 `README-总览.md`。本文件为本地整理新增，未改动上游源码。

## 1. 基本信息

| 项目 | 内容 |
|---|---|
| 源地址 | https://github.com/ZZctines/lane-smooth-tesla |
| 本地路径 | `C:/Users/Ming/Desktop/特斯拉/ZZctines/lane-smooth-tesla` |
| 定位 | 车道平滑与 SR 显示增强补丁，产物 libApVizGodot.so.1.0.0（固件 2026.26.200.11） |
| 语言 / 许可 | C / 未标注 |
| 规模 | 14 个文件 |
| 最近提交 | `fec9fe3 2026-12-25` |

## 2. 目录速查

```
lane-smooth-tesla/
   README.md / README-SR显示增强.md / SHA256SUMS.txt
   docs/sr-01-lanes.png、sr-02-ego-lanes.png
   source/lane_smooth.c、smooth.py、junction_camera.py、native.py
   source/_build_ca.py、_build_cz.py、test_smooth.c、tests/
```

## 3. 关键要点

1. 面向 libApVizGodot + ap_visualization.zip 的显示增强
2. 最新提交新增路口鸟瞰摄像头与 Type4 水平线 shader 并同步构建脚本
3. 附 QEMU 测试脚本与 SHA256SUMS.txt

## 4. 注意事项

1. 未附 LICENSE 文件
2. 替换视觉库前核对 SHA256SUMS.txt
3. 与 tesla-infoz-* 的 GUI/VAPI 补丁作用层不同

## 5. 关联文档

- 工作区总览：`../../README-总览.md`
