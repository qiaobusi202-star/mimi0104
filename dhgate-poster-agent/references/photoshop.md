# Photoshop V1 制作适配

## 范围

`photoshop_engine.jsx` 接收经过 Python 校验的布局：原生文字、矩形/多边形形状、等比嵌入图像、从参考 PSD 复制原生图层/组。每个尺寸先做独立 PSD，保存关闭重开导出，再合并为一个真正多画板主 PSD。当前引擎新建原生画板；要保留现有 PSD 的画板框架，应在工作副本中通过实际软件接口操作，不是本引擎已实现的模板导入功能。

仅生成脚本不会运行 Photoshop。Windows 可用已授权的 Photoshop COM：

```powershell
$posterApp = New-Object -ComObject Photoshop.Application
$posterApp.DoJavaScriptFile((Resolve-Path -LiteralPath './build.jsx').Path)
```

macOS/Windows 也可在 Photoshop 的“文件 → 脚本 → 浏览”执行。没有实际软件时只交布局与 JSX 工作文件，不能称已完成 PSD。软件接口错误和字体替换错误必须保留记录。

## 布局格式

参照 templates/layout.example.json。所有坐标为对应画板本地 px；每个对象 id 唯一；layers 数组按从底到顶绘制。artboard 的 origin 是主 PSD 中的位置；独立导出仍是 board.width/height。路径相对 layout.json；`emit-photoshop` 解析为本次运行机器的绝对路径后嵌入 JSX，迁移到另一机器应重新生成。

text：text、font（PostScript 名）、size、x、y、color；x/y 表示可见文字左上角，tracking 可选。引擎不自动压缩或旋转文本。需要居中时由 AI 根据测试结果求 x，不能用名称“center”代替正确坐标。文本换行统一为 Photoshop 原生换行。

rect：x/y/width/height/color。polygon：至少三个 `[x,y]` 节点，color。image：path、x/y/width/height，等比 contain，保留智能对象。clone：source（参考PSD）、layer_path（逐级层/组名称数组）、x/y；复制原组件不缩放。多个同名 sibling 属于歧义，应先清理副本或使用唯一命名，不靠第一个匹配碰运气。

image 的完整性以素材本身为准。商品隐藏部分不会由 place 自动复原。引擎不进行 AI 抠图/扩图、不重构光影、不自动生成任意蒙版。负责写 layout 的 agent 先准备合格素材，必要时用原生软件制作。

## 字体与样稿

构建前逐一在 `app.fonts` 核对 PostScript 名，复制组件时递归核对其文字字体。缺失直接失败，禁止软件静默替代。完整性和覆盖另按 fonts.md 验证。配置 `edit_test` 可在构建后创建独立测试副本：指定第一画板中的 replace_layer_id（默认 headline），保留该层原字体替换文案，同时新增英文数字与显式中文文本，并覆盖 layout 中直接使用的各字体/字重。保存关闭重开后核对内容与字体并导出。它仍不替代人工检查缺字和视觉；clone 引入的其他字体也应补充实际改字测试。

第一画板应是至少 400×400 的代表画板，给独立测试文字留空间；仅窄条任务应单独制作字体证明文件，不把测试字挤在35px条中。正式使用须在独立副本修改已有标题层，测删除、插入和替换。测试新增中文用明确中文字体；英文展示字体不假定支持中文。

## 对象与运行保障

引擎只关闭自己创建/打开的文档；拒绝输出目录已有文件，避免覆盖手工修订。运行前生成到新的版本目录，确保不存在；最终记录 app.version、文本字体、尺寸与重开结果。恢复 Photoshop 对话框、尺标、字体单位偏好。发生错误保留失败日志与已写文件，清理自己创建的未保存工作文档，不影响用户已打开文档。

主 PSD 的保存重开会导出全画布预览；各画板导出来自合并前保存重开的独立源稿。还需按主 PSD 画板逐一核对导出一致性；正式交付优先从最终保存重开的主 PSD 按实际画板导出。若使用独立 PSD 的导出，必须与最终主稿对应画板逐张比对；主稿经手改后，从手改稿重新导出受影响画板。

另行使用参考模板时必须核查唯一画板与正确尺寸。当前引擎只操作新建主稿，不直接改参考。若 native artboard 创建在某 Photoshop 版本失败，先保留最小失败样稿并修复，不悄悄改用普通组伪装多画板。
