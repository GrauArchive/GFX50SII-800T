# 文件来源与使用范围

本目录收录 800T 光晕算法和特定版本的本地升级工具。它没有附带原厂 DAT、完整启动文件、原厂菜单或色彩表、机身存储镜像、私人照片、实机写卡记录与全机仿真快照。

- `src/sparse.c` 与 `src/gate19.c` 提供 ARM 光晕函数及适用条件。`src/oracle.c` 为电脑端标量参考实现。
- `format/halation.hex` 仅含该函数的 10,852 字节 ARM 编译输出。编译顺序、选项与 ELF 检查见 [tests/verify_kernel.py](tests/verify_kernel.py)。本轮使用 Apple Clang 21.0.0（clang-2100.5.3.3）。其他编译器可能无法逐字节复现。
- `format/lz4.csv` 存放 3,823 组压缩布局参数。工具复用已核对旧包的共同前段，从旧包读取其他必要内容。新函数入口为 0x00892400，升级工具同步校验并调整 0x008920C8 的调用指令。
- [tests/vectors.json](tests/vectors.json) 只列可生成的测试图参数和摘要，[tests/results.json](tests/results.json) 保留本轮测试统计。校验表用于检查文件一致性，不提供发布者身份认证。

### 公开发布前

机主尚未决定对外发布或仓库许可。发布前请逐项确认代码、旧包与相关材料的使用范围和署名要求。前期项目资料列有 [富士 GFX50S II 固件页面](https://www.fujifilm-x.com/global/support/download/firmware/cameras/gfx50s-ii/)、[FujiMod 参考版本](https://github.com/justjake/fujimod/tree/ceeedba2bed2489fcaef7bc3927ed3ede88869a0) 和 [GFX100S 固件项目](https://github.com/xlxsui/gfx100s-firmware)。请按实际使用的版本核对。本候选包未代替权利人授予许可。

机型及风格名称仅作兼容性说明。本项目未获品牌背书。光晕以夜景观感为目标，未获实体胶片色彩或光学行为认证。
