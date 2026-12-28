# tools/ — 补丁脚本

## patch_ios_bundle.py

从**原版** `main.jsbundle` 一键复现全部补丁，输出补丁后的 bundle。

```bash
python3 tools/patch_ios_bundle.py <原版bundle> <输出bundle>
```

无第三方依赖（只用 `hashlib`）。脚本会：

1. 校验源文件大小 = 130,755,079 字节、末尾 20 字节 SHA1 正确
2. 把 4 个函数整体替换为 `LoadConstTrue; Ret` + `Unreachable` 填充
3. 把 5 处 `JmpFalse` 改成 `Jmp` + `Unreachable`（保持 3 字节长度与全部跳转目标）
4. 重算末尾 20 字节 SHA1
5. 打印每处补丁的偏移与新旧字节、输出 md5

输出示例：

```
capableShowingWebcam           @0x03b88a38  101B  old=6c 04 01 29 ...
shouldShowVehicleCameraRow     @0x03d78936   77B  old=6c 03 01 37 ...
...
VehicleChargingBalanceRow          @0x03d2d581  92 71 40 -> 8e 71 00
...
wrote main.jsbundle.patched 130755079 md5 4306efc42e047554a87ccfbd95469e93
```

## 打完补丁后

```bash
# 1. 替换进解压后的 IPA 目录
cp main.jsbundle.patched Payload/TeslaV4Unreal.app/main.jsbundle

# 2. ad-hoc 重签（自动更新 CodeResources 里的 main.jsbundle 哈希）
codesign -f -s - --entitlements entitlements-original.plist --generate-entitlement-der Payload/TeslaV4Unreal.app

# 3. 重新打包
zip -q -r Tesla-4.63.5-LiveCam.ipa Payload iTunesMetadata.plist META-INF

# 4. 校验
unzip -tq Tesla-4.63.5-LiveCam.ipa
unzip -p Tesla-4.63.5-LiveCam.ipa Payload/TeslaV4Unreal.app/main.jsbundle | md5
```

## 复核 / 重新定位偏移（需要 hermes-dec）

```bash
pip install hermes-dec==0.1.8
```

```python
from hermes_dec.parsers.hbc_file_parser import HBCReader
from hermes_dec.disassembly.hbc_disassembler import disassemble_function
r = HBCReader()
f = open('main.jsbundle','rb')   # 保持文件句柄打开，反汇编器会 seek
r.read_whole_file(f)
disassemble_function(r, 101747, r.function_headers[101747])
```

函数头信息：`r.function_headers[fid].offset` / `.bytecodeSizeInBytes` / `.paramCount`，函数名在 `r.strings[fh.functionName]`。

用 `hermes_dec.decompilation.hbc_decompiler` 可以反编译出伪 JS，便于理解门控逻辑。

详细偏移表与适配方法见 [../docs/technical.md](../docs/technical.md)。
