# PaperHarness (Figo) for Antigravity

**科研论文方法图、局部精修、可编辑 SVG/draw.io 矢量重构与学术会议海报全栈插件**  
*Adapted from [jzx05/PaperHarness (Figo)](https://github.com/jzx05/PaperHarness) (Apache-2.0) for Google Antigravity.*

---

## 核心设计哲学

1. **环境做裁判，智能体只提主张（The environment judges; the agent claims）**：所有最终交付物（规格、局部精修、矢量 SVG/PDF/draw.io、单页学术海报）都必须通过真实无头浏览器（Playwright + Chromium/Chrome）、RapidOCR 与像素几何硬门禁校验，绝不靠“肉眼差不多”收工。
2. **先访谈冻结规格，再绘图（Spec first, frozen by SHA-256）**：先通过多轮决策树确认核心表达（`Must show` vs `Supporting`）并冻结 `figure_spec.json` / `poster_spec.json`，防止模型为了偷懒删减难画的核心模块。
3. **原生双模生图（Zero-Key Built-in + Custom API Dual-Mode）**：
   - **默认零配置模式**：直接由当前 Antigravity 智能体担任规划大脑，无缝调用内置 `generate_image` 工具生成候选图、局部重绘与独立透明素材，再交由本地 Python 硬门禁引擎做 OCR 筛查、对齐羽化粘贴与 25 项几何门禁重构。
   - **自定义 API 并发模式**：若在环境变量（`GEMINI_API_KEY` / `OPENAI_API_KEY`）或 `config.toml` 中配置了生图模型（如 `gemini-3-pro-image` 2K / `21:9`），亦可一键并发批量抽卡。

---

## 包含的 5 大 Skills 与组件

| Skill / 组件 | 触发口令 / 场景 | 复刻能力覆盖 |
| --- | --- | --- |
| **`figo-paper`** | `/figo-paper` 或“给这篇 arXiv/PDF/想法画方法图” | 多源解析（arXiv / PDF / LaTeX / Markdown 想法 / `--mask` 遮盖原图）→ 先验文献调研 → 多轮意图访谈 → 冻结 `FigureSpec`（校验词数、禁 3D/阴影/未声明文字）→ 4 大布局 × 4 大学科风格 × 配色/参考图归纳 → 双模候选图生成与 RapidOCR 标签覆盖率排序 → `blueprint.png` 与 `report.md` |
| **`figo-edit`** | `/figo-edit` 或“修改这张科研图的某个模块/颜色/图标” | 像素级放大网格测量（`view-region` / `measure-region`）→ 消除歧义生成 `plan.json` → 全图无遮罩重绘 → 整体平移对齐 + 边缘中值色偏补偿 + 6px 羽化粘贴回原图（非编辑区像素 100% 不变）→ 偏移 + RapidOCR 文字保留 + 视觉裁判三重门禁 + 多版本 `undo` |
| **`figo-svg`** | `/figo-svg` 或“把这张蓝图/方法图转成可编辑 SVG / PDF / draw.io” | 分区追踪 `layout.json`（含 `grid`/`stack`/`cylinder` 像素测量矢量化与 `cv2.inpaint` 插图裁剪）→ 编译 `ph-*` 语义 SVG（6 套内嵌 TrueType 字体）→ **25 项浏览器几何与保真硬门禁** → XeLaTeX+`dvisvgm` 矢量公式（`place_formulas`）→ 259 个精选图标（`place_icon`）→ 3 轮残差网格对比 → 导出 **SVG / 矢量 PDF / 2x PNG / 经浏览器 MathJax 校验的 `.drawio`** |
| **`figo-poster`** | `/figo-poster` 或“把这篇论文做成单页学术海报 Poster” | 自动裁剪论文 PDF 图表 → 7 张核心证据卡片规格冻结（逐字校验论文数值）→ 顶会海报风格归纳 → 二维码生成 + 4 套 HTML/CSS 候选模板浏览器实测字数容量 → 连续杠杆（`gap` / `figure_scale` / `font_scale`）自主填充 → 海报硬门禁（`FULL` 满版无溢出/无空洞/字号下限/忠实度核查）→ 单页 `poster.pdf` |
| **`figo-library`** | `/figo-library` 或“换一套 Nature/Science 配色 / 搜科研图标 / 拉取顶会图库” | 内置 **22 套顶刊/色盲安全/柔和配色卡**（Nature/NPG、Science/AAAS、NEJM、Lancet、JAMA、Okabe-Ito、Paul Tol、Studio Pastel、小红书柔和色等）、**8 套风格预设**、**259 个精选科研矢量图标**（10 大图标集、93 个概念），并支持按需一键拉取 1.2GB `figo-libraries`（648 张顶会方法图 + 顶会海报库）、Pack 诊断与 `agy-figo web` 浏览器工作台 |

同时内置两个专用智能体：
- **`figo-illustrator`**：全流程科研绘图主智能体 / 子智能体。
- **`figo-svg-reconstructor`**：全自动后台矢量重构子智能体（可由主对话一键委派，在独立上下文中完成数十步 SVG 编译、25 项硬门禁修复与 3 轮残差精修）。

---

## 安装与使用方式

### 1. 本地 Antigravity App / CLI / IDE

```bash
# 从 GitHub 仓库直接安装插件
agy plugin install https://github.com/kgcgz/paper-harness

# 或从本地克隆目录安装并校验
agy plugin validate ./paper-harness
agy plugin install ./paper-harness
```

### 2. 云端 Antigravity Remote Agents（网页端 / 远程对话）

- **账号全局即开即用（Personal Skills）**：核心 5 个 Skills 已支持安装为账号个人 Skills（自带 `scripts/agy-figo` 自动引导器），在任何新建对话中直接描述绘图需求或输入 `/figo-paper`、`/figo-svg` 即可使用。
- **挂载到 Project（推荐重度使用）**：将本仓库添加到 Antigravity **Project Resources**，每次新对话会自动执行 `.agents/environment.json` 预装完整 Python + 浏览器测量 + XeLaTeX 公式渲染环境，并自动加载 `skills/` 与 `rules/`。

### 3. 命令行自检与可选 1.2GB 顶会样本库

```bash
./scripts/agy-figo doctor
./scripts/agy-figo palette list
./scripts/agy-figo icons search "neural network"

# （可选）按需从 ModelScope 或 HuggingFace 拉取 1.2GB 顶会参考图与海报库
./scripts/agy-figo library pull
# 或：./scripts/agy-figo library pull --hub huggingface
```

---

## 致谢与许可证

本项目基于 Apache License 2.0 开源，核心确定性测量、编译与门禁引擎源自 [jzx05/PaperHarness (Figo)](https://github.com/jzx05/PaperHarness)，保留完整上游版权与第三方字体/图标许可证声明（见 [LICENSE](LICENSE) 与 [NOTICE](NOTICE)）。
