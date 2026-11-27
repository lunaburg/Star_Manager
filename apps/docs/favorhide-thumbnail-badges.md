# HS2 FavorHide 服装与头发扩展

## 2026-10-30：1.2.0 将收藏、隐藏、筛选和缩略图操作扩展到头发

背景：用户希望 HS2 FavorHide 也能管理头发，并保留已确定的常驻金色收藏星标、悬停空心星星及按隐藏状态划红线的眼睛。

根因：原插件 `FavorHideHooks.IsTargetController(CustomSelectScrollController)` 仅检查 `GetComponentInParent<CvsC_Clothes>()`。列表创建前的缓存/隐藏过滤入口 `OnListCreating` 与创建后的侧栏入口 `OnListCreated` 均通过这个范围判断。头发 `CvsH_Hair.UpdateHairList` 使用相同 `CustomSelectScrollController.CreateList`；实际初始化类别数组为 300、301、302、303（后发、前发、侧发、扩展发）。原插件的身份转换、筛选和侧栏代码没有对应的服装控制器依赖。

静态来源：原插件身份仍为下文 SHA-256 / MVID；游戏 `Assembly-CSharp.dll` SHA-256 为 `D7E7E0D51403A0A3A71935A14487F063C6BF6F93F004B98B8F4B8B89047AF770`、MVID `f4b3ed4e-0357-48ed-a610-b0642947f317`。REA 原插件入口证据 `ev_975cc8f25dc52ee3d5565fe0f2cd99edeb67808e5aa177be64e5e90a9eb416b5`，头发控制器证据 `ev_e6c3471d0aaa791ab31bbf94995dbd6c51651cdbb114cdf3931aeeac787cf264`；只读 Cecil 检查补充核对实际类别常量与数组字节。这些证据只证明静态调用关系，不代表游戏内执行成功。

解决方案：在现有配套 DLL 中为原插件 `IsTargetController` 增加 Postfix，原返回值为 false 且控制器位于 `CvsH_Hair` 下时改为 true；原有 true 值保留。启动时在捏人列表创建前安装补丁，沿用原插件的列表缓存、筛选、侧栏、文件夹及保存流程，不自行重建列表。缩略图绑定范围同步允许 `CvsC_Clothes` / `CvsH_Hair`，其余面板清除已有角标。没有另建状态文件，没有改写原 DLL；头发功能不随角标显示开关关闭。文件夹管理窗口的头发类别名称仍按原插件回退为 `#300`–`#303`。卸载扩展后记录保留，但原插件恢复只处理服装。

验证：真实游戏引用 Release 构建 0 警告 / 0 错误；290 项检查通过。新增真实原插件范围入口/侧栏调用契约、真实头发控制器/四类数组核对，以及范围补丁注册、头发允许/无关面板拒绝/保留原 true 值。四类头发分别覆盖原版与 UAR 模组身份、相同 Slot 的类别隔离、收藏/隐藏互斥、悬停显隐、红线变化、空绑定清除与重绑，以及服装状态不受头发操作影响。原有几何、点击、状态同步和清理检查继续通过。Unity/BepInEx/Harmony 使用 stand-in，未实际运行原插件过滤/文件夹流程或游戏画面。

交付：`apps/artifacts/HS2_FavorHide.Badges-1.2.0.zip`，覆盖旧扩展同名 DLL，保留 `HS2_FavorHide.dll` 1.2.7。未安装到游戏。适用范围仅捏人四类头发与服装，不包括发色预设、发丝纹理、眉毛等其他列表；实际 Harmony 执行、头发侧栏位置、筛选/文件夹、重启持久化、VR 和第三方插件共存按扩展 README 验收。Star Manager 自动安装清单保持原样。

## 2026-10-29：1.1.1 眼睛按隐藏状态显示红色斜线

背景：1.1.0 的眼睛始终带斜线，不能区分物品当前是否隐藏。用户要求未隐藏时眼睛无红线，已隐藏时才有红线。

解决方案：绑定组件保留原插件 `IsHidden` 查询结果，传给图形组件独立的隐藏状态。眼睛主体为白色，只有已隐藏时叠加红色斜线；状态变化时标记网格重绘。悬停显隐、收藏星标及点击切换操作延续 1.1.0 规则。空绑定清除隐藏状态，复用绑定从当前物品重新读取。

验证：新增检查普通物品、隐藏的原版物品、保存后取消隐藏，以及点击隐藏/取消隐藏后的眼睛网格，核对红色顶点仅在隐藏时出现，并核对斜线的四个三角形。真实引用构建和隔离验证通过；未运行游戏。交付包为 `apps/artifacts/HS2_FavorHide.Badges-1.1.1.zip`，替换旧扩展同名 DLL。

## 2026-10-29：1.1.0 改为常驻收藏状态与悬停操作入口（历史实现）

背景：用户要求避免操作按钮常驻：已收藏时右上角显示金色星星；未收藏时仅在鼠标悬停缩略图后显示空心星星和右下角红色划线眼睛。

解决方案：未悬停时仅已收藏物品显示无按钮底盘的金色实心星星；悬停后显示星星（已收藏金色实心、未收藏白色空心）与右下角红色划线眼睛。离开后隐藏操作入口。眼睛在已隐藏物品上也只随悬停出现。两种入口分别调用原插件 `ToggleFavorite(CustomSelectInfo)` / `ToggleHidden(CustomSelectInfo)`，保留保存、互斥和刷新规则。

缩略图 `BadgeBinding` 实现 pointer enter/exit，原 `Image` 即使不是 raycast target 也能接收悬停；普通点击仍通过父 Toggle 执行换装。仅图标实现 pointer down/up/click，消费图标点击，防止下传至换装。鼠标跨入图标时缩略图仍是其祖先，维持悬停；格子换绑或清除后取消未完成的按压，避免按下后滚动导致对新物品执行动作。卸载/清除时恢复原图 raycast 设置。悬停切换只更新显示，原状态查询仍在绑定或保存后发生。

验证：真实游戏引用编译通过；隔离验证扩展了 hover、点击动作、原版 Toggle 签名、原版互斥、白色空心/金色实心几何、按下换绑取消、非悬停不拦截输入及卸载恢复检查。行为测试使用 stand-in，尚未进行 Unity 实机验收。当前交付为 `apps/artifacts/HS2_FavorHide.Badges-1.1.0.zip`；覆盖旧扩展的同名 DLL，保留原 `HS2_FavorHide.dll`。

## 2026-10-29：1.0.0 收藏和隐藏状态直接显示在缩略图上（历史实现）

背景：用户提供的 HS2 FavorHide 1.2.7 能收藏、隐藏、按文件夹管理服装，但需要通过侧栏或管理窗口判断状态。需求是在服装格子上直接显示收藏与隐藏角标。

目标 DLL 最初位于下载目录，实施时该文件已不在原位置。游戏目录找到哈希完全一致的副本：SHA-256 `BC1138FAD022C9E46030827AD08089E9F3B1992F9A25B183B8E0E86009206B79`，MVID `549b9b6d-bd66-48a2-85d6-22ebed84df93`。REA 元数据证据 `ev_c1b7f564c10e738036780e97af0bf1955a561c5411581309f5f83de17938a3b5`。只读 Cecil 检查进一步确认原插件 GUID `com.kumiho.bepinex.hs2.favorhide`、内部状态 API 和仅限 `CvsC_Clothes` 的范围。

根因与技术边界：游戏使用池化行，`CustomSelectScrollViewInfo.SetData(int, ScrollData, Action<bool>, Action<string,int>, Action)` 为每列绑定当前物品；`rows[column].imgThumb` 是实际缩略图。仅在格子创建时设置角标会在滚动复用后残留。原 `SetData` 遇到空数据提前返回，不能依赖 `RowInfo.info` 被清空，必须读取本次 `ScrollData`。

解决方案：新增独立配套 BepInEx 扩展 [HS2_FavorHide.Badges](../tools/favorhide-thumbnail-badges/README.md)，源码位于 `apps/tools/favorhide-thumbnail-badges/`。

- 对原插件声明最低 1.2.7 硬依赖，缓存其 `GetItemIdentity`、`IsFavorited`、`IsHidden` 委托。身份转换完全交给原插件，包含 UAR 原始 Slot 和原版专用 GUID，不自行解析 XML。
- 在游戏 `SetData` Postfix 中绑定本次物品或清除空绑定。仅在 `CvsC_Clothes` 层级下启用；移出范围时清除已有角标。
- 每个缩略图只创建一个 `BadgeBinding`，两种角标按首次需要创建并复用。右上金色星星、右下红色划线眼睛，默认 22 UI 像素，可在 F1 中设置 14–36 及分别开关。
- 角标为无字体、无贴图的 `MaskableGraphic` 几何；禁用 raycast，LayoutElement 忽略布局，不改 NEW 标记、Toggle 或事件监听。
- 原插件 `SaveFavorites` / `SaveHidden` Postfix 将扩展设为 dirty，在一个 `LateUpdate` 中刷新活动绑定，合并批量保存。无状态变更时不轮询每个格子；格子重新激活时读取最新状态。
- 析构时撤销自身 Harmony 补丁并删除角标组件/对象；未修改原 DLL、收藏/隐藏文件、原图缓存或游戏安装目录。

验证结果：真实游戏引用 Release 构建 0 警告 / 0 错误。验证程序通过 75 项检查，包括原版哈希、真实方法/字段契约、原始 Slot 与原版身份、池化换绑、空数据清空、同格子保存刷新、批量刷新合并、配置开关和大小、非活动后恢复、服装范围、raycast/Mask/layout 属性、14/22/36 像素网格几何，以及卸载清理。行为检查使用同一份扩展源码与引擎 stand-in，不等于 Unity 或 Harmony 在游戏内执行成功；静态检查不能替代画面验收。

交付：`apps/artifacts/favorhide-badges-1.0.0/` 和对应 ZIP，包含 `BepInEx/Plugins/HS2_FavorHide.Badges.dll` 及说明。保留原 `HS2_FavorHide.dll`，退出游戏后复制扩展 DLL，再启动游戏。扩展不属于 Star Manager 自动安装的 companion 插件，不更改其安装清单。

适用边界：目前契约和原版身份仅对给定 1.2.7 DLL 以及当前 HS2 游戏程序集做了静态核对。Filtered 中隐藏物品仍由原插件排除，因此要在 All / Hidden 中查看隐藏角标。未启动游戏，实际层级、Mask、材质、缩放、VR 和第三方补丁共存仍需按扩展 README 的游戏内验收步骤确认。
