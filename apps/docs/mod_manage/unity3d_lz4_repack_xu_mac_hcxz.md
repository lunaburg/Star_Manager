# `[xu]_[Mac]hcxz` Unity3D LZ4 重打包记录

## 问题背景

输入模组为 `E:\[xu]_[Mac]hcxz.zipmod`。用户要求检查其中 Unity3D 的压缩方式；如果不是 LZ4，则按 LZ4 重压缩并重新打包，对比前后文件大小。

## 根因与判定

- zipmod 内只有一个 `abdata/chara/xu/[Mac]hcxz.unity3d`。
- 该文件是 UnityFS format 6、Unity `2018.2.21f1`，数据块 flags 为 `64`，低六位为 `0`，表示 Bundle 数据块未压缩（`none`）。
- zipmod 外层所有成员原本均为 ZIP Store；这与 UnityFS 内层 Bundle block compression 是两个独立层次。

## 解决方案

新增 `apps/scripts/repack_unity3d_lz4.py`。脚本只重写 UnityFS 外层 block layout：先解压原数据块，再按 128 KiB 分块使用 UnityPy 的 LZ4HC 压缩函数，写入 LZ4 flags，并保留 SerializedFile、资源流和目录节点的原始字节。脚本拒绝非 UnityFS format 6、加密 Bundle 和不支持的压缩类型，不覆盖输入文件。

输出文件：

- Unity3D：`apps/artifacts/xu_Mac_hcxz_lz4_test/outer_lz4.unity3d`
- zipmod：`apps/artifacts/[xu]_[Mac]hcxz_LZ4.zipmod`

## 验证结果

| 项目 | 原始 | LZ4 输出 | 变化 |
| --- | ---: | ---: | ---: |
| Unity3D | 63,334,395 B | 22,022,725 B | -41,311,670 B（-65.23%） |
| 完整 zipmod | 63,715,514 B | 22,404,276 B | -41,311,238 B（-64.84%） |

- 原 Unity3D SHA-256：`3c40c4eb0f759dbf71c22fd88ad235e417cacce905c625f0c97026e0ad8062cd`。
- 输出 Unity3D SHA-256：`8fd89bcbd44c1fcfcb06e173a5be30397d2bcf2c02c08773694fbb0beeb167fe`。
- 输出 zipmod SHA-256：`07bbc26f5e052ae8d648f6251e42a482f931afe080d59aa8bdb2f07bc48bef89`。
- 输出 Unity3D 检测为 `lz4`；UnityPy 可读取 1 个 AssetBundle、3892 个对象和 64 个容器项。
- 原始与输出解压后的 UnityFS payload SHA-256 均为 `4db14ada3cae3a513d3854fc7567c392ab05d16bb9f96a01a29fc69706204ece`，说明本次只改变外层压缩。
- 原始和输出 zip 均通过 `ZipFile.testzip()`；manifest、PNG、4 个 CSV 和目录项字节保持一致。

## 适用边界

该脚本适用于未加密的 UnityFS format 6 Bundle 外层压缩转换；它不解密自定义保护层，不重编码纹理，也不保证 UnityFS 以外的 UnityWeb/UnityRaw 或加密 Bundle 可处理。输出位于工作区隔离目录，原始 `E:` 文件未修改。

## `[xu]_[Mac]yjsyznsp` 重压缩失败诊断（2026-10-24）

### 问题背景

目标文件位于：

```text
E:\game\HoneySelect 2 DX - TSYMQ\mods\StandardEditionAuthor\xu\[xu]_[Mac]yjsyznsp.zipmod
```

zipmod 本身包含 7 个成员，`ZipFile.testzip()` 通过，外层成员全部为 ZIP Store；唯一的 Unity3D 成员为 `abdata/MO/[Mac]yjsyznsp.unity3d`。

### 根因

该 Unity3D 是可读取的标准 UnityFS format 6（Unity `2018.2.21f1`），数据块 flags 为 `0x40`，低六位为 `0`，即数据块未压缩。UnityFS 头部声明文件长度为 `16,976,747` 字节，但从 zipmod 读出的物理长度为 `16,976,779` 字节，多出的 32 字节位于声明范围之外；这 32 字节与文件倒数第 64 至倒数第 33 字节完全重复。数据块和唯一节点均在声明长度内，额外字节不属于任何 UnityFS 节点。

应用批量 LZMA 重压缩路径的完整性检查要求 `declared_size == len(raw)`，因此在进入压缩阶段前抛出：

```text
ValueError: UnityFS declared size does not match file size
```

这不是 UnityFS 加密、LZMA/LZ4 解码失败或对象内容损坏；UnityPy 原始读取可得到 222 个对象、1 个 AssetBundle 和 30 个容器项。

### 隔离验证

仅截断到 UnityFS 头部声明的 `16,976,747` 字节后，现有 `repack_unity3d_lzma_bytes` 成功生成 5,207,487 字节输出。输出与截断输入的逻辑 payload、目录和数据哈希签名一致，UnityPy 仍读取 222 个对象、1 个 AssetBundle 和 30 个容器项。该验证没有覆盖原始 zipmod，也没有替换游戏目录文件。

### 适用边界

本例可安全归类为“声明长度外的重复尾部”这一窄边界。修复器只能在确认尾部完全位于声明范围之外、且尾部不属于节点或外部资源引用时截断；不能把这个规则推广到任意 UnityFS 长度不一致文件。批量重压缩仍应保留源文件并在截断后验证 payload/目录签名和 UnityPy 对象表。

## 重压缩工具兼容 32 字节重复尾部（2026-11-07）

本节记录首轮实现；当前变长及叠加兼容规则见下一节。

### 问题与根因

用户再次报告 `[xu]_[Mac]yjsyzn.zipmod` 批量重压缩失败。其 `abdata/MO/[Mac]yjsyzn.unity3d` 头部声明为 **54,241,215 B**，实际为 **54,241,247 B**；声明范围外的 32 B 与前面的 32 B 完全相同。ZIP CRC 正常，UnityPy 可读取 **3,932** 个对象；按声明长度解析的数据块和目录完整。这与上文 `yjsyznsp` 属于同一窄边界，旧工具的严格长度检查阻止了可行的重压缩。

### 实现

`mod_database_assets.py` 的源 UnityFS 解析增加显式 `allow_duplicate_tail` 选项，默认关闭；只有单项/批量共用编码器和源签名计算开启。兼容条件同时要求：

- 物理长度恰好多于声明长度 32 B，且尾部等于声明范围内紧邻的 32 B。
- 声明长度足以容纳完整头部和用于比较的原始 32 B。
- 仅在声明范围内解析 block info 和 payload；所有块解压长度和所有节点范围通过校验。
- payload 块精确结束于声明文件末尾（info 在前），或结束于 block info 起点（info 在后）；目录精确消费完整 block info。

满足条件后编码器只重新压缩声明范围内的逻辑内容，不将重复尾部写入新包。编码输出和临时 ZIP 的签名验证仍使用严格模式，拒绝任何尾部；原有 ZIP CRC、源 SHA-256、防并发变更、原子替换和索引恢复流程保持有效。未知尾部、其它尾部长度、截断或结构不完整继续报错，不允许把尾部用作缺失数据。

### 验证

- `test_bulk_unity3d_repack.py` **34/34** 通过，其中新增 8 项覆盖重复尾部、两种 block info 位置、截断/未知尾部/越界节点/未消费数据拒绝、单项与批量成功及重复跳过、失败包保留和后续包继续、输出严格校验。
- 生产 SQLite 仅只读查询；使用 `verify_unity3d_duplicate_tail.py` 建立独立数据库、缩略图和真实模组副本，运行生产批量服务，未修改游戏原件。当前库中两包 id 为 **4246 / 10565**，不同于旧截图中的索引 id。

| 副本 | 原 zipmod | 重压缩后 zipmod | 结果 |
| --- | ---: | ---: | --- |
| `[xu]_[Mac]yjsyzn` | 54,245,609 B | 12,644,820 B | 成功，3,932 个对象保持一致 |
| `[xu]_[Mac]yjsyznsp` | 17,025,594 B | 5,256,302 B | 成功，222 个对象保持一致 |

两包逻辑 payload、目录、data hash 和独立 UnityPy 对象 id/type、container keys、assets 数比较一致；成员集合和非 Unity3D 内容不变，ZIP CRC 通过，外层全部为 Store。索引物品数不变、未压缩计数归零、包体大小一致、无待恢复记录；再次执行均跳过且副本 SHA-256 不变。游戏原件 SHA-256 不变。结果位于 `apps/tmp/unity3d_duplicate_tail_20261107/results.json`。

复现（`--output` 必须为 `apps/tmp` 内尚不存在的目录；id 需按当前生产库核对）：

```powershell
& 'D:\desktop_app\anaconda\envs\mm_env\python.exe' apps/scripts/verify_unity3d_duplicate_tail.py --ids 4246 10565 --output apps/tmp/unity3d_duplicate_tail_new
```

`npm run build` 通过，保留既有 lottie eval 和大 chunk 提示。未进行游戏内加载，也未重新打包或发布应用；变更仅覆盖应用共用的 LZMA 重压缩路径，独立 LZ4 实验脚本不在此次范围内。

## 变长和叠加重复尾部兼容（2026-11-07）

### 问题与根因

用户随后提供的 9 个包同样在 UnityFS 声明长度之外包含重复字节。`clydqhair`、`FXC01`、`FXC02`、`G051`、`G05`、`G06`、`G09` 各多 40 B；`F02` 多 72 B（先追加 32 B 副本，再追加 40 B 副本）；`G081` 多 80 B（连续两次追加 40 B 副本）。旧 32 B 定长条件全部拒绝。9 个 ZIP CRC 均正常，按声明长度解析 UnityFS 和 UnityPy 对象表通过。

### 当前实现与边界

源解析改用 `_has_repeated_unityfs_tail` 检查重复历史，不再限定作者或单段长度。由文件末尾向声明末尾搜索，每次只能剥离与紧邻前段逐字节相同的后缀；所有剥离段必须完整位于声明范围之外，用于比较的前段不得进入 UnityFS 头部。通过队列和已访问边界集合探索可行分段，支持不同长度及连续叠加；必须能恰好回到声明末尾，含任何无法解释字节时拒绝。

为限制异常输入的 CPU/内存成本，额外尾部最多 **64 KiB**，候选比较长度累计预算为 **16 MiB**；超过任一限制则保留原件并按现有失败协议报告。该规则只适用于可证明的后缀复制，不接受任意注释、标记、未知数据或截断文件。声明范围内的完整 block/info/node 校验、输出严格长度检查、payload/目录/data hash 一致性和 ZIP 原子提交/恢复协议继续有效。

### 回归和真实副本验证

`test_bulk_unity3d_repack.py` **37/37** 通过，包含 1/7/16/32/40/64/257/4096/65536 B、混合与叠加副本、250 个短输入与穷举结果对照、大小/比较预算边界、禁止引用头部、未知尾部/截断拒绝，以及单项/批量、失败恢复和严格输出验证。`npm run build` 和 `npm run check:python` 通过；构建保留既有 lottie eval 与大 chunk 提示。

隔离脚本 `verify_unity3d_duplicate_tail.py` 使用只读生产库定位样本，建立独立 SQLite、缩略图和游戏目录副本；生产批量服务处理结果如下（名称省略共同 `LSworkqq1753890142` 后缀）：

| 副本 | 多出字节 | 原 zipmod | 重压缩后 zipmod |
| --- | ---: | ---: | ---: |
| clydqhair | 40 | 20,540,047 B | 16,262,665 B |
| F02 | 72 | 84,796,571 B | 11,315,261 B |
| FXC01 | 40 | 66,217,472 B | 16,150,650 B |
| FXC02 | 40 | 284,912,768 B | 112,099,367 B |
| G051 | 40 | 37,895,449 B | 7,400,557 B |
| G05 | 40 | 36,247,356 B | 7,706,257 B |
| G06 | 40 | 187,972,220 B | 16,537,936 B |
| G081 | 80 | 74,107,897 B | 9,974,093 B |
| G09 | 40 | 76,338,577 B | 8,821,199 B |

原有 `yjsyzn/sp` 在本轮生产库/游戏目录中已经是压缩状态，作为正常跳过对照；32 B 输入兼容由本轮编码器及单项/批量回归覆盖。隔离脚本现允许选中项包含这些对照，并核对跳过副本内容保持一致。

最终 **9 包重压缩成功、2 包正常跳过、0 失败**，9 包合计 **869,028,357 B → 206,267,985 B**。11 个 Unity3D 的完整逻辑 payload、目录、data hash 及 UnityPy 对象 id/type、container keys、assets 数均与对应输入一致；ZIP CRC、成员集合和其它成员字节验证通过。索引物品数不变、未压缩计数归零、文件大小与磁盘一致、无待恢复记录。再次执行全部正常跳过，副本 SHA-256 不变；游戏原件 SHA-256 与本轮测试前一致。完整结果：`apps/tmp/unity3d_variable_tail_20261107_verified/results.json`。

复现（当前索引 id；输出目录必须尚不存在）：

```powershell
& 'D:\desktop_app\anaconda\envs\mm_env\python.exe' apps/scripts/verify_unity3d_duplicate_tail.py --ids 4957 1832 1843 1844 1947 1948 1949 1952 1953 4246 10565 --output apps/tmp/unity3d_variable_tail_new
```

本轮只修改应用共用的单项/批量 LZMA 路径，未覆盖游戏模组、重新打包、发布或进行游戏内实例化验证。
