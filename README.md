# Job Agent

Job Agent is a local AI job-search assistant built with LangGraph. It turns a resume and a target job description into actionable job-search support: resume parsing, JD extraction, evidence-based matching, targeted resume rewriting, and mock interview coaching.

The project is designed as a portfolio-ready AI Agent demo: the user can upload a PDF/DOCX resume, paste a JD, and work through a multi-turn assistant flow in a lightweight web UI.

## What It Does

- Parses PDF/DOCX resumes into Markdown and a candidate profile.
- Extracts structured requirements from pasted JD text.
- Compares resume evidence against JD requirements without inventing facts.
- Rewrites resumes directly or against a specific JD, with a user feedback loop before saving.
- Runs mock interviews based on the resume and JD, including follow-up questions and a final review.
- Persists conversation checkpoints and resume versions locally with SQLite.

## Architecture

The system uses a supervisor-centered LangGraph topology.

- `supervisor`: a ReAct-style coordinator that calls tools, checks available assets, and routes tasks.
- `match_analyzer`: compares resume evidence with JD requirements.
- `resume_editor`: an interrupt-driven subgraph for draft, feedback, revision, and save.
- `interview_coach`: an interrupt-driven subgraph for question generation, follow-ups, and summary.
- `FastAPI`: exposes upload, chat, resume-interrupt, and state endpoints.
- `web/`: static chat-style UI served by the API.

Architecture assets:

- `output/prd-supervisor-agent-architecture.svg`
- `output/prd-supervisor-core-flow.svg`
- `output/graph/job-agent-graph.png`

## Tech Stack

- Python 3.11+
- LangGraph, LangChain, `langchain-openai`
- FastAPI + Uvicorn
- SQLite checkpoint/store
- `pdfplumber` and `python-docx`
- Vanilla HTML/CSS/JavaScript frontend

## Quick Start

```powershell
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
py -3 -m pip install -r requirements.txt
Copy-Item .env.example .env
```

Fill in `DEEPSEEK_API_KEY` in `.env`, then run:

```powershell
py -3 api.py
```

Open:

```text
http://127.0.0.1:8000
```

For a command-line conversation:

```powershell
py -3 main.py --fresh
```

## Demo Mode

The frontend includes local demo scenes that do not require real resume files:

```text
http://127.0.0.1:8000/?demo=welcome
http://127.0.0.1:8000/?demo=match
http://127.0.0.1:8000/?demo=optimize
http://127.0.0.1:8000/?demo=interview
```

## Validation

Run an offline smoke check:

```powershell
py -3 scripts/smoke_check.py
```

Compile Python files:

```powershell
py -3 -m compileall api.py main.py graph.py state.py agents storage scripts
```

## Security Notes

This repository is intended to be shared without runtime data. Do not commit:

- `.env` or provider API keys
- local SQLite databases
- uploaded resumes
- screenshots or JSON files containing real candidate information

The included `.gitignore` excludes those files by default.
