# src/auto_swe/graph/schemas.py
from typing import Literal
from pydantic import BaseModel, Field

class PlannedSubTask(BaseModel):
    id: str = Field(description="Short unique ID, e.g., task-1")
    role: Literal["architecture", "backend", "database", "test", "security"]
    description: str = Field(description="Concrete implementation instructions with exact requirements")
    target_files: list[str] = Field(description="Relative file paths this worker is allowed to modify or create")
    depends_on: list[str] = Field(default_factory=list, description="IDs of subtasks that must finish first")
    acceptance_criteria: list[str] = Field(description="Verifiable conditions that prove this task is done")

class OrchestratorPlan(BaseModel):
    summary: str = Field(description="1-2 sentence architectural summary of the approach")
    risks: list[str] = Field(default_factory=list, description="Key concurrency, security, or regression risks")
    subtasks: list[PlannedSubTask] = Field(min_length=1)

class FileEdit(BaseModel):
    path: str = Field(description="Relative file path inside the worktree")
    action: Literal["create", "modify", "delete"]
    content: str = Field(description="Full updated file content (for create/modify) or empty string (for delete)")
    rationale: str = Field(description="Brief reason for this edit")

class WorkerOutput(BaseModel):
    edits: list[FileEdit]
    commands_to_run: list[str] = Field(default_factory=list, description="Optional verification commands, e.g. pytest paths")
    notes: str = Field(description="Concise summary of changes made and any edge cases handled")

class RubricScore(BaseModel):
    correctness: int = Field(ge=1, le=5)
    architecture_consistency: int = Field(ge=1, le=5)
    security_and_safety: int = Field(ge=1, le=5)
    test_coverage: int = Field(ge=1, le=5)

class VerifierJudgement(BaseModel):
    passed: bool = Field(description="True ONLY if all tests pass and no rubric score is below 4")
    scores: RubricScore
    blocking_issues: list[str] = Field(default_factory=list, description="Specific bugs, missing checks, or failing tests that must be fixed")
    suggested_fixes: list[str] = Field(default_factory=list, description="Actionable instructions for the worker retry")
    summary: str = Field(description="Concise review verdict for the human approver")