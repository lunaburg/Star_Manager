# Sakuraba Bit/LZMA 前缀重建与批量打包

适用于 2026-11-18 第八期移植头发案例及经独立结构验证符合相同条件的文件。原始证据、逐文件哈希和验证结果见 [项目解密记录](../../../docs/unity3d-decryption-notes.md)。本参考保留可复用步骤，不依赖临时产物目录或当次恢复脚本仍然存在。

## 选择该重建路径的条件

本例恢复的是被改写的压缩前缀，没有取得 Bit 密钥，也没有目标文件的完整正常原件可作逐字节比较。确认以下组合后再尝试；任一条件不成立，应重新分类，不能只按作者或标记套用：

| 项目 | 已验证特征 |
| --- | --- |
| Bundle | UnityFS 6，Unity `2018.2.21f1` |
| 节点 | 一个 SerializedFile 和一个 `.resS` |
| 数据块 | 单 LZMA 块，属性 `5d 00 00 08 00` |
| 标记 | 原文件物理偏移 `144..159` 为 `455a975ae1cab99356b210fc7c4c6c59` |
| 长度 | 物理长度比 UnityFS 声明长度多 56 字节 |
| 多余尾部 | 最末 40 字节与紧邻它的前 40 字节完全相同 |
| 受保护区间 | 删除 16 字节标记后的规范化坐标 `160..287`，共 128 字节 |

删除标记和重复尾部只能恢复布局，不能单独恢复压缩流。必须保留原件并验证尾部相等，不能因为长度多 56 就盲删。

## 重建压缩字节

1. 在副本上删除物理区间 `[144, 160)`，再核对末尾重复 40 字节并去除多出的那一份。确认规范化长度等于声明长度。之后所有 `160..287` 均指规范化坐标；不要混用原文件偏移。

2. 解析 UnityFS 头、block-info 和节点目录，核对压缩块及解压后节点范围。可复用 `apps/scripts/decrypt_unity3d.py` 中的头/目录解析函数；其 `decompress_payload` 不支持 LZMA1，数据块需要另用 Python `lzma`。本例是 RAW LZMA1：

   ```python
   filters = [{
       "id": lzma.FILTER_LZMA1,
       "dict_size": 524288,
       "lc": 3,
       "lp": 0,
       "pb": 2,
   }]
   decoder = lzma.LZMADecompressor(format=lzma.FORMAT_RAW, filters=filters)
   ```

   5 字节属性属于块前缀，传入 RAW 解码器时应跳过；压缩流起点必须从目录解析，不能把规范化偏移 160 当成流起点。

3. 从压缩流起点仅输入保护区间之前的字节，记录解码器实际输出的可靠前缀；不要输入受保护字节后再把输出当成已知明文。前 8 字节为 SerializedFile 的大端 `metadata_size` 和 `file_size`。本例 scfy Mesh 得到 12 字节，可完整读出格式 17；wyly/yysy Mesh 只有 11 字节，格式 17 应记为同版本参考提出的候选；tex 得到 18–21 字节。不得把候选描述成完整观测值。

4. 本 profile 的 SerializedFile 数据起点候选为 `max(4096, align16(metadata_size + 20))`，其中 `align16(n) = (n + 15) & ~15`。小 tex 必须保留最低 4096；单独对齐元数据末尾会得到错误起点。候选还须通过后续节点大小、元数据和对象范围验证，不能推广成所有 Unity 版本的公式。

5. 按技能入口的 GUID → 实际 manifest 作者顺序寻找可读参考，要求相同 Unity revision 和可比的初始内嵌 TypeTree。Mesh 本例使用公共 MonoScript（classID 115）前缀，tex 使用公共 Texture2D（classID 28）前缀。已验证参考为 `[sakuraba]白天鹅之梦23-12-S02_hair.zipmod`，GUID `23-12-S02_hair`；其中 Mesh 成员为 `abdata/chara/sakuraba/sakuraba_23-12-S02_hair_mesh.unity3d`，SHA-256 为 `191ac88ed42da9489cabb4dda21787d0a44552866fb460b618044aaa54eca794`，tex 参考来自同包相应 `*_hair_tex.unity3d`。实际使用时仍要检查参考字节，名称相同不代表内容相同。

6. 取参考 SerializedFile 足够长的初始元数据前缀（本例使用前 16 KiB），用目标可靠字段及格式/数据起点候选替换其头字段，再枚举有界的 TypeTree 数候选。本例范围为 `1..48`，scfy Mesh 唯一有效值为 17；该枚举范围和结果都不是通用常数。每个候选必须与目标可靠解出的全部前缀字节一致。

7. 用相同 RAW LZMA1 参数重编码候选前缀，带回属性字节后，先要求规范化偏移 160 之前的压缩字节与目标未保护前段完全一致。再仅取候选压缩字节替换规范化 `[160, 288)`；其他规范化字节逐字节保留。参考只供应公共元数据前缀，不能复制参考的对象表、Mesh 或纹理，也不能零填补未知区间。

8. 用目标保留的压缩流其余部分完成整块解压与下述验证。对多个参考产生的相同输出按 SHA-256 去重，只接受一个唯一有效输出；没有有效候选或出现多个不同的有效输出时，保留失败/歧义状态并停止该重建路径。失败仅说明当前 profile 未建立，不能推断该资源绝不可能恢复。

## 接受候选的验证门槛

- LZMA 解压长度等于块声明值，解码器到达 `eof`，`unused_data` 为空。元数据长度/结束位置、对象数据区间、节点边界均自洽。
- UnityPy 严格读取每个对象（`obj.read(check_read=True)`），对象数大于零；解码全部 Texture2D 图像；读取 Mesh 顶点/索引，检查坐标有限、索引不越界。
- 全部本地 PPtr 可解析，Renderer 的 Mesh、骨骼、材质引用类型正确，Transform 的父/子引用双向一致。外部引用需结合配套资源检查，不能把跨包引用误记成本地悬空引用。
- 用独立 AssetStudio helper 重新打开，比较对象总数和完整 PathID 集合。本例 Build Target 为 19（Windows64），还要核对 Unity revision、容器及 CSV 引用。
- 对规范化输入与输出做区间差异校验，仅允许 `[160, 288)` 的替换；记录原件与输出哈希，交付前复验原件未变。

独立解析入口与参数约定见 [AssetStudio helper 文档](../../../docs/assetstudio-helper.md)，现有命令为：

```powershell
apps/tools/assetstudio-helper/bin/Release/net8.0/StarManager.AssetStudioHelper.exe list --input <恢复文件>
```

本例 scfy/wyly/yysy 的 mesh + tex 共 6 文件、350 对象、12 张纹理通过上述静态验证；3 个 Mesh 顶点数分别为 25,808 / 34,048 / 24,344。它们可作该案例的复核值，不能作为未知资源的通过条件。未执行 Bit 插件，未进行游戏内 prefab 实例化。

## 批量打包与交付

1. 递归清点所有散装 `.unity3d`，同时检查配套 zipmod 的实际 manifest 和 CSV，逐文件标记恢复、跳过或失败。读取 CSV 时使用 CSV 解析器并识别真实的 `ID`、`MainAB` 表头；本例表头前有三行元数据，gift CSV 还有额外空单元格和回车，不能用固定列数或简单字符串切分。

2. 将 `MainAB`、`TexAB`、`ThumbAB` 统一到包内原有 `abdata/` 路径。检查 `MainData` 对应的容器/prefab 对象名、`TexD`/`TexC` 对应的真实纹理容器名，以及提供了 `ThumbTex` 时对应的纹理。结构说明见 [标准 zipmod 记录](../../../docs/mod_manage/standard_mod_structure_record.md)。

3. 从每个对应原 zipmod 创建独立 `.recovered.zipmod`。用恢复字节替换对应成员，包内仍用原资源文件名，不能把散装输出的 `.decrypted` 后缀带入 CSV 引用。保留原 manifest、GUID、CSV 和无关成员的解压后字节，禁止重复 ZIP 成员名；不要混入目录内无关注册表或安装解码插件。

4. 回读生成包，校验 ZIP CRC、恢复资源 SHA-256、保留成员字节及全部 CSV 引用。缺失 MainAB/TexAB 时不能宣称包完整；仅缺缩略图时可交付明确注明缺失的包，保留原 ThumbAB/ThumbTex 并报告，不能编造原缩略图或拿其他纹理替代。

5. 本例三个原包都缺 `*_hair_thumb.unity3d`，故保留原字段并报告缺失。额外散装 `ao_head_00.csv`、`fo_top_00.csv` 指向未提供的 `sakuraba_wyly.unity3d` 服装/头部资源，不属于四个配套头发包，不应混入。gift 文件未恢复时不生成其“恢复包”。

6. 交付报告保留每文件输入/输出哈希、参考来源、验证结果和失败原因，每包列出资源映射与缺失项，并给出准确总数。本例为 7 个输入恢复 6 个、生成 3 个包；应明确缩略图缺失和 UFES 未解决。静态可读及打包校验通过不等于游戏运行已验证。

## UFES2022 的未解决边界

`sakuraba_gifthair1.unity3d` 属于另一种包裹：头为 ASCII `UFES2022`，大小 8,227,128，SHA-256 为 `c35ea0251d2c14aad52acdd0c9819bc4d56f9f79583d84781c7ae9ccbd70fae5`。偏移 8 的大端 uint64 值为 272，但语义未知，不能据此声称是 RSA/AES 参数或头长度。没有明文 UnityFS/CAB/Unity 版本、Bit 标记或已知 LZMA 属性；UnityPy 返回零对象是解析失败，不能当成合法空包。

配套 manifest 的实际作者是 **SPMod**，GUID 为 `sakuraba_gifthair1`；不能因文件名或目录名含 Sakuraba 而只查 sakuraba。此次无同 GUID/provider 路径；100 个存在的 SPMod 包中 212 个 Unity3D 均为标准 UnityFS，未找到精确资源对照。同作者正常文件可以帮助比较，但不足以解开该包裹。

对已检查插件和 BepInEx 目录未找到 UFES 字符串、一次精确公开检索未找到有效解码器，都只是搜索结果，不能证明混淆或打包的 Bit 插件不支持它。继续处理需要相应 UFES 加载器/解码器及所需配置/材料，或目标的精确正常原件。保持原始字节和未解决状态，不套用 Bit 前缀、不把原文件改名充当恢复结果、不输出假恢复 zipmod；运行未知加载器应遵守技能入口的隔离要求。
