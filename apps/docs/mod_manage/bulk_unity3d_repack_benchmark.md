# 批量 Unity3D 重压缩：隔离实测与优化方案（2026-10-20）

## 背景与结论

用户要求对模组浏览多选栏的“批量重压缩 Unity3D”复制真实模组测试，并根据结果给出任务优化方案。首轮基准调用生产批量服务，压缩参数实验仅在测试 Python 进程中替换函数，没有改动应用压缩行为。随后按“先修任务可靠性”实施了本文末尾的 P0 修复；压缩参数保持不变，两轮均没有修改游戏模组或生产 SQLite。

后续按“采用小字典”将 **128 KiB 字典接入单项/批量默认路径**。下文首轮数据保留为历史对照，接入说明见末尾“小字典默认接入”章节。

接入后复测同样 10 包及跳过对照，包含可靠性校验的任务耗时由 **238.57 s 降至 184.68 s（减少 22.6%）**，输出合计比 8 MiB 字典小 4 B。

最终进一步接入有界块并行：同样副本两轮完整任务对照，128 KiB 字典串行为 **187.71 s**、2 worker 为 **113.28 s**、4 worker 为 **79.18 s**（均为两轮中位数，两次时等于均值）。4 worker 相对本轮串行减少 **57.8%**，全部目标成员压缩字节一致，采样峰值工作集约 **1.36 GiB**。默认采用 CPU 自适应、最多 4 worker；完整证据与边界见末节。

结论：**主要性能瓶颈是反复初始化 LZMA 编码器及其压缩计算，约占基线总时间的 92.4%。应先修复部分成功和索引失败的结果边界，再将 128 KiB 数据块的字典从 8 MiB 缩到 128 KiB。** 本次后者将批次从 217.11 s 降至 158.87 s（减少 26.8%），10 个模组的输出总大小只相差 4 B。更激进的快速模式为 54.60 s，但会多占 19.47 MiB，适合作为可选档位而非直接覆盖默认值。

## 首轮基准调用路径与根因

```text
App.vue submitBulkRepackUnity3d
  → /tasks: bulk_repack_zipmods_unity3d_lzma
  → bridge.py report_repack_progress
  → mod_database_assets.bulk_repack_zipmods_unity3d_lzma
  → 对每个 id 串行 repair_zipmod_unity3d_lzma
      → init_db / 查阈值与未压缩依赖
      → ZIP 成员读取
      → repack_unity3d_lzma_bytes
          → 展开 UnityFS payload
          → 每 128 KiB 新建 _compress_unity_lzma 编码器
      → rewrite_zip_members / 临时归档原子替换
      → _replace_mod_items / 整包重扫与 SQLite 提交
      → 一个包结束后才回调批量进度
```

`_compress_unity_lzma` 固定使用 8 MiB 字典、`MODE_NORMAL`、`MF_BT4`、`nice_len=123`。每块只有 128 KiB，且各块使用独立编码器，无法利用跨块的 8 MiB 历史。样本批次调用编码器 **13,922 次**（含 block info）。

批量 Unity3D 重压缩现在会将整个输出 zipmod 的外层 ZIP 成员统一写为 `ZIP_STORED`，避免对已经由 UnityFS/LZMA 处理的内容进行 ZIP Deflate 二次压缩。其它 CSV、PNG 和 Manifest 等写回流程仍使用原有的共享归档重写策略。原子替换保证替换前的归档完整，但文件替换与后续数据库提交不是同一事务。

## 样本、隔离和测量方法

- 从现有 `apps/backend/runtime/star_manager.sqlite` 以 SQLite `mode=ro` 查询。正式轮次查询到符合当前警告条件的 **2,114** 个存在模组，条件是 `scan_status=ok`、未压缩依赖数大于 0、物品数大于 0、平均物品包体大于 10 MiB。
- 限制单个 zipmod ≤350 MiB 后有 **2,100** 个，占 99.34%；14 个更大包未测试。按包体排序分成十等份，每份固定种子 `20261020` 抽 1 个，共 10 个，另复制 1 个无未压缩警告的真实包作为跳过对照。
- 10 包合计 **590.24 MiB**，25 个索引物品，**21 个**可重压缩 Unity3D 成员；其展开后的逻辑 payload 合计 **1,736.28 MiB**。外层 ZIP 体积不能直接代表压缩工作量。
- 每个实验组独立复制源包，建立独立 SQLite、缩略图与 runtime 目录。生产库只读；不复制外部游戏 `abdata` 或完整 provider 索引。原缓存 PNG 作为隔离 fixture 复制保留，但新缩略图目录为空，因此索引重扫是冷缩略图路径，不能当作生产缓存命中耗时。
- 计时覆盖真实批量服务，包括逐包初始化、重压缩、归档替换和索引刷新；不包括复制、建测试库、前后哈希、UnityPy 校验和 JSON 结果分析。少量逐包 profiling 结果写出包含在批次墙钟时间中。
- 三组依次运行 `baseline`、`small_dictionary`、`fast_hc4`，每组一轮，未清空 Windows 文件缓存；这是同机探索性对照，不是多轮随机交错后的性能保证。
- 使用 `mm_env` Python 与当前安装的 UnityPy；具体版本、平台与样本完整字段保存在 `results.json`。可选内存采样依赖 psutil，本轮未安装，原始结果中的 `peak_rss_bytes=0` 表示未取得数据，**不表示内存占用为零，也不据此推荐并发数**。脚本已改为在不可测时输出 null。

| 索引 id | 模组名 | 原包 MiB | 物品数 | 处理 Unity3D 数 | 基线 s |
| --- | --- | ---: | ---: | ---: | ---: |
| 774 | NZmiqing | 12.19 | 1 | 1 | 10.07 |
| 401 | FY shilianshengnv10 | 13.39 | 1 | 1 | 11.39 |
| 2195 | GDC Super Sexy cross lace me super tight | 17.07 | 1 | 1 | 11.95 |
| 9046 | sjjpl_yztop035 | 22.28 | 1 | 1 | 3.24 |
| 1858 | FY OVR9 | 32.61 | 2 | 2 | 17.13 |
| 10797 | youfei6 | 37.14 | 3 | 3 | 18.85 |
| 2878 | ORCA125797 资源所在包（原名称见 JSON） | 48.97 | 2 | 1 | 24.21 |
| 1904 | FYshengzhan5 | 76.16 | 4 | 4 | 38.10 |
| 1853 | FY Atina5 | 90.31 | 6 | 6 | 48.83 |
| 8984 | sjjpl_top222 | 240.12 | 4 | 1 | 33.32 |

## 性能结果

| 实验组 | 唯一参数变化 | 批次耗时 | 相对基线耗时下降 | 输出合计 | 节省合计 |
| --- | --- | ---: | ---: | ---: | ---: |
| 当前实现 | 8 MiB 字典，NORMAL/BT4/123 | **217.11 s** | — | 321.96 MiB | 268.28 MiB |
| 小字典 | 128 KiB 字典，其余不变 | **158.87 s** | **26.8%** | 321.96 MiB | 268.28 MiB |
| 快速编码 | 128 KiB 字典，FAST/HC4/32 | **54.60 s** | **74.9%** | 341.43 MiB | 248.81 MiB |

三组均为 10 包成功、21 个成员重压缩、1 个对照包跳过、0 个自然失败。小字典最终 zipmod 合计比基线小 4 B，各包变化介于 -4 B 与 +2 B；不是压缩字节完全相同。快速编码输出比基线大 **6.05%**，但相对输入仍节省 **42.15%**。

| 基线阶段 | 总时间 | 占批次时间 |
| --- | ---: | ---: |
| LZMA 编码（含编码器构造、compress、flush） | **200.61 s** | **92.4%** |
| UnityFS 其它解析、组装（repack 扣除编码） | 1.60 s | 0.7% |
| ZIP 归档重写与原子替换 | 6.30 s | 2.9% |
| 整包重扫与物品/依赖索引替换 | 5.62 s | 2.6% |
| 逐包 init_db | 0.03 s | <0.1% |
| 其它（ZIP 读取、查询、manifest、提交等） | 2.95 s | 1.4% |

基线均值 21.71 s/包，范围 3.24–48.83 s；小字典均值 15.89 s/包，快速编码 5.46 s/包。不要将 10 包的均值直接乘到全库：作者、资源内容、成员解压后大小和磁盘缓存均会改变分布。

## 正确性和任务故障验证

### 正常完成及重复执行

- 三组所有输出的 ZIP 成员读取均通过 CRC 校验，成员集合不变；manifest、CSV、图片及其它未改成员逐项 SHA-256 相同。
- 21 个目标 UnityFS 成员在三组共 63 次比较中，解压后的完整 payload SHA-256、目录节点的 offset/size/flags/name 及原数据 hash 相同。
- 使用 UnityPy 独立加载原件和输出，对比对象 path id/type、container key 与 assets 数；**63/63** 相同。
- 每包扫描后物品数保持不变、未压缩依赖归零、LZMA 计数与修复成员数一致、`scan_status=ok`，索引大小与输出包相符。
- 三组完成后再执行同一批量任务，均为 **0 修复、11 跳过**，所有归档哈希不变。
- 正式轮次结束时，11 个原游戏包的 SHA-256、大小和 mtime 均与测试前一致。生产 SQLite 仅以只读连接打开。

### 故障注入（仅新的隔离副本）

| 场景 | 实测行为 | 需要优化的边界 |
| --- | --- | --- |
| 原子替换发生模拟 Windows 共享占用 | 返回单包失败、原包哈希不变、临时包清除，后续 id 继续处理 | 保留原子替换；只对真正的短暂共享占用做有界重试 |
| SQLite 索引阶段抛出 `OperationalError` | 异常逃出批量函数；后续 id 不执行；文件已经变为 10,565,693 B，但索引仍记 12,781,718 B 和未压缩数 1 | 必须区分“文件已替换、索引待恢复”，让批次继续并能重扫恢复 |
| 两个成员中的第一个模拟不支持格式、第二个成功 | 单包服务内部有 skipped 信息，但批量汇总丢弃该字段，仍报 1 包成功、0 跳过、0 失败；数据库仍有 1 个未压缩依赖 | 增加部分成功状态、保留逐成员跳过原因和未解决数 |
| 1 个正常跳过 + 1 个替换失败 + 1 个不存在 id | 顶层 `ok=true`，虽然修复数为 0、失败数为 2 | `ok` 不能作为“全成功”提示；提供明确的 success/partial/failed 语义 |

这些是人为触发指定失败位置的确定性边界检查，不代表真实故障发生率。未进行游戏内加载、前端点击截图或中途强制杀进程测试。

## 建议实施顺序

### P0：任务结果和失败恢复

1. 批量循环按包捕获可预期的 SQLite、ZIP 和资源异常，继续其它包；保留 id、路径、阶段、错误、文件是否已替换。不要用泛化“失败”覆盖已经完成的文件写回，也不要吞掉取消信号或进程退出。
2. 单包返回 `repacked`、`member_skipped`、`unresolved_count`、`file_replaced`、`index_updated`；批量保留这些字段。部分成员未修复应显示“部分完成”，包括纯跳过混合失败的情况。
3. 临时输出在原子替换前先校验 ZIP CRC、UnityFS 结构与解压 payload/目录；准备好索引变更后再切换文件，并记录可恢复的阶段状态。跨文件系统与 SQLite 无法直接做同一原子事务，需要明确采用保留旧包/回滚或持久恢复记录，启动或重试时重扫待恢复索引。
4. 恢复流程要识别“磁盘已压缩但数据库仍旧”的包，避免按旧 `compression=none` 再压一次；不得因原错误日志而无限重写归档。

验收使用本次三个 fault 场景：后续包继续，部分失败不报全成功，失败替换保留原件，已替换而索引失败可恢复为一致状态。

### P1：先实施小字典，再改善进度

1. 将 128 KiB 数据块的 LZMA 字典缩为 128 KiB；block info 单独处理，按实际输入大小选不超过既定上限的字典。保留 NORMAL/BT4/123、128 KiB 分块和 LZMA 格式，先不改数据库/HTTP 契约。本轮固定 128 KiB 字典是测过的方案，按长度动态选字典仍需单独验证。
2. 以相同固定样本做交错多轮 A/B，补充 >350 MiB 包与游戏内读取；验证 payload/目录一致、CRC、索引、失败恢复和输出增长边界后再进入默认路径。本次 26.8% 为探索性实测收益，不是上线保证。
3. 预检选中项并去重实际成员，按待处理成员的**解压字节**估算权重；进度细化为“读取 / 压缩 / 验证 / 写回 / 索引”。每 200–500 ms 节流回报已压字节、当前包与成员，不能每块一条日志。本轮最长单包约 49 s，而现有回调只有整包结束后才发生，会形成可见停顿。
4. 增加“安全点取消”：块之间和提交之前检查取消；提交进行中完成本包一致性后再停止，已经完成的包保留成功记录。

### P2：可选快速档和受控并发

- 提供可选快速 LZMA 档（FAST/HC4/32、128 KiB 字典），在结果中显示实际节省空间。本轮约为基线 **3.98 倍吞吐**，代价是输出大 6.05%；应让用户选择，并补充游戏验证。
- 仅并发压缩计算，归档提交和 SQLite 写入由协调端控制；先试 2 个 worker，再测 4 个。按解压后字节设置在途内存上限，不能按 zipmod 外层大小或 CPU 核数盲目放大。当前实现会同时保留原成员、展开 payload、分块列表和压缩输出，本轮未取得 RSS，不给出并发收益承诺。
- 更大的压缩块、整包单流 LZMA 或 LZ4 均需单独实验；它们会改变压缩比例、随机访问和加载行为。本次未对比，不能直接沿用快速 LZMA 的数字。

### P3：归档和索引局部刷新

- 归档重写只占 2.9%，先测“LZMA 成员外层 ZIP Store 与 Deflate”的体积/读取差异，再决定是否去掉二次压缩；不要全局改动 `rewrite_zip_members`，它还服务 CSV 和 PNG 等其它修复。
- 纯重压缩且 payload 已验证一致时，可保留物品、缩略图和依赖路径，仅更新压缩类型、计数、大小/mtime 与相关 provider 元数据；源签名不符或验证失败回退全扫。全部消掉本轮全扫的理论上限仅 5.62 s（2.6%），优先级低于 LZMA。
- 逐包 `init_db` 仅 0.03 s，不应作为主要优化目标。

建议最终任务流程：**预检 → 受控压缩与字节进度 → 临时包校验 → 可恢复原子提交 → 局部索引更新/必要全扫 → 汇总成功、部分完成、跳过、失败**。

## 复现、产物和维护边界

脚本：`apps/scripts/benchmark_bulk_unity3d_repack.py`、`apps/scripts/audit_bulk_unity3d_repack.py`。输出目录必须位于 `apps/tmp/`，实验组目录已存在会拒绝覆盖；重跑使用新的 `--output`。

```powershell
cd apps
& 'D:\desktop_app\anaconda\envs\mm_env\python.exe' scripts/benchmark_bulk_unity3d_repack.py --output tmp/bulk_unity3d_repack_new
& 'D:\desktop_app\anaconda\envs\mm_env\python.exe' scripts/audit_bulk_unity3d_repack.py tmp/bulk_unity3d_repack_new
```

本轮可审查产物位于 `apps/tmp/bulk_unity3d_repack_20261020_v2/`：

- `selection.json`：样本及运行环境。
- `results.json`：三个实验组的逐包阶段耗时、批量结果、payload/目录哈希与索引校验。
- `audit.json`：63 项 UnityPy 对比、重复执行及三个故障注入结果。
- `baseline/game/mods/`、`small_dictionary/game/mods/`、`fast_hc4/game/mods/`：各组压缩后的隔离副本；其它对应目录保存独立 SQLite/缩略图。
- `fault_rescan/`、`fault_partial/`、`fault_replace/`：专供复现异常的副本，部分刻意保留文件/索引不一致，不应放回游戏目录。

这些是开发测试产物，不参与应用 runtime、游戏 mods 扫描或打包，不属于用户回收站。可在测试结束后仅清理本测试目录。早期脚本准备失败的 `apps/tmp/bulk_unity3d_repack_20261020/` 不含有效基准结果。

首轮脚本语法检查和 `npm run build` 均通过；构建仍有既有 lottie eval 与大 chunk 提示。首轮只新增可复用测试脚本、结果说明与索引入口；当时小字典与快速档均未接入生产。

## P0 任务可靠性修复（2026-10-20）

### 根因与已实现方案

1. **逐包异常隔离**：SQLite/ZIP/I/O/可预期资源错误归入单包失败，保留路径、阶段、成员错误和已写回状态，后续包继续执行。`KeyboardInterrupt`、`SystemExit` 等中断信号仍向上传递。
2. **明确结果语义**：顶层结果分为 `success / partial / failed`；包内部分成功进入独立 `partial` 列表，保留 `member_skipped` 与 `unresolved_count`。有失败且没有任何实际完成的模组时，即使存在正常跳过也返回 `ok=false`。部分完成沿用任务终态 `completed`，前端依据 `data.status` 显示警告和“部分完成”，日志记录阶段及成员错误。
3. **替换前验证**：比较源/输出 UnityFS 的头部身份、数据 hash、完整展开 payload SHA-256 和目录节点；临时 ZIP 比较成员名称/数量并读取所有成员校验 CRC，再验证压缩成员。源归档 SHA-256 在提交前必须保持一致；验证失败不替换原件。
4. **可恢复提交**：验证后先在 SQLite 提交 `unity3d_repack_recovery`（路径、原/新 SHA-256、成员结果和大小），再原子替换。索引重扫校验物品数和扫描状态，索引更新与删除恢复记录在同一事务中提交。索引异常则回滚索引、保留已替换归档和恢复意图，批次继续。
5. **安全重试**：恢复记录先于警告阈值处理；磁盘匹配新 SHA-256 则只恢复索引，匹配原 SHA-256 则清除未执行的意图并正常重试。路径或指纹变化时拒绝写入并保留记录。旧版本没有意图但索引压缩统计过时的包，会检查实际成员压缩类型，避免再次压缩已处理的成员。
6. **统计和界面**：新增完整/部分/恢复/待恢复/成员未处理计数；尺寸汇总包含本次实际替换但索引失败的包。索引恢复重试不重复算压缩文件数、文件替换数或节省空间，也不重复发放修复成就。替换失败不把临时包大小伪装为磁盘压缩后大小。成功、部分完成、失败均释放忙状态并刷新列表。

### 验证结果

- `apps/backend/tests/test_bulk_unity3d_repack.py`：**16/16 通过**。覆盖正常压缩与重复跳过、索引失败继续后续包、索引事务回滚与恢复、替换后模拟退出恢复、意图写入失败不替换、外部指纹变化拒绝恢复、部分成员错误保留、替换失败原件保护、错误压缩输出/临时 ZIP 校验失败不替换、旧索引恢复、恢复统计不重复，以及任务桥日志/终态。
- 共享 ZIP 写回/批量作者回归 **3/3**、单包索引回归 **1/1**、数据库查询回归 **17/17** 通过，包含原压缩字节、data descriptor 与 ZIP64 保留。
- `npm run build`、6 个修改/新增 Python 文件的 AST 检查、修改源码新增行的乱码检查和 `git diff --check` 通过；构建仍有既有 lottie eval 与大 chunk 提示。
- 资源大套件 **65 项中 58 通过、7 失败**。在独立 Python 进程将 `mod_database_assets.py` 换成 Git `HEAD` 源码后复跑，同样 7 项失败；失败集中于旧测试的假 Unity3D 头部、读取状态/错误信息预期。此次不修改这些既有诊断逻辑或测试来消除失败。基线日志保存在 `apps/tmp/bulk_unity3d_repack_reliability_20261020/baseline_assets_tests.log`。
- 真实模组采用前轮 id **774**、**1858** 和跳过对照 **5** 的新副本及独立 SQLite，验证索引失败后仍回调后续包、只恢复索引不重写归档、两个成员中部分完成保留错误、模拟共享占用后原副本不变/临时包清除。原游戏文件 SHA-256 均未改变。最终产物为 `apps/tmp/bulk_unity3d_repack_reliability_20261020_final/results.json`，首轮可靠性产物仍保留在同名前缀无 `_final` 的目录。

复现命令（指定尚不存在且位于 `apps/tmp/` 的输出目录）：

```powershell
& 'D:\desktop_app\anaconda\envs\mm_env\python.exe' -m unittest discover -s apps/backend/tests -p test_bulk_unity3d_repack.py -v
& 'D:\desktop_app\anaconda\envs\mm_env\python.exe' apps/scripts/verify_bulk_unity3d_repack_reliability.py --output apps/tmp/bulk_unity3d_repack_reliability_new
```

### 适用边界

- 本轮只完成 P0；128 KiB 分块、8 MiB 字典、NORMAL/BT4/123 和串行处理保持不变。新增验证需要额外读取/解压，首轮性能数字不能直接代表修复后的耗时；未宣称性能收益。
- 恢复需重新选中同一模组提交；没有启动后台恢复 worker、自动占用重试、取消或并发压缩。部分包恢复索引后若仍有未压缩成员，本次返回部分完成，再次提交才处理剩余成员。
- 锁仅在当前 Python 进程内串行化单项/批量重压缩，不覆盖其它资源编辑流程；提交前指纹检查不能替代跨进程文件锁。
- 恢复记录不保存完整旧包；原子替换前失败保留原件，替换后依赖新包及恢复意图完成索引一致性。未承诺磁盘损坏/断电恢复，删除整库或对应模组记录会丢失意图。
- `SystemExit` 注入验证的是替换后异常退出位置，不是实际强制终止进程；未进行游戏内加载或前端点击截图验证。

## 小字典默认接入（2026-10-20）

### 问题、方案和范围

首轮分析发现，每个 128 KiB payload 块都独立创建 8 MiB 字典的编码器，不能利用跨块历史，却重复承担大字典初始化开销。`_compress_unity_lzma` 现固定使用 **128 KiB 字典**，payload 仍按 128 KiB 分块，block info 独立压缩并使用同一固定字典上限；MODE_NORMAL、MF_BT4、nice_len=123、lc/lp/pb 和 UnityFS 输出格式保持不变。

采用的是首轮真实样本已验证过的固定小字典，没有加入按长度动态选字典。即使 block info 大于 128 KiB，LZMA 仍支持用 128 KiB 的滑动历史编码完整输入。字典大小写入每个流的 5 字节 properties，解码器按流自身参数读取；单项和批量共用该编码器，已有已压缩资源继续跳过，不主动改写历史包。

基准脚本现在将 `baseline` 显式固定为历史 8 MiB 参数，新增 `production` 调用真实默认编码器，并记录每组的实际参数，避免默认实现变更后误把小字典当作旧基线。`small_dictionary` 显式实验组仍可用于固定 128 KiB 对照。

### 验证与复现

- 可靠性/任务桥与编码测试 **18/18 通过**。新增 UnityPy 独立解码检查，覆盖空流、短流、超过字典长度的流、多个 payload 块与超过 128 KiB 的目录信息；核对 payload、目录、块大小、LZMA properties 和流边界。
- `npm run build`、3 个相关 Python 文件 AST 检查、源码新增行乱码检查和 `git diff --check` 通过；保留既有构建警告。

```powershell
& 'D:\desktop_app\anaconda\envs\mm_env\python.exe' apps/scripts/benchmark_bulk_unity3d_repack.py --output apps/tmp/bulk_unity3d_small_dictionary_new --variants baseline production
& 'D:\desktop_app\anaconda\envs\mm_env\python.exe' apps/scripts/audit_bulk_unity3d_repack.py apps/tmp/bulk_unity3d_small_dictionary_new
```

本轮产物目录为 `apps/tmp/bulk_unity3d_small_dictionary_20261020/`。两个实验组均经过 P0 校验与恢复流程；本轮结果应在同轮内部比较，不与修复前的 217.11 s/158.87 s 混算。

### 接入后的真实副本对照

使用与首轮相同的 10 个模组（590.24 MiB、21 个目标 UnityFS 成员），另含 1 个正常跳过对照包。每组独立复制并索引，顺序为 `baseline` → `production`；使用当前包含可靠性修复的相同服务，唯一编码参数差异是字典大小。

| 同轮实验组 | 字典 | 任务总耗时 | LZMA 编码合计 | 输出总字节 |
| --- | ---: | ---: | ---: | ---: |
| 历史编码参数 `baseline` | 8 MiB | 238.57 s | 191.93 s | 337,596,073 |
| 真实默认路径 `production` | 128 KiB | 184.68 s | 140.58 s | 337,596,069 |

任务耗时减少 **53.89 s（22.6%）**，LZMA 编码耗时减少 **26.8%**。输出合计小 **4 B**；两组均为 10 包完整完成、21 成员重压缩、1 包跳过、0 失败/部分完成/待恢复。

两组逐项通过 ZIP CRC、成员集合、非目标成员 SHA-256、完整 UnityFS payload/目录/data hash 一致性检查；物品数保持不变、未压缩依赖归零、LZMA 数量符合处理成员数、索引大小等于真实包体、扫描状态为 `ok`。原游戏文件 SHA-256、大小和 mtime 均未改变，生产数据库只读。

独立 UnityPy 复核 **42/42 通过**：两组 21 个目标成员的对象 path id/type、container keys 和 assets 数均与原件一致。两组重复执行均为 0 重压缩、11 跳过，归档哈希不变；小字典默认下的索引失败继续后续包、成员部分失败明确报告、替换失败原副本保护和临时文件清除也通过故障复测。完整结果保存于本轮 `results.json` 与 `audit.json`。

### 适用边界

仅调整默认编码字典，不引入快速模式、并发、取消或索引局部刷新。实测样本仍限制在原包 ≤350 MiB，未验证更大包或游戏内实际加载；独立解析和 payload/目录验证提供静态正确性证据。单轮顺序对照受文件缓存和机器负载影响，耗时差异不作全库固定收益承诺。

## GitHub 编码优化方案调研（2026-10-20）

### 兼容前提

本次检索 GitHub 项目 README、接口头文件和编码实现，基于已经接入生产的 128 KiB 字典重新判断下一步；不再把历史 8 MiB 字典作为当前状态。当前 Python `lzma` 已经调用原生 liblzma，另装一个 C 扩展是否更快需要对照实验，不能只根据“原生实现”推断收益。

当前写入 UnityFS 的格式为 **5 B properties + raw LZMA1**，payload 每 128 KiB 一个独立流。UnityPy 的 `CompressionHelper.decompress_lzma` 也显式以 `FILTER_LZMA1` 读取该格式。候选实现必须保留 properties、完整 EOS、独立块边界和 block flags；不能把 XZ、7z、LZMA2 或额外 framing 数据直接放入现有 LZMA 数据块。相关源码：[CPython 3.11 _lzmamodule.c](https://github.com/python/cpython/blob/3.11/Modules/_lzmamodule.c)、[UnityPy CompressionHelper.py](https://github.com/K0lb3/UnityPy/blob/master/UnityPy/helpers/CompressionHelper.py)。

### 候选判断

| 项目或路线 | 可用能力与接入条件 | 本项目建议 |
| --- | --- | --- |
| [python/cpython](https://github.com/python/cpython/blob/3.11/Modules/_lzmamodule.c) + 现有 liblzma | `compress` 内调用 `lzma_code` 时释放 GIL；各独立块使用各自压缩器即可并发，无须更换编码格式或新增原生包 | **优先**：块级有界线程池，固定参数，保留顺序；本节有真实块微基准 |
| [ip7z/7zip](https://github.com/ip7z/7zip) / C LZMA SDK | `LzmaEnc_Create`、`LzmaEnc_SetProps`、`LzmaEnc_WriteProperties`、`LzmaEnc_MemEncode` 支持显式管理句柄、properties 与 EOS；头文件的单流 `numThreads` 是 1 或 2 | **第二候选**：小型 DLL/helper 一次处理多个块，每个 worker 私有句柄和输出缓冲；通过多次 MemEncode 复用部分分配，但每个新流仍需重置概率/匹配状态。是否快于 liblzma 尚未测 |
| [amd/aocl-compression](https://github.com/amd/aocl-compression) | 有 LZMA 优化代码与 CPU 动态分派，Windows 多线程支持标为实验性。README 对 RAP 作通用说明，但本次核对 `amd-main` 的 LZMA 实现为并行 LZ77 第一遍、串行熵编码第二遍，添加 RAP/并行解码仍为 TODO；不能由通用说明断言 LZMA 最终输出必带 RAP | **第三候选**：优先隔离评估原生单线程编码器与现有外层块并行，固定参数并检查实际输出；不能只凭 RAP 通用说明判定不兼容，也不能未经验证直接接入 |
| [fancycode/pylzma](https://github.com/fancycode/pylzma) | Python 的 LZMA SDK 绑定，支持字典、fastBytes、algorithm、EOS 等；`pylzma_compress.c` 每次仍创建并销毁 encoder | 可做 SDK 初步 A/B；不是现成的编码器池，也没有本项目可引用的确定加速数字；需核对当前 Python/Windows 打包兼容性 |
| [conor42/fast-lzma2](https://github.com/conor42/fast-lzma2) | radix match finder 与并行策略针对 **LZMA2**；其 README 有作者的语料性能声明 | **不直接接入**当前 LZMA1 块。上游收益不能搬到本项目，也不能只修改 flags 伪装兼容 |
| [mcmilk/7-Zip-zstd](https://github.com/mcmilk/7-Zip-zstd) | 集成多种 codec，包括 Fast-LZMA2 | 不是可直接替换当前 raw LZMA1 函数的方案；不为此引入完整归档工具 |

SDK 关键依据：[LzmaEnc.h](https://github.com/ip7z/7zip/blob/main/C/LzmaEnc.h)、[LzmaEnc.c](https://github.com/ip7z/7zip/blob/main/C/LzmaEnc.c)、[lzma.txt](https://github.com/ip7z/7zip/blob/main/DOC/lzma.txt)。不要对每个 128 KiB 块启动一次 `7z.exe`；建议评估的是同一进程的批量 API/持久 helper。SDK 外部块并行时先设单流 `numThreads=1`，避免内外线程叠加；不同句柄之间不得共享可变编码状态。句柄复用降低分配成本是基于源码的待验证推断，不是已测收益。

本轮未下载、编译或运行 7-Zip SDK、AOCL、PyLZMA，不宣称它们在本项目更快。检索的分支页面是调研证据；正式接入必须固定审查过的 commit/tag 并记录依赖及打包信息。本轮不依据 README 中的通用语料数字作项目性能承诺。

2026-10-20 原理复核补充：此前把“多线程输出带 RAP”笼统套用到 LZMA，应以具体算法路径为准。AOCL 的通用 RAP 是并行解码所用的分区偏移/长度等元数据，不是 LZMA 算法本身，也不是加速指令。`threads/threads.h` 定义 RAP magic、帧长度、线程/分区信息和各分区偏移/长度；兼容标准解码器时，适用格式需要跳过该帧，不能把带 RAP 的字节直接当 raw 流。

本次读取的 `algos/lzma/LzmaEnc.c` 中，`AOCL_LzmaEncode_MT` 用 OpenMP 生成各分区的 LZ77 序列，再调用 `LzmaEnc_MemEncode_st_2nd_pass` 按序用同一个熵编码器生成最终流；第二遍从原始 `dst` 起始位置输出，并非保留通用 setup 暂写的 RAP 前缀。源码仍保留“添加 RAP 以支持 MT 解码”的 TODO；README 也明确 LZMA 仅支持多线程压缩。该结论是当前分支源码判读，没有编译或解码实测，不能外推所有版本。`api/codec.cpp` 的 unified LZMA wrapper 还固定 `writeEndMark=0`，与本项目现有完整 EOS 约定不同，因此候选验证应走可控制 properties/EOS 的原生接口，而不是直接替换函数名。

CPU 优化中，`algos/common/aoclHashChain.h` 把同一哈希链节点连续存储以改善局部性，`LzFind.c` 按输入大小和 hash-chain/binary-tree 模式选择匹配器；缓存友好哈希链不等于当前 BT4 路径天然获得同样收益。库级 CPU 动态分派也不能推导 LZMA 每个热点都有 AVX2/AVX512 实现。对本项目 128 KiB 独立块，继续优先验证 AOCL 单线程原生路径的单块成本，避免与现有外层 4 worker 叠加内部线程。

源码依据：[LzmaEnc.c](https://github.com/amd/aocl-compression/blob/amd-main/algos/lzma/LzmaEnc.c)、[LzFind.c](https://github.com/amd/aocl-compression/blob/amd-main/algos/lzma/LzFind.c)、[aoclHashChain.h](https://github.com/amd/aocl-compression/blob/amd-main/algos/common/aoclHashChain.h)、[threads.h](https://github.com/amd/aocl-compression/blob/amd-main/threads/threads.h)、[threads.c](https://github.com/amd/aocl-compression/blob/amd-main/threads/threads.c)、[codec.cpp](https://github.com/amd/aocl-compression/blob/amd-main/api/codec.cpp)。

### 补充实测：现有 LZMA1 的块级线程并行

为了验证 CPython 释放 GIL 是否能带来本机收益，新增 `apps/scripts/benchmark_lzma_block_threads.py`。仅只读读取上一轮相同的 10 个真实源模组、21 个目标成员，固定种子 `20261020` 每个成员随机取 16 个完整 128 KiB 块，共 **336 块 / 42 MiB**。从未写回源归档或生产库。

继续调用当前 `_compress_unity_lzma`（128 KiB 字典、NORMAL/BT4/123），按 `1→2→4`、`4→1→2`、`2→4→1` 交错测试三轮；数据已读入内存，编码器各自独立，计时包括编码器创建、编码/flush、线程池启动和结果收集，解码校验在计时外。

| 线程数 | 3 轮中位数 | 相对单线程吞吐 | 输出总大小 |
| --- | ---: | ---: | ---: |
| 1 | **3.6184 s** | 1.00× | 8,973,600 B |
| 2 | **1.8729 s** | **1.93×** | 8,973,600 B |
| 4 | **0.9521 s** | **3.80×** | 8,973,600 B |

9 次输出拼接 SHA-256 完全一致，均为 `b78e8753ba6f6586e3d1b42855b8a098faba1285dbf13ea663cd16da17812bd8`；每次全部块经过现有解码器逐字节往返校验。这说明当前机器上无需更换 codec 就已有可测的纯编码并行收益，且本次没有压缩体积代价。

**范围限制**：这是 CPU 内存编码微基准，包含 32 个逻辑处理器机器上的 42 MiB 抽样，未纳入整包 payload 分配、ZIP 读取/重写、P0 双重验证、SQLite、RSS、取消或 UI。不能把 3.80× 直接当作整个批量任务加速，也不能由此保证其它机器选择 4 线程合适。`executor.map` 在这个固定小测试中收集全部任务；生产实现必须限制在途 future/字节，并处理尾部短块、空 payload、block info 和失败退出。

原始结果：`apps/tmp/lzma_block_threads_20261020.json`。复现：

```powershell
& 'D:\desktop_app\anaconda\envs\mm_env\python.exe' apps/scripts/benchmark_lzma_block_threads.py
```

### 调研时的建议（实施结果见下一节）

1. 先在测试副本中为单个 bundle 的独立块加入 **2/4 线程有界队列**，按原序拼装，协调端独占 ZIP 和 SQLite 提交。复用已有 P0 的 CRC、payload/目录验证和恢复意图，补齐空/短流、异常块与线程退出回归。
2. 用相同 10 包对照当前串行服务，交错多轮报告**任务总时长、纯编码时长、峰值内存和最大在途任务数**，而不是只报告上述微基准。必要时先限 2 线程，再按内存与 CPU 情况配置 4 线程。
3. 若并行后仍需减少 CPU 消耗，再做 7-Zip SDK 的“单次 API / 句柄复用 / 外部线程池”对照；配置字典、lc/lp/pb、EOS 等，解码等价即可，不能要求不同算法实现压缩字节相同。
4. AOCL 列为后续实验，优先审查标准 raw LZMA1 输出和 Windows 分发；快速 LZMA2 不进入当前格式的候选清单。

调研轮仅新增测试脚本和调研记录；下节记录随后执行的生产接入与完整任务验证。

## 有界块并行接入与验证（2026-10-20）

### 根因与实现

128 KiB 字典已经消除小块使用过大字典的开销，串行编码仍占完整任务大部分时间。沿用现有 raw LZMA1 编码器，让各个独立块同时编码，避免新增原生依赖或改变 UnityFS 格式。实现位于 `mod_database_assets.py` 的 `_iter_unity_lzma_blocks`：

- 单个 payload 按 128 KiB 分块；编码参数仍为 128 KiB 字典、lc/lp/pb=3/0/2、NORMAL/BT4、nice_len=123。目录信息保持串行编码。
- 默认 worker 数为 `min(4, max(1, (os.cpu_count() or 1) // 2))`，低核心数退化到 1/2/3 线程，最多 4 线程。少于 8 块的 payload 走串行分支。
- 每个 bundle 一个线程池，最多 `2 * workers` 个已提交且尚未消费的任务；4 worker 时至多 8 个块，队列输入切片总计至多 1 MiB。该上限不包含每个编码器的状态、future 输出和既有整包缓冲。
- 按原始块顺序等待和写入输出，异步完成次序不会改变压缩字节。失败或关闭迭代器时取消未开始的任务，并等待已运行任务结束；不遗留后台压缩线程。
- 模组、成员、ZIP 写入及 SQLite 提交仍由协调端逐个处理；保留源指纹、CRC、payload/目录、临时归档校验、原子替换与持久恢复协议。

### 验证口径

新增 `apps/scripts/benchmark_bulk_lzma_parallel.py`，固定上一轮 `results.json` 的 10 个真实模组、21 个成员和 1 个跳过对照包。每次运行创建独立副本、测试 SQLite 和全新 Python 子进程。两轮顺序为 `1→2→4`、`4→2→1`；复制、准备库、外部审计和重复执行不计入任务时长。生产数据库以只读 URI 打开。

内存使用 Windows `GetProcessMemoryInfo` 每 20 ms 采样当前工作集和私有提交字节；只覆盖任务计时阶段。该采样有遗漏短暂峰值的可能，不能当作进程整个生命周期的操作系统峰值。独立进程避免上一组分配器残留影响下一组。

`benchmark_bulk_unity3d_repack.py` 的计时器增加线程锁；`lzma_s` 现在明示为各 worker 的重叠耗时之和，不能解释为编码墙钟时间或相加计算阶段占比。`block_encode_wall_s` 为协调端推进块迭代器的耗时，包含线程池启动、调度、等待与清理，不包含输出拼接与目录编码。`repack_s` 和总任务时间仍为墙钟时间。旧字典参数比较脚本显式固定 1 worker，避免后续默认并发污染历史编码参数对照。

单元测试 **25/25 通过**：在原 18 项基础上增加 worker 策略、短 payload 串行、1/2/4 线程完整 bundle 字节一致、尾部短块、乱序完成、队列上限、编码异常/提前关闭时线程退出，以及编码失败不替换归档。保留原有可靠性和任务桥回归。

### 完整任务结果

相同 10 包外层总大小 590.24 MiB，21 个成员展开 payload 合计 1,736.28 MiB，每轮包含 13,922 次编码调用（含目录）。所有组使用完全相同的 128 KiB 字典参数与 P0 校验，仅 worker 数变化。本轮机器 32 逻辑处理器，默认策略返回 4。

| worker | 两轮任务耗时 | 中位任务耗时 | 中位块编码墙钟 | 工作集采样峰值（两轮） | 私有提交采样峰值（两轮） | 最大在途块 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 182.46 / 192.96 s | 187.71 s | 144.06 s | 1393.23 / 1393.18 MiB | 1387.77 / 1387.00 MiB | 0（串行） |
| 2 | 113.28 / 113.27 s | 113.28 s | 69.73 s | 1331.95 / 1392.89 MiB | 1387.46 / 1387.38 MiB | 4 |
| 4 | 79.14 / 79.22 s | **79.18 s** | **35.52 s** | 1393.12 / 1393.30 MiB | 1387.73 / 1387.93 MiB | 8 |

这里中位数在两次时等于均值，只提供两次观测，不作统计显著性结论。4 worker 相对串行节省 **108.53 s / 57.8%**，吞吐约 **2.37×**；相对 2 worker 再减少 **30.1%**。块编码墙钟减少 **75.3%**；其余约 43.6 s 并未随线程数减少，因此不把编码加速当作整任务四倍加速。串行第二轮编码较慢，完整两轮原始值全部保留；两次 4 worker 结果与两次 2 worker 结果各自接近。

4 worker 组的采样峰值未显示出实质性内存增长，但这不表示线程无内存成本：编码器状态和队列存在额外开销，整任务峰值主要由既有展开/校验缓冲主导，采样和分配器也会产生波动。6 个全新进程的初始内存及逐项计时均存于原始结果。

验证结果：

- 六组均为 **10 包成功、21 成员重压缩、1 包跳过、0 失败/部分完成/待恢复**。每组输出总大小都为 **337,596,069 B**；六组全部目标成员 SHA-256 完全一致。
- 六组逐项通过 ZIP CRC、成员集合、非目标成员 SHA-256、UnityFS payload/目录/data hash 检查；物品数、压缩状态、扫描状态及数据库文件大小一致，恢复表为空。
- 独立 UnityPy 解析 **126/126 通过**，每组 21 个成员的对象 id/type、container keys 和 assets 数与原件一致。每组再次执行均为 0 重压缩、11 跳过、归档哈希不变。
- 六组源游戏文件 SHA-256、大小、mtime 均未改变；生产数据库只读。最后用未修改 worker 策略的真实默认路径另建副本故障复测：索引失败继续后续包/只恢复索引、部分成员失败保留错误、替换失败保护副本/删除临时包全部通过。故障证据：`apps/tmp/bulk_lzma_parallel_reliability_20261020/results.json`。
- 最终 **25/25** 专项测试、4 个相关 Python 文件 AST 检查、`git diff --check` 和 `npm run build` 通过。构建仍提示既有 lottie-web eval 和大 chunk 警告。本次未重打包或启动发布 exe，也未声称完成游戏内加载验证。

### 最终实现选择与边界

采用 **128 KiB 字典 + NORMAL/BT4 + CPU 自适应、最多 4 worker 的有界块并行**，作为单项/批量共享路径默认实现。没有新增第三方编码器、DLL 或进程；保留当前归档/索引可靠性机制。7-Zip SDK、AOCL 和快速压缩模式仍属于单独实验，不进入本次默认路径。

这项优化降低编码墙钟时间，不是整包流式内存改造。进程仍会保留原始成员、展开 payload、压缩输出和校验缓冲，样本任务峰值约 1.36 GiB；不能据队列输入上限 1 MiB 推断整个任务只占 1 MiB，也不应叠加多个模组同时压缩。超过 350 MiB 的源包、低内存机器、不同 CPU 型号和游戏内实际加载仍未实测。worker 降档策略只有单元测试覆盖，完整任务性能数据仅来自本机 32 逻辑处理器。

测试目录保留于 `apps/tmp/bulk_lzma_parallel_20261020/`，包含每轮每组独立归档、索引、逐包计时和结果；开发产物不参与生产扫描或打包。复现必须指定新目录，避免覆盖已测证据：

```powershell
& 'D:\desktop_app\anaconda\envs\mm_env\python.exe' apps/scripts/benchmark_bulk_lzma_parallel.py --rounds 2 --output apps/tmp/bulk_lzma_parallel_new
```

## AOCL 单线程编码器与外层块并行实验（2026-10-20）

### 实验边界与构建

用户要求先实测、再评估是否采用。本实验只增加 `apps/scripts/` 下显式调用的测试适配器和基准脚本，不更换生产编码器、不安装系统软件、不写生产数据库、不修改游戏模组。沿用上述相同 10 个模组、21 个目标成员、1 个跳过对照包，以及现有 4 worker / 最多 8 在途块的调度与全部校验。

AOCL 来源固定为 AMD 官方仓库提交 `8a0b4ba0e53c1a0fabfcb1c1d849baa43947c3a8`（2026-08-20），下载源码压缩包 SHA-256 为 `667084605b89bd401c859d7bf69f8b432b58271a3888bd08c3295a12600fe857`。使用 LLVM clang-cl 19.1.7、MSVC 14.44.35207、Windows SDK 10.0.26100.0，Release `/O2 /MD /arch:AVX2`。只构建 LZMA，`AOCL_ENABLE_THREADS=OFF`、`NATIVE_ENABLE_THREADS=OFF`、保留 `AOCL_LZMA_OPT` 与动态调度；上游算法源码未修改。关闭严格警告开关以允许上游 Windows deprecated 警告。

机器为 AMD Ryzen 9 8940HX、32 逻辑处理器，Python 3.11.15 / liblzma 5.8.3。系统原有 Clang 13 与当前 MSVC STL 不兼容，首次构建失败；未绕过 STL 版本安全检查，而将 LLVM 官方包解到 `apps/tmp` 后成功构建。源码、工具链、日志和所有测试产物均位于 `apps/tmp/aocl_lzma_trial_20261020/`。LLVM 解包不执行安装程序、不改注册表或 PATH。

`aocl_lzma_trial.c` 使用实际构建头文件桥接 ABI，调用原生 `LzmaEncode`，不使用统一 API 中缺少 EOS 的封装。明确固定 128 KiB 字典、lc/lp/pb=3/0/2、NORMAL、BT4、fb=123、mc=77、EOS=1、numThreads=1；BT4 不使用 cache-efficient hash chain。每块各自创建/释放编码器和输出缓冲，`ctypes.CDLL` 释放 GIL，主线程提前完成动态调度初始化，外层 worker 不重置全局调度。未叠加句柄复用或改压缩等级。

liblzma 当前未显式设置 depth；用相同 336 个真实块验证其默认输出与显式 `depth=77` 的 SHA-256 完全相同（`depth_validation.json`）。两个实现仍可能采用不同的解析决策，因此只要求解码和内容等价，不要求跨编码器压缩字节一致。

### 格式与初筛

- 31 个边界输入覆盖空、极短、尾块、随机、全零、重复串及跨字典长度；4 worker 重复 8 次共 248 个并发输入。全部通过标准 Python liblzma 解码、EOS 到达、无尾随字节和同编码器确定性检查。
- 上游 AOCL 单次 API 拒绝空输入，测试适配器对空输入显式回退原编码器并记录次数；不能据此声称空输入由 AOCL 编码。非空输入失败直接抛错，不自动降级。
- 所有输出前 5 字节均为标准 properties `5d 00 00 02 00`，其余为可由标准 raw LZMA1 解码器完整消费的流。本实验无 RAP 头、无内部 OpenMP，也不经过 Windows 实验性内部多线程路径。
- 同一随机种子抽取的 336 个真实块、42 MiB 输入，三轮交错运行。串行中位耗时：liblzma 3.6402 s、AOCL 3.4504 s（减少 5.21%）；外层 4 worker：0.9424 s、0.8940 s（减少 5.13%）。输出由 8,973,600 B 增至 9,013,226 B（+0.442%）。初筛不包含整任务 I/O、校验、索引或内存峰值，不能直接当作实际任务收益。

构建脚本：`apps/scripts/build_aocl_lzma_trial.py`；Python 适配器：`apps/scripts/aocl_lzma_trial.py`；实验入口：`apps/scripts/benchmark_aocl_lzma.py`。生产代码不导入这些文件。构建及 DLL 身份见 `environment.json` / `source.json`，初筛见 `screen/smoke.json` 和 `screen/micro.json`。

### 两轮完整任务 A/B

每次以全新 Python 子进程、独立归档副本和测试 SQLite 执行；顺序为 `liblzma → AOCL`、`AOCL → liblzma`。每轮处理 1,736.28 MiB 展开 payload、13,922 次编码调用。外部审计、复制和初始 DLL 调度预热不计时，块级上下文分配、Python/native 调用及输出复制开销均计时。后者是实际替换适配器的净收益，不是纯 C 函数数字。

| 指标 | 当前 liblzma＋外层 4 worker | AOCL ST＋外层 4 worker | AOCL 变化 |
| --- | ---: | ---: | ---: |
| 第一轮完整任务 | 81.598 s | 79.317 s | -2.281 s / -2.80% |
| 第二轮完整任务 | 82.958 s | 79.379 s | -3.578 s / -4.31% |
| 两轮中位任务耗时 | 82.278 s | 79.348 s | **-2.930 s / -3.56%** |
| 中位块编码墙钟 | 37.042 s | 34.697 s | -2.345 s / -6.33% |
| 10 包输出总大小 | 337,596,069 B | 339,194,807 B | **+1,598,738 B / +0.474%** |
| 工作集采样峰值 | 1393.21 / 1393.89 MiB | 1394.19 / 1393.66 MiB | 基本持平 |
| 私有提交采样峰值 | 1387.68 / 1387.62 MiB | 1388.52 / 1387.89 MiB | 基本持平 |

输出约增加 1.525 MiB；10 包中 9 包增大、1 包减少 9,370 B。相同参数不意味着相同压缩率，因为两个编码器的解析选择不同。整任务中的 ZIP、解压校验和索引开销仍占约 45 s，编码小幅改善不足以产生明显的全流程加速。这里的两轮中位数只是两个观测的均值，不能据此宣称统计显著。第一组试验期间还执行了自动 depth 与显式 depth 的辅助复核，可能影响当时 AOCL 观测；因此另加反向确认组，单独报告。

四次完整任务均为 10 包成功、21 成员重压缩、1 对照包跳过，0 失败/部分完成/待恢复；AOCL 两次均为 13,922 次原生调用、0 空输入回退。逐项 ZIP CRC、成员集合、非目标成员哈希、UnityFS payload/目录/data hash、物品索引、文件大小和恢复表检查全部通过；独立 UnityPy 对象签名比较 84/84 通过。同编码器跨轮目标成员压缩 SHA-256 一致，重复任务均为 0 重压缩/11 跳过、归档哈希不变。原件 SHA-256、大小和 mtime 不变，生产数据库仅只读打开。原始证据：`apps/tmp/aocl_lzma_trial_20261020/full/results.json`。

### 追加确认、收益判断与待用户评估

追加组按 `AOCL → liblzma` 顺序、各自全新进程再跑一次相同完整任务；编码计时期间不同时运行本次其他 CPU 密集检查。AOCL 为 **83.533 s**、liblzma 为 **84.160 s**，仅节省 **0.627 s / 0.745%**。对应块编码墙钟为 36.518 / 38.016 s（减少 3.94%）。两者同时变慢，且 AOCL 的整任务优势缩小，说明系统运行状态、调度和其他阶段波动会影响这一级别的收益。构建在两组计时结束后、外部审计期间运行，不计入编码或整任务计时。证据见 `confirm/results.json`。

合并三个观测后：

| 指标 | 当前 liblzma＋外层 4 worker | AOCL ST＋外层 4 worker | 解释 |
| --- | ---: | ---: | --- |
| 三次完整任务耗时 | 81.598 / 82.958 / 84.160 s | 79.317 / 79.379 / 83.533 s | 同组分别节省 2.80% / 4.31% / 0.745% |
| 三次中位任务耗时 | 82.958 s | 79.379 s | 减少 3.578 s / 4.31%；少量观测，不能承诺稳定收益 |
| 三次中位块编码墙钟 | 37.531 s | 34.712 s | 减少 7.51%；不同阶段/轮次波动会影响中位差 |
| 输出大小 | 321.957 MiB | 323.481 MiB | 增加 1.525 MiB / 0.474%；每次一致 |
| 工作集采样峰值范围 | 1393.21～1395.69 MiB | 1393.66～1394.19 MiB | 均约 1.36 GiB，未解决整包缓冲峰值 |

追加组所有内容/索引/原件/重复执行审计也通过。六次任务累计独立 UnityPy 比较 **126/126**，AOCL 三次各 **13,922 次原生编码、0 回退**，最大在途数均为 8，无遗留压缩线程。同编码器三次成员压缩哈希及输出大小一致；合并数字在 `summary.json`。

**建议：目前保留现有 liblzma 默认实现，AOCL 留作实验候选，交由用户决定是否值得进一步接入。** 本次确认它能配合现有外层并行，且保持标准 raw LZMA1＋EOS；但真实流程仅减少约 0.6～3.6 s，最小观察收益不足 1%，还要支付约 0.47% 体积和原生 DLL 构建/分发/CPU 兼容维护成本。不能把三个中位数差解读为稳定 4.31% 加速，也不能归因于 AVX2 指令本身。下一步如追求额外性能，应作为新的独立实验比较句柄/缓冲复用或剩余校验与重扫阶段，而不将其效果混入这次结果。

适用边界：仅本机 Ryzen 9 8940HX / Windows x64 / AVX2 Release 构建、上述样本及 4 worker 已实测；没有验证其他 CPU/操作系统、分发 DLL 的最低指令集、发布 exe 或游戏内加载。当前 DLL 约 98.5 KiB＋测试 ABI 桥约 10.5 KiB，依赖 Windows UCRT/VCRUNTIME140；未加入生产打包。不因单机解码成功声称全平台兼容。

专项单元测试 **25/25**、四个 Python 文件 AST、文档 UTF-8 及 `git diff --check` 通过；`npm run build` 通过，仍有既有 lottie-web eval 和 chunk 大小警告。没有更改应用编码器、任务默认值或前端功能。

复现（输出须为新目录）：

```powershell
& 'D:\desktop_app\anaconda\envs\mm_env\python.exe' apps/scripts/benchmark_aocl_lzma.py --mode screen --aocl-dll apps/tmp/aocl_lzma_trial_20261020/build19/aocl_trial.dll --output apps/tmp/aocl_screen_new
& 'D:\desktop_app\anaconda\envs\mm_env\python.exe' apps/scripts/benchmark_aocl_lzma.py --mode full --aocl-dll apps/tmp/aocl_lzma_trial_20261020/build19/aocl_trial.dll --output apps/tmp/aocl_full_new
```

## 批量重压缩外层 ZIP 改为仅储存（2026-10-23）

### 背景与根因

批量重压缩通过共享的 `rewrite_zip_members` 重写临时 zipmod。此前临时归档默认使用 ZIP Deflate，替换后的 Unity3D 成员会再次经过外层 Deflate；这对已经在 UnityFS 内部使用 LZMA 的数据属于重复压缩，也会让外层压缩方式依赖原成员是否被替换。

### 解决方案

批量 Unity3D 重压缩调用 `rewrite_zip_members(..., store_all_members=True)`。该模式将新归档的默认压缩方式设为 `ZIP_STORED`，替换成员和未替换成员都以解压后的字节重新写入并标记为 Store。共享函数的默认行为保持不变，因此作者、CSV、PNG 和 Manifest 等其它写回操作不受影响。

### 验证结果

- `apps/backend/tests/test_bulk_unity3d_repack.py`：**26/26 通过**。
- 新增回归覆盖：输入中包含原本 ZIP Deflate 的成员，批量重压缩后检查所有外层成员均为 `ZIP_STORED`，内容和 CRC 仍可正常读取。
- 原有 UnityFS 内容签名、索引刷新、恢复流程、失败保护和重复执行测试全部通过。

### 适用边界

该修改只影响批量 Unity3D 重压缩任务生成的输出归档；它不会把历史 zipmod 自动重写为 Store，也不会改变其它归档写回路径。Unity3D 内部仍按现有 raw LZMA1 方案重压缩，外层 ZIP Store 不等同于取消 UnityFS 内部压缩。
