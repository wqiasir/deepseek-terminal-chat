#!/usr/bin/env python3
"""ds-chat：DeepSeek 流式对话 CLI，支持模型切换与历史摘要。"""

import argparse
import hashlib
import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Optional

from openai import OpenAI, APIError

# ---------- 默认配置 ----------
PROJECT_ROOT = Path(__file__).resolve().parent
SESSION_DIR = PROJECT_ROOT / "history"                # 历史会话目录
SESSION_INDEX = SESSION_DIR / "sessions_index.json"   # 序号/哈希/消息索引
SESSION_TITLE_MAX = 24                                # 会话文件名截断长度
DEFAULT_MODEL = "deepseek-flash"          # 当前官方推荐的 Flash 模型，1M 上下文
DEFAULT_BASE_URL = "https://api.deepseek.com"
DEFAULT_KEEP_TURNS = 6                    # 保留最近 N 轮不参与摘要
DEFAULT_SUMMARIZE_AFTER = 12              # 总轮次超过此值时触发一次摘要
DEFAULT_MAX_TOKENS = 8192                 # 默认单次输出上限
SUMMARY_PROMPT = (
    "请将以下对话历史压缩为一段简洁的摘要，保留关键事实、用户意图和已确认的结论。"
    "不要遗漏重要约束条件。只输出摘要正文，不要加标题或解释。"
)
SUMMARY_PREFIX = "以下是之前对话的摘要，供你参考：\n"  # 用于识别历史中的摘要消息
COMMAND_HELP = """\
可用命令（在对话中输入，以 / 开头）：
  /help      显示本帮助
  /clear     清空当前上下文（保留系统提示）
  /compact   立即压缩历史对话，保留最近 keep-turns 轮原文
  /exit      退出对话（也可输入 exit / quit / 退出）
"""


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ds-chat",
        description="与 DeepSeek 进行流式对话，支持模型切换、深度思考、联网搜索和历史摘要。",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument(
        "-m", "--model",
        default=DEFAULT_MODEL,
        help="模型名称。常用：deepseek-flash（快速、便宜）、deepseek-v4-pro（更强）",
    )
    parser.add_argument(
        "--base-url",
        default=os.environ.get("DEEPSEEK_BASE_URL") or DEFAULT_BASE_URL,
        help="API 基础地址，一般无需修改；也可用 DEEPSEEK_BASE_URL 环境变量覆盖",
    )
    parser.add_argument(
        "-k", "--keep-turns",
        type=int,
        default=DEFAULT_KEEP_TURNS,
        help="触发摘要时，保留最近多少轮对话原文不参与压缩",
    )
    parser.add_argument(
        "-s", "--summarize-after",
        type=int,
        default=DEFAULT_SUMMARIZE_AFTER,
        help="总轮次超过此值后触发一次历史摘要；设为 0 表示关闭摘要",
    )
    parser.add_argument(
        "--max-tokens",
        type=int,
        default=DEFAULT_MAX_TOKENS,
        help="单次回复的最大输出 token 数",
    )
    parser.add_argument(
        "--system",
        default=None,
        help="可选的系统提示词，用于设定助手人设",
    )
    parser.add_argument(
        "--think",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="开启/关闭深度思考模式（默认开启，可用 --no-think 关闭）",
    )
    parser.add_argument(
        "--search",
        action=argparse.BooleanOptionalAction,
        default=False,
        help="开启/关闭联网搜索（默认关闭；仅 deepseek-flash 支持，可用 --search 开启）",
    )
    parser.add_argument(
        "--show-reasoning",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="是否打印思考过程（默认开启，可用 --no-show-reasoning 关闭）",
    )
    parser.add_argument(
        "--log",
        action="store_true",
        help="列出历史会话（序号、文件名、哈希）后退出",
    )
    parser.add_argument(
        "--resume",
        metavar="HASH",
        default=None,
        help="按哈希（可只给前缀）恢复某次历史会话；该会话序号会变为 1",
    )
    parser.add_argument(
        "--api-key",
        default=None,
        help="显式传入 API Key；不传时依次尝试 DEEPSEEK_API_KEY 环境变量",
    )
    return parser


def resolve_api_key(cli_key: Optional[str]) -> str:
    key = cli_key or os.environ.get("DEEPSEEK_API_KEY")
    if not key:
        sys.exit(
            "错误：未找到 API Key。\n"
            "请设置环境变量 DEEPSEEK_API_KEY，或通过 --api-key 传入。"
        )
    return key.strip()


def sanitize_no_proxy() -> None:
    """去掉 NO_PROXY 中 IPv6 的方括号写法（如 [::1]）。

    httpx/httpx2 解析代理白名单时会把 ``[::1]`` 误当成非法端口 ``:1]``，
    抛出 InvalidURL，导致 OpenAI 客户端在创建阶段就崩溃。
    """
    for name in ("NO_PROXY", "no_proxy"):
        raw = os.environ.get(name)
        if not raw:
            continue
        parts = [p.strip() for p in raw.split(",") if p.strip()]
        cleaned = [p for p in parts if not (p.startswith("[") or p.endswith("]"))]
        os.environ[name] = ",".join(cleaned)


def make_client(api_key: str, base_url: str) -> OpenAI:
    sanitize_no_proxy()
    return OpenAI(api_key=api_key, base_url=base_url)


def summarize_history(
    client: OpenAI,
    model: str,
    history: list[dict],
    keep_turns: int,
    summarize_after: int,
    force: bool = False,
) -> list[dict]:
    """超过阈值（或被 force 强制）时，把超出保留范围的历史压成一条摘要。"""
    if not force and summarize_after <= 0:
        return history

    # 统计“轮次”：以 user 消息为界的对话回合数
    turns = sum(1 for m in history if m["role"] == "user")
    if not force and turns <= summarize_after:
        return history

    # 找出需要保留的最近 keep_turns 轮
    user_indices = [i for i, m in enumerate(history) if m["role"] == "user"]
    if len(user_indices) <= keep_turns:
        if force:
            print("[系统] 当前对话轮次不足，无需压缩。", flush=True)
        return history

    cut_index = user_indices[-keep_turns]  # 从此位置开始保留原文
    # 保留开头的用户系统提示词；历史摘要本身会参与下一轮摘要
    preserved_system: list[dict] = []
    for message in history:
        if message["role"] != "system":
            break
        if (message.get("content") or "").startswith(SUMMARY_PREFIX):
            break
        preserved_system.append(message)
    preserved_ids = {id(message) for message in preserved_system}
    to_summarize = [m for m in history[:cut_index] if id(m) not in preserved_ids]
    to_keep = history[cut_index:]

    if not to_summarize:
        return history

    # 将待摘要内容拼成文本交给模型
    transcript = "\n".join(
        f"{m['role']}: {m.get('content') or ''}" for m in to_summarize
    )
    print("\n[系统] 历史对话较长，正在生成摘要以控制上下文长度……", flush=True)

    try:
        resp = client.chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": SUMMARY_PROMPT},
                {"role": "user", "content": transcript},
            ],
            stream=False,
            max_tokens=1024,
            # 摘要属于内部整理任务，不需要深度思考，避免浪费 token 和截断正文
            extra_body={"thinking": {"type": "disabled"}},
        )
        summary = (resp.choices[0].message.content or "").strip()
    except APIError as e:
        print(f"[警告] 摘要生成失败，保留原始历史：{e}", flush=True)
        return history

    if not summary:
        return history

    # 用一条 system 消息承载摘要，保留原始系统提示和最近原文
    summarized = [{"role": "system", "content": f"{SUMMARY_PREFIX}{summary}"}]
    print("[系统] 摘要已生成，较早的历史已被压缩。", flush=True)
    return preserved_system + summarized + to_keep


def _extract_citations(delta) -> list[dict]:
    """从流式 delta 的 annotations 字段中提取 url_citation。"""
    annotations = getattr(delta, "annotations", None)
    if not annotations:
        extra = getattr(delta, "model_extra", None) or {}
        annotations = extra.get("annotations")
    if not annotations:
        return []

    result: list[dict] = []
    for annotation in annotations:
        if hasattr(annotation, "model_dump"):
            annotation = annotation.model_dump()
        if not isinstance(annotation, dict) or annotation.get("type") != "url_citation":
            continue
        data = annotation.get("url_citation") or {}
        if hasattr(data, "model_dump"):
            data = data.model_dump()
        if not isinstance(data, dict):
            continue
        url = str(data.get("url") or "").strip()
        if not url:
            continue
        title = str(data.get("title") or url).strip()
        result.append({"url": url, "title": title})
    return result


def stream_chat(
    client: OpenAI,
    model: str,
    messages: list[dict],
    max_tokens: int,
    show_reasoning: bool,
    extra_body: Optional[dict] = None,
    tools: Optional[list] = None,
) -> tuple[str, Optional[dict], list[dict], Optional[str], bool]:
    """流式请求并打印回复。

    返回 (完整回复文本, usage, 引用来源列表, finish_reason, 是否被用户中断)。
    """
    req = dict(
        model=model,
        messages=messages,
        stream=True,
        max_tokens=max_tokens,
        stream_options={"include_usage": True},  # 让最后一帧携带用量
    )
    if tools:
        req["tools"] = tools
    if extra_body:
        req["extra_body"] = extra_body

    full_content = ""
    usage = None
    citations: list[dict] = []
    seen_urls: set[str] = set()
    finish_reason = None
    interrupted = False
    reasoning_started = False
    reasoning_closed = False

    print("DeepSeek：", end="", flush=True)
    try:
        stream = client.chat.completions.create(**req)
        for chunk in stream:
            if chunk.usage:  # 最后一帧可能出现 usage
                usage = chunk.usage.model_dump()

            if not chunk.choices:
                continue

            choice = chunk.choices[0]
            if choice.finish_reason:
                finish_reason = choice.finish_reason
            delta = choice.delta

            for citation in _extract_citations(delta):
                if citation["url"] not in seen_urls:
                    seen_urls.add(citation["url"])
                    citations.append(citation)

            # 思考过程用 *** 包裹展示，不混入最终答案
            if hasattr(delta, "reasoning_content") and delta.reasoning_content:
                if not reasoning_started:
                    reasoning_started = True
                    if show_reasoning:
                        print("\n***", flush=True)
                if show_reasoning:
                    print(delta.reasoning_content, end="", flush=True)

            if delta.content:
                # 思考阶段首次出现正文时，收尾思考块
                if reasoning_started and not reasoning_closed:
                    reasoning_closed = True
                    if show_reasoning:
                        print("\n***", flush=True)
                        print("--- 思考过程结束 ---", flush=True)
                        print("DeepSeek：", end="", flush=True)
                full_content += delta.content
                print(delta.content, end="", flush=True)
    except KeyboardInterrupt:
        interrupted = True
        print("\n[系统] 已中断本次回复。", flush=True)
    finally:
        # 流结束时思考块仍未收尾（例如只有思考没有正文）
        if reasoning_started and not reasoning_closed and show_reasoning:
            print("\n***", flush=True)
            print("--- 思考过程结束 ---", flush=True)

    if usage:
        print(
            f" // 输入 {usage.get('prompt_tokens', '?')} tokens，"
            f"输出 {usage.get('completion_tokens', '?')} tokens",
            flush=True,
        )
    else:
        print()  # 换行

    if finish_reason == "length":
        print(
            f"[系统] 已达到 --max-tokens={max_tokens} 上限，回复可能被截断。",
            flush=True,
        )
    elif finish_reason and finish_reason != "stop":
        print(f"[系统] 回复未正常结束（finish_reason={finish_reason}）。", flush=True)

    if citations:
        print("\n来源：", flush=True)
        for index, citation in enumerate(citations, 1):
            print(f"  [{index}] {citation['title']}\n      {citation['url']}", flush=True)

    return full_content, usage, citations, finish_reason, interrupted


def handle_command(
    line: str,
    messages: list[dict],
    client: OpenAI,
    model: str,
    keep_turns: int,
    summarize_after: int,
    system_prompt: Optional[str],
) -> tuple[bool, list[dict], bool]:
    """处理以 / 开头的命令，返回 (是否已处理, 新的 messages, 是否退出)。"""
    cmd = line.strip().lower()
    if cmd in ("/help", "/?"):
        print(COMMAND_HELP, flush=True)
        return True, messages, False
    if cmd in ("/clear", "/reset"):
        messages = (
            [{"role": "system", "content": system_prompt}]
            if system_prompt else []
        )
        print("[系统] 已清空当前上下文。", flush=True)
        return True, messages, False
    if cmd in ("/compact", "/summarize"):
        messages = summarize_history(
            client, model, messages, keep_turns, summarize_after, force=True
        )
        return True, messages, False
    if cmd in ("/exit", "/quit"):
        return True, messages, True
    print(f"[系统] 未知命令：{cmd}，输入 /help 查看可用命令。", flush=True)
    return True, messages, False


def _make_key_bindings():
    """Enter 提交；Ctrl+Enter（LF）或 Alt+Enter 换行。"""
    from prompt_toolkit.key_binding import KeyBindings

    kb = KeyBindings()

    @kb.add("c-m")  # Enter：提交
    def _submit(event):
        event.current_buffer.validate_and_handle()

    @kb.add("c-j")  # Ctrl+Enter（多数终端发送 LF）：插入换行
    def _newline_ctrl(event):
        event.current_buffer.insert_text("\n")

    @kb.add("escape", "enter")  # Alt+Enter：插入换行（终端不区分 Ctrl+Enter 时用）
    def _newline_alt(event):
        event.current_buffer.insert_text("\n")

    return kb


def make_input_session():
    """创建支持多行编辑与粘贴的输入会话；不可用时返回 None。"""
    from prompt_toolkit import PromptSession
    from prompt_toolkit.formatted_text import HTML

    return PromptSession(
        message=HTML("<ansigreen><b>【你】</b></ansigreen>："),
        multiline=True,
        key_bindings=_make_key_bindings(),
    )


def read_user_input(session) -> str:
    """优先走多行会话；非 TTY 或初始化失败时回退到单行 input()。"""
    if session is not None:
        return session.prompt()
    return input("【你】：")


def _slugify_first_input(text: str) -> str:
    """把第一次用户输入压成可用于文件名的短标题。"""
    first_line = text.strip().splitlines()[0] if text.strip() else ""
    slug = re.sub(r'[\\/:*?"<>|\s]+', "-", first_line).strip("-.")
    if not slug:
        slug = "未命名会话"
    return slug[:SESSION_TITLE_MAX]


def _migrate_legacy_sessions() -> None:
    """把旧版放在项目根目录的会话与索引迁移到 history/。"""
    legacy_index = PROJECT_ROOT / "sessions_index.json"
    if not legacy_index.exists() or SESSION_INDEX.exists():
        return
    SESSION_DIR.mkdir(parents=True, exist_ok=True)
    try:
        data = json.loads(legacy_index.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    for item in data.get("sessions", []):
        name = item.get("file", "")
        source = PROJECT_ROOT / name
        if name and source.is_file():
            source.replace(SESSION_DIR / name)
    legacy_index.replace(SESSION_INDEX)


def _load_sessions() -> list[dict]:
    _migrate_legacy_sessions()
    if not SESSION_INDEX.exists():
        return []
    try:
        data = json.loads(SESSION_INDEX.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    sessions = data.get("sessions", [])
    sessions.sort(key=lambda s: s.get("order", 0))
    return sessions


def _save_sessions(sessions: list[dict]) -> None:
    SESSION_DIR.mkdir(parents=True, exist_ok=True)
    SESSION_INDEX.write_text(
        json.dumps({"sessions": sessions}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def _new_session_hash() -> str:
    return hashlib.sha256(f"{time.time_ns()}".encode()).hexdigest()[:10]


def _unique_session_file(slug: str) -> str:
    name = f"{slug}.md"
    index = 2
    while (SESSION_DIR / name).exists():
        name = f"{slug}-{index}.md"
        index += 1
    return name


def _promote_session(sessions: list[dict], target: dict) -> None:
    """把目标会话提到最前并重新编号 1..n。"""
    sessions.sort(key=lambda s: s.get("order", 0))
    sessions.remove(target)
    sessions.insert(0, target)
    for position, item in enumerate(sessions, 1):
        item["order"] = position


def _find_session(sessions: list[dict], prefix: str) -> Optional[dict]:
    prefix = prefix.strip().lower()
    matches = [s for s in sessions if s.get("hash", "").lower().startswith(prefix)]
    if not matches:
        return None
    if len(matches) > 1:
        raise ValueError(f"哈希前缀 {prefix} 匹配到多个会话，请输入更长的哈希")
    return matches[0]


def _print_sessions(sessions: list[dict]) -> None:
    if not sessions:
        print("暂无历史会话。")
        return
    print("序号\t会话文件\t哈希")
    for item in sorted(sessions, key=lambda s: s.get("order", 0)):
        print(f"{item['order']}\t{item['file']}\t{item['hash']}")


def _write_session_header(path: Path, title: str, session_hash: str) -> None:
    created = time.strftime("%Y-%m-%d %H:%M:%S")
    path.write_text(
        f"# {title}\n\n"
        f"> 会话哈希：`{session_hash}`  \n"
        f"> 创建时间：{created}\n\n---\n\n",
        encoding="utf-8",
    )


def _append_turn(
    path: Path,
    user_text: str,
    assistant_text: str,
    citations: Optional[list[dict]] = None,
) -> None:
    """用户输入做 Markdown 美化并在右侧标注“用户”；助手输出原样保存。"""
    lines = ['<div align="right">🧑 用户</div>', ""]
    quoted = user_text.splitlines() or [""]
    lines.extend(f"> {line}" for line in quoted)
    lines.append("")
    lines.append(assistant_text)
    if citations:
        lines.append("")
        lines.append("**引用来源：**")
        for index, citation in enumerate(citations, 1):
            title = citation.get("title") or citation.get("url", "")
            lines.append(f"{index}. [{title}]({citation.get('url', '')})")
    lines.append("")
    with path.open("a", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n\n---\n\n")


def main(argv: Optional[list[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.keep_turns < 1:
        parser.error("--keep-turns 必须 ≥ 1")
    if args.summarize_after < 0:
        parser.error("--summarize-after 不能为负数")
    if args.max_tokens < 1:
        parser.error("--max-tokens 必须 ≥ 1")

    if args.log:
        _print_sessions(_load_sessions())
        return 0

    api_key = resolve_api_key(args.api_key)
    client = make_client(api_key, args.base_url)

    model = args.model
    if args.search and model == "deepseek-v4-pro":
        print(
            "[提示] deepseek-v4-pro 不支持服务端联网搜索，已忽略 --search；"
            "联网搜索请使用 deepseek-flash。",
            flush=True,
        )
        args.search = False

    # 官方思考模式参数：thinking 是对象而不是布尔值；默认开启。
    extra_body: dict = {"thinking": {"type": "enabled" if args.think else "disabled"}}
    tools = [{"type": "deepseek_web_search"}] if args.search else None

    sessions = _load_sessions()
    current_session = None
    session_path: Optional[Path] = None

    if args.resume:
        try:
            current_session = _find_session(sessions, args.resume)
        except ValueError as e:
            sys.exit(str(e))
        if current_session is None:
            sys.exit(f"未找到哈希匹配的会话：{args.resume}")
        _promote_session(sessions, current_session)
        _save_sessions(sessions)
        messages = [dict(m) for m in current_session.get("messages", [])]
        session_path = SESSION_DIR / current_session["file"]
        print(f"已恢复会话：{current_session['file']}"
              f"（哈希 {current_session['hash']}，序号已置为 1）")
    else:
        messages = []
        if args.system:
            messages.append({"role": "system", "content": args.system})

    print(
        f"已进入 ds-chat（模型：{model}，"
        f"深度思考：{'开' if args.think else '关'}，"
        f"联网搜索：{'开' if args.search else '关'}，"
        f"保留最近 {args.keep_turns} 轮，超过 {args.summarize_after} 轮触发摘要）"
    )
    session = None
    if sys.stdin.isatty():
        try:
            session = make_input_session()
        except Exception as e:  # 缺少依赖或终端不支持时回退
            print(f"[提示] 多行输入初始化失败，已回退单行：{e}", flush=True)

    print("输入 Enter 发送；Ctrl+Enter 或 Alt+Enter 换行；支持多行粘贴。")
    print("输入 /help 查看命令，或 exit / quit / 退出 结束对话。\n")

    while True:
        try:
            user_input = read_user_input(session)
        except (EOFError, KeyboardInterrupt):
            print("\n再见。")
            break

        if user_input.strip().lower() in ("exit", "quit", "退出"):
            print("再见。")
            break
        if not user_input.strip():
            continue

        stripped = user_input.strip()
        if stripped.startswith("/") and "\n" not in stripped:
            previous_messages = messages
            _, messages, should_exit = handle_command(
                user_input,
                messages,
                client,
                model,
                args.keep_turns,
                args.summarize_after,
                args.system,
            )
            if current_session is not None and messages != previous_messages:
                current_session["messages"] = messages
                _save_sessions(sessions)
            if should_exit:
                print("再见。")
                break
            continue

        messages.append({"role": "user", "content": user_input})

        # 在请求前检查是否需要压缩历史
        messages = summarize_history(
            client,
            model,
            messages,
            args.keep_turns,
            args.summarize_after,
        )

        try:
            reply, _, citations, _, interrupted = stream_chat(
                client,
                model,
                messages,
                args.max_tokens,
                args.show_reasoning,
                extra_body,
                tools,
            )
        except APIError as e:
            print(f"\n[错误] 请求失败：{e}", flush=True)
            messages.pop()  # 回滚本轮 user 消息，避免污染历史
            continue

        if interrupted:
            messages.pop()  # 取消本轮，避免把不完整回复写入上下文和历史
            continue

        messages.append({"role": "assistant", "content": reply})

        if current_session is None:
            first_input = next(
                (m["content"] for m in messages if m["role"] == "user"), ""
            )
            slug = _slugify_first_input(first_input)
            filename = _unique_session_file(slug)
            current_session = {
                "order": 1,
                "file": filename,
                "hash": _new_session_hash(),
                "messages": messages,
                "created": time.strftime("%Y-%m-%d %H:%M:%S"),
            }
            sessions.insert(0, current_session)
            for position, item in enumerate(sessions, 1):
                item["order"] = position
            _save_sessions(sessions)
            session_path = SESSION_DIR / filename
            _write_session_header(session_path, slug, current_session["hash"])
            print(f"\n[系统] 会话已保存：{filename}"
                  f"（哈希 {current_session['hash']}）", flush=True)
        else:
            current_session["messages"] = messages
            _save_sessions(sessions)

        if session_path is not None:
            _append_turn(session_path, user_input, reply, citations)


    return 0


if __name__ == "__main__":
    sys.exit(main())