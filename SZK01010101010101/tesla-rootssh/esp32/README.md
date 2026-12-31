# ESP32-S3 LVM gadget（300.12 诊断 · AMD / Atom 双芯片）

一块 ESP32-S3 当 **USB 大容量存储设备**，把 300.12 LVM 触发链的 128 MiB 虚拟盘放在 RAM 里喂给车机，同时用 Wi-Fi 把车机发出的每一次 SCSI 读/写记录出来。

它的用处是**回答「车机到底卡在哪一段」**——纯 U 盘方案只能看 LBA 131329 那一个字节（命中/没命中），gadget 能看到 udev 有没有读 LBA 1（`LABELONE`）、有没有读 MDA（`read_mda`），以及加载器有没有回写 `'L'`（`ran`）。

固件基于 [Kaiser-DMr/esp32-lvm-gadget-static-analysis](https://github.com/Kaiser-DMr/esp32-lvm-gadget-static-analysis)（CC BY-NC-SA 4.0），本仓库的改动是：

- **blob 改成按芯片两份**：社区 sketch 的 `#include "usb_blob_cmd.h"` 写死 AMD blob（`2c04da17…`），包里那份「atom 版」`.ino` 与 AMD 版逐字节相同、并没有用到 Atom 的 blob。这里改为 `usb_blob_amd.h` / `usb_blob_atom.h` 两份由 `lvm_usb.py --emit-esp32-headers` 生成，sketch 顶部一行 `#define G_CHIP_ATOM 1/0` 切换。
- **遥测加了命中判据**：`ran` / `ran_marker`（LBA 131329 首字节，`'L'` = 加载器跑过 = 越界写命中）。社区的 `/marker` 读的是 LBA 131072（脚本被加载器改写过），不是这条判据。
- `/` 的 JSON 多 `chip` / `img` 字段（`atom`→`B_6a040`，`amd`→`B_66030`）。

## 目录

```
esp32/lvm_gadget/
├── lvm_gadget.ino       Arduino sketch（USB MSC + Wi-Fi AP + HTTP 遥测）
├── usb_blob_amd.h       AMD   blob 头（sha 2c04da17…，与 lvm/B_66030_blob.bin 同）
└── usb_blob_atom.h      Atom  blob 头（sha 5ea143f9…，= 社区 B_6a040_atom_blob.bin）
```

两份头文件**不要手改**，改 `lvm_usb.py`（`PE_ATOM` / `retune_blob`）后重新生成：

```sh
cd mac && python3 lvm_usb.py --emit-esp32-headers ../esp32/lvm_gadget
```

`tests/test_lvm_chip.py` 会校验仓库里的头文件与生成结果一致（过期就报错）。

## 烧录

Arduino IDE，核心 `esp32 by Espressif Systems` 3.x：

| 选项 | 值 |
|---|---|
| Board | ESP32S3 Dev Module |
| Flash Size | 16MB (128Mb) |
| PSRAM | OPI PSRAM |
| USB Mode | **USB-OTG (TinyUSB)** |
| USB CDC On Boot | **Disabled** |
| USB MSC On Boot | **Disabled** |
| USB DFU On Boot | **Disabled** |

`USB MSC On Boot` 必须关：核心会自建一个 FirmwareMSC 的 FAT 盘，和 sketch 自己的 `USBMSC` 冲突。板子选 Waveshare ESP32-S3-RS485-CAN（ESP32-S3R8 / 16MB / 8MB OPI PSRAM）实测可行；其它 S3R8 + USB-C 原生口 + 8MB PSRAM 的板子同理。

进不了下载模式：按住 BOOT → 点一下 RESET → 松开 BOOT，再点上传。

## 用

1. 选芯片：打开 `lvm_gadget.ino`，`#define G_CHIP_ATOM 1` 是 Atom（Intel MCU2，默认），换 AMD 车机改成 `0`。
2. 编译烧录后拔下，插到车机 USB-C 口（板子吃这个口的 5V）。
3. 手机/电脑连 Wi-Fi：**`lvm-gadget`** / **`lvmtest123`**，网关 `192.168.4.1`。
4. `curl -s http://192.168.4.1/` 看遥测。

```sh
curl -s http://192.168.4.1/          # 汇总 JSON
curl -s http://192.168.4.1/events    # 逐条 R/W/S 事件（160 条环形）
curl -s http://192.168.4.1/reset     # 清计数与事件环
```

拿到 root 之后（`ran=true`）也可以当命令通道：`/cmd?x=<cmd>` 写命令（`g_cmd_id` 回显），`/out` 取输出（`STATUS=done/pending`），`/ui` 是自带的小网页 shell。命令由车机侧 1777 字节的 agent 脚本执行（LBA 131200 命令扇区 → 131264 输出 → 131327 状态）。

## 遥测判读

`GET /` 返回：

```json
{"img":"B_6a040","chip":"atom","reads":90,"writes":1,"read_sector0":true,
 "read_label":true,"read_mda":true,"read_other":true,"startstop":false,
 "ran":true,"ran_marker":76,"first_read_lba":0,"cmd_id":0,"out_len":0}
```

| 观测 | 含义 | 该干什么 |
|---|---|---|
| `reads == 0` | 车机没发过任何 SCSI 读 | ① 枚举失败：换口/换线/车机没醒/供电不足 |
| `read_sector0=false` | 只做了 INQUIRY/READ CAPACITY，没读数据扇区 | udev 没对这个块设备起 `pvscan` |
| `read_sector0=true`、`read_label=false` | 读了 LBA 0 没读 LBA 1 | `blkid` 没认出 `LVM2_member`（blob 头写坏了？） |
| `read_label=true`、`read_mda=false` | 认出 PV 了但没读 MDA | `69-dm-lvm.rules` 的 `pvscan` 没跑（规则被删 / 不是 300.12） |
| `read_mda=true`、`ran=false` | `pvscan` 解析了恶意元数据，**exploit 没打中** | 换芯片（`G_CHIP_ATOM`）或换 pe 候选（见下） |
| `ran=true`（`ran_marker=76`=`'L'`） | 越界写命中 `cmd->filter`，LBA0 加载器已执行 | 成功。接下来是 LBA 131072 的 agent 在跑 |
| `ran=false` 但 `writes>0` 且事件里有 `W lba=131329` | 该地址被写过但不是 `'L'` | 看 `/events` 的 `off/len` 确认是不是加载器 |

`read_mda=true` + `ran=false` 是「芯片/偏移不匹配」的铁证，此时该看的不再是盘，而是 **pe 调参**：`pe49 = F − 0x230` 顺着 `cmd->filter` 偏移扫（社区 44 个候选在 Atom 上全不中，说明 Atom 的 `F` 不在这条线上），或者拿 Atom 的 `/usr/sbin/lvm` 在 QEMU 里量偏移。**其它失败形态（`reads=0`、`read_label=false`）跟芯片无关，别急着调 blob。**

`read_mda=true` 时的 `events` 里能看到 `R lba=8 len=…`、`R lba=20 …` 这类解析轨迹；`read_other=true` 说明读过了 10752 字节（进了脚本区）。

## 和 U 盘方案的关系

| | U 盘 `lvm_usb.py` | ESP32 gadget |
|---|---|---|
| 载体 | 真 U 盘，整盘 128 MiB 镜像 | ESP32-S3 的 RAM 虚拟盘 |
| 芯片切换 | `--chip amd|atom`（生成时选） | `G_CHIP_ATOM`（编译时选） |
| 车机回写 | LBA 131329 = `'L'`（`--inspect` 的 `ran` 字段 / `LvmDisk.Inspect` 的提示） | `ran` / `ran_marker` 实时遥测 |
| 诊断粒度 | 命中 / 没命中 | 枚举 → label → mda → 命中，逐段 |
| 拿到 root 后 | 走 revwatch 反连（`REV_HOSTS`） | `/cmd` 命令通道（不必先通 SSH） |

两者 blob 完全相同（`usb_blob_atom.h` 与 `blob_for_chip("atom")` 逐字节一致），可以互相验证：gadget 上 `read_mda=true, ran=false` 说明 U 盘那份 Atom 镜像也不会有反应；反过来 U 盘插完读出 `ran=true` 说明 gadget 的 Atom blob 对。

## 注意

- 只有一个 USB-C 口：插着车机时没法用串口看日志，遥测全靠 Wi-Fi。
- Wi-Fi 发射峰值电流可能让板子从车机 5V 掉电重启；要稳就把板子改成外部 7–36V 端子供电（共地）。
- 插拔重枚举会再触发一次 udev `pvscan`，若加载器已跑过，可能拉起第二个 agent 实例（共享同一命令信箱，同一命令会被执行两次）。
- 固件里没有鉴权（AP 口令固定、HTTP 明文）；测试完把板子断电即可，状态全在 RAM 里。
