# P12 远程摄像头访问 · 改动说明

> 仓库收录说明：本文记录 r211 / 2026.2.11 / AMD Ryzen（MCU3）对应的分析结果。Tesla-USB-Root 仅归档方案，没有自动补丁实现；应用前须对照原厂文件 SHA-256、长度和每个补丁点原字节。

- 适用：特斯拉 r211 车机，2026.2.11 固件，平台 AMD Ryzen / x86-64（MCU3 世代）
- 结论：**全部是二进制字节补丁，一共 3 个文件、15 个点。没有修改任何 DataValue 值，也没有写任何 ConfigValue 配置键。**
- 结果：手机端「实时摄像头」已能出画面

---

## 一、直接回答：「改值」还是「打补丁」

**打补丁。**

| 方式                                               | 本次是否使用   | 说明                           |
| ------------------------------------------------ | -------- | ---------------------------- |
| 改 DataValue（GUI_xxx / VAPI_xxx 运行时数据值）           | ✗ 未使用    | 只在只读读取（`ldvs`）时看过当前值，一个字节都没写 |
| 改 ConfigValue（配置键，如 `vapi/forceWebcamAvailable`） | ✗ 未使用    | 只在反汇编里确认它是判断条件之一，没有去改它       |
| **二进制字节补丁（改机器码，bind 覆盖）**                        | **✓ 使用** | 15 个点，改动合计 67 字节，三个文件长度都不变   |

有一点需要说清，避免误解：车机上 `GUI_mobileCameraAccessEnabled` 确实从 `false` 变成了 `true`，但**这不是我写进去的值**。它是原厂逻辑在「摄像头能力判断返回 true」之后自己写入的 —— 我把能力判断函数改成恒真，原厂流程就顺理成章地把它打开了。这正是打补丁和改值的区别：值是被逻辑算出来的，不是被塞进去的。

---

## 二、原厂为什么中国区没有这个功能

摄像头链路本身完全正常（实抓：7 路摄像头全部 Streaming、舱内摄像头型号已识别、webcam 总 feature 为 true）。挡住的是三道地区/能力判断：

| 判断                         | 原厂行为                                                                   | 中国区结果           |
| -------------------------- | ---------------------------------------------------------------------- | --------------- |
| `hasWebcamLocale()`        | 只允许欧洲国家码白名单（IL/FI/BE/AE/FR… ）                                          | CN 不在名单 → false |
| `hasMobileDashcamViewer()` | `countryCode == "CN"` 直接返回 false（`cmp ebp,0x434e` + `jne`）             | 硬编码排除           |
| `hasWebcamFeature()`       | `ConfigBoolValue("vapi/forceWebcamAvailable")`（默认 false） 或 高级连接 + 能力判断 | false           |
| `webcamEnabled()`          | 上面三项 与 `GUI_mobileCameraAccessEnabled` 串联                              | false           |

另外还有一个容易漏的点：**判断逻辑在两个地方各有一份**。

- `libQtCarGUI.so` —— 车机界面（开关是否可见、文案、哨兵预览）
- `libQtCarVAPI.so` —— 车辆接口层（上报给手机端的能力值）
- `QtCarServer`（qtcar-carserver 进程）—— **自己静态编进去的第三份**，不加载上面两个库，手机请求的放行判定（`WebcamCommandHandler::checkWebcamAllowed`）走的是它

只改前两个库，车机界面会放行，但手机点进去仍然是「车辆禁用了远程摄像头访问」—— 因为 carserver 那一份没动。三个文件必须同改。

---

## 三、改了哪三个文件

| 文件（车机路径）                                | 点数  | 改前大小                     | 改后大小                     | 差值    | 实际变更字节 | sha256（原厂）                                                         | sha256（补丁）                                                         |
| --------------------------------------- | --- | ------------------------ | ------------------------ | ----- | ------ | ------------------------------------------------------------------ | ------------------------------------------------------------------ |
| /usr/tesla/UI/lib/libQtCarGUI.so.1.0.0  | 5   | 77,012,104 B (73.45 MiB) | 77,012,104 B (73.45 MiB) | **0** | 23 B   | `617b909e03160bc00c3cc45a8463d74581f68053bcf5fbe64e108b234293e8ae` | `e3f93941a133a3bb7496b4230bd7706eb3474a29be3a9cc1adba4917022e604b` |
| /usr/tesla/UI/lib/libQtCarVAPI.so.1.0.0 | 5   | 15,243,008 B (14.54 MiB) | 15,243,008 B (14.54 MiB) | **0** | 23 B   | `ad20aa76dc44a8e0d73cf92fec5553994d5d2c0f61da09f23468e829327f3bc1` | `7d086a86aeaed23fa5949452f3680607bbc381e490ccbf02995cea4d3748579b` |
| /usr/tesla/UI/bin/QtCarServer           | 5   | 24,895,720 B (23.74 MiB) | 24,895,720 B (23.74 MiB) | **0** | 21 B   | `d8edbe6c73f59e4ef3f9233fe0d341ff4a83d245be94674713d115d8583792ee` | `2cfa7743a8f40126fcd32f9badfa0061d3af887c9b1a67e5af941c4cc68cb76c` |

三个文件都是等长替换，差值均为 0，ELF 头 `7f 45 4c 46` 未变。改动合计 67 字节。

---

## 四、逐点清单（15 点）

字节含义：`b0 01` = `mov al,1`，`c3` = `ret`，`90` = `nop`；`75→eb` 是把「不相等就跳」改成「无条件跳」，相对位移 `0x27` 不变，跳转目标仍是原来的「非中国区」分支。

### 4.1 libQtCarGUI.so（车机界面）

| #   | 偏移       | 原厂字节           | 补丁字节           | 符号                         | 作用             |
| --- | -------- | -------------- | -------------- | -------------------------- | -------------- |
| 1   | 59454320 | `55534883ec28` | `b001c3909090` | hasWebcamCapabilities      | 恒真：认为具备摄像头能力   |
| 2   | 59416519 | `7527`         | `eb27`         | hasMobileDashcamViewer     | 取消 `"CN"` 地区排除 |
| 3   | 59454624 | `4883ec08`     | `b001c390`     | hasWebcamFeature           | 恒真：等同强制可用      |
| 4   | 59454688 | `55534883ec38` | `b001c3909090` | webcamEnabled              | 恒真：哨兵实时预览入口    |
| 5   | 59416592 | `55534883ec38` | `b001c3909090` | mobileDashcamViewerEnabled | 恒真             |

### 4.2 libQtCarVAPI.so（车辆接口层，上报给手机）

| #   | 偏移      | 原厂字节           | 补丁字节           | 符号                         | 作用       |
| --- | ------- | -------------- | -------------- | -------------------------- | -------- |
| 6   | 6480880 | `55534883ec28` | `b001c3909090` | hasWebcamCapabilities      | 恒真       |
| 7   | 6443079 | `7527`         | `eb27`         | hasMobileDashcamViewer     | 取消 CN 排除 |
| 8   | 6481184 | `4883ec08`     | `b001c390`     | hasWebcamFeature           | 恒真       |
| 9   | 6481248 | `55534883ec38` | `b001c3909090` | webcamEnabled              | 恒真       |
| 10  | 6443152 | `55534883ec38` | `b001c3909090` | mobileDashcamViewerEnabled | 恒真       |

### 4.3 QtCarServer（手机请求的放行判定，关键）

| #   | 偏移       | 原厂字节           | 补丁字节           | 符号                         | 作用                                         |
| --- | -------- | -------------- | -------------- | -------------------------- | ------------------------------------------ |
| 11  | 13090832 | `55534883ec28` | `b001c3909090` | hasWebcamCapabilities      | 恒真                                         |
| 12  | 13091248 | `415455534883` | `b001c3909090` | hasWebcamFeature           | 恒真                                         |
| 13  | 13091488 | `5553488d3557` | `b001c3909090` | **webcamEnabled**          | **恒真 —— 这是 `checkWebcamAllowed` 里唯一的能力判断** |
| 14  | 13048071 | `7527`         | `eb27`         | hasMobileDashcamViewer     | 取消 CN 排除                                   |
| 15  | 13048224 | `5553488d35f7` | `b001c3909090` | mobileDashcamViewerEnabled | 恒真                                         |

附带确认：你说的两个字段确实存在，在 `libSharedProto.so` 里以 protobuf 字段描述符形式出现——`CarServer.VehicleConfig.webcam_supported` 和 `CarServer.VehicleState.mobile_dashcam_viewer_enabled`。它们不是普通字符串常量，所以直接扫字符串找不到（这是之前误判「固件里没有这两个键」的原因）。

---

## 五、怎么生效的、怎么回退

1. 三个文件各自复制一份到 `/var/car-menu/`（`libGUI.patch`、`libVAPI.patch`、`QtCarServer.patch`）
2. `chmod 755`（U 盘拷来的常缺执行位）
3. `mount --bind 副本 原路径` 覆盖
4. `mount -o remount,bind,exec,nosuid,nodev 原路径` —— 必须去掉 `noexec`，否则库加载/程序执行会失败
5. 重启对应服务：`sv restart qtcar`、`sv restart qtcar-vehicle`、`sv restart qtcar-carserver`（已运行进程已映射旧库，不重启不生效）

**回退**：断电或重启后 bind 挂载自动消失，原库一个字节都没动，功能回到原厂。不需要回退包。要临时回退不重启，执行 `umount` 对应路径再 `sv restart` 即可。

---

## 六、验证结果

| 检查项                                | 结果                                                  |
| ---------------------------------- | --------------------------------------------------- |
| 三个文件经真实路径回读的 sha256                | 与副本完全一致（证明 bind 生效）                                 |
| `sv status`                        | qtcar / qtcar-vehicle / qtcar-carserver 均 run，无崩溃循环 |
| 车端 `GUI_mobileCameraAccessEnabled` | 由 false → true（原厂逻辑自行写入）                            |
| 手机 App「实时摄像头」                      | **已出画面**                                            |

---

## 七、说明

换车或换固件版本时，sha256 与偏移都需要重新核对，不能直接套用。
