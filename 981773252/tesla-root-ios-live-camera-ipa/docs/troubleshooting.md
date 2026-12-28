# 排错清单

## A. 首页没有「实时摄像头」行

按顺序排查：

1. **确认签名时导入的 IPA 是 `Tesla-4.63.5-LiveCam-v5.ipa`**。历史版本（v1/v2/v3/v4）与 `Tesla-4.63.5-Original.ipa`（原版对照包）都不带完整补丁。这是最常见原因。
2. 确认已**卸载旧包**再安装，避免新旧签名身份的钥匙串组不通。
3. 强退 App 重新打开，等车辆状态同步完成。
4. 若仍无：检查 bundle 是否为补丁版（md5 应为 `4306efc42e047554a87ccfbd95469e93`）。

按代码，`VehicleCameraProps` 只依赖已被恒置 true 的 `shouldShowVehicleCameraRow`，`CameraRow` 本身无门控，所以**补丁版必然显示该行**；不显示基本可断定不是补丁版。

## B. 每次打开要重新登录 / 手机钥匙设置不了

- 没注入 `TeslaKeychainFix.dylib`，或注入时目标选成了扩展（必须选主程序 Tesla）
- 注入必须在**签名那一刻**完成，已装好的 App 事后改不了
- 若「权限」页导入过 entitlements plist 或选了「保留原包权限」，去掉，两条路不要混用

验证：注入生效后，首页「手机钥匙」行会出现「设置」按钮（而不是「启动蓝牙以便使用手机钥匙」）。

## C. 注入后闪退

- 去掉该 dylib 重签即可，**IPA 本身一个字节没改**，回退零成本
- 检查 dylib 是否为 arm64 iOS 版本（`file TeslaKeychainFix.dylib`）
- 检查轻松签是否把 dylib 一起签了名（用「添加注入」功能会自动处理）

## D. 点「实时摄像头」没有画面

**先确认有没有按 [README 第四章](../README.md#四前置车机侧先刷入务必先做) 先刷入车机**：[tesla-cn-live-camera-mod](https://github.com/981773252/tesla-cn-live-camera-mod) 的 `sh car/apply_all.sh`。车机没刷（或车机重启后 `/tmp` 被清空、bind-mount 失效）是「入口有、画面没有」最常见的原因；刷完记得在车机开启哨兵模式与「通过手机应用程序查看摄像头」。

App 内的门控已全部拆除，剩下的在车机 / 云端链路：

```bash
# 通过 RootSSH 进入车机后
sv status hermes-livestream
cat /var/log/hermes-livestream/current | tail -100
ls -la /tmp/dashcam/remote_dashcam_enabled
lv GUI_mobileCameraAccessEnabled
lv FEATURE_CamViewerServiceEnabled
lv VAPI_connectivityPackage
lv GUI_sentryModeState
```

期望：`GUI_mobileCameraAccessEnabled=true`、`FEATURE_CamViewerServiceEnabled=true`、`Premium`、`hermes-livestream` 处于 run、哨兵模式开启。

车机上还需在「控制 → 安全」里开启「通过手机应用程序查看摄像头」。若日志里出现 factory / country 门控，说明车机侧 run 脚本需要处理（不同固件偏移不同，见 `docs/technical.md` 第 7 节与参考仓库的 `car/apply_all.sh`）。

## E. 两个黄色感叹号还在

- 装的不是 v5（v5 已把 5 个横幅行从渲染数组移除）
- 若你用的是付费开发者账号 / TrollStore 且想保留账户待办提示，可自行不打补丁 B，只保留 4 个恒真函数

## F. 轻松签的橙色警告

| 警告 | 处理 |
|---|---|
| Bundle ID 与描述文件 App ID 不匹配 | 点「从描述文件填入」 |
| N 个扩展没有匹配描述文件 | 勾「移除未覆盖扩展」（Widget / 通知扩展会没有，不影响主 App） |
| 证书不受信任 | 在「设置 → 通用 → VPN 与设备管理」里信任自己的开发者证书 |

## G. 签名校验

```bash
# 检查 IPA 完整性
unzip -tq Tesla-4.63.5-LiveCam-v5.ipa

# 检查 IPA 内的 bundle 是否补丁版
unzip -p Tesla-4.63.5-LiveCam-v5.ipa Payload/TeslaV4Unreal.app/main.jsbundle | md5
# 期望 4306efc42e047554a87ccfbd95469e93

# 检查 zip 内容（应只有 2 个文件且在根目录）
unzip -l Tesla-4.63.5-LiveCam-v5.zip
```
