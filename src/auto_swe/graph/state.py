# src/auto_swe/graph/state.py
from typing import Annotated, Literal, TypedDict
from operator import add

class SubTask(TypedDict):
    id: str
    role: Literal["architecture", "backend", "database", "test", "security"]
    description: str
    target_files: list[str]
    branch_name: str
    status: Literal["pending", "in_progress", "completed", "failed"]
    diff: str

class ReviewFeedback(TypedDict):
    passed: bool
    rubric_scores: dict[str, int]  # e.g., {"correctness": 4, "security": 5}
    issues: list[str]

class GraphState(TypedDict):
    repo_path: str
    task_prompt: str
    repo_map: dict[str, list[str]]          # file -> symbols/dependencies
    plan: list[SubTask]
    active_branch: str
    test_results: str
    review: ReviewFeedback | None
    retry_count: int
    human_approved: bool | None
    logs: Annotated[list[str], add]         # append-only audit trail