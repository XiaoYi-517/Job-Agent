"""Interactive resume editing subgraph."""

from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path
from typing import Annotated, Any, Literal, TypedDict

from langchain_core.messages import AIMessage, AnyMessage
from langchain_openai import ChatOpenAI
from langgraph.config import get_store
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.types import interrupt

from state import EditorMode
from storage.resume_assets import DEFAULT_USER_ID, commit_optimized_resume_version


PROMPTS_DIR = Path(__file__).resolve().parent.parent / "prompts"
RESUME_ONLY_PROMPT_PATH = PROMPTS_DIR / "resume_edit_resume_only.txt"
WITH_JD_PROMPT_PATH = PROMPTS_DIR / "resume_edit_with_jd.txt"
BY_FEEDBACK_PROMPT_PATH = PROMPTS_DIR / "resume_edit_by_feedback.txt"
FEEDBACK_JUDGE_PROMPT_PATH = PROMPTS_DIR / "resume_edit_feedback_judge.txt"
SAVE_SUMMARY_PROMPT_PATH = PROMPTS_DIR / "resume_edit_save_summary.txt"

RESUME_EDIT_SUMMARY_MESSAGE_NAME = "resume_edit_summary"
PREFERENCE_NAMESPACE_KIND = "resume_edit_preferences"


class ResumeEditorState(TypedDict, total=False):
    """State for the resume editing subgraph.

    user_id, editor_mode, resume_markdown, jd_markdown, and messages are shared
    with the parent graph. The remaining fields are private to this subgraph.
    """

    messages: Annotated[list[AnyMessage], add_messages]
    user_id: str
    editor_mode: EditorMode
    resume_markdown: str | None
    jd_markdown: str | None

    current_draft: str
    user_feedback: str
    feedback_decision: Literal["pending", "satisfied", "unsatisfied"]
    diagnosis: str
    revision_log: list[dict[str, Any]]


FirstEditRoute = Literal["revise_resume_only", "revise_with_jd"]
FeedbackRoute = Literal["feedback", "revise_by_feedback", "save"]


def _load_prompt(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _build_llm() -> ChatOpenAI:
    return ChatOpenAI(
        api_key=os.getenv("DEEPSEEK_API_KEY"),
        base_url=os.getenv("DEEPSEEK_BASE_URL"),
        model=os.getenv("DEEPSEEK_MODEL", "deepseek-v4-pro"),
        timeout=180,
        max_retries=2,
    )


def _extract_json(raw: str) -> dict[str, Any]:
    cleaned = raw.strip()
    match = re.search(r"```(?:json)?\s*(.*?)\s*```", cleaned, re.DOTALL)
    if match:
        cleaned = match.group(1).strip()

    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start == -1 or end == -1 or end <= start:
            raise
        return json.loads(cleaned[start : end + 1])


def _excerpt(text: str | None, limit: int = 9000) -> str:
    value = str(text or "").strip()
    if len(value) <= limit:
        return value
    return value[:limit] + "\n\n[truncated]"


def _user_id(state: ResumeEditorState) -> str:
    return str(state.get("user_id") or DEFAULT_USER_ID)


def _preference_namespace(user_id: str) -> tuple[str, ...]:
    return ("users", user_id, PREFERENCE_NAMESPACE_KIND)


def _preference_key(text: str) -> str:
    digest = hashlib.sha256(text.strip().lower().encode("utf-8")).hexdigest()[:16]
    return f"resume_pref_{digest}"


def _read_resume_preferences(user_id: str) -> list[dict[str, Any]]:
    store = get_store()
    items = store.search(_preference_namespace(user_id), limit=50)
    preferences: list[dict[str, Any]] = []
    for item in items:
        value = getattr(item, "value", {}) or {}
        if isinstance(value, dict):
            preferences.append({"key": getattr(item, "key", ""), **value})
    return preferences


def _format_preferences(preferences: list[dict[str, Any]]) -> str:
    if not preferences:
        return "无"

    lines: list[str] = []
    for item in preferences:
        preference_text = str(item.get("preference_text") or "").strip()
        if not preference_text:
            continue
        key = str(item.get("key") or "")
        evidence = str(item.get("evidence") or "").strip()
        if evidence:
            lines.append(f"- key={key}: {preference_text}；依据：{evidence}")
        else:
            lines.append(f"- key={key}: {preference_text}")
    return "\n".join(lines) if lines else "无"


def _normalize_first_edit(raw: str) -> dict[str, str]:
    data = _extract_json(raw)
    diagnosis = str(data.get("diagnosis") or "").strip()
    change_summary = str(data.get("change_summary") or "").strip()
    draft = str(data.get("draft") or "").strip()

    if not diagnosis:
        raise ValueError("resume editor output missing diagnosis")
    if not change_summary:
        raise ValueError("resume editor output missing change_summary")
    if not draft:
        raise ValueError("resume editor output missing draft")

    return {
        "diagnosis": diagnosis,
        "change_summary": change_summary,
        "draft": draft,
    }


def _normalize_feedback_edit(raw: str) -> dict[str, str]:
    data = _extract_json(raw)
    change_summary = str(data.get("change_summary") or "").strip()
    draft = str(data.get("draft") or "").strip()

    if not change_summary:
        raise ValueError("resume feedback edit output missing change_summary")
    if not draft:
        raise ValueError("resume feedback edit output missing draft")

    return {
        "change_summary": change_summary,
        "draft": draft,
    }


def _normalize_feedback_decision(raw: str) -> Literal["satisfied", "unsatisfied"]:
    data = _extract_json(raw)
    decision = str(data.get("feedback_decision") or "").strip()
    if decision == "satisfied":
        return "satisfied"
    return "unsatisfied"


def _build_feedback_display(state: ResumeEditorState) -> str:
    current_draft = str(state.get("current_draft") or "").strip()
    revision_log = state.get("revision_log") or []
    latest_log = revision_log[-1] if revision_log else {}
    change_summary = str(latest_log.get("change_summary") or "").strip()
    round_no = int(latest_log.get("round") or 1)

    if round_no <= 1:
        diagnosis = str(state.get("diagnosis") or "").strip()
        return (
            "## 用户简历问题\n\n"
            f"{diagnosis}\n\n"
            "## 修改方向与风险\n\n"
            f"{change_summary}\n\n"
            "## 修改后的简历\n\n"
            f"{current_draft}"
        )

    return (
        "## 修改方向\n\n"
        f"{change_summary}\n\n"
        "## 修改后的简历\n\n"
        f"{current_draft}"
    )


def _build_feedback_payload(state: ResumeEditorState) -> dict[str, Any]:
    """Expose editor results as structured UI data instead of parsed markdown."""
    current_draft = str(state.get("current_draft") or "").strip()
    revision_log = state.get("revision_log") or []
    latest_log = revision_log[-1] if revision_log else {}
    change_summary = str(latest_log.get("change_summary") or "").strip()
    round_no = int(latest_log.get("round") or 1)

    return {
        "type": "resume_optimizer_feedback",
        "message": "好的，已分析完匹配缺口，优化结果如下。",
        "round": round_no,
        "diagnosis": str(state.get("diagnosis") or "").strip(),
        "change_summary": change_summary,
        "draft": current_draft,
    }


def route_first_edit(state: ResumeEditorState) -> FirstEditRoute:
    """Choose the first edit node from editor_mode."""

    if state.get("editor_mode") == "with_jd":
        return "revise_with_jd"
    return "revise_resume_only"


def revise_resume_only(state: ResumeEditorState) -> dict[str, Any]:
    """Create the first resume-only draft."""

    resume_markdown = state.get("resume_markdown")
    if not resume_markdown:
        raise ValueError("resume_editor missing resume_markdown")

    preferences = _read_resume_preferences(_user_id(state))
    prompt = (
        _load_prompt(RESUME_ONLY_PROMPT_PATH)
        .replace("{resume_markdown}", _excerpt(resume_markdown))
        .replace("{resume_preferences}", _format_preferences(preferences))
    )

    response = _build_llm().invoke(prompt)
    raw = response.content if hasattr(response, "content") else str(response)
    result = _normalize_first_edit(str(raw))

    print("[resume_editor] first resume-only draft completed")
    return {
        "diagnosis": result["diagnosis"],
        "current_draft": result["draft"],
        "user_feedback": "",
        "feedback_decision": "pending",
        "revision_log": [
            {
                "round": 1,
                "user_feedback": "",
                "change_summary": result["change_summary"],
            }
        ],
    }


def revise_with_jd(state: ResumeEditorState) -> dict[str, Any]:
    """Create the first JD-targeted resume draft."""

    resume_markdown = state.get("resume_markdown")
    if not resume_markdown:
        raise ValueError("resume_editor missing resume_markdown")

    jd_markdown = state.get("jd_markdown")
    if not jd_markdown:
        raise ValueError("resume_editor with JD missing jd_markdown")

    preferences = _read_resume_preferences(_user_id(state))
    prompt = (
        _load_prompt(WITH_JD_PROMPT_PATH)
        .replace("{resume_markdown}", _excerpt(resume_markdown))
        .replace("{jd_markdown}", _excerpt(jd_markdown))
        .replace("{resume_preferences}", _format_preferences(preferences))
    )

    response = _build_llm().invoke(prompt)
    raw = response.content if hasattr(response, "content") else str(response)
    result = _normalize_first_edit(str(raw))

    print("[resume_editor] first JD-based draft completed")
    return {
        "diagnosis": result["diagnosis"],
        "current_draft": result["draft"],
        "user_feedback": "",
        "feedback_decision": "pending",
        "revision_log": [
            {
                "round": 1,
                "user_feedback": "",
                "change_summary": result["change_summary"],
            }
        ],
    }


def feedback(state: ResumeEditorState) -> dict[str, Any]:
    """Show draft, collect feedback, then judge satisfaction."""

    feedback_text = str(state.get("user_feedback") or "").strip()
    decision = str(state.get("feedback_decision") or "pending").strip()

    if not feedback_text:
        user_reply = interrupt(_build_feedback_payload(state))
        return {
            "user_feedback": str(user_reply or "").strip(),
            "feedback_decision": "pending",
        }

    if decision != "pending":
        return {}

    prompt = (
        _load_prompt(FEEDBACK_JUDGE_PROMPT_PATH)
        .replace("{user_feedback}", feedback_text)
    )
    response = _build_llm().invoke(prompt)
    raw = response.content if hasattr(response, "content") else str(response)
    feedback_decision = _normalize_feedback_decision(str(raw))

    print(f"[resume_editor] feedback -> {feedback_decision}")
    update: dict[str, Any] = {"feedback_decision": feedback_decision}
    if feedback_decision == "satisfied":
        revision_log = state.get("revision_log") or []
        update["revision_log"] = [
            *revision_log,
            {
                "round": len(revision_log) + 1,
                "user_feedback": feedback_text,
                "change_summary": "",
            },
        ]
    return update


def route_feedback(state: ResumeEditorState) -> FeedbackRoute:
    """Route based on feedback progress and satisfaction."""

    decision = state.get("feedback_decision")
    if decision == "satisfied":
        return "save"
    if decision == "unsatisfied":
        return "revise_by_feedback"
    return "feedback"


def revise_by_feedback(state: ResumeEditorState) -> dict[str, Any]:
    """Revise the current draft according to latest user feedback."""

    current_draft = str(state.get("current_draft") or "").strip()
    user_feedback = str(state.get("user_feedback") or "").strip()
    diagnosis = str(state.get("diagnosis") or "").strip()
    if not current_draft:
        raise ValueError("resume_editor missing current_draft")
    if not user_feedback:
        raise ValueError("resume_editor missing user_feedback")

    prompt = (
        _load_prompt(BY_FEEDBACK_PROMPT_PATH)
        .replace("{current_draft}", _excerpt(current_draft))
        .replace("{diagnosis}", diagnosis)
        .replace("{user_feedback}", user_feedback)
    )

    response = _build_llm().invoke(prompt)
    raw = response.content if hasattr(response, "content") else str(response)
    result = _normalize_feedback_edit(str(raw))
    revision_log = state.get("revision_log") or []

    print("[resume_editor] draft revised by feedback")
    return {
        "current_draft": result["draft"],
        "user_feedback": "",
        "feedback_decision": "pending",
        "revision_log": [
            *revision_log,
            {
                "round": len(revision_log) + 1,
                "user_feedback": user_feedback,
                "change_summary": result["change_summary"],
            },
        ],
    }


def _normalize_save_result(raw: str) -> dict[str, Any]:
    data = _extract_json(raw)
    summary_message = str(data.get("summary_message") or "").strip()
    if not summary_message:
        raise ValueError("resume edit save output missing summary_message")

    preference_updates = data.get("preference_updates")
    if not isinstance(preference_updates, list):
        preference_updates = []

    return {
        "summary_message": summary_message,
        "preference_updates": preference_updates,
    }


def _write_preference_updates(
    *,
    user_id: str,
    updates: list[Any],
    existing_preferences: list[dict[str, Any]],
) -> int:
    existing_keys = {
        str(item.get("key") or ""): item for item in existing_preferences
    }
    store = get_store()
    namespace = _preference_namespace(user_id)
    saved_count = 0

    for item in updates:
        if not isinstance(item, dict):
            continue
        if not bool(item.get("is_stable_preference")):
            continue

        preference_text = str(item.get("preference_text") or "").strip()
        evidence = str(item.get("evidence") or "").strip()
        try:
            confidence = float(item.get("confidence", 0.0))
        except (TypeError, ValueError):
            confidence = 0.0

        if not preference_text or not evidence or confidence < 0.8:
            continue

        action = str(item.get("action") or "add").strip()
        requested_key = str(item.get("preference_key") or "").strip()
        if action == "update" and requested_key in existing_keys:
            key = requested_key
        else:
            key = _preference_key(preference_text)

        store.put(
            namespace,
            key,
            {
                "preference_text": preference_text,
                "evidence": evidence,
                "confidence": min(1.0, max(0.0, confidence)),
                "source": "resume_editor_save",
            },
        )
        saved_count += 1

    return saved_count


def save(state: ResumeEditorState) -> dict[str, Any]:
    """Persist accepted draft, summarize the edit, and update memory."""

    current_draft = str(state.get("current_draft") or "").strip()
    if not current_draft:
        raise ValueError("resume_editor cannot save empty current_draft")

    user_id = _user_id(state)
    diagnosis = str(state.get("diagnosis") or "").strip()
    revision_log = state.get("revision_log") or []
    existing_preferences = _read_resume_preferences(user_id)

    prompt = (
        _load_prompt(SAVE_SUMMARY_PROMPT_PATH)
        .replace("{diagnosis}", diagnosis)
        .replace(
            "{revision_log}",
            json.dumps(revision_log, ensure_ascii=False, indent=2),
        )
        .replace("{existing_preferences}", _format_preferences(existing_preferences))
    )

    response = _build_llm().invoke(prompt)
    raw = response.content if hasattr(response, "content") else str(response)
    result = _normalize_save_result(str(raw))
    saved_preferences = _write_preference_updates(
        user_id=user_id,
        updates=result["preference_updates"],
        existing_preferences=existing_preferences,
    )

    commit_optimized_resume_version(user_id=user_id, markdown=current_draft)
    print(
        "[resume_editor] saved accepted resume; "
        f"stored {saved_preferences} preference updates"
    )

    return {
        "resume_markdown": current_draft,
        "messages": [
            AIMessage(
                content=result["summary_message"],
                name=RESUME_EDIT_SUMMARY_MESSAGE_NAME,
            )
        ],
    }


builder = StateGraph(ResumeEditorState)
builder.add_node("revise_resume_only", revise_resume_only)
builder.add_node("revise_with_jd", revise_with_jd)
builder.add_node("feedback", feedback)
builder.add_node("revise_by_feedback", revise_by_feedback)
builder.add_node("save", save)

builder.add_conditional_edges(
    START,
    route_first_edit,
    {
        "revise_resume_only": "revise_resume_only",
        "revise_with_jd": "revise_with_jd",
    },
)
builder.add_edge("revise_resume_only", "feedback")
builder.add_edge("revise_with_jd", "feedback")
builder.add_conditional_edges(
    "feedback",
    route_feedback,
    {
        "feedback": "feedback",
        "revise_by_feedback": "revise_by_feedback",
        "save": "save",
    },
)
builder.add_edge("revise_by_feedback", "feedback")
builder.add_edge("save", END)

resume_editor = builder.compile()
