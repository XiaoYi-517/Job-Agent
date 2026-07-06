"""JD parser: extract JD information from user messages into structured Markdown."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

from langchain_core.messages import HumanMessage
from langchain_openai import ChatOpenAI

PROMPT_PATH = Path(__file__).resolve().parent.parent / "prompts" / "jd_parser.txt"
PROJECT_ROOT = PROMPT_PATH.parent.parent
JD_TEXT_SUFFIXES = {".txt", ".md"}


# ── file reading ──────────────────────────────────────────────────────────

def _load_prompt() -> str:
    return PROMPT_PATH.read_text(encoding="utf-8")


def _build_llm() -> ChatOpenAI:
    return ChatOpenAI(
        api_key=os.getenv("DEEPSEEK_API_KEY"),
        base_url=os.getenv("DEEPSEEK_BASE_URL"),
        model=os.getenv("DEEPSEEK_MODEL", "deepseek-v4-pro"),
    )


def _extract_jd_text_file_paths(text: str) -> list[str]:
    matches = re.findall(
        r'"([^"]+\.(?:txt|md))"|'
        r"'([^']+\.(?:txt|md))'|"
        r"([A-Za-z]:\\[^\n\r,;]+?\.(?:txt|md)|[^\s,;:：]+?\.(?:txt|md))",
        text,
        flags=re.IGNORECASE,
    )
    paths: list[str] = []
    for groups in matches:
        path = next((item for item in groups if item), "").strip()
        if path:
            paths.append(path)
    return paths


def _resolve_text_file_path(path_text: str) -> Path:
    path = Path(path_text.strip().strip("\"'")).expanduser()
    if path.is_absolute():
        return path
    return PROJECT_ROOT / path


def _read_jd_text_file(path_text: str) -> str:
    path = _resolve_text_file_path(path_text)
    if path.suffix.lower() not in JD_TEXT_SUFFIXES:
        raise ValueError(f"Unsupported JD file type: {path.suffix}")
    if not path.exists():
        raise FileNotFoundError(f"JD file not found: {path}")
    return path.read_text(encoding="utf-8").strip()


def _expand_jd_text_files(user_message_text: str) -> str:
    """If the message references .txt/.md JD files, read and inline them."""
    file_blocks: list[str] = []
    for path_text in _extract_jd_text_file_paths(user_message_text):
        jd_text = _read_jd_text_file(path_text)
        if jd_text:
            file_blocks.append(f"## JD file: {path_text}\n\n{jd_text}")

    if not file_blocks:
        return user_message_text

    return user_message_text + "\n\n" + "\n\n".join(file_blocks)


# ── LLM extraction ────────────────────────────────────────────────────────

def _parse_llm_response(raw: str) -> str:
    cleaned = raw.strip()

    match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, re.DOTALL)
    if match:
        cleaned = match.group(1)

    data = json.loads(cleaned)
    return str(data.get("jd_markdown") or "").strip()


def extract_jd_markdown(user_message_text: str) -> str:
    """Extract structured JD markdown from raw user message text.

    Handles inline .txt/.md file references automatically.
    Returns the jd_markdown string.
    Raises ValueError if no valid JD could be extracted.
    """
    expanded = _expand_jd_text_files(user_message_text)
    if not expanded.strip():
        raise ValueError("Empty JD input")

    prompt = _load_prompt().format(message=expanded)
    response = _build_llm().invoke(prompt)
    raw = response.content if hasattr(response, "content") else str(response)
    jd_markdown = _parse_llm_response(str(raw))

    if not jd_markdown:
        raise ValueError("LLM could not extract structured JD from input")

    print(f"[jd_parser] completed — markdown {len(jd_markdown)} chars")
    return jd_markdown


# ── helpers for extracting JD text from conversation ──────────────────────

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


def recent_user_text(messages: list, limit: int = 4) -> str:
    """Collect the most recent user messages as a single string."""
    texts: list[str] = []
    for message in reversed(messages):
        if isinstance(message, HumanMessage) or getattr(message, "type", None) == "human":
            text = _content_to_text(getattr(message, "content", "")).strip()
            if text:
                texts.append(text)
            if len(texts) >= limit:
                break
    return "\n\n".join(reversed(texts))
