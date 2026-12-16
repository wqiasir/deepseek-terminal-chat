# ds-chat

一个轻量的 **DeepSeek 终端聊天 CLI**：支持流式输出、深度思考/智能搜索开关、多行编辑与粘贴、历史会话自动保存与恢复。

整个项目只有一个核心模块 `ds_chat.py`，依赖少、安装简单，适合在本地终端快速与 DeepSeek（或兼容 OpenAI 协议的服务）对话。

## 功能特性

- **流式对话**：逐字输出回复，实时显示思考过程与 token 用量
- **深度思考 / 智能搜索开关**：可通过参数开启或关闭，字段名可按后端实际支持情况配置
- **多行输入**：支持多行编辑与多行粘贴，`Enter` 发送，`Ctrl+Enter` / `Alt+Enter` 换行
- **斜杠命令**：对话中输入 `/help`、`/clear`、`/compact`、`/exit`
- **历史会话**：每轮对话自动保存为 Markdown，支持 `--log` 查看与 `--resume` 恢复
- **上下文压缩**：对话过长时自动摘要，也支持手动 `/compact`
- **可配置模型**：支持通过 `-m` 切换模型与 `--base-url` 指向兼容服务

## 安装

### 环境要求

- Python 3.9 及以上
- 可访问 DeepSeek API（或兼容 OpenAI 协议的服务）

### 从源码安装（推荐开发使用）

```bash
git clone https://github.com/wqiasir/deepseek-terminal-chat.git
cd deepseek-chat
pip install -e .
```

安装后会注册命令行入口 `ds-chat`，可在任意目录直接执行。

### 仅安装依赖后运行

如果不希望安装为命令，也可以直接运行脚本：

```bash
pip install -r requirements.txt   # 若仓库提供
# 或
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

## 快速开始

```bash
# 使用默认配置进入对话
ds-chat

# 指定模型与系统提示
ds-chat -m deepseek-flash --system "你是一个严谨的编程助手"

# 关闭深度思考，开启智能搜索
ds-chat --no-think --search

# 查看历史会话
ds-chat --log

# 按哈希恢复某次会话
ds-chat --resume d508e78fa0
```

## 命令行参数

| 参数 | 默认值 | 说明 |
|---|---|---|
| `-m, --model` | `deepseek-flash` | 模型名称 |
| `--base-url` | `https://api.deepseek.com` | API 基础地址，可指向兼容服务 |
| `-k, --keep-turns` | `6` | 触发摘要时保留最近多少轮原文 |
| `-s, --summarize-after` | `12` | 总轮次超过该值触发摘要；`0` 表示关闭 |
| `--max-tokens` | `8192` | 单次回复最大输出 token 数 |
| `--system` | 无 | 系统提示词，用于设定助手人设 |
| `--think / --no-think` | 开启 | 深度思考模式开关 |
| `--search / --no-search` | 关闭 | 智能搜索模式开关 |
| `--think-field` | 无 | 深度思考的请求字段名（后端真实字段） |
| `--search-field` | 无 | 智能搜索的请求字段名（后端真实字段） |
| `--think-model` | 无 | 开启深度思考时切换到的模型名 |
| `--show-reasoning / --no-show-reasoning` | 开启 | 是否打印思考过程 |
| `--log` | 关闭 | 列出历史会话后退出 |
| `--resume HASH` | 无 | 按哈希（可只给前缀）恢复历史会话 |
| `--api-key` | 无 | 显式传入 API Key |
| `-h, --help` | - | 查看帮助 |

> **关于深度思考与智能搜索**：这两个开关最终能否生效取决于你的后端是否支持对应字段。程序默认**不会透传**任何非标字段，避免后端返回 400。确认后端字段后，用 `--think-field` / `--search-field` 指定即可；也可以直接用 `--think-model` 切换到推理模型。

## 斜杠命令

在对话输入框中以 `/` 开头即可触发命令，命令不会发送给模型，也不消耗 token。

| 命令 | 作用 |
|---|---|
| `/help`（或 `/?`） | 显示命令帮助 |
| `/clear`（或 `/reset`） | 清空当前上下文（保留系统提示） |
| `/compact`（或 `/summarize`） | 立即压缩历史对话，保留最近 `--keep-turns` 轮 |
| `/exit`（或 `/quit`） | 退出对话 |

也可以直接输入 `exit`、`quit`、`退出` 结束。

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
- DeepSeek 输出：原文直接保存，不做改写

示例：

```markdown
<div align="right">🧑 用户</div>

> 请解释一下什么是流式输出

流式输出是指服务端分帧持续推送内容，客户端边接收边渲染……
```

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

- 思考内容用 `***` 包裹
- 思考结束后输出 `--- 思考过程结束 ---`
- 正文结束后同一行给出 token 用量

关闭展示（`--no-show-reasoning`）时只输出正文与用量。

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
| `DEEPSEEK_BASE_URL` | 可选，脚本中用于覆盖默认地址（如自行扩展） |

## 常见问题

**Q：启动时报 `Invalid port ':1]'` 或 OpenAI 客户端初始化失败？**

通常是环境变量 `NO_PROXY` 中包含 `[::1]` 这类 IPv6 方括号写法，httpx 会将其误解析为非法端口。程序启动时会自动清理这类写法；若仍出现，可手动把 `NO_PROXY` 中的 `[::1]` 去掉。

**Q：`--search` 打开了但没有联网搜索效果？**

DeepSeek 官方 API 没有标准的联网搜索布尔参数。是否生效取决于你的后端是否支持，需要用 `--search-field` 指定真实字段。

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