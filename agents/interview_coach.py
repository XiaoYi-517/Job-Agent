"""Interactive interview coaching subgraph."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Annotated, Any, Literal, TypedDict

from langchain_core.messages import AIMessage, AnyMessage
from langchain_openai import ChatOpenAI
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.types import interrupt


PROMPTS_DIR = Path(__file__).resolve().parent.parent / "prompts"
QUESTION_BANK_PROMPT_PATH = PROMPTS_DIR / "interview_question_bank.txt"
EVALUATOR_PROMPT_PATH = PROMPTS_DIR / "interview_answer_evaluator.txt"
SUMMARY_PROMPT_PATH = PROMPTS_DIR / "interview_summary.txt"

INTERVIEW_SUMMARY_MESSAGE_NAME = "interview_summary"
MAX_FOLLOWUP_DEPTH = 2


class InterviewState(TypedDict, total=False):
    """Private state for the interview subgraph.

    Only messages, resume_markdown, and jd_markdown are shared with the parent
    graph. The remaining keys are private to this subgraph.
    """

    messages: Annotated[list[AnyMessage], add_messages]
    resume_markdown: str | None
    jd_markdown: str | None

    question_bank: list[str]
    current_index: int
    current_question: str
    followup_depth: int
    last_answer: str
    evaluations: list[dict[str, Any]]


InterviewRoute = Literal["ask_followup", "next_question", "summarize"]


def _load_prompt(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _build_llm() -> ChatOpenAI:
    return ChatOpenAI(
        api_key=os.getenv("DEEPSEEK_API_KEY"),
        base_url=os.getenv("DEEPSEEK_BASE_URL"),
        model=os.getenv("DEEPSEEK_MODEL", "deepseek-v4-pro"),
        timeout=60,
        max_retries=2,
    )


def _excerpt(text: str | None, limit: int = 8000) -> str:
    value = str(text or "").strip()
    if len(value) <= limit:
        return value
    return value[:limit] + "\n\n[truncated]"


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


def _normalize_questions(raw: str) -> list[str]:
    data = _extract_json(raw)
    questions = data.get("questions")
    if not isinstance(questions, list):
        raise ValueError("interview question bank output missing questions")

    normalized: list[str] = []
    for item in questions:
        if isinstance(item, dict):
            question = str(item.get("question") or "").strip()
        else:
            question = str(item or "").strip()
        if question:
            normalized.append(question)

    if not normalized:
        raise ValueError("interview question bank is empty")
    return normalized


def _render_question_bank_prompt(state: InterviewState) -> str:
    return (
        _load_prompt(QUESTION_BANK_PROMPT_PATH)
        .replace("{jd_markdown}", _excerpt(state.get("jd_markdown")))
        .replace("{resume_markdown}", _excerpt(state.get("resume_markdown")))
    )


def prepare_question_bank(state: InterviewState) -> dict[str, Any]:
    """Generate interview questions once and initialize interview progress."""

    if state.get("question_bank"):
        return {}

    if not state.get("resume_markdown"):
        raise ValueError("interview_coach missing resume_markdown")
    if not state.get("jd_markdown"):
        raise ValueError("interview_coach missing jd_markdown")

    response = _build_llm().invoke(_render_question_bank_prompt(state))
    raw = response.content if hasattr(response, "content") else str(response)
    questions = _normalize_questions(str(raw))

    print(f"[interview_coach] prepared {len(questions)} questions")
    return {
        "question_bank": questions,
        "current_index": 0,
        "current_question": "",
        "followup_depth": 0,
        "last_answer": "",
        "evaluations": [],
    }


def ask_current_question(state: InterviewState) -> dict[str, Any]:
    """Ask the current main question and wait for the user's answer."""

    questions = state.get("question_bank") or []
    index = int(state.get("current_index") or 0)
    if index < 0 or index >= len(questions):
        raise ValueError(f"interview current_index out of range: {index}")

    question = questions[index]
    answer = interrupt(
        {
            "type": "interview_question",
            "question_type": "main",
            "question_index": index + 1,
            "total_questions": len(questions),
            "message": question,
        }
    )
    return {
        "current_question": question,
        "last_answer": str(answer or "").strip(),
        "followup_depth": 0,
    }


def ask_followup(state: InterviewState) -> dict[str, Any]:
    """Ask the follow-up question prepared by evaluate_answer."""

    question = str(state.get("current_question") or "").strip()
    if not question:
        raise ValueError("interview follow-up question is empty")

    answer = interrupt(
        {
            "type": "interview_followup",
            "question_type": "followup",
            "question_index": int(state.get("current_index") or 0) + 1,
            "followup_depth": int(state.get("followup_depth") or 0) + 1,
            "message": question,
        }
    )
    return {
        "last_answer": str(answer or "").strip(),
        "followup_depth": int(state.get("followup_depth") or 0) + 1,
    }


def _format_history_summary(evaluations: list[dict[str, Any]], limit: int = 6) -> str:
    if not evaluations:
        return "None yet."

    lines: list[str] = []
    for item in evaluations[-limit:]:
        question_index = item.get("question_index", "?")
        question_type = item.get("question_type", "main")
        assessment = str(item.get("assessment") or "").strip()
        decision = str(item.get("decision") or "").strip()
        answer = _excerpt(str(item.get("answer") or ""), limit=300)
        lines.append(
            f"- Q{question_index} {question_type}: answer={answer}; "
            f"assessment={assessment}; decision={decision}"
        )
    return "\n".join(lines)


def _render_evaluator_prompt(state: InterviewState) -> str:
    followup_depth = int(state.get("followup_depth") or 0)
    question_type = "followup" if followup_depth > 0 else "main"
    return (
        _load_prompt(EVALUATOR_PROMPT_PATH)
        .replace("{current_question_type}", question_type)
        .replace("{current_question}", str(state.get("current_question") or ""))
        .replace("{last_answer}", str(state.get("last_answer") or ""))
        .replace("{followup_depth}", str(followup_depth))
        .replace("{max_followup_depth}", str(MAX_FOLLOWUP_DEPTH))
        .replace(
            "{history_summary}",
            _format_history_summary(state.get("evaluations") or []),
        )
    )


def _normalize_evaluation(raw: str, state: InterviewState) -> dict[str, Any]:
    data = _extract_json(raw)
    assessment = str(data.get("assessment") or "").strip()
    decision = str(data.get("decision") or "next_question").strip()
    followup_question = str(data.get("followup_question") or "").strip()

    if decision not in {"followup", "next_question"}:
        decision = "next_question"
    if decision == "followup" and not followup_question:
        decision = "next_question"
    if int(state.get("followup_depth") or 0) >= MAX_FOLLOWUP_DEPTH:
        decision = "next_question"
    if decision == "next_question":
        followup_question = ""

    return {
        "question_index": int(state.get("current_index") or 0) + 1,
        "question_type": "followup"
        if int(state.get("followup_depth") or 0) > 0
        else "main",
        "question": str(state.get("current_question") or ""),
        "answer": str(state.get("last_answer") or ""),
        "assessment": assessment or "No assessment provided.",
        "decision": decision,
        "followup_question": followup_question,
    }


def evaluate_answer(state: InterviewState) -> dict[str, Any]:
    """Evaluate one user answer and decide whether to ask a follow-up."""

    response = _build_llm().invoke(_render_evaluator_prompt(state))
    raw = response.content if hasattr(response, "content") else str(response)
    evaluation = _normalize_evaluation(str(raw), state)
    evaluations = [*(state.get("evaluations") or []), evaluation]

    update: dict[str, Any] = {"evaluations": evaluations}
    if evaluation["decision"] == "followup":
        update["current_question"] = evaluation["followup_question"]

    print(
        "[interview_coach] evaluated "
        f"q{evaluation['question_index']} {evaluation['question_type']} -> "
        f"{evaluation['decision']}"
    )
    return update


def route_after_eval(state: InterviewState) -> InterviewRoute:
    """Route after answer evaluation without mutating state."""

    evaluations = state.get("evaluations") or []
    if not evaluations:
        raise ValueError("interview route missing evaluations")

    last_eval = evaluations[-1]
    if (
        last_eval.get("decision") == "followup"
        and int(state.get("followup_depth") or 0) < MAX_FOLLOWUP_DEPTH
        and str(last_eval.get("followup_question") or "").strip()
    ):
        return "ask_followup"

    questions = state.get("question_bank") or []
    if int(state.get("current_index") or 0) + 1 < len(questions):
        return "next_question"

    return "summarize"


def next_question(state: InterviewState) -> dict[str, Any]:
    """Advance to the next main question."""

    return {
        "current_index": int(state.get("current_index") or 0) + 1,
        "current_question": "",
        "followup_depth": 0,
        "last_answer": "",
    }


def _render_summary_prompt(state: InterviewState) -> str:
    return _load_prompt(SUMMARY_PROMPT_PATH).replace(
        "{evaluations}",
        json.dumps(state.get("evaluations") or [], ensure_ascii=False, indent=2),
    )


def summarize(state: InterviewState) -> dict[str, Any]:
    """Summarize the structured interview record for the parent graph."""

    evaluations = state.get("evaluations") or []
    if not evaluations:
        content = "本轮模拟面试没有可复盘的回答记录。"
    else:
        response = _build_llm().invoke(_render_summary_prompt(state))
        raw = response.content if hasattr(response, "content") else str(response)
        content = str(raw).strip()
        if not content:
            content = "本轮模拟面试已结束，但复盘报告生成为空。"

    print("[interview_coach] summarized interview session")
    return {
        "messages": [
            AIMessage(content=content, name=INTERVIEW_SUMMARY_MESSAGE_NAME)
        ]
    }


builder = StateGraph(InterviewState)
builder.add_node("prepare_question_bank", prepare_question_bank)
builder.add_node("ask_current_question", ask_current_question)
builder.add_node("ask_followup", ask_followup)
builder.add_node("evaluate_answer", evaluate_answer)
builder.add_node("next_question", next_question)
builder.add_node("summarize", summarize)

builder.add_edge(START, "prepare_question_bank")
builder.add_edge("prepare_question_bank", "ask_current_question")
builder.add_edge("ask_current_question", "evaluate_answer")
builder.add_edge("ask_followup", "evaluate_answer")
builder.add_edge("next_question", "ask_current_question")
builder.add_conditional_edges(
    "evaluate_answer",
    route_after_eval,
    {
        "ask_followup": "ask_followup",
        "next_question": "next_question",
        "summarize": "summarize",
    },
)
builder.add_edge("summarize", END)

interview_coach = builder.compile()
