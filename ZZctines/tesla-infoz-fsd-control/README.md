# FSD 控制权

适用固件：Tesla INFOZ 2026.26.200.11（x86_64）

## 作用

放开 FSD 控制权与相关能力：FSD 控制、批准区域、FSD 应用、允许 FSD 控制、允许自动启用 FSD、驻车启动 FSD、FSD 面板启动、驻车启动偏好、FSD 目的地行为、DAS 驻车启动、DAS 全自动驾驶、DAS 全自动驾驶启用。GUI 与 VAPI 两库各 12 处，共 24 处。

## 改动项

| 函数 / 位置 | 作用 |
|---|---|
| VehicleUtils::hasFSDControl()（GUI FILE 63995552 / VAPI FILE 7693984） | FSD 控制权 恒 true |
| VehicleUtils::isCarLocalizedToFsdApprovedRegion()（GUI FILE 63981584 / VAPI FILE 7680016） | FSD 批准区域 恒 true |
| VehicleUtils::hasFsdApp()（GUI FILE 63857824 / VAPI FILE 7556256） | FSD 应用 恒 true |
| VehicleUtils::allowFSDControl()（GUI FILE 64005184 / VAPI FILE 7703616） | 允许 FSD 控制 恒 true |
| VehicleUtils::allowAutoEnableFsd()（GUI FILE 63860672 / VAPI FILE 7559104） | 允许自动启用 FSD 恒 true |
| VehicleUtils::hasStartFsdFromPark()（GUI FILE 64004080 / VAPI FILE 7702512） | 驻车启动 FSD 恒 true |
| VehicleUtils::startFsdFromFsdPanelEnabled()（GUI FILE 64004512 / VAPI FILE 7702944） | FSD 面板启动 恒 true |
| VehicleUtils::enableStartFsdFromParkPreference()（GUI FILE 64004352 / VAPI FILE 7702784） | 驻车启动偏好 恒 true |
| VehicleUtils::hasFsdDestinationBehavior()（GUI FILE 64004672 / VAPI FILE 7703104） | FSD 目的地行为 恒 true |
| DasUtils::startFsdFromParkEnabled()（GUI FILE 47042240 / VAPI FILE 7968896） | DAS 驻车启动 恒 true |
| DasUtils::hasFullSelfDriving()（GUI FILE 47040880 / VAPI FILE 7967536） | DAS 全自动驾驶 恒 true |
| DasUtils::fullSelfDrivingEnabled()（GUI FILE 47041008 / VAPI FILE 7967664） | DAS 全自动驾驶启用 恒 true |

## 涉及文件与服务

- 文件：`/usr/tesla/UI/lib/libQtCarGUI.so.1.0.0`（副本 `/var/car-menu/libGUI.patch`）、`/usr/tesla/UI/lib/libQtCarVAPI.so.1.0.0`（副本 `/var/car-menu/libVAPI.patch`）
- 服务：`sv restart qtcar` / `sv restart qtcar-vehicle`

## 安装（实车，root）

```bash
export PATH=/bin:/usr/bin:/sbin:/usr/sbin:/usr/local/bin
# 1) 若副本不存在先复制：cp -f <原库> <副本> && chmod 644 <副本>
# 2) 按 patches.txt 逐条执行 dd（每条带 od 校验）
# 3) 挂载：umount -l <原路径>; mount --bind <副本> <原路径>;
#          mount -o remount,bind,exec,nosuid,nodev <原路径>
# 4) 重启：sv restart qtcar && sv restart qtcar-vehicle
```

## 校验（安装后）

```bash
# GUI hasFSDControl（63995552）
od -An -tx1 -j 63995552 -N 8 /var/car-menu/libGUI.patch | tr -d ' \n'; echo   # 期望 b001c39090
# VAPI hasFSDControl（7693984）
od -An -tx1 -j 7693984 -N 8 /var/car-menu/libVAPI.patch | tr -d ' \n'; echo   # 期望 b001c39090
# 其余同 patches.txt 每条后的 od 期望
```

## 回退

```bash
umount /usr/tesla/UI/lib/libQtCarGUI.so.1.0.0 && umount /usr/tesla/UI/lib/libQtCarVAPI.so.1.0.0
sv restart qtcar && sv restart qtcar-vehicle
```

## 说明

- 只改 `/var/car-menu/*.patch` 副本 + bind，不动 `/usr` 原件；重启/断电后挂载消失。
- 完整逐条命令见 `patches.txt`（每项带原字节 od 校验与 dd 写入）。
