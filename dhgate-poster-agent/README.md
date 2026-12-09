# DHgate 活动海报制作 Agent

这是一个可由 AI 助手执行的 Agent Skills 技能包，附跨操作系统 Python 工具和 Photoshop 原生制作适配。不是独立聊天模型，不包含模型服务、密钥、云端队列或一个独立桌面应用。运行任务仍需要具有适当工具权限的宿主 AI。

## 最快开始

1. 将完整 `dhgate-poster-agent` 文件夹安装到目标平台支持的技能目录。不要只复制 SKILL.md，参考、脚本和资源也需要保留。
2. 在新会话或刷新技能后，明确调用本技能。若宿主不原生识别 Skills，把完整目录提供给它，要求先读 SKILL.md。新主题先读包内视觉知识库、按钮与居中规程和相近样图，再打开当次项目材料。
3. 提供活动文案、商品、尺寸表和认可参考，说明先看方案还是直接制作。可以发送：

> 使用 dhgate-poster-agent。商品和尺寸表见附件。沿用文具那套文字层级，但根据商品重新配色。先做两版完整视觉稿，选定后做一个多画板 PSD。主标题……，副标题……。

4. 新建任务工作区：

```text
python scripts/poster_agent.py doctor
python scripts/poster_agent.py init "./jobs/winter-bags"
python scripts/poster_agent.py validate "./jobs/winter-bags"
python scripts/poster_agent.py plan "./jobs/winter-bags"
```

`init` 生成的需求是未填写模板。补全真实主题、copy、sizes 后 validate 才会通过。脚本可用 Python 3.10+；Windows 可用 `py -3`，macOS/Linux 常用 `python3` 代替命令中的 python。

## 安装与平台边界

| 宿主 | 方式 | 本包的支持范围 |
|---|---|---|
| Codex | `install --host codex` 默认复制到用户 `.codex/skills`，适合本机运行时；当前公开文档中的 `.agents/skills` 目录可通过 `--dest` 指定 | 通用技能及脚本；本机安装验收另见 validation-report.md |
| Claude Code | `install --host claude` 复制到用户 `.claude/skills`；调用 `/dhgate-poster-agent` | 按公开 Skills 目录适配；未在 Claude 客户端实跑 |
| Gemini CLI | `install --host gemini` 复制到用户 `.gemini/skills`；用 `/skills list` 检查、必要时 `/skills reload` | 按公开 Skills 目录适配；未在 Gemini 客户端实跑 |
| 其他支持 Agent Skills 的客户端 | `install --host generic --dest <平台要求的技能根目录>` | 标准 SKILL.md + 相对资源；宿主兼容性需自检 |
| ChatGPT/Claude 等普通网页对话 | 提供本包文件，使用 `adapters/manual-entry.md` 的入口说明；支持技能上传时按其当前产品指引导入 | 有文件/脚本工具才可运行相应步骤；只有聊天或图片功能时仅完成方案与规范 |
| 自建 API agent | 按 `adapters/tool-contract.md` 绑定真实的文件、生图、设计软件和视觉检查工具 | 提供接口契约，不包含已接通的模型 API 服务 |

安装例：`python scripts/poster_agent.py install --host codex`。已存在且内容相同则保持；不同则停止并报告差异，不覆盖。可用 `--dest` 指定项目级目录；脚本只复制本包，不修改 CLAUDE.md、GEMINI.md 或用户 AGENTS.md。

Windows/macOS/Linux 可运行通用 Python 工具。Photoshop JSX 需要真正安装的桌面 Photoshop；Linux 不能因此宣称能原生制作或验证 PSD。Windows 可使用 Photoshop COM；macOS 可在 Photoshop 的“文件 → 脚本 → 浏览”执行生成的 JSX；实际版本须做小样。Figma/Illustrator 路径需对应平台的原生接口，V1 不把它们列为已实现自动制作适配。

## 目录

```text
SKILL.md                       AI 的工作入口
references/                    工作流、设计、字体、素材、尺寸、版本、验收、平台与案例
scripts/poster_agent.py         任务管理、检查和安装工具
scripts/photoshop_engine.jsx    原生文本/形状/智能对象/多画板 PSD 引擎
templates/                     需求、素材台账、清单、验收、布局与状态模板
assets/cases/                  14 张代表样图及来源映射
assets/components/             两种标准 CTA 的原生 PSD 和透明预览
assets/fonts/                  可分发的真实完整字体与对应 OFL
adapters/                      普通对话入口和自建工具契约
evals/                         行为场景与可执行测试
validation-report.md            本版本实际验证范围和未验证项
```

## 制作与验收

原生制作需要 AI 根据获选稿填写 `layout.json`，而不是直接采用通用演示构图。运行：

```text
python scripts/poster_agent.py emit-photoshop "layout.json" --out "build.jsx"
```

生成 JSX 后由宿主调用 Photoshop。示例布局只用于验证链路；完整人物、真实商品、阴影和原按钮都应由实际素材与需求指定。Photoshop 引擎支持原生文字、矩形/多边形、等比嵌入图像和原参考图层组复制；不含生图、自动抠图、任意矢量导入和自动视觉审美判断。

主 PSD 保存重开后，应在独立副本完成新增文字测试，检查导出再填写 verification.json。`qa` 会把未检验或证据过期列为失败；不能通过填“通过”替代实际操作。规范见 references/quality.md。

```text
python scripts/poster_agent.py qa "./jobs/winter-bags" --delivery "./jobs/winter-bags/delivery/正式交付"
```

总交付文件夹下用 `正式交付` 放 PSD 和对应 PNG，用同级 `字体包` 放本稿所用的可分发完整字体、许可及用字清单。总览、制作说明与验收记录放在总交付文件夹外。同尺寸的不同资源位或语种按 `placement_id` 一对一匹配。只交 PSD 时使用 `source_only`，逐画板和改字验收照常。细节见 [验收](references/quality.md)。旧 `package` 命令用于兼容历史工作流。

## 技能维护

先复制现有任务有效源稿再修改。将你的手工修订记录为“范围 + 前后差异 + 证据 + 是否长期适用”；单尺寸调整不自动升级成全局风格规则。用户认可后才改变认可基准。字体和商品来源保留边界，不能将历史错误复用为规范。

运行 `python -m unittest discover -s evals -v` 验证工具逻辑。新平台还需执行至少一个真实样稿及其保存重开检查；本包不能替宿主授予文件或软件权限。

## 文档来源

截至 2026-10-30 核对：[Agent Skills 标准](https://agentskills.io/specification)、[OpenAI Skills](https://learn.chatgpt.com/docs/build-skills)、[Claude Code Skills](https://code.claude.com/docs/en/skills)、[Gemini CLI Skills](https://geminicli.com/docs/cli/tutorials/skills-getting-started/)。客户端目录和功能可能变化，安装前以当前官方说明和本机运行时实际识别结果为准。

此包内的海报缩略图仅作为用户现有项目参考，不授予第三方品牌、商品照片或人物素材的再分发许可。字体遵守各自附带 OFL；不打包 Windows 商业系统字体。跨团队分发前可移除私有 cases 目录，并同步填写自己的案例索引。
