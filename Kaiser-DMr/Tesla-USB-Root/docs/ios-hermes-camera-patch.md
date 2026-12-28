# Tesla iOS App 功能门控解锁：Hermes 字节补丁方法

> 仓库收录说明：此方法的补丁表绑定于文中记录的 Hermes v96 bundle（92,103,629 字节，SHA-256 `fe918e2ac9558541aeef0a36ecc3de4f69343d593e45bef94be4cd7daac407cc`）。本仓库只归档说明，不会改写 IPA；其他 bundle 必须重新分析并验证原字节，不能直接复用偏移。

适用范围：Tesla iOS 客户端（React Native + Hermes 字节码）。目标是把客户端里两个被门控隐藏的功能入口解锁显示——**行车记录仪查看器**与**实时摄像头**。

---

## 0. 结论摘要

- 这两个功能并不是没做，代码、页面、原生播放器、WebRTC 链路全部齐备，只是入口渲染被"车辆上报能力位 + 车机开关 + 手机钥匙授权"三重条件挡死。
- 解锁方式不是改业务逻辑，而是把几个**纯布尔判定函数**改成恒真，外加两处**分支强制**。
- 全部改动都是**等长原地替换**，bundle 字节数不变（差值为 0），出问题直接换回原 bundle 即可，无持久化痕迹。

---

## 1. 分析链路（可复现）

### 1.1 解包与引擎判定

```
unzip app.ipa -d out
# 主产物：Payload/<App>.app/main.jsbundle
```

判断是不是 Hermes 字节码，看文件头 4 字节：

```
c6 1f bc 03
```

该魔数 + 紧随其后的版本号（本项目为 `0x60` = 96）决定后续所有 opcode 编号与指令长度，**版本对不上会导致补丁字节全错**，必须先从头部读出真实版本。

### 1.2 字符串粗筛

先不看代码，直接抓字符串把功能名和原生类名捞出来：

```
strings -a -n 3 main.jsbundle | grep -iE 'dashcam|sentry|webcam|live.?camera'
```

注意 Hermes 字符串表是连续存储，`strings` 常把多条挤在一行，需要配合反汇编结果交叉确认。

### 1.3 反汇编与反编译

```
hbc-disassembler main.jsbundle out.asm      # 约 570 MB，可 grep
hbc-decompiler  main.jsbundle out.js        # 约 320 MB，恢复成带 if/else 的伪 JS
```

反汇编给的是逐条指令 + 函数内偏移（`==> 00000cd3: <JmpTrue>: <Addr8: 100, Reg8: 7> # Address: 00000d37`），反编译给的是可读控制流，两者配合用：**先用伪 JS 看懂逻辑，再用反汇编定位字节偏移**。

### 1.4 函数表（关键一步）

不要靠 grep 偏移猜，直接遍历 Hermes 的函数头，拿"函数名 → 文件偏移 → 字节码长度"：

```python
from hermes_dec.parsers.hbc_file_parser import HBCReader
r = HBCReader(); r.read_whole_file(open('main.jsbundle','rb'))
for i, h in enumerate(r.function_headers):
    print(i, r.strings[h.functionName], hex(h.offset), h.bytecodeSizeInBytes)
```

拿到 `offset` 后，函数内任意指令的文件位置 = `函数offset + 指令相对偏移`。

### 1.5 opcode 表

必须用与字节码版本对应的表（本项目 v96）：

| 指令 | opcode | 长度 |
|---|---|---|
| LoadConstTrue | `0x78` | 2（opcode + Reg8） |
| Ret | `0x5C` | 2 |
| Jmp | `0x8E` | 2 |
| JmpTrue | `0x90` | 3 |
| JmpFalse | `0x8F` | 3（同族，本项目未用） |
| Unreachable | `0x00` | 1 |

**偏移基准**：Hermes 的分支指令 `Addr8 / Addr32` 是相对**当前指令起始地址**，不是相对下一条指令。这一点搞反，跳转全部会落在错误的指令中间，运行时直接崩。

验证方法：任取一条反汇编行，用 `指令偏移 + Addr值` 应正好等于注释里的 `# Address:`。

---

## 2. 功能定位结果

| 功能 | 文案 key（中文） | RN 页面/组件 | 原生支撑 |
|---|---|---|---|
| 行车记录仪查看器 | `vehicle_dashcam_clips_row_title`（行车记录仪查看器） | `SecurityControls` 里的 `dashcam_viewer_row` → `VehicleDashcamEventListScreen` → `VehicleDashcamEventPlayerScreen` | `DashcamViewer_VideoView` / `_WebRTC` / `_Cache` / `_VideoDownloader` / `_VideoDecoder` |
| 实时摄像头 | `vehicle_cameras_screen_header`（实时摄像头）、`cameras_view_live_camera`（查看实时摄像头） | 页面 id `vehicle-cameras-screen`，组件 `VehicleCamerasScreen`，入口行 `VehicleCameraRow` | `WebRTC.framework`，`WebcamLogicController.startWebcamPeerConnection` |

原生类名可以直接从主 Mach-O 里 `strings` 出来，用来确认"功能是真的存在，只是 UI 没渲染"。

---

## 3. 门控链（原始逻辑）

### 3.1 实时摄像头

```js
shouldShowVehicleCameraRow = (props) =>
  props.canUseCamera &&
  props.phoneKeyAuthorized &&
  (props.sentryModeEnabled ||
   (props.supportsSentryCamWithDogMode && props.dogModeEnabled))

canUseCamera = !!webcamData
            && canShowWebcam(webcamData)
            && isWebcamAvailable(vehicleState)

isWebcamSupported = (vehicle) => vehicle?.getWebcamSupported() === true
```

即：车辆上报 `webcam_supported !== true` 时，`isWebcamSupported` 直接 false，入口整行不渲染。

### 3.2 行车记录仪查看器

`SecurityControls` 里这一行由两个分支决定，伪 JS 结构：

```js
if (gateFlag) {                       // 指向 dashcam 分支
  if (sentryModeExists == null) {
    rows.push(<dashcam_viewer_row title="行车记录仪查看器" .../>)
  } else {
    rows.push(<sentry_preview_row title="哨兵模式录像预览" .../>)
  }
} else if (...) {
  ...
}
```

也就是说：**支持哨兵模式的车看到的是"哨兵模式录像预览"，不支持的车才看到"行车记录仪查看器"**，两者进的是同一个播放器。

使能位来自 `isMobileDashcamViewerEnabled` → 车辆上报 `mobile_dashcam_viewer_enabled`。

### 3.3 页面内二次门控

`VehicleCamerasScreen.canShowWebcam()`：

```js
const prompts = [cancelOTAPrompt, carNotParkedPrompt, turnSentryOnPrompt,
                 updateFirmwarePrompt, enableMobileCameraAccessPrompt];
if (props.isUsingStaticVehicleData) return true;
if (prompts.includes(true)) return false;      // 有任一提示项 → 不显示画面
if (!props.hermesConnected) return false;
return true;
```

其中 `enableMobileCameraAccessPrompt` 对应车机 **控制 > 安全 > 通过手机应用程序查看摄像头**（`cameras_allow_mobile_access`）未开启。

### 3.4 结论：为什么用户看不到

1. 车辆不报 `webcam_supported` / `mobile_dashcam_viewer_enabled` → 入口不渲染；
2. 车机没开"通过手机应用程序查看摄像头" → 就算有入口也进不去；
3. 手机钥匙未授权、非哨兵/爱犬模式 → 行被条件过滤。

---

## 4. 字节补丁表

全部打在 `main.jsbundle`，偏移为文件绝对偏移。

### 4.1 布尔函数恒真（5 处，统一改为 `78 00 5C 00`）

| 偏移 | 目标函数 | 原字节 | 新字节 |
|---|---|---|---|
| `0x028D8DC4` | `shouldShowVehicleCameraRow` | `6C 03 01 37` | `78 00 5C 00` |
| `0x0220C41D` | `isMobileDashcamViewerEnabled` | `6C 02 01 77` | `78 00 5C 00` |
| `0x021D57A3` | `isWebcamSupported` | `6C 02 01 77` | `78 00 5C 00` |
| `0x021D582B` | `isWebcamAvailable` | `6C 02 01 77` | `78 00 5C 00` |
| `0x02D5FFF2` | `VehicleCamerasScreen.canShowWebcam` | `7C 01 36 00` | `78 00 5C 00` |

`78 00` = `LoadConstTrue r0`，`5C 00` = `Ret r0`。原函数体后续字节保持不动，`Ret` 之后永不执行，**不需要填充、不需要 Nop**（Hermes 也没有 Nop）。

### 4.2 分支强制（2 处）

| 偏移 | 位置 | 原字节 | 新字节 | 说明 |
|---|---|---|---|---|
| `0x02D4CAE0` | `SecurityControls` 分支门 | `90 64 07`（JmpTrue Addr8=0x64, Reg8=7） | `8E 64 00`（Jmp Addr8=0x64 + Unreachable） | 无条件进入 dashcam 分支 |
| `0x02D4CB44` | `SecurityControls` 行选择 | `B8 59 0B 01`（JEqual Addr8=0x59, Reg11, Reg1） | `8E 59 00 00`（Jmp Addr8=0x59 + 2×Unreachable） | 强制走 `dashcam_viewer_row` |

为什么这么换：`JmpTrue`(3B) → `Jmp`(2B) 差 1 字节，用一个 `Unreachable` 补齐；`JEqual`(4B) → `Jmp`(2B) 差 2 字节，用两个 `Unreachable` 补齐。**总长度必须完全一致**，否则后续所有函数地址整体位移，全部跳转失效。

`Jmp` 的 Addr8 取值与 `JmpTrue` 相同，因为 Hermes 的偏移基准是当前指令地址——这一点让替换变得非常干净，不需要重算偏移。

---

## 5. 测出偏移的方法（关键手法）

不要靠反编译行号硬数，用三步定位：

1. 伪 JS 里找到目标判断，例如 `if(r8) { _fun106305_ip = 3745; }`，记下 `case` 编号；
2. 反汇编里搜对应的 `JmpTrue` / `JEqual`，拿到 `<函数内偏移>`；
3. 文件偏移 = `函数头 offset + 函数内偏移`，用十六进制编辑器确认原始字节与反汇编一致，再改。

改完必须回头用反汇编器重新解析，确认该位置指令名已经变成 `Jmp`，而不是"看起来改对了"。

---

## 6. 完整性校验（最容易漏）

Hermes 字节码文件**末尾 20 字节是 SHA-1 校验和**，覆盖前面全部内容：

```
assert sha1(file[:-20]) == file[-20:]
```

任何字节修改后必须重算尾部，否则解析器直接抛 `AssertionError`，运行时也会判文件损坏：

```python
import hashlib
d = bytearray(open('main.jsbundle','rb').read())
# ... 打补丁 ...
d[-20:] = hashlib.sha1(bytes(d[:-20])).digest()
open('main.jsbundle','wb').write(d)
```

改完后重新解析整个文件做冒烟测试：函数总数、字符串总数应与原包一致（本项目 163124 个函数 / 443080 条字符串），数量对不上说明改坏了结构。

---

## 7. 重新打包

```
# 保持目录结构，不要重新组织层级
zip -qry out.ipa Payload
```

打包后必须验证包内 bundle 与被测补丁版 sha256 一致，避免"改了 A 目录、打包了 B 目录"这种低级错误。

---

## 8. 签名

`main.jsbundle` 属于 App 主 bundle 内容，改动后原有 `_CodeSignature` 必然失效，**必须重签**才能安装：

- 有 TrollStore：直接安装，无需证书；
- 否则用 Sideloadly / AltStore / 爱思自签，需 Apple ID 或证书。

签名不是本方法的一部分，但漏了这一步会表现为"安装失败/闪退"，容易被误判成补丁打错。

---

## 9. 产物与校验值

| 项 | 值 |
|---|---|
| 改前 bundle | 92,103,629 字节（87.8 MiB） |
| 改后 bundle | 92,103,629 字节（87.8 MiB） |
| 差值 | **0** |
| 实际变更 | 27 字节指令 + 20 字节尾部 SHA-1 |
| 改前 sha256 | `fe918e2ac9558541aeef0a36ecc3de4f69343d593e45bef94be4cd7daac407cc` |
| 改后 sha256 | `b135ea348aad83cf6c8c8f8120cd7427e911ed88b6eccce5c7505f9655267f3a` |
| 整包 IPA | 318,866,950 字节（304.1 MiB） |
| 整包 sha256 | `07849d9f27f58a77b053ed885461faaf63f0e75667a649ea662de8b2a910d325` |

---

## 10. 边界与风险

1. **补丁只解决"看得见入口"**。实时画面依赖车端真实推流（`webcam_supported` 为真 + 哨兵开启 + 车机允许手机访问 + 数据链路可达）。车端不推流，进去会停在"等待连接"或提示页——这是链路问题，不是 UI 门控能解决的。
2. **`canShowWebcam` 恒真会跳过 OTA 升级中、未驻车、固件过旧等提示**，这些原本是安全提示，强行跳过只是把提示藏了，实际连接条件不满足时仍会失败。
3. **两处分支强制会让"哨兵模式录像预览"入口被"行车记录仪查看器"替代**。二者进同一个播放器，但标题与统计口径不同，需要保留原形态时不要打第 4.2 节第二处补丁。
4. **版本敏感**。所有偏移与本包的 Hermes 版本、RN 打包产物强绑定，App 升级后偏移全部失效，必须重新按第 5 节流程定位，不能复用字节表。
5. **回退成本为零**：换回原 `main.jsbundle` 重新签名即可，没有任何持久化写操作。

---

## 11. 定位过程中的两个坑

- **别用字符串表判断逻辑**。Hermes 把标识符（属性名、selector 名）和字符串常量分表存储，同名标识符在导出对象、selector 表、i18n 大对象里会重复出现十几次，`grep` 命中的绝大多数是导出声明，不是真正的判定点。要认准"函数体内部的 `GetById` + 后续 `JmpFalse`"才算逻辑点。
- **大 bundle 反编译会吃内存**。320 MB 级别产物在 3 GB 内存机器上容易在收尾阶段 OOM，输出被截断成半成品；要么加内存，要么只反汇编、按函数粒度单独解析，不要指望一次全量反编译成功。

---

## 附：完整流程速查

```
1. unzip 解包 → 取 main.jsbundle
2. 读头 4 字节确认 Hermes + 版本号
3. strings 粗筛功能关键词 → 确认功能与原生类存在
4. hbc-disassembler → 全量指令；hbc-decompiler → 伪 JS 看逻辑
5. 遍历 function_headers → 函数名/offset/size
6. 伪 JS 定逻辑点 → 反汇编定指令偏移 → 文件偏移 = 函数 offset + 指令偏移
7. 应用等长替换（布尔函数 78 00 5C 00 ／ 分支 Jmp + Unreachable 补齐）
8. 重算尾部 SHA-1
9. 重新解析冒烟测试（函数数/字符串数一致）
10. zip 打包 → 校验包内 sha256 → 重签名 → 安装
```
