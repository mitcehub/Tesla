# 剧场 / 全档视频 / 剧场全屏 / 个性喇叭

适用固件：Tesla INFOZ 2026.26.200.11（x86_64）

## 作用

放开剧场可点与全档位视频播放、剧场左上角全屏按钮（挡内）、以及个性喇叭 Boombox 的挡位/通话限制。

## 改动项

| 函数 / 位置 | 作用 |
|---|---|
| TheaterManager::theaterAllowed(int) / VideoManager::allowVideoPlaybackInAllGears() 恒 true | 剧场应用可点，任何挡位都能播放视频。 |
| VehicleUtils::fullscreenAppsInGearAllowed() 恒 true | 挡内（D/R/N）也允许剧场进入全屏，左上角出现全屏/还原按钮；其余限制（双闪、通话、语音、紧急呼叫、供电恢复）保持原样。 |
| 个性喇叭 Boombox 9 处 | 去掉 Boombox 的挡位/通话限制：5 处立即数改 1、2 处恒 0、1 处跳转改 jmp、1 处改调 `boomboxAllowed()`。 |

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
# 剧场可点 + 全档播放（47288112 / 53530928）
od -An -tx1 -j 47288112 -N 14 /var/car-menu/libGUI.patch | tr -d ' \n'; echo
# 期望：b001c39090909090909090909090
od -An -tx1 -j 53530928 -N 6 /var/car-menu/libGUI.patch | tr -d ' \n'; echo
# 期望：b801000000c3

# 剧场全屏（63853440）
od -An -tx1 -j 63853440 -N 16 /var/car-menu/libGUI.patch | tr -d ' \n'; echo
# 期望：b001c390909090...
```

## 回退
```bash
umount /usr/tesla/UI/lib/libQtCarGUI.so.1.0.0 && sv restart qtcar
# 或用原始库重新生成 libGUI.patch（不要逐处手写回原字节）
```

## 说明

- 只改 `/var/car-menu/*.patch` 副本 + bind，不动 `/usr` 原件；重启/断电后挂载消失。
- 完整逐条命令见 `patches.txt`（每项带原字节 od 校验与 dd 写入）。
