"""Supervisor node: ReAct agent that orchestrates the Job Agent graph.

The supervisor is the single entry point for user interaction. It:
- Converses with the user via natural language
- Calls tool functions to parse resumes, extract JD info, and query assets
- Routes to subgraphs (match_analyzer, resume_editor, interview_coach) when ready
- Handles chat, clarification, and wrap-up directly
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import tool
from langchain_openai import ChatOpenAI
from langgraph.config import get_store

from agents.jd_parser import extract_jd_markdown
from agents.resume_parser import parse_resume_file
from state import EditorMode, JobAgentState, NextAgent

PROMPT_PATH = Path(__file__).resolve().parent.parent / "prompts" / "supervisor.txt"

MAX_SUPERVISOR_ITERATIONS = 10


# ── helpers ───────────────────────────────────────────────────────────────

def _load_prompt() -> str:
    return PROMPT_PATH.read_text(encoding="utf-8")


def _build_llm() -> ChatOpenAI:
    return ChatOpenAI(
        api_key=os.getenv("DEEPSEEK_API_KEY"),
        base_url=os.getenv("DEEPSEEK_BASE_URL"),
        model=os.getenv("DEEPSEEK_MODEL", "deepseek-v4-pro"),
        timeout=30,
        max_retries=2,
    )


def _content_to_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, dict):
                text = item.get("text")
                if text:
                    parts.append(str(text))
            else:
                parts.append(str(item))
        return "\n".join(parts)
    return str(content or "")


def _message_role(message) -> str:
    if isinstance(message, HumanMessage) or getattr(message, "type", None) == "human":
        return "user"
    if getattr(message, "type", None) == "ai":
        return "assistant"
    if getattr(message, "type", None) == "tool":
        return "tool"
    return str(getattr(message, "type", "message"))


def _format_conversation(messages: list, limit: int = 20) -> str:
    recent = messages[-limit:]
    lines = []
    for message in recent:
        role = _message_role(message)
        content = _content_to_text(getattr(message, "content", ""))
        # Truncate very long messages in the prompt.
        if len(content) > 3000:
            content = content[:3000] + "\n\n[truncated]"
        lines.append(f"{role}: {content}")
    return "\n\n".join(lines) if lines else "(empty)"


def _extract_json(raw: str) -> dict[str, Any]:
    cleaned = raw.strip()
    match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, re.DOTALL)
    if match:
        cleaned = match.group(1)
    return json.loads(cleaned)


def _parse_decision(raw: str) -> dict[str, Any]:
    """Parse the supervisor's final decision from LLM output."""
    data = _extract_json(raw)
    next_agent = str(data.get("next_agent") or "__end__").strip()
    if next_agent not in {"match_analyzer", "resume_editor", "interview_coach", "__end__"}:
        next_agent = "__end__"

    message = str(data.get("message") or "").strip() or None

    editor_mode: str | None = str(data.get("editor_mode") or "").strip() or None
    if editor_mode not in {"direct", "with_jd"}:
        editor_mode = None

    return {
        "next_agent": next_agent,
        "message": message,
        "editor_mode": editor_mode,
    }


def _safe_print(message: str) -> None:
    """Print logs without crashing on Windows console encodings."""
    try:
        print(message)
    except UnicodeEncodeError:
        print(message.encode("utf-8", errors="replace").decode("utf-8"))


# ── format state summary for the prompt ────────────────────────────────────

def _format_state_summary(state: JobAgentState) -> str:
    lines = [
        f"has_resume_file: {bool(state.get('resume_file_path'))}",
        f"has_resume_markdown: {bool(state.get('resume_markdown'))}",
        f"has_user_portrait: {bool(state.get('user_portrait'))}",
        f"has_jd_markdown: {bool(state.get('jd_markdown'))}",
    ]
    pending = state.get("pending_task")
    if pending:
        lines.append(f"pending_task: {pending} (subgraph just completed, wrap up)")
    else:
        lines.append("pending_task: none (fresh entry, assess user request)")
    return "\n".join(lines)


# ── format resume preferences ──────────────────────────────────────────────

def _format_preferences(items: list) -> str:
    if not items:
        return "(no stored preferences)"
    lines: list[str] = []
    for item in items:
        value = getattr(item, "value", {}) or {}
        if isinstance(value, dict):
            text = str(value.get("preference_text") or "").strip()
            if text:
                lines.append(f"- {text}")
    return "\n".join(lines) if lines else "(no stored preferences)"


# ── supervisor node ────────────────────────────────────────────────────────

def supervisor(state: JobAgentState) -> dict[str, Any]:
    """ReAct supervisor: reason, call tools, then decide next step.

    Returns a dict with at minimum ``next_agent``, and optionally
    ``messages`` and ``editor_mode``.  Tool-initiated state writes
    (resume_markdown, jd_markdown, etc.) are folded into the return.
    """

    messages = state.get("messages", [])
    user_id = str(state.get("user_id") or "default")
    pending_task = state.get("pending_task")

    # If we just returned from a subgraph, wrap up.
    if pending_task:
        _safe_print(
            f"[supervisor] subgraph {pending_task!r} completed, wrapping up"
        )
        return {"next_agent": "__end__", "pending_task": None}

    # ── build tool set (closures over state_updates) ───────────────────
    state_updates: dict[str, Any] = {}

    @tool
    def parse_resume(file_path: str) -> str:
        """Parse a resume file (PDF or DOCX). Use when the user provides
        a file path ending in .pdf or .docx, or mentions they uploaded a resume.
        """
        try:
            fp_, markdown, portrait = parse_resume_file(file_path, user_id=user_id)
        except FileNotFoundError:
            return f"Error: file not found at '{file_path}'. Ask the user to verify the path."
        except ValueError as exc:
            return f"Error: {exc}. Ask the user to provide a PDF or DOCX file."
        state_updates["resume_file_path"] = fp_
        state_updates["resume_markdown"] = markdown
        state_updates["user_portrait"] = portrait
        preview = portrait[:500] if portrait else markdown[:500]
        return f"Parsed resume successfully. Profile: {preview}..."

    @tool
    def extract_jd(content: str) -> str:
        """Extract and structure a job description from the provided text.
        Use when the user pastes JD text or references a JD file (.txt/.md).
        The content can be the full user message that contains the JD.
        """
        try:
            jd_md = extract_jd_markdown(content)
        except ValueError as exc:
            return f"Error extracting JD: {exc}. Ask the user to paste the JD text directly."
        state_updates["jd_markdown"] = jd_md
        preview = jd_md[:500]
        return f"JD extracted. Summary: {preview}..."

    @tool
    def get_asset_status() -> str:
        """Check which assets (resume, JD, portrait) are already available.
        Call this when you are unsure whether the resume or JD has been parsed yet.
        """
        return json.dumps(
            {
                "has_resume": bool(state.get("resume_markdown")
                                   or state_updates.get("resume_markdown")),
                "has_jd": bool(state.get("jd_markdown")
                               or state_updates.get("jd_markdown")),
                "has_portrait": bool(state.get("user_portrait")
                                     or state_updates.get("user_portrait")),
                "resume_summary": (
                    (state.get("user_portrait")
                     or state_updates.get("user_portrait")
                     or state.get("resume_markdown")
                     or state_updates.get("resume_markdown")
                     or "")[:300]
                ) or None,
                "jd_summary": (
                    (state.get("jd_markdown")
                     or state_updates.get("jd_markdown")
                     or "")[:300]
                ) or None,
            },
            ensure_ascii=False,
        )

    @tool
    def search_resume_preferences(query: str) -> str:
        """Search for the user's past resume editing preferences.
        Call before routing to resume_editor so you can give personalised advice.
        The query should be a short description of what kind of preferences
        you are looking for, e.g. 'project descriptions' or 'skill formatting'.
        """
        store = get_store()
        items = store.search(
            ("users", user_id, "resume_edit_preferences"), limit=20
        )
        preferences: list[dict[str, Any]] = []
        for item in items:
            value = getattr(item, "value", {}) or {}
            if isinstance(value, dict):
                preferences.append({"key": getattr(item, "key", ""), **value})

        if not preferences:
            return "No stored preferences found for this user."
        return _format_preferences(
            [type("Item", (), {"value": p}) for p in preferences]
        )

    # ── ReAct loop ────────────────────────────────────────────────────
    tools = [parse_resume, extract_jd, get_asset_status, search_resume_preferences]
    llm = _build_llm()
    llm_with_tools = llm.bind_tools(tools)

    system_text = _load_prompt()
    state_blurb = _format_state_summary(state)

    system_message = SystemMessage(
        content=(
            f"{system_text}\n\n"
            f"## Current State\n\n{state_blurb}"
        )
    )

    chat_messages: list = [system_message]
    # Add recent conversation (skip system-level tool messages from prior turns).
    for m in messages[-20:]:
        if getattr(m, "type", None) == "tool":
            continue  # don't feed old tool messages to a new turn
        chat_messages.append(m)

    for iteration in range(MAX_SUPERVISOR_ITERATIONS):
        response = llm_with_tools.invoke(chat_messages)

        if response.tool_calls:
            # ── execute tools ──────────────────────────────────────────
            # Add the assistant message with tool_calls to the transcript.
            chat_messages.append(response)
            for tc in response.tool_calls:
                tool_name = tc.get("name", "")
                tool_args = tc.get("args", {})
                tool_id = tc.get("id", "")

                # Execute tool.
                for t in tools:
                    if t.name == tool_name:
                        try:
                            result = t.invoke(tool_args)
                        except Exception as exc:  # noqa: BLE001
                            result = f"Tool error: {exc}"
                        break
                else:
                    result = f"Unknown tool: {tool_name}"

                _safe_print(
                    f"[supervisor] tool {tool_name}({tool_args}) -> "
                    f"{str(result)[:200]}"
                )

                chat_messages.append(
                    ToolMessage(content=str(result), tool_call_id=tool_id)
                )
            continue  # back to the loop — LLM sees tool results

        # ── no tool_calls → final decision ─────────────────────────────
        raw_text = response.content if hasattr(response, "content") else str(response)
        _safe_print(f"[supervisor] final decision: {raw_text[:300]}")

        try:
            decision = _parse_decision(raw_text)
        except Exception as exc:  # noqa: BLE001
            _safe_print(f"[supervisor] decision parse failed: {exc}")
            decision = {
                "next_agent": "__end__",
                "message": str(raw_text).strip() or None,
                "editor_mode": None,
            }

        # Build return.
        update: dict[str, Any] = {
            "next_agent": decision["next_agent"],
        }

        # Fold in tool-produced state writes.
        update.update(state_updates)

        # If routing to resume_editor, set editor_mode.
        if decision["next_agent"] == "resume_editor" and decision.get("editor_mode"):
            update["editor_mode"] = decision["editor_mode"]
        # If routing to subgraph, set pending_task.
        if decision["next_agent"] in {"match_analyzer", "resume_editor",
                                       "interview_coach"}:
            update["pending_task"] = {
                "match_analyzer": "match_analysis",
                "resume_editor": "resume_editing",
                "interview_coach": "interview_coaching",
            }[decision["next_agent"]]

        # If the supervisor wants to say something to the user, add it.
        if decision.get("message"):
            update["messages"] = [AIMessage(content=decision["message"])]

        return update

    # ── fallback ──────────────────────────────────────────────────────
    _safe_print("[supervisor] max iterations reached, falling back to __end__")
    update = {"next_agent": "__end__"}
    update.update(state_updates)
    return update
