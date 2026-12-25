# 副驾出风关闭 / 欢迎动画

适用固件：Tesla INFOZ 2026.26.200.11（x86_64）

## 作用

放开副驾出风关闭能力与车辆欢迎动画播放。

## 改动项

| 函数 / 位置 | 作用 |
|---|---|
| VehicleUtils::supportsVentShutoff() 恒 true | 副驾出风关闭能力恒可用。 |
| VehicleUtils::supportsVehicleIntro() 恒 true | 欢迎动画恒可播放。 |

## 涉及文件与服务

- 文件：`/usr/tesla/UI/lib/libQtCarGUI.so.1.0.0`（副本 `/var/car-menu/libGUI.patch`）
- 服务：`sv restart qtcar`

## 安装（实车，root）

```bash
export PATH=/bin:/usr/bin:/sbin:/usr/sbin:/usr/local/bin
# 1) 若副本不存在先复制：cp -f <原库> <副本> && chmod 644 <副本>
# 2) 按 patches.txt 逐条执行 dd（每条带 od 校验）
# 3) 挂载：umount /<原路径>; mount --bind <副本> <原路径>;
#          mount -o remount,bind,exec,nosuid,nodev <原路径>
# 4) 重启：`sv restart qtcar`
```

## 校验（安装后）
```bash
od -An -tx1 -j 63942000 -N 5 /var/car-menu/libGUI.patch | tr -d ' \n'; echo
# 期望：b001c39090
od -An -tx1 -j 63839056 -N 4 /var/car-menu/libGUI.patch | tr -d ' \n'; echo
# 期望：b001c390
```

## 回退
```bash
umount /usr/tesla/UI/lib/libQtCarGUI.so.1.0.0 && sv restart qtcar
```

## 说明

- 只改 `/var/car-menu/*.patch` 副本 + bind，不动 `/usr` 原件；重启/断电后挂载消失。
- 完整逐条命令见 `patches.txt`（每项带原字节 od 校验与 dd 写入）。
