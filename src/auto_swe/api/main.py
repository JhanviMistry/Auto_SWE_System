from pathlib import Path
from typing import Any
from uuid import uuid4

from fastapi import BackgroundTasks, FastAPI, HTTPException
from langgraph.checkpoint.postgres import PostgresSaver
from pydantic import BaseModel, Field

from auto_swe.graph.state import GraphState
from auto_swe.graph.workflow import build_workflow
from auto_swe.sandbox.worktree import WorktreeManager

APP_DSN = "postgresql://postgres:postgres@localhost:5432/auto_swe"
REPO_ROOT = Path("tests/fixtures/banking_app").resolve()

app = FastAPI(title="Auto-SWE Control Plane", version="0.1.0")
worktree_manager = WorktreeManager(REPO_ROOT)

_checkpointer_cm = PostgresSaver.from_conn_string(APP_DSN)
_checkpointer = _checkpointer_cm.__enter__()
_checkpointer.setup()
workflow_app = build_workflow(_checkpointer)


class CreateTaskRequest(BaseModel):
    task_prompt: str = Field(min_length=5)
    base_branch: str = "main"
    repo_map: dict[str, list[str]] = Field(default_factory=dict)


class ApprovalRequest(BaseModel):
    approved: bool
    reviewer_notes: str = ""


def _run_graph(task_id: str, initial_state: GraphState) -> None:
    config = {"configurable": {"thread_id": task_id}}
    workflow_app.invoke(initial_state, config=config)


@app.post("/tasks", status_code=202)
def create_task(req: CreateTaskRequest, background_tasks: BackgroundTasks) -> dict[str, Any]:
    task_id = str(uuid4())
    branch_name = f"agent/task-{task_id[:8]}"
    worktree_manager.create(branch_name=branch_name, base_branch=req.base_branch)

    initial_state: GraphState = {
        "repo_path": str(REPO_ROOT),
        "task_prompt": req.task_prompt,
        "repo_map": req.repo_map,
        "plan": [],
        "active_branch": branch_name,
        "test_results": "",
        "review": None,
        "retry_count": 0,
        "human_approved": None,
        "logs": [f"[API] Created task {task_id} on branch {branch_name}"],
    }

    background_tasks.add_task(_run_graph, task_id, initial_state)
    return {"task_id": task_id, "branch_name": branch_name, "status": "queued"}


@app.get("/tasks/{task_id}")
def get_task(task_id: str) -> dict[str, Any]:
    config = {"configurable": {"thread_id": task_id}}
    snapshot = workflow_app.get_state(config)
    if not snapshot.values:
        raise HTTPException(status_code=404, detail="Task not found")

    values = snapshot.values
    return {
        "task_id": task_id,
        "next_nodes": list(snapshot.next),
        "awaiting_approval": "human_approval" in snapshot.next,
        "active_branch": values.get("active_branch"),
        "review": values.get("review"),
        "retry_count": values.get("retry_count", 0),
        "human_approved": values.get("human_approved"),
        "logs": values.get("logs", []),
    }


@app.get("/tasks/{task_id}/diff")
def get_task_diff(task_id: str, base_branch: str = "main") -> dict[str, str]:
    config = {"configurable": {"thread_id": task_id}}
    snapshot = workflow_app.get_state(config)
    if not snapshot.values:
        raise HTTPException(status_code=404, detail="Task not found")

    branch_name = snapshot.values["active_branch"]
    wt_path = worktree_manager.base_dir / branch_name.replace("/", "_")
    diff = worktree_manager.get_diff(wt_path, base_branch=base_branch)
    return {"task_id": task_id, "branch_name": branch_name, "diff": diff}


@app.post("/tasks/{task_id}/approve")
def approve_task(task_id: str, req: ApprovalRequest) -> dict[str, Any]:
    config = {"configurable": {"thread_id": task_id}}
    snapshot = workflow_app.get_state(config)
    if not snapshot.values:
        raise HTTPException(status_code=404, detail="Task not found")

    logs = [f"[API] Human {'approved' if req.approved else 'rejected'} task."]
    if req.reviewer_notes:
        logs.append(f"[API] Reviewer notes: {req.reviewer_notes}")

    workflow_app.update_state(
        config,
        {"human_approved": req.approved, "logs": logs},
        as_node="human_approval",
    )
    final_state = workflow_app.invoke(None, config=config)

    return {
        "task_id": task_id,
        "human_approved": final_state.get("human_approved"),
        "logs": final_state.get("logs", []),
    }