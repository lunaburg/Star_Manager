# HS2 FavorHide Thumbnail Badges 1.2.0

将 HS2 FavorHide 1.2.7 扩展到捏人的头发页，并为服装、头发缩略图增加状态角标：

- 头发支持后发、前发、侧发、扩展发四类，接入原插件的收藏、隐藏、All / Favorites / Hidden / Filtered 筛选及侧栏、文件夹管理流程。
- 原版与模组头发均沿用原插件的 GUID / Category / Slot 身份和收藏、隐藏记录；不同头发类别及服装之间不会因 Slot 相同而串标。文件夹管理窗口的头发类别徽标沿用原插件回退显示（`#300`–`#303`）。

- 鼠标未悬停：已收藏物品右上角常显金色实心星星；未收藏物品不显示入口。眼睛平时隐藏。
- 鼠标悬停在缩略图上：右上角显示星星（已收藏为金色实心，未收藏为白色空心），右下角显示白色眼睛；仅已隐藏时在眼睛上叠加红色斜线。
- 点击星星收藏/取消收藏；点击眼睛隐藏/取消隐藏。动作使用原插件逻辑，收藏和隐藏仍按原插件规则互斥。
- 鼠标离开后收起操作入口，仅保留已收藏的金色星星；常显星星没有按钮底盘。
- 收藏、隐藏、取消标记、批量和文件夹操作后刷新；滚动换绑时更新，空格子清除。
- 图标仅悬停时接收点击，点击图标不会向下触发换装；缩略图其余区域保留原来的点击/滚轮行为。图标随缩略图容器裁剪，不改变原版 NEW 标记。

这是配套扩展，不替换原版 DLL，不修改原插件 XML，也不安装进 Star Manager 的自动插件清单。

## 安装

1. 退出 HS2。
2. 保留已有的 `HS2_FavorHide.dll`。
3. 将本包 `BepInEx/Plugins/HS2_FavorHide.Badges.dll` 复制到游戏的 `BepInEx/Plugins/`；已有旧版扩展时覆盖同名文件，只保留一份扩展。
4. 启动游戏，进入捏人服装页或头发页。头发支持自动启用，与角标显示开关相互独立。

F1 配置中找到 **HS2 FavorHide Thumbnail Badges**：

| 设置 | 默认值 | 用途 |
| --- | --- | --- |
| Show favorites | true | 显示常驻收藏星标和悬停收藏入口 |
| Show hidden | true | 显示悬停隐藏入口 |
| Size | 22 | 角标大小，14–36 UI 像素 |

配置文件：`BepInEx/config/star.manager.hs2.favorhide.badges.cfg`。修改配置即时刷新。

卸载时退出游戏后移除 `HS2_FavorHide.Badges.dll` 即可；收藏、隐藏记录继续由原插件管理。卸载后原插件恢复仅处理服装，已保存的头发记录保留，但头发页不再提供收藏、隐藏和筛选入口。

## 构建与验证

在仓库 `apps/` 目录执行，`GameDir` 换成实际游戏目录：

```powershell
dotnet build tools/favorhide-thumbnail-badges/HS2_FavorHide.Badges.csproj -c Release -p:GameDir="E:\game\HoneySelect 2 DX - TSYMQ"
dotnet run --project tools/favorhide-thumbnail-badges/validation/Validation.csproj -c Release -- "E:\game\HoneySelect 2 DX - TSYMQ" "tools/favorhide-thumbnail-badges/bin/Release/net472/HS2_FavorHide.Badges.dll"
```

验证和只读 inspection 工具使用本机已有 coverlet.collector 6.0.0 内的 Mono.Cecil；如路径不同，用 `-p:CecilPath="完整 Mono.Cecil.dll 路径"` 指定。插件本身不依赖 Cecil。

验证读取真实原插件与游戏程序集，核对 DLL 身份、状态 API、UAR 身份转换、原插件的列表范围入口、游戏头发控制器和四类 Category、行绑定签名；行为检查编译同一份扩展源码，使用 Unity/BepInEx/Harmony stand-in，覆盖头发范围补丁注册、四类头发的原版/模组身份与操作、服装状态隔离、池化、清空、状态变更、刷新合并、配置、重新激活、类别边界、点击/裁剪属性、几何与清理。

已验证编译 0 警告 / 0 错误，290 项隔离检查通过。未启动游戏，未安装到游戏目录；原插件 Harmony 范围补丁的实际执行、头发侧栏位置、筛选/文件夹实际流程、材质、Mask、缩放、VR 显示及第三方插件共存仍需游戏内验收。此扩展不涉及发色预设、发丝纹理、眉毛或其他非 `CvsH_Hair` 列表。

## 游戏内验收

1. 在 All 视图查看未收藏且未隐藏的衣服：无悬停时没有图标；悬停时出现白色空心星星和不带斜线的白色眼睛。
2. 点击空心星星收藏，确认变成金色实心，鼠标离开后仍显示；点击金色星星取消收藏，移开后不显示图标。
3. 悬停时点击眼睛隐藏衣服，确认眼睛叠加红色斜线；在 All / Hidden 中悬停对应衣服并再次点击眼睛可取消隐藏，红色斜线随即消失，移开后眼睛应始终收起。
4. 搜索后批量收藏/隐藏，核对当前结果与角标一致。
5. 快速上下滚动、切换衣服类别、切换 All / Favorites / Hidden / Filtered，检查没有残留错标。
6. 确认点击星星或眼睛只执行对应动作，点击其余区域才换装，悬停名称、滚轮、NEW 标记保持正常。
7. 分别进入后发、前发、侧发和扩展发，确认有原插件侧栏及相同的悬停操作；对原版和模组头发各测试收藏、取消收藏、隐藏、取消隐藏与四种筛选。
8. 在头发页执行文件夹加入/移除、批量操作，快速切换四类头发和服装页，检查列表及角标一致，头发侧栏不遮挡选发/颜色控件。
9. 重启游戏后检查头发收藏和隐藏记录仍在，且相同编号的不同类别及服装没有串标。

详细实现与边界见 `apps/docs/favorhide-thumbnail-badges.md`。
