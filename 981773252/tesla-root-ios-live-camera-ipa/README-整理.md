# 981773252/tesla-root-ios-live-camera-ipa · 整理索引

> 统一命名：每个仓库根目录内均为 `README-整理.md`，工作区根目录为 `README.md`。本文件为本地整理新增，未改动上游源码。

## 1. 基本信息

| 项目 | 内容 |
|---|---|
| 源地址 | https://github.com/981773252/tesla-root-ios-live-camera-ipa |
| 本地路径 | `C:/Users/Ming/Desktop/特斯拉/981773252/tesla-root-ios-live-camera-ipa` |
| 定位 | 中国区 Tesla App（iOS 4.63.5）解锁「实时摄像头 / Live Camera」入口的补丁包说明、钥匙串修复 dylib 与签名安装教程 |
| 语言 / 许可 | C（hook.c）+ Python / 未标注（另见 `DISCLAIMER.md`） |
| 规模 | 18 个文件（约 302 KB）；成品 IPA 约 649 MB 仅作 Release 附件，未纳入源码快照 |
| 最近提交 | `2932d64 2026-12-28`（docs: release/README.md） |
| 发布产物 | [v5](https://github.com/981773252/tesla-root-ios-live-camera-ipa/releases/tag/v5)（2026-12-27）：`Tesla-4.63.5-LiveCam-v5.ipa`（680,916,098 B）与 `Tesla-4.63.5-LiveCam-v5.zip`（680,983,114 B），单文件均超 GitHub 100 MB 仓库上限，故仅保留下载链接 |

## 2. 目录速查

```
tesla-root-ios-live-camera-ipa/
├── README.md                      效果对照、文件清单、车机前置、三种签名安装方式、自制补丁
├── DISCLAIMER.md                  免责声明
├── docs/
│   ├── technical.md               技术原理、Hermes 偏移表、门控链与 md5 基线
│   ├── troubleshooting.md         常见问题排查
│   └── images/00~04*.svg          下单 / 总览 / 签名流程 / 轻松签 UI / 校验图解
├── dylib/
│   ├── TeslaKeychainFix.dylib     钥匙串组修复注入程序
│   ├── hook.c                     dylib 源码
│   ├── build.sh                   编译脚本
│   └── README.md
├── tools/
│   ├── patch_ios_bundle.py        main.jsbundle 补丁工具
│   └── README.md
└── release/
    ├── README.md                  v5 IPA/zip 附件清单与校验命令
    └── publish.sh                 维护者一键发布脚本（需 GH_TOKEN）
```

## 3. 关键要点

1. **两套组件缺一不可**：`main.jsbundle`（Hermes v96，130,755,079 B，原版 md5 `e57981d142202c119183483525663411` → v5 补丁后 `4306efc42e047554a87ccfbd95469e93`）打补丁解锁实时摄像头入口；`TeslaKeychainFix.dylib` 修复免费个人证书重签后钥匙串组丢失导致的反复重登与手机钥匙无法设置。
2. **安装顺序**：必须先刷车机侧 `tesla-cn-live-camera-mod`（`sh /tmp/car/apply_all.sh`，开启哨兵模式与「通过手机应用程序查看摄像头」），再签名安装本仓库 IPA；否则「入口有、画面没有」。
3. **适用条件**：Tesla App iOS 4.63.5 (4961)、`com.teslamotors.TeslaApp`、中国区账号/车辆（`VAPI_countryCode=CN`）、车机 `GUI_mobileCameraAccessEnabled=true`、`FEATURE_CamViewerServiceEnabled=true`、Premium 连通性套餐、`hermes-livestream` 运行；作者实测 `feature-2026.26.200-fsd-cn` 已满足全部条件，无需改车机。
4. **签名与校验**：IPA 为脱壳重打包，不含官方签名，需用轻松签 / Sideloadly 等以免费个人 Apple ID 重签；Hermes bundle 末尾 20 字节为 `sha1(file[:-20])`，改动后必须重算，否则启动即崩。
5. **车机侧参考**：`docs/technical.md` 列出 `libQtCarGUI.so` 与 `QtCarServer` 的 md5 基线（仅匹配 `feature-2026.14.13-4-d87d2e2c46`，Intel ICE x86-64），md5 不一致不可套用偏移。

## 4. 注意事项

1. **大体积 IPA 未归档**：v5 的 `.ipa` / `.zip` 各约 649 MB，超出 GitHub 单文件 100 MB 限制，无法提交进集合仓库；需要成品时从上游 Release 页面下载：https://github.com/981773252/tesla-root-ios-live-camera-ipa/releases/tag/v5
2. **校验方式**：`unzip -p Tesla-4.63.5-LiveCam-v5.ipa Payload/TeslaV4Unreal.app/main.jsbundle | md5` 期望 `4306efc42e047554a87ccfbd95469e93`；`unzip -tq` 检查包完整性。
3. **法律风险**：涉及脱壳重打包与签名绕过，请先阅读 `DISCLAIMER.md`，仅限自有设备与授权研究；不提供 Apple 证书、描述文件或账号。
4. **许可未标注**：仓库未附 LICENSE 文件。

## 5. 关联文档

- 工作区总览：`../../README.md`
- 上游说明：`README.md`、`docs/technical.md`、`release/README.md`
- 车机侧补丁参考仓库：https://github.com/981773252/tesla-cn-live-camera-mod
