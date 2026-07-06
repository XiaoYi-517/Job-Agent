"""Offline smoke checks for the Job Agent codebase.

The checks avoid LLM calls and only verify that the local graph/API modules can
be imported and that key prompt files are present.
"""

from __future__ import annotations

import importlib
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

REQUIRED_FILES = [
    "prompts/supervisor.txt",
    "prompts/resume_parser.txt",
    "prompts/jd_parser.txt",
    "prompts/match_analyzer.txt",
    "prompts/resume_edit_resume_only.txt",
    "prompts/resume_edit_with_jd.txt",
    "prompts/interview_question_bank.txt",
]


def main() -> None:
    missing = [path for path in REQUIRED_FILES if not Path(path).exists()]
    if missing:
        raise SystemExit(f"Missing required prompt files: {', '.join(missing)}")

    for module_name in ["state", "storage.resume_assets", "agents", "graph", "api"]:
        importlib.import_module(module_name)

    print("smoke check passed")


if __name__ == "__main__":
    main()
