"""FastAPI interface for the Job Agent LangGraph app."""

from __future__ import annotations

import re
import shutil
import os
from typing import Any
from pathlib import Path

import uvicorn
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from dotenv import load_dotenv
from langchain_core.messages import AIMessage, HumanMessage
from langgraph.types import Command
from pydantic import BaseModel

from graph import app as graph_app


load_dotenv()

api = FastAPI(title="Job Agent API")

def _allowed_origins() -> list[str]:
    raw = os.getenv("JOB_AGENT_ALLOWED_ORIGINS", "http://127.0.0.1:8000,http://localhost:8000")
    origins = [origin.strip() for origin in raw.split(",") if origin.strip()]
    return origins or ["http://127.0.0.1:8000"]


api.add_middleware(
    CORSMiddleware,
    allow_origins=_allowed_origins(),
    allow_methods=["*"],
    allow_headers=["*"],
)

sessions: dict[str, dict[str, Any]] = {}
UPLOAD_ROOT = Path(os.getenv("JOB_AGENT_UPLOAD_ROOT", "uploads"))
ALLOWED_RESUME_SUFFIXES = {".pdf", ".docx"}


class ChatRequest(BaseModel):
    thread_id: str
    user_id: str
    message: str


class ResumeRequest(BaseModel):
    thread_id: str
    value: str


def _safe_segment(value: str, fallback: str = "default") -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_.-]+", "_", value.strip())
    return cleaned.strip("._") or fallback


def _config(thread_id: str) -> dict[str, Any]:
    return {"configurable": {"thread_id": thread_id}}


def _create_initial_state(user_id: str) -> dict[str, Any]:
    return {
        "user_id": user_id,
        "messages": [],
        "resume_file_path": None,
        "resume_markdown": None,
        "user_portrait": None,
        "jd_markdown": None,
    }


def _get_interrupt_value(result: dict[str, Any]) -> Any | None:
    interrupts = result.get("__interrupt__") or []
    if not interrupts:
        return None

    interrupt_obj = interrupts[0]
    return getattr(interrupt_obj, "value", interrupt_obj)


def _latest_new_ai_content(messages: list[object], start_index: int) -> str | None:
    for message in reversed(messages[start_index:]):
        if isinstance(message, AIMessage) or getattr(message, "type", None) == "ai":
            content = getattr(message, "content", "")
            return str(content).strip() if content else None
    return None


def _get_state_values(config: dict[str, Any]) -> dict[str, Any]:
    try:
        snapshot = graph_app.get_state(config)
    except Exception:  # noqa: BLE001
        return {}
    return dict(getattr(snapshot, "values", None) or {})


def _message_count(values: dict[str, Any]) -> int:
    return len(values.get("messages") or [])


def _ensure_session(thread_id: str, user_id: str | None = None) -> dict[str, Any]:
    if thread_id in sessions:
        session = sessions[thread_id]
        if user_id:
            session["user_id"] = user_id
        return session

    config = _config(thread_id)
    values = _get_state_values(config)
    session = {
        "user_id": user_id or values.get("user_id") or "default",
        "previous_message_count": _message_count(values),
    }
    sessions[thread_id] = session
    return session


def _interrupt_response(interrupt_value: Any, thread_id: str) -> dict[str, Any]:
    if isinstance(interrupt_value, dict):
        interrupt_type = interrupt_value.get("type")
        message = interrupt_value.get("message")
        payload = {
            key: value
            for key, value in interrupt_value.items()
            if key not in {"type", "message"}
        }
    else:
        interrupt_type = None
        message = str(interrupt_value)
        payload = {}

    return {
        "type": "interrupt",
        "interrupt_type": interrupt_type,
        "message": message,
        "payload": payload,
        "thread_id": thread_id,
    }


def _record_message_count(thread_id: str, values: dict[str, Any]) -> None:
    session = sessions.setdefault(
        thread_id,
        {
            "user_id": values.get("user_id") or "default",
            "previous_message_count": 0,
        },
    )
    session["previous_message_count"] = _message_count(values)


def _format_graph_result(
    *,
    result: dict[str, Any],
    config: dict[str, Any],
    thread_id: str,
    previous_message_count: int,
) -> dict[str, Any]:
    interrupt_value = _get_interrupt_value(result)
    values = _get_state_values(config)

    if interrupt_value is not None:
        _record_message_count(thread_id, values)
        return _interrupt_response(interrupt_value, thread_id)

    if not values:
        values = result

    messages = values.get("messages") or []
    content = _latest_new_ai_content(messages, previous_message_count) or ""
    _record_message_count(thread_id, values)

    return {
        "type": "message",
        "content": content,
        "thread_id": thread_id,
    }


@api.post("/upload")
def upload_resume(
    thread_id: str = Form(...),
    file: UploadFile = File(...),
) -> dict[str, str]:
    safe_thread_id = _safe_segment(thread_id)
    filename = Path(file.filename or "").name
    if not filename:
        raise HTTPException(status_code=400, detail="filename is required")

    suffix = Path(filename).suffix.lower()
    if suffix not in ALLOWED_RESUME_SUFFIXES:
        raise HTTPException(
            status_code=400,
            detail="only PDF and DOCX resume files are supported",
        )

    upload_dir = UPLOAD_ROOT / safe_thread_id
    upload_dir.mkdir(parents=True, exist_ok=True)
    destination = upload_dir / filename

    with destination.open("wb") as out_file:
        shutil.copyfileobj(file.file, out_file)

    return {
        "filename": filename,
        "file_path": str(destination.resolve()),
        "thread_id": thread_id,
    }


@api.post("/chat")
def chat(request: ChatRequest) -> dict[str, Any]:
    thread_id = request.thread_id.strip()
    user_id = request.user_id.strip()
    if not thread_id:
        raise HTTPException(status_code=400, detail="thread_id is required")
    if not user_id:
        raise HTTPException(status_code=400, detail="user_id is required")

    config = _config(thread_id)
    session = _ensure_session(thread_id, user_id)
    previous_message_count = int(session.get("previous_message_count") or 0)

    existing_values = _get_state_values(config)
    update = (
        {"user_id": user_id}
        if existing_values
        else _create_initial_state(user_id)
    )
    update["messages"] = [HumanMessage(content=request.message)]

    result = graph_app.invoke(update, config=config)
    return _format_graph_result(
        result=result,
        config=config,
        thread_id=thread_id,
        previous_message_count=previous_message_count,
    )


@api.post("/resume")
def resume(request: ResumeRequest) -> dict[str, Any]:
    thread_id = request.thread_id.strip()
    if not thread_id:
        raise HTTPException(status_code=400, detail="thread_id is required")

    config = _config(thread_id)
    session = _ensure_session(thread_id)
    previous_message_count = int(session.get("previous_message_count") or 0)

    result = graph_app.invoke(Command(resume=request.value), config=config)
    return _format_graph_result(
        result=result,
        config=config,
        thread_id=thread_id,
        previous_message_count=previous_message_count,
    )


@api.get("/state/{thread_id}")
def get_state(thread_id: str) -> dict[str, Any]:
    values = _get_state_values(_config(thread_id))
    resume_markdown = values.get("resume_markdown")
    jd_markdown = values.get("jd_markdown")
    return {
        "has_resume": bool(resume_markdown),
        "has_jd": bool(jd_markdown),
        "resume_markdown": resume_markdown,
        "jd_markdown": jd_markdown,
        "user_portrait": values.get("user_portrait"),
        "next_agent": values.get("next_agent"),
        "pending_task": values.get("pending_task"),
        "editor_mode": values.get("editor_mode"),
    }


WEB_DIR = Path(__file__).resolve().parent / "web"
if WEB_DIR.exists():
    api.mount("/", StaticFiles(directory=WEB_DIR, html=True), name="web")


if __name__ == "__main__":
    uvicorn.run("api:api", host="127.0.0.1", port=8000)
