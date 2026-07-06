"""Resume parser: read PDF/DOCX, convert to Markdown, summarize portrait."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

import pdfplumber
from docx import Document
from langchain_core.messages import BaseMessage, HumanMessage
from langchain_openai import ChatOpenAI

from storage.resume_assets import (
    DEFAULT_USER_ID,
    get_current_resume_version,
    save_original_resume_version,
)

PROMPT_PATH = Path(__file__).resolve().parent.parent / "prompts" / "resume_parser.txt"


# ── file reading ──────────────────────────────────────────────────────────

def _read_pdf(path: str) -> str:
    with pdfplumber.open(path) as pdf:
        pages = []
        for index, page in enumerate(pdf.pages, start=1):
            text = (page.extract_text() or "").strip()
            if text:
                pages.append(f"## Page {index}\n\n{text}")
    return "\n\n".join(pages)


def _read_docx(path: str) -> str:
    doc = Document(path)
    blocks: list[str] = []

    for para in doc.paragraphs:
        text = para.text.strip()
        if text:
            blocks.append(text)

    for table in doc.tables:
        rows: list[list[str]] = []
        for row in table.rows:
            cells = [cell.text.strip().replace("\n", " ") for cell in row.cells]
            if any(cells):
                rows.append(cells)
        if not rows:
            continue

        max_cols = max(len(row) for row in rows)
        normalized = [row + [""] * (max_cols - len(row)) for row in rows]
        header = normalized[0]
        blocks.append("| " + " | ".join(header) + " |")
        blocks.append("| " + " | ".join(["---"] * max_cols) + " |")
        for row in normalized[1:]:
            blocks.append("| " + " | ".join(row) + " |")

    return "\n\n".join(blocks)


def file_to_markdown(path: str) -> str:
    """Read a PDF or DOCX file and convert it to Markdown text."""
    suffix = Path(path).suffix.lower()
    if suffix == ".pdf":
        return _read_pdf(path)
    if suffix == ".docx":
        return _read_docx(path)
    raise ValueError(f"Unsupported file type: {suffix}, only PDF and DOCX are supported")


# ── LLM helpers ────────────────────────────────────────────────────────────

def _load_prompt() -> str:
    return PROMPT_PATH.read_text(encoding="utf-8")


def _build_llm() -> ChatOpenAI:
    return ChatOpenAI(
        api_key=os.getenv("DEEPSEEK_API_KEY"),
        base_url=os.getenv("DEEPSEEK_BASE_URL"),
        model=os.getenv("DEEPSEEK_MODEL", "deepseek-v4-pro"),
    )


def _parse_llm_response(raw: str) -> str:
    cleaned = raw.strip()

    match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, re.DOTALL)
    if match:
        cleaned = match.group(1)

    data = json.loads(cleaned)
    return data["portrait"]


def generate_portrait(resume_markdown: str) -> str:
    """Call LLM to generate a user portrait from resume markdown."""
    prompt = _load_prompt().format(resume_markdown=resume_markdown)
    response = _build_llm().invoke(prompt)
    raw = response.content if hasattr(response, "content") else str(response)
    return _parse_llm_response(str(raw))


# ── file path extraction from messages ────────────────────────────────────

def _attachment_path(message: BaseMessage) -> str | None:
    attachments = getattr(message, "additional_kwargs", {}).get("attachments", [])
    if isinstance(attachments, list):
        for item in attachments:
            if not isinstance(item, dict):
                continue
            path = item.get("path") or item.get("file_path")
            if path and str(path).lower().endswith((".pdf", ".docx")):
                return str(path)
    return None


def _content_file_path(content: Any) -> str | None:
    if not isinstance(content, list):
        return None

    for item in content:
        if not isinstance(item, dict):
            continue
        path = item.get("path") or item.get("file_path")
        if path and str(path).lower().endswith((".pdf", ".docx")):
            return str(path)
    return None


def _extract_resume_path(text: str) -> str | None:
    match = re.search(
        r"([A-Za-z]:\\[^\n\r,;]+?\.(?:pdf|docx)|[^\s,;]+?\.(?:pdf|docx))",
        text,
        re.IGNORECASE,
    )
    return match.group(1).strip("\"'") if match else None


def extract_resume_file_path(messages: list[BaseMessage]) -> str | None:
    """Extract a resume file path from recent messages, if any."""
    for message in reversed(messages):
        attachment = _attachment_path(message)
        if attachment:
            return attachment

        content_path = _content_file_path(getattr(message, "content", None))
        if content_path:
            return content_path

        if isinstance(message, HumanMessage) or getattr(message, "type", None) == "human":
            text_path = _extract_resume_path(str(getattr(message, "content", "") or ""))
            if text_path:
                return text_path

    return None


# ── public API ─────────────────────────────────────────────────────────────

def parse_resume_file(
    file_path: str,
    *,
    user_id: str = DEFAULT_USER_ID,
) -> tuple[str, str, str]:
    """Parse a resume file and save the result.

    Returns (file_path, resume_markdown, user_portrait).
    Raises FileNotFoundError if the file doesn't exist.
    Raises ValueError if the file type is unsupported.
    """
    resume_path = Path(file_path)
    if not resume_path.exists():
        raise FileNotFoundError(f"Resume file not found: {file_path}")

    markdown = file_to_markdown(file_path)
    portrait = generate_portrait(markdown)

    # Persist to SQLite.
    version = save_original_resume_version(
        user_id=user_id,
        file_path=file_path,
        markdown=markdown,
    )
    print(
        f"[resume_parser] completed; saved original resume version "
        f"v{version.version_no}; portrait {len(portrait)} chars"
    )

    return file_path, markdown, portrait


def load_or_parse_resume(
    user_id: str = DEFAULT_USER_ID,
) -> tuple[str | None, str | None, str | None]:
    """Try to load the current resume from SQLite. Returns (file_path, markdown, portrait)."""
    version = get_current_resume_version(user_id=user_id)
    if version:
        print(
            f"[resume_parser] loaded current resume version "
            f"v{version.version_no} from SQLite"
        )
        return version.file_path, version.markdown, None
    return None, None, None
