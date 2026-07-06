"""Core LangGraph state for Job Agent."""

from __future__ import annotations

from typing import Annotated, Literal, TypedDict

from langchain_core.messages import AnyMessage
from langgraph.graph.message import add_messages


NextAgent = Literal[
    "match_analyzer",
    "resume_editor",
    "interview_coach",
    "__end__",
]

EditorMode = Literal[
    "direct",
    "with_jd",
]

PendingTask = Literal[
    "match_analysis",
    "resume_editing",
    "interview_coaching",
]


class JobAgentState(TypedDict, total=False):
    """Main cross-node state for Job Agent.

    Keep only business assets and routing fields here. One-off user-facing
    outputs belong in messages.
    """

    # Conversation context.
    messages: Annotated[list[AnyMessage], add_messages]

    # Current turn routing.
    user_id: str
    next_agent: NextAgent
    pending_task: PendingTask | None
    editor_mode: EditorMode | None

    # Resume asset.
    resume_file_path: str | None
    resume_markdown: str | None
    user_portrait: str | None

    # JD asset.
    jd_markdown: str | None


def create_initial_state(
    *,
    messages: list[AnyMessage] | None = None,
    user_id: str = "default",
) -> JobAgentState:
    """Create the minimal valid initial state for a new run."""

    state: JobAgentState = {
        "user_id": user_id,
        "pending_task": None,
        "editor_mode": None,
    }
    if messages:
        state["messages"] = messages
    return state
