# 技术原理与偏移表

## 0. 前置：车机侧（先做，再签名）

本仓库的补丁**只作用于 iPhone App 端**。中国区车机对实时摄像头另有硬编码门控，由 [tesla-cn-live-camera-mod](https://github.com/981773252/tesla-cn-live-camera-mod) 负责，安装顺序必须是**先刷车机、再签名装 App**（见 [README 第四章](../README.md#四前置车机侧先刷入务必先做)）。

车机侧原理（`QtCarServer` / `libQtCarGUI.so` 内置 `VehicleUtils` 对 CN 区硬编码 `return false`）：

- `hasMobileDashcamViewer` / `hasWebcamLocale`：`countryCode == "CN"` → false
- `hasPremiumConnectivity`：`VAPI_connectivityPackage == "Base"` → false
- `/sys/firmware/oem/eom=1` 被判 factory-gated → `hermes-livestream` 被 run 脚本关掉
- `VehicleManager` / `DashCamManager` 据上述结果写 `/tmp/dashcam/remote_dashcam_enabled` 并上报 `webcam_supported` / `webcam_available`

参考仓库 `car/apply_all.sh` 的改动：`libQtCarGUI.so` 3 处字节补丁、`hermes-livestream` run 脚本去 factory 门控、`QtCarServer` 4 处字节补丁（含 `hasWebcamFeature → true`），全部通过 `/tmp` 生成补丁副本 + `mount --bind` 覆盖，不改只读 rootfs，**重启失效需重刷**。仅匹配固件 `feature-2026.14.13-4-d87d2e2c46`（Intel ICE x86-64）的二进制 md5：

| 文件 | 原版 md5 |
|---|---|
| `/usr/tesla/UI/lib/libQtCarGUI.so.1.0.0` | `d9ad2569ca554a0fb3befd9e6766e7bc` |
| `/usr/tesla/UI/bin/QtCarServer` | `f9b6946ca73120381e7a1de4a9771d72` |

就绪判据（车机 root shell）：`sv status hermes-livestream` = run、`/tmp/dashcam/remote_dashcam_enabled` 存在、`GUI_mobileCameraAccessEnabled=true`、`FEATURE_CamViewerServiceEnabled=true`、`VAPI_connectivityPackage=Premium`、`GUI_sentryModeState` 非 Off。

> 本项目实测车机 `feature-2026.26.200-fsd-cn` 已天然满足以上全部条件，因此未开车机补丁；其 `libQtCarGUI.so` md5 `d431078f…` / `QtCarServer` `19b14632…` 与参考仓库不匹配，若强行套用偏移会失败，**md5 不一致就不要刷**。

## 1. 目标文件

| 项 | 值 |
|---|---|
| App | Tesla App iOS 4.63.5 (build 4961), `com.teslamotors.TeslaApp` |
| 主逻辑 | `Payload/TeslaV4Unreal.app/main.jsbundle` |
| 格式 | Hermes bytecode **v96** |
| 大小 | 130,755,079 字节 |
| 原版 md5 | `e57981d142202c119183483525663411` |
| v5 补丁后 md5 | `4306efc42e047554a87ccfbd95469e93` |
| 末尾 20 字节 | SHA1 校验值 = `sha1(file[:-20])`，改动后必须重算 |

Hermes 在加载 bundle 时会校验末尾 20 字节的 SHA1，任何字节改动都要重算，否则 App 启动即崩。

## 2. 功能门控链（为什么中国区看不到实时摄像头）

Tesla App 全球同一个包，功能代码（`startWebcam`、`WEBCAM_CREATE_SESSION`、`VehicleCamerasScreen`）本来就在，只是被多层门控隐藏：

```
getIsCNUser(state) = state.auth.isCNUser === true
capableShowingWebcam(state) = !getIsCNUser(state) && canShowWebcam(getSelectedVehicle(state))
canShowWebcam(vehicle)      = SoftwareUpdateStatus != INSTALLING && webcamSupported && ...
VehicleCameraStaticProps     canUseCamera = !isCNUser ? canShowWebcam(v) : isWebcamAvailable(getVehicleState(v))
shouldShowVehicleCameraRow   = supportsSelfieCam && canUseCamera && phoneKeyAuthorized && (Sentry || DogMode)
VehicleCameraProps           = shouldShowVehicleCameraRow(props) ? props : null
VehicleCTARow                isSomething(VehicleCameraProps(state)) -> jsx(VehicleCameraRow)
```

关键：`VehicleCTARow` 的摄像头行由 `VehicleCameraProps` 返回的 Maybe 决定，而 `VehicleCameraProps`(#115033, 26B) 只是调用 `shouldShowVehicleCameraRow`(env slot 5) 决定返回对象还是 null。因此**把 `shouldShowVehicleCameraRow` 恒置 true，入口行必然出现**。`CameraRow`(#115035) 本身无门控，标题 `vehicle_controls_cameras`、描述 `cameras_sentry_mode_enabled`，`onPress` 直接 navigate 到 `VehicleCamerasScreen`，并带 `camera_location`。

车机侧另有一层：`VehicleCamerasScreen` 的 `canShowWebcam`(#141923) 检查 `showPrompts`（cancelOTAPrompt / carNotParkedPrompt / updateFirmwarePrompt / enableMobileCameraAccessPrompt / sentryPromptVisible）、`isUsingStaticVehicleData`、`hermesConnected`，任一不满足就阻止连接。

## 3. 补丁 A：4 个函数恒置 true

整体替换函数体为 `LoadConstTrue r0; Ret r0`（`78 00 5c 00`），其余字节填 `Unreachable`(`0x00`)。Hermes 执行到 `Ret` 即返回，后面不会执行。

| 函数 | ID | 文件偏移 | 字节数 | 作用 |
|---|---|---|---|---|
| `capableShowingWebcam` | #101747 | `0x03b88a38` | 101 | 绕过 `!getIsCNUser` 及 `canShowWebcam` 能力位 |
| `shouldShowVehicleCameraRow` | #115031 | `0x03d78936` | 77 | 强制显示首页摄像头行 |
| `isWebcamAvailable` | #32311 | `0x0322073d` | 34 | CN 分支 `canUseCamera` 恒可用 |
| `canShowWebcam`（预览页） | #141923 | `0x041da581` | 170 | 跳过 showPrompts / hermes 门控 |

## 4. 补丁 B：5 处横幅行移除

`VehicleCTARow`(#112734, `@0x3d2c4e7`, 6832 B) 构造 CTA 行数组 `r19`，每行模式为：

```
LoadConstNull r9        ; 行值先置 null
JmpFalse <addr>, rCond  ; 条件不满足 -> 跳过 jsx 到 PutOwnByIndex
... jsx(组件) -> r9
PutOwnByIndex r19, r9, idx
... 最后 filter(#112753 = x => x) 剔除 null
```

把 `JmpFalse`(opcode `0x92`, `[Addr8, Reg8]`, 3 字节) 改成 `Jmp`(opcode `0x8e`, `[Addr8]`, 2 字节) + 1 字节 `Unreachable`，即 `92 AA BB` → `8E AA 00`：

- **总字节数不变**，后续所有指令字节偏移不变，所有相对跳转目标不变
- `Jmp` 的 Addr8 与原 `JmpFalse` 相同，直接跳到对应的 `PutOwnByIndex`
- `Unreachable` 位于跳转目标之前，永远不会被执行到
- 行值保持 `null`，被 `filter` 剔除

| 行 | `VehicleCTARow` 内偏移 | 文件偏移 | 原字节 → 新字节 |
|---|---|---|---|
| `VehicleChargingBalanceRow` (idx 6) | `+0x109a` | `0x03d2d581` | `92 71 40` → `8e 71 00` |
| `DismissableSecureYourAccountPromptRow` (idx 29) | `+0x17cb` | `0x03d2dcb2` | `92 3c 18` → `8e 3c 00` |
| `FinancingOverduePayment` (idx 30) | `+0x180d` | `0x03d2dcf4` | `92 24 16` → `8e 24 00` |
| `FinancingLeaseReturnBanner` (idx 31) | `+0x1837` | `0x03d2dd1e` | `92 29 15` → `8e 29 00` |
| `FinancingIDVerificationBanner` (idx 32) | `+0x1866` | `0x03d2dd4d` | `92 24 11` → `8e 24 00` |

这些行由服务端账户状态驱动，点击走外部跳转（免费证书无 associated-domains），`canDismiss` / `dismissBanner` 的忽略状态依赖 App Group（免费账号拿不到），因此本地无法消除，只能从渲染层移除。

## 5. 收尾

1. `d[-20:] = sha1(d[:-20]).digest()`
2. 把 `main.jsbundle` 写回 IPA（zip 内 `Payload/TeslaV4Unreal.app/main.jsbundle`）
3. 同步 `_CodeSignature/CodeResources` 中 `main.jsbundle` 的 SHA1（`codesign -f -s - ...` 会自动更新）
4. 用 `hermes-dec` 反汇编复核每个函数与跳转目标

## 6. 注入 dylib 原理

免费个人证书重签会剥掉原包 entitlements：

```
keychain-access-groups = <TeamID>.com.teslamotors.TeslaApp.SharedKeychainAccess
com.apple.security.application-groups = group.com.teslamotors.TeslaApp
aps-environment = production
```

主二进制里有 `%@.%@.SharedKeychainAccess`、`setUpWithAppPrefix:withBundleIdentifier:`、`Invalid access group '%1'...`、`-[BLEHelper retryPhoneKeyLoadAfterLockedKeychain]`、`Storing phone key in legacy keychain` 等字符串，登录 token 与手机钥匙 RSA 密钥都存共享钥匙串组。组未授权时 `SecItem*` 返回 `-34018`（`errSecMissingEntitlement`）。

Tesla 主程序使用 **dyld chained fixups**（`LC_DYLD_CHAINED_FIXUPS`，无 `__la_symbol_ptr`），所以 fishhook 无效。dylib 在 constructor 里改写 `__DATA_CONST,__got` 中已绑定的 4 个指针（只动数据页，COW 允许），槽位偏移由 `dyld_info -fixups` 静态解出、相对 Mach-O 头（`__TEXT.vmaddr = 0x100000000`）：

| 符号 | 相对头偏移 |
|---|---|
| `SecItemAdd` | `0x3b7a808` |
| `SecItemCopyMatching` | `0x3b7a810` |
| `SecItemDelete` | `0x3b7a818` |
| `SecItemUpdate` | `0x3b7a820` |

hook 逻辑：把参数字典里的 `kSecAttrAccessGroup`(`"agrp"`) 键删掉，Security.framework 回退到默认组（`application-identifier`），绕开未授权的 `.SharedKeychainAccess` 组。不需要改 entitlements、不需要 Team ID、不需要越狱。

## 7. 车机侧

本车机 `feature-2026.26.200-fsd-cn` 实测已满足条件，**无需打补丁**：

```
GUI_mobileCameraAccessEnabled=true
FEATURE_CamViewerServiceEnabled=true
VAPI_countryCode=CN
VAPI_connectivityPackage=Premium
GUI_sentryModeState=Idle
/tmp/dashcam/remote_dashcam_enabled 存在
hermes-livestream 处于 run，run 脚本已去 factory 门控
```

参考项目 `tesla-cn-live-camera-mod` 针对 `feature-2026.14.13-4-d87d2e2c46` 的 `libQtCarGUI.so` / `QtCarServer` 字节补丁，因固件版本与二进制 md5 不同，偏移需重新定位，不能直接套用。

## 8. 版本适配方法

App 升级后偏移会变，用 `hermes-dec` 重新定位：

```python
from hermes_dec.parsers.hbc_file_parser import HBCReader
r = HBCReader()
r.read_whole_file(open('main.jsbundle','rb'))
S = r.strings
for fid, fh in enumerate(r.function_headers):
    if S[fh.functionName] in ('capableShowingWebcam', 'shouldShowVehicleCameraRow', ...):
        print(fid, S[fh.functionName], fh.bytecodeSizeInBytes, hex(fh.offset))
```

定位 `VehicleCTARow` 内 5 处跳转：先找函数名 `VehicleCTARow` 的函数头，反汇编后搜索 `JmpFalse` 与 `PutOwnByIndex` 的组合；或用字符串 ID 在原始字节中做 little-endian `<I` 扫描，用函数偏移区间（`bisect`）定位所属函数。

改完务必用 `hermes-dec` 的 `disassemble_function` 复核：跳转目标的 `# Address:` 必须与对应 `PutOwnByIndex` 的地址一致。
