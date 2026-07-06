"""LangGraph definition for Job Agent supervisor-centered topology."""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.store.sqlite import SqliteStore

from agents import (
    interview_coach,
    match_analyzer,
    resume_editor,
    supervisor,
)
from state import JobAgentState, NextAgent


def route_supervisor(state: JobAgentState) -> NextAgent:
    """Route from supervisor to the chosen next agent or end."""
    next_agent = state.get("next_agent", "__end__")
    if next_agent not in {"match_analyzer", "resume_editor",
                           "interview_coach", "__end__"}:
        return "__end__"
    return next_agent


graph = StateGraph(JobAgentState)

graph.add_node("supervisor", supervisor)
graph.add_node("match_analyzer", match_analyzer)
graph.add_node("resume_editor", resume_editor)
graph.add_node("interview_coach", interview_coach)

graph.add_edge(START, "supervisor")
graph.add_conditional_edges(
    "supervisor",
    route_supervisor,
    {
        "match_analyzer": "match_analyzer",
        "resume_editor": "resume_editor",
        "interview_coach": "interview_coach",
        "__end__": END,
    },
)

# Subgraphs return to supervisor for wrap-up / next-step decisions.
graph.add_edge("match_analyzer", "supervisor")
graph.add_edge("resume_editor", "supervisor")
graph.add_edge("interview_coach", "supervisor")

DB_PATH = Path(os.getenv("JOB_AGENT_DB_PATH", "job_agent.db"))
DB_PATH.parent.mkdir(parents=True, exist_ok=True)

_sqlite_conn = sqlite3.connect(DB_PATH, check_same_thread=False)
checkpointer = SqliteSaver(_sqlite_conn)
_store_conn = sqlite3.connect(DB_PATH, check_same_thread=False)
store = SqliteStore(_store_conn)
store.setup()
_store_conn.commit()
app = graph.compile(checkpointer=checkpointer, store=store)
