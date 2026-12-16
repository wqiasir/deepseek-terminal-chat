# ds-chat

一个轻量的 **DeepSeek 终端聊天 CLI**：支持流式输出、深度思考、联网搜索与引用来源、多行编辑、历史会话自动保存与恢复。

整个项目只有一个核心模块 `ds_chat.py`，依赖少、安装简单，适合在本地终端快速与 DeepSeek 对话。

## 功能特性

- **流式对话**：逐字输出回复，实时显示思考过程、token 用量与联网搜索引用
- **深度思考**：默认开启，可用 `--no-think` 关闭；使用官方 `thinking` 参数
- **联网搜索**：默认关闭，可用 `--search` 开启；仅 `deepseek-flash` 支持
- **多行输入**：支持多行编辑与多行粘贴，`Enter` 发送，`Ctrl+Enter` / `Alt+Enter` 换行
- **斜杠命令**：对话中输入 `/help`、`/clear`、`/compact`、`/exit`
- **历史会话**：每轮对话自动保存为 Markdown，支持 `--log` 查看与 `--resume` 恢复
- **上下文压缩**：对话过长时自动摘要，也支持手动 `/compact`；摘要保留系统提示词
- **模型切换**：支持通过 `-m` 在 `deepseek-flash` 与 `deepseek-v4-pro` 之间切换
- **引用来源**：搜索回答中的 URL 引用会在终端列出，并写入会话 Markdown

## 安装

### 环境要求

- Python 3.9 及以上
- 可访问 DeepSeek API

### 从源码安装（推荐开发使用）

```bash
git clone https://github.com/wqiasir/deepseek-terminal-chat.git
cd deepseek-chat
pip install -e .
```

安装后会注册命令行入口 `ds-chat`，可在任意目录直接执行。

### 仅安装依赖后运行

```bash
pip install "openai>=1.0" "prompt_toolkit>=3.0"
python ds_chat.py
```

## 配置 API Key

程序按以下顺序查找 API Key：

1. `--api-key` 参数
2. 环境变量 `DEEPSEEK_API_KEY`

推荐使用环境变量：

```bash
# Linux / macOS
export DEEPSEEK_API_KEY="sk-xxxx"

# Windows PowerShell
setx DEEPSEEK_API_KEY "sk-xxxx"
```

也可以通过环境变量 `DEEPSEEK_BASE_URL` 或参数 `--base-url` 覆盖 API 地址；默认地址为 `https://api.deepseek.com`。

> 说明：思考参数 `thinking` 和联网搜索工具 `deepseek_web_search` 是 DeepSeek 官方 API 的能力。如果 `--base-url` 指向其他兼容服务，需确认该服务是否支持这些扩展字段。

## 快速开始

```bash
# 默认配置进入对话（deepseek-flash，思考开启，联网搜索关闭）
ds-chat

# 使用其他模型（deepseek-v4-pro 不支持服务端联网搜索）
ds-chat -m deepseek-v4-pro

# 关闭深度思考
ds-chat --no-think

# 开启联网搜索（仅 deepseek-flash 支持）
ds-chat --search

# 联网搜索 + 非思考模式
ds-chat --search --no-think

# 指定系统提示
ds-chat --system "你是一个严谨的编程助手"

# 查看历史会话
ds-chat --log

# 按哈希恢复历史会话
ds-chat --resume d508e78fa0
```

## 命令行参数

| 参数 | 默认值 | 说明 |
|---|---|---|
| `-m, --model` | `deepseek-flash` | 模型名称；常用 `deepseek-flash`、`deepseek-v4-pro` |
| `--base-url` | `https://api.deepseek.com` | API 基础地址，也可用 `DEEPSEEK_BASE_URL` 覆盖 |
| `-k, --keep-turns` | `6` | 触发摘要时保留最近多少轮原文 |
| `-s, --summarize-after` | `12` | 总轮次超过该值后触发摘要；`0` 表示关闭自动摘要 |
| `--max-tokens` | `8192` | 单次回复的最大输出 token 数 |
| `--system` | 无 | 系统提示词，用于设定助手人设；摘要后仍会保留 |
| `--think / --no-think` | 开启 | 深度思考模式开关 |
| `--search / --no-search` | 关闭 | 联网搜索开关；仅 `deepseek-flash` 支持 |
| `--show-reasoning / --no-show-reasoning` | 开启 | 是否打印思考过程 |
| `--log` | 关闭 | 列出历史会话后退出 |
| `--resume HASH` | 无 | 按哈希（可只给前缀）恢复历史会话；该会话序号会变为 1 |
| `--api-key` | 无 | 显式传入 API Key |
| `-h, --help` | - | 查看帮助 |

> **关于深度思考与联网搜索**
>
> - `deepseek-flash` 支持思考/非思考两种模式；程序通过官方 `thinking` 参数控制。
> - `deepseek-flash` 支持服务端联网搜索；搜索使用 `deepseek_web_search` 工具，由服务端自动完成，回答末尾会列出引用来源。
> - `deepseek-v4-pro` 不支持服务端联网搜索；使用 `--search` 时程序会提示并忽略搜索开关，仍可正常对话。
> - 历史摘要在内部使用非思考模式，减少额外耗时和 token 消耗。

## 斜杠命令

对话输入框中以 `/` 开头即可触发命令，命令不会发送给模型，也不消耗 token。

| 命令 | 作用 |
|---|---|
| `/help`（或 `/?`） | 显示命令帮助 |
| `/clear`（或 `/reset`） | 清空当前上下文（保留系统提示），并立即保存当前会话状态 |
| `/compact`（或 `/summarize`） | 立即压缩历史对话，保留最近 `--keep-turns` 轮原文，并立即保存当前会话状态 |
| `/exit`（或 `/quit`） | 退出对话 |

也可以直接输入 `exit`、`quit`、`退出` 结束对话。

## 多行输入

- `Enter`：发送消息
- `Ctrl+Enter`：换行
- `Alt+Enter`：换行（终端无法区分 `Ctrl+Enter` 时使用）
- 粘贴多行内容会保留在编辑区，可继续手动编辑，按 `Enter` 才发送

> 不同终端对 `Ctrl+Enter` 的编码不同。若 `Ctrl+Enter` 没有换行，请改用 `Alt+Enter`。

## 历史会话

### 保存位置

每次成功对话后，会话会保存到项目根目录下的 `history/`：

```
history/
├── <第一次输入总结>.md      # 会话记录（Markdown）
└── sessions_index.json      # 序号、文件名、哈希、消息索引
```

文件名规则：取第一次用户输入的首行，清理非法字符后截断 24 个字符；重名时追加 `-2`、`-3`。

### Markdown 格式

- 用户输入：右侧标注“用户”，正文用引用块美化
- DeepSeek 输出：正文原样保存
- 联网搜索回答末尾会追加引用来源列表

示例：

```markdown
<div align="right">🧑 用户</div>

> 请解释一下什么是流式输出

流式输出是指服务端分帧持续推送内容，客户端边接收边渲染……

**引用来源：**

1. [示例标题](https://example.com/article)
```

> 引用来源仅在开启联网搜索且服务端返回 citations 时写入。

### 查看与恢复

```bash
# 查看历史会话：序号、文件名、哈希
ds-chat --log

# 按哈希（支持前缀）恢复
ds-chat --resume d508e78fa0
```

恢复某次会话后，该会话序号会变为 `1`，其余会话按相对顺序重新编号。

### 隐私提示

`history/` 包含完整对话内容，默认已在 `.gitignore` 中忽略，不会提交到仓库。发布或分享项目前请确认没有把会话文件纳入版本控制。

## 输出格式

开启思考过程时，终端输出形如：

```
DeepSeek：
***
（思考内容）
***
--- 思考过程结束 ---
DeepSeek：正文内容 // 输入 10 tokens，输出 20 tokens
```

开启联网搜索并返回引用时，回答末尾会追加：

```
来源：
  [1] 文档标题
      https://example.com/page
```

当回复因达到 `--max-tokens` 被截断时，程序会输出提示：

```
[系统] 已达到 --max-tokens=8192 上限，回复可能被截断。
```

按 `Ctrl+C` 中断正在生成的回复时，本轮不会写入上下文和历史记录。

关闭思考展示（`--no-show-reasoning`）时只输出正文与用量；但模型仍会进行思考，除非同时使用 `--no-think`。

## 项目结构

```
.
├── ds_chat.py          # 全部核心实现（参数解析、对话、命令、会话保存）
├── pyproject.toml      # 打包配置、依赖与命令行入口
├── README.md           # 项目说明
├── .gitignore          # 忽略依赖产物、工具目录与会话记录
└── history/            # 运行时自动生成，默认不入库
    ├── <会话总结>.md
    └── sessions_index.json
```

`.codeartsdoer/`、`.security/` 等为本机工具生成的目录，已在 `.gitignore` 中忽略，不属于项目源码。

## 环境变量

| 变量 | 说明 |
|---|---|
| `DEEPSEEK_API_KEY` | API Key（推荐） |
| `DEEPSEEK_BASE_URL` | 可选，覆盖默认 API 地址 |

## 常见问题

**Q：启动时报 `Invalid port ':1]'` 或 OpenAI 客户端初始化失败？**

通常是环境变量 `NO_PROXY` 中包含 `[::1]` 这类 IPv6 方括号写法，httpx 会将其误解析为非法端口。程序启动时会自动清理这类写法；若仍出现，可手动把 `NO_PROXY` 中的 `[::1]` 去掉。

**Q：`--search` 开启后没有联网搜索？**

联网搜索仅 `deepseek-flash` 支持；使用 `deepseek-v4-pro` 时程序会忽略 `--search` 并提示。若仍在使用旧版本的 `--search-field` 参数，请改用 `--search`。

**Q：为什么 `--think-field`、`--search-field`、`--think-model` 不可用了？**

DeepSeek 官方 API 已经提供明确的 `thinking` 参数和 `deepseek_web_search` 工具，旧的字段猜测参数已移除。思考/搜索请直接使用 `--think`/`--no-think` 和 `--search`/`--no-search`；切换模型请使用 `-m`。

**Q：`--no-think` 和 `--no-show-reasoning` 有什么区别？**

`--no-think` 会通过官方参数真正关闭模型的思考模式；`--no-show-reasoning` 只是不在终端显示思考过程，模型仍会思考。

**Q：联网搜索的引用保存在哪里？**

引用会在本次回答末尾显示在终端，并写入对应会话的 Markdown 文件；历史消息索引只保存纯对话内容。

**Q：`Ctrl+Enter` 不换行？**

部分终端会把 `Ctrl+Enter` 与 `Enter` 发送为同一控制字符，无法区分。请改用 `Alt+Enter`。

**Q：会话文件会不会被提交？**

不会。`history/` 与会话索引已在 `.gitignore` 中忽略。

## 开发

```bash
# 以可编辑模式安装
pip install -e .

# 运行
python -m ds_chat
# 或
ds-chat
```

项目为单文件实现，暂无自动化测试套件；修改后建议至少验证：

```bash
python -c "import py_compile; py_compile.compile('ds_chat.py', doraise=True)"
python ds_chat.py --help
python ds_chat.py --log
```

## 许可证

当前仓库尚未附带许可证文件。发布到 GitHub 前，建议根据你的意愿添加 `LICENSE`（例如 MIT、Apache-2.0 等），并在本小节补充说明。

## 贡献

欢迎提交 Issue 或 Pull Request。建议在提交前：

1. 保持单文件、低依赖的实现风格；
2. 不提交 `history/` 中的真实会话内容；
3. 不提交任何 API Key 或密钥信息。
