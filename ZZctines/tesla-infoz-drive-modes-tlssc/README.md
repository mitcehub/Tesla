# 加速模式 / 牵引力控制 / TLSSC / 自动换挡 / AP 速度限制 / USS 十区

适用固件：Tesla INFOZ 2026.26.200.11（x86_64）

## 作用

加速模式多档位、牵引力控制滑块、TLSSC（GUI+VAPI 侧）、自动换挡（GUI+VAPI 侧）、AP 速度限制、USS 十区显示。

## 改动项

| 函数 / 位置 | 作用 |
|---|---|
| 加速模式多档位 4 处（GUI） | switchLabels / updatePosition / requestToSwitchPosition 各改跳转/索引，加速模式多一档并按性能版外观显示。 |
| 牵引力控制滑块 2 处（GUI） | `setupControls` 内 `hasTractionControlSlider()` 两个调用点改成立即数 1，滑块恒显示。 |
| TLSSC（GUI 侧）5 处 | hasFSDStopsControl / hasFSDFollowCipvOnGreen / isFSDStopsControlAllowed / hasFSDStopsMaps / 国家位图（CN 加位），5 处函数体 ret 1。 |
| TLSSC（VAPI 侧）5 处 | hasFSDStopsControl / hasFSDFollowCipvOnGreen / isFSDStopsControlAllowed / hasFSDStopsMaps / isStopsLocationApproved，5 处 ret 1。 |
| 自动换挡（GUI 侧 2 处 / VAPI 侧 2 处） | 两侧共 4 处函数体 ret 1，自动换挡能力恒真。 |
| AP 速度限制 2 处（VAPI） | `83 e0 7f→83 c8 80`（位恒 1）；`83 e0 01→31 c0`（恒 0）。 |
| USS 十区（VAPI 侧） | `updateValue` 分支跳转 nop + 状态对象输入改回 `RUBBERBAND_status`。 |

## 涉及文件与服务

- 文件：`libQtCarGUI.so.1.0.0`（`libGUI.patch`） + `libQtCarVAPI.so.1.0.0`（`libVAPI.patch`）
- 服务：`sv restart qtcar` / `sv restart qtcar-vehicle`

## 安装（实车，root）

```bash
export PATH=/bin:/usr/bin:/sbin:/usr/sbin:/usr/local/bin
# 1) 若副本不存在先复制：cp -f <原库> <副本> && chmod 644 <副本>
# 2) 按 patches.txt 逐条执行 dd（每条带 od 校验）
# 3) 挂载：umount /<原路径>; mount --bind <副本> <原路径>;
#          mount -o remount,bind,exec,nosuid,nodev <原路径>
# 4) 重启：`sv restart qtcar` / `sv restart qtcar-vehicle`
```

## 校验（安装后）
```bash
# VAPI 侧 TLSSC（7697056 等）
od -An -tx1 -j 7697056 -N 6 /var/car-menu/libVAPI.patch | tr -d ' \n'; echo   # 期望 b001c3909090
od -An -tx1 -j 7900101 -N 3 /var/car-menu/libVAPI.patch | tr -d ' \n'; echo   # 期望 83c880
od -An -tx1 -j 7932238 -N 3 /var/car-menu/libVAPI.patch | tr -d ' \n'; echo   # 期望 31c0
```

## 回退
```bash
umount /usr/tesla/UI/lib/libQtCarGUI.so.1.0.0 && umount /usr/tesla/UI/lib/libQtCarVAPI.so.1.0.0
sv restart qtcar && sv restart qtcar-vehicle
```

## 说明

- 只改 `/var/car-menu/*.patch` 副本 + bind，不动 `/usr` 原件；重启/断电后挂载消失。
- 完整逐条命令见 `patches.txt`（每项带原字节 od 校验与 dd 写入）。
