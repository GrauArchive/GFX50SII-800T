# GFX50S II · 800T 红色光晕

**R23 RC1　|　GFX50S II v2.12　|　离线升级工具与算法测试**

R23 把 800T 强档的红晕从灯边向外扩散。拍夜景时，可以看看白色灯箱两侧的暗墙，以及大招牌旁的小灯。弱、中、关沿用上一版效果。REALA ACE、FORTE CHROME 与 CineStill 800T 保持独立。

**电脑验证已完成，R23 真机试拍结果待确认。** 这是非官方实验项目，未做实物胶片标定。请先看[本轮改动和测试边界](CHANGELOG.md)与[材料来源](PROVENANCE.md)。

## 先选用途

- **想直接试机**　请看[附件与安装说明](../docs/INSTALL.md)。从 Releases 下载指定的 R23 RC1 试机 ZIP 即可，无需旧包。本目录的命令只供开发验证。

- **想看算法或复测**　不需要相机或固件。可直接使用下方的合成测试。
- **已经持有指定旧包**　支持 R19S、R20、R21 和 R22。工具按文件内容识别版本，可在本地生成与本轮验收一致的三文件 ZIP。
- **只有原厂 DAT**　可用于[Mac 仿真](../mac-emulator/README.md)。本目录的重建工具不支持从 DAT 生成试机包。

## 在电脑上核对

以下命令请在仓库的 `r23/` 子目录运行。第一项只需 Python 3.9 或更高版本，检查包内摘要、错误输入和增量布局。

```sh
python3 -IB tests/test_update.py
```

以下是可选的独立测试。前两项需要 macOS 或 Linux 与 C11 编译器。第三项要用匹配的 Clang，第四项要有 Unicorn 2.1.4 的 Python 绑定。

```sh
python3 -IB tests/test_budget.py
python3 -IB tests/test_vectors.py
python3 -IB tests/verify_kernel.py
python3 -IB tests/test_arm.py
```

本目录带有 24 组可重新生成的合成用例。完整相机仿真和实拍照片回放的统计见 [tests/results.json](tests/results.json)，照片和私有测试会话未随附，另有 [Mac 模拟器适配源码](../mac-emulator/README.md)。

## 由指定旧版生成 R23

请使用有权使用的旧版副本。把同一旧包的 `FFINIT.BIN` 与 `FFBOOT.BIN` 放到电脑上的一个空文件夹。保留旧包原件。若一起放入 `FFMOD.CFG`，只接受该版原始默认配置。升级工具不会迁移你的自定义设置。

在仓库的 `r23/` 子目录执行，把路径换成本地输入文件夹。请勿使用相机、存储卡或磁盘设备作为工作目录或输入。

```sh
python3 -IB upgrade.py "/path/to/local/R22" --check
python3 -IB upgrade.py "/path/to/local/R22"
```

第一条只在内存中检查。第二条在当前目录新建 `GFX50SII-2.12-R23-800T-RC1.zip`，拒绝覆盖同名文件。工具在本机运行，不联网、不自动写卡。输入不匹配、校验失败或缺文件时请停止。

输出 ZIP 的 SHA-256 应为

```text
cc7dc8d13b5ce8aa595e994d3461afb90dbc6b92d3e5eacf9790ce2cdc463392
```

| 文件 | 字节 | SHA-256 前 12 位 |
| --- | ---: | --- |
| FFINIT.BIN | 43,112 | 065879ba0e6a |
| FFBOOT.BIN | 230,400 | c0dcce845067 |
| FFMOD.CFG | 258 | bbfc65b4f327 |

## 使用和观察

选择 **胶片模拟 → CineStill 800T**，再进入 **拍摄设置第 2 页 → 800T 红色光晕** 选择弱、中或强。光晕重启默认关，构图线和遮幅也默认关。内置 800T 无需另放替换 FC 的 LUT。

验证范围为单张、L 4∶3、8256 × 6192 的 JPEG 主图。固定机位、白平衡、曝光和焦点，选有白色发光字和暗背景的场景，在一次开机内拍 **强 → 关 → 强**。在电脑上对比同一位置的原尺寸 JPEG。取景画面、RAF、缩略图及 EXIF 不适合判断红晕是否生效。光源过暗、反差低、极小或密集时，部分亮点可能看不到红晕。

R23 的实体机启动、写入延迟、长期稳定性与异常断电恢复仍待验证。原厂设置保存路径仍可运行，无法保证机身设置不变或拔卡恢复。请保留备份，勿用于重要拍摄。若出现卡顿、报错或文件异常，请停止试验，勿在存储卡写入时拔卡。可用[试拍反馈模板](.github/ISSUE_TEMPLATE/feedback.md)记录结果。
