"""Manual runner for the Job Agent graph."""

from __future__ import annotations

import argparse
import os
import uuid

from dotenv import load_dotenv

load_dotenv()

from langchain_core.messages import AIMessage, HumanMessage
from langgraph.types import Command

from graph import app


DEFAULT_USER_ID = "default"


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run Job Agent in manual chat mode.")
    parser.add_argument(
        "--user-id",
        default=os.getenv("JOB_AGENT_USER_ID", DEFAULT_USER_ID),
        help="Stable user id for resume versions and long-term preferences.",
    )
    parser.add_argument(
        "--thread-id",
        default=os.getenv("JOB_AGENT_THREAD_ID"),
        help="Stable LangGraph thread id. Defaults to manual_<user-id>.",
    )
    parser.add_argument(
        "--fresh",
        action="store_true",
        help="Start a fresh manual thread while keeping the same user id.",
    )
    return parser.parse_args()


def _get_interrupt_value(result: dict):
    interrupts = result.get("__interrupt__") or []
    if not interrupts:
        return None

    interrupt_obj = interrupts[0]
    return getattr(interrupt_obj, "value", interrupt_obj)


def _read_multiline_input(end_marker: str = "END") -> str:
    lines: list[str] = []
    while True:
        line = input()
        if line.strip() == end_marker:
            break
        lines.append(line)
    return "\n".join(lines).strip()


def _collect_interrupt_input(interrupt_value) -> str:
    if isinstance(interrupt_value, dict):
        interrupt_type = interrupt_value.get("type")
        message = interrupt_value.get("message", "请补充信息")
    else:
        interrupt_type = None
        message = str(interrupt_value)

    if interrupt_type == "interview_question":
        question_index = interrupt_value.get("question_index")
        total_questions = interrupt_value.get("total_questions")
        if question_index and total_questions:
            print(f"\n[模拟面试 第 {question_index}/{total_questions} 题]")
        else:
            print("\n[模拟面试]")
        print(message)
        return input("你的回答: ").strip()

    if interrupt_type == "interview_followup":
        print("\n[模拟面试 追问]")
        print(message)
        return input("你的回答: ").strip()

    if interrupt_type == "resume_optimizer_feedback":
        print("\n[简历修改确认]")
        print(message)
        return input("满意请说明接受；否则告诉我还要怎么改: ").strip()

    print(f"\n[需要补充] {message}")

    if interrupt_type == "missing_resume_file":
        return input("请输入简历文件路径: ").strip()

    if interrupt_type == "missing_jd_text":
        print("请输入 JD 文本，输入完成后单独输入一行 END:")
        return _read_multiline_input()

    if interrupt_type == "supervisor_clarification":
        return input("请直接回答你的选择: ").strip()

    return input("请输入补充内容: ").strip()


def _resume_until_complete(result: dict, config: dict) -> dict:
    while "__interrupt__" in result:
        interrupt_value = _get_interrupt_value(result)
        user_value = _collect_interrupt_input(interrupt_value)
        result = app.invoke(Command(resume=user_value), config=config)
    return result


def _latest_new_ai_content(messages: list[object], start_index: int) -> str | None:
    for message in reversed(messages[start_index:]):
        if isinstance(message, AIMessage) or getattr(message, "type", None) == "ai":
            content = getattr(message, "content", "")
            return str(content).strip() if content else None
    return None


def _new_session_id() -> str:
    return uuid.uuid4().hex[:8]


def _resolve_ids(args: argparse.Namespace) -> tuple[str, str]:
    user_id = str(args.user_id or DEFAULT_USER_ID).strip() or DEFAULT_USER_ID
    if args.fresh:
        return user_id, f"manual_{user_id}_{_new_session_id()}"
    thread_id = str(args.thread_id or f"manual_{user_id}").strip()
    return user_id, thread_id or f"manual_{user_id}"


def _create_initial_state(user_id: str) -> dict:
    return {
        "user_id": user_id,
        "messages": [],
        "resume_file_path": None,
        "resume_markdown": None,
        "user_portrait": None,
        "jd_markdown": None,
    }


def _load_current_state(config: dict, user_id: str) -> dict:
    try:
        snapshot = app.get_state(config)
    except Exception:  # noqa: BLE001
        return _create_initial_state(user_id)

    values = dict(getattr(snapshot, "values", None) or {})
    if not values:
        return _create_initial_state(user_id)

    values.setdefault("user_id", user_id)
    values.setdefault("messages", [])
    return values


def main() -> None:
    args = _parse_args()
    user_id, thread_id = _resolve_ids(args)
    config = {"configurable": {"thread_id": thread_id}}
    current_state = _load_current_state(config, user_id)
    print(f"thread_id: {thread_id}")
    print(f"user_id: {user_id}")
    if args.fresh:
        print("fresh_thread: true")

    print("=== Job Agent 对话模式 ===")
    print("输入 exit 结束。")

    while True:
        user_message = input("\n你: ").strip()
        if user_message.lower() in {"exit", "quit"}:
            break

        turn_update = {
            "user_id": user_id,
            "messages": [HumanMessage(content=user_message)],
        }

        previous_message_count = len(current_state.get("messages") or [])
        result = app.invoke(turn_update, config=config)
        result = _resume_until_complete(result, config)
        current_state.update(result)

        messages = current_state.get("messages") or []
        response = _latest_new_ai_content(messages, previous_message_count)
        if response:
            print(f"\n助手: {response}")

    print("\n=== Job Agent 对话结束 ===")


if __name__ == "__main__":
    main()
