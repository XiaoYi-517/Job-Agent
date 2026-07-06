"""Match analyzer node: compare resume evidence with JD analysis."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

from langchain_core.messages import AIMessage
from langchain_openai import ChatOpenAI

from state import JobAgentState

PROMPT_PATH = Path(__file__).resolve().parent.parent / "prompts" / "match_analyzer.txt"


def _load_prompt() -> str:
    return PROMPT_PATH.read_text(encoding="utf-8")


def _build_llm() -> ChatOpenAI:
    return ChatOpenAI(
        api_key=os.getenv("DEEPSEEK_API_KEY"),
        base_url=os.getenv("DEEPSEEK_BASE_URL"),
        model=os.getenv("DEEPSEEK_MODEL", "deepseek-v4-pro"),
    )


def _extract_json(raw: str) -> dict:
    cleaned = raw.strip()

    match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, re.DOTALL)
    if match:
        cleaned = match.group(1)

    return json.loads(cleaned)


def _as_string_list(value) -> list[str]:
    if not isinstance(value, list):
        return []
    return [str(item).strip() for item in value if str(item).strip()]


def _parse_llm_response(raw: str) -> tuple[list[str], list[str], list[str]]:
    data = _extract_json(raw)
    return (
        _as_string_list(data.get("advantages")),
        _as_string_list(data.get("gaps")),
        _as_string_list(data.get("suggestions")),
    )


def _format_items(items: list[str]) -> str:
    if not items:
        return "- 暂无明确结果"
    return "\n".join(f"- {item}" for item in items)


def match_analyzer(state: JobAgentState) -> JobAgentState:
    resume_markdown = state.get("resume_markdown")
    jd_markdown = state.get("jd_markdown")

    if not resume_markdown:
        raise ValueError("match_analyzer 缺少 resume_markdown，请先执行 resume_parser")
    if not jd_markdown:
        raise ValueError("match_analyzer 缺少 jd_markdown，请先执行 jd_parser")

    prompt_template = _load_prompt()
    prompt = prompt_template.format(
        resume_markdown=resume_markdown,
        jd_markdown=jd_markdown,
    )

    llm = _build_llm()
    response = llm.invoke(prompt)
    raw = response.content if hasattr(response, "content") else str(response)

    advantages, gaps, suggestions = _parse_llm_response(raw)

    print(
        f"[match_analyzer] 完成 — "
        f"优势 {len(advantages)} 条，差距 {len(gaps)} 条，"
        f"建议 {len(suggestions)} 条"
    )

    content = (
        "## 匹配分析结果\n\n"
        "### 匹配优势\n"
        f"{_format_items(advantages)}\n\n"
        "### 主要差距\n"
        f"{_format_items(gaps)}\n\n"
        "### 建议\n"
        f"{_format_items(suggestions)}"
    )

    return {"messages": [AIMessage(content=content)]}
