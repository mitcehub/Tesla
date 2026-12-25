# 智能召唤距离限值 / 配置变化不自动重启

适用固件：Tesla INFOZ 2026.26.200.11（x86_64）

## 作用

智能召唤 Travel/Proximity 距离限值固定 1000m；配置变化后不自动重启 GUI。

## 改动项

| 函数 / 位置 | 作用 |
|---|---|
| SelfparkManager::readDasSmartSummonMessage() 固定 1000m | 解 Type14 时把 `+0x18`/`+0x1C` 两个 float 写成 1000.0f，下游 Travel/Proximity 限值全变 1000；原因字段原样透传。 |
| 配置变化后不自动重启（libQtCarUtils） | 配置变化触发器的调用点改成立即数 1，避免改配置导致 QtCar 进程重启丢状态。 |

## 涉及文件与服务

- 文件：`libQtCarGUI.so.1.0.0`（副本 `libGUI.patch`） + `libQtCarUtils.so.1.0.0`（副本 `libUtils.patch`）
- 服务：`sv restart qtcar`；Utils 还需 `sv restart qtcar-vehicle`

## 安装（实车，root）

```bash
export PATH=/bin:/usr/bin:/sbin:/usr/sbin:/usr/local/bin
# 1) 若副本不存在先复制：cp -f <原库> <副本> && chmod 644 <副本>
# 2) 按 patches.txt 逐条执行 dd（每条带 od 校验）
# 3) 挂载：umount /<原路径>; mount --bind <副本> <原路径>;
#          mount -o remount,bind,exec,nosuid,nodev <原路径>
# 4) 重启：`sv restart qtcar`；Utils 还需 `sv restart qtcar-vehicle`
```

## 校验（安装后）
```bash
od -An -tx1 -j 47460321 -N 18 /var/car-menu/libGUI.patch | tr -d ' \n'; echo
# 期望：c7431800007a449090909090909090909090
od -An -tx1 -j 47460353 -N 18 /var/car-menu/libGUI.patch | tr -d ' \n'; echo
# 期望：c7431c00007a449090909090909090909090
od -An -tx1 -j 4706215 -N 5 /var/car-menu/libUtils.patch | tr -d ' \n'; echo
# 期望：b801000000
```

## 回退
```bash
umount /usr/tesla/UI/lib/libQtCarGUI.so.1.0.0 && umount /usr/tesla/UI/lib/libQtCarUtils.so.1.0.0
sv restart qtcar && sv restart qtcar-vehicle
```

## 说明

- 只改 `/var/car-menu/*.patch` 副本 + bind，不动 `/usr` 原件；重启/断电后挂载消失。
- 完整逐条命令见 `patches.txt`（每项带原字节 od 校验与 dd 写入）。
