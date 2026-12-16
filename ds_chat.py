#!/usr/bin/env python3
"""ds-chat：DeepSeek 流式对话 CLI，支持模型切换与历史摘要。"""

import argparse
import os
import sys
from typing import Optional

from openai import OpenAI, APIError, APIConnectionError

# ---------- 默认配置 ----------
DEFAULT_MODEL = "deepseek-flash"          # 当前官方推荐的 Flash 模型，1M 上下文
DEFAULT_BASE_URL = "https://api.deepseek.com"
DEFAULT_KEEP_TURNS = 6                    # 保留最近 N 轮不参与摘要
DEFAULT_SUMMARIZE_AFTER = 12              # 总轮次超过此值时触发一次摘要
DEFAULT_MAX_TOKENS = 8192                 # 非思考模式默认输出上限
SUMMARY_PROMPT = (
    "请将以下对话历史压缩为一段简洁的摘要，保留关键事实、用户意图和已确认的结论。"
    "不要遗漏重要约束条件。只输出摘要正文，不要加标题或解释。"
)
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
        description="与 DeepSeek 进行流式对话，支持模型切换和历史摘要。",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument(
        "-m", "--model",
        default=DEFAULT_MODEL,
        help="模型名称。常用：deepseek-flash（快速、便宜）、deepseek-v4-pro（更强）",
    )
    parser.add_argument(
        "--base-url",
        default=DEFAULT_BASE_URL,
        help="API 基础地址，一般无需修改",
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
        help="开启/关闭智能搜索模式（默认关闭，可用 --search 开启）",
    )
    parser.add_argument(
        "--think-field",
        default=None,
        help="深度思考的请求字段名；未知时留空不传，避免后端返回 400",
    )
    parser.add_argument(
        "--search-field",
        default=None,
        help="智能搜索的请求字段名；未知时留空不传，避免后端返回 400",
    )
    parser.add_argument(
        "--think-model",
        default=None,
        help="开启深度思考时切换到的模型名；留空则沿用 --model",
    )
    parser.add_argument(
        "--show-reasoning",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="是否打印思考过程（默认开启，可用 --no-show-reasoning 关闭）",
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
    to_summarize = history[:cut_index]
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
        )
        summary = (resp.choices[0].message.content or "").strip()
    except (APIError, APIConnectionError) as e:
        print(f"[警告] 摘要生成失败，保留原始历史：{e}", flush=True)
        return history

    if not summary:
        return history

    # 用一条 system 消息承载摘要，放在保留原文之前
    summarized = [
        {"role": "system", "content": f"以下是之前对话的摘要，供你参考：\n{summary}"}
    ]
    print("[系统] 摘要已生成，较早的历史已被压缩。", flush=True)
    return summarized + to_keep


def stream_chat(
    client: OpenAI,
    model: str,
    messages: list[dict],
    max_tokens: int,
    show_reasoning: bool,
    extra_body: Optional[dict] = None,
) -> tuple[str, Optional[dict]]:
    """流式请求并打印回复，返回 (完整回复文本, usage信息或None)。"""
    req = dict(
        model=model,
        messages=messages,
        stream=True,
        max_tokens=max_tokens,
        stream_options={"include_usage": True},  # 让最后一帧携带用量
        tools=[{"type": "deepseek_web_search"}],  # 关键：声明联网搜索工具
    )
    if extra_body:
        req["extra_body"] = extra_body
    stream = client.chat.completions.create(**req)

    full_content = ""
    reasoning_buf = ""
    usage = None
    reasoning_started = False
    reasoning_closed = False

    print("DeepSeek：", end="", flush=True)
    try:
        for chunk in stream:
            if chunk.usage:  # 最后一帧可能出现 usage
                usage = chunk.usage.model_dump()

            if not chunk.choices:
                continue

            delta = chunk.choices[0].delta

            # 思考过程单独收集，不混入最终答案；用 *** 包裹展示
            if hasattr(delta, "reasoning_content") and delta.reasoning_content:
                if not reasoning_started:
                    reasoning_started = True
                    if show_reasoning:
                        print("\n***", flush=True)
                reasoning_buf += delta.reasoning_content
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

    return full_content, usage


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

    return PromptSession(
        message="你：",
        multiline=True,
        key_bindings=_make_key_bindings(),
    )


def read_user_input(session) -> str:
    """优先走多行会话；非 TTY 或初始化失败时回退到单行 input()。"""
    if session is not None:
        return session.prompt()
    return input("你：")


def main(argv: Optional[list[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.keep_turns < 1:
        parser.error("--keep-turns 必须 ≥ 1")
    if args.summarize_after < 0:
        parser.error("--summarize-after 不能为负数")
    if args.max_tokens < 1:
        parser.error("--max-tokens 必须 ≥ 1")

    api_key = resolve_api_key(args.api_key)
    client = make_client(api_key, args.base_url)

    model = args.model
    if args.think and args.think_model:
        model = args.think_model

    # 仅在明确给出后端真实字段时才透传，避免未知字段导致 400
    extra_body: dict = {}
    if args.think_field:
        extra_body[args.think_field] = args.think
    if args.search_field:
        extra_body[args.search_field] = args.search
    if not extra_body:
        extra_body = None

    messages: list[dict] = []
    if args.system:
        messages.append({"role": "system", "content": args.system})

    print(
        f"已进入 ds-chat（模型：{model}，"
        f"深度思考：{'开' if args.think else '关'}"
        f"（字段：{args.think_field or '未配置'}），"
        f"智能搜索：{'开' if args.search else '关'}"
        f"（字段：{args.search_field or '未配置'}），"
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
            _, messages, should_exit = handle_command(
                user_input,
                messages,
                client,
                args.model,
                args.keep_turns,
                args.summarize_after,
                args.system,
            )
            if should_exit:
                print("再见。")
                break
            continue

        messages.append({"role": "user", "content": user_input})

        # 在请求前检查是否需要压缩历史
        messages = summarize_history(
            client,
            args.model,
            messages,
            args.keep_turns,
            args.summarize_after,
        )

        try:
            reply, _ = stream_chat(
                client,
                model,
                messages,
                args.max_tokens,
                args.show_reasoning,
                extra_body,
            )
        except (APIError, APIConnectionError) as e:
            print(f"\n[错误] 请求失败：{e}", flush=True)
            messages.pop()  # 回滚本轮 user 消息，避免污染历史
            continue

        messages.append({"role": "assistant", "content": reply})


    return 0


if __name__ == "__main__":
    sys.exit(main())