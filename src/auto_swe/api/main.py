from contextlib import asynccontextmanager
import os
from pathlib import Path
from typing import Any
from uuid import uuid4

from dotenv import load_dotenv
from fastapi import BackgroundTasks, FastAPI, HTTPException, Request
from langgraph.checkpoint.postgres import PostgresSaver
from pydantic import BaseModel, Field

from auto_swe.graph.state import GraphState
from auto_swe.graph.workflow import build_workflow
from auto_swe.memory.store import PgVectorMemoryStore
from auto_swe.sandbox.runner import DockerSandboxRunner
from auto_swe.sandbox.worktree import WorktreeManager
from auto_swe.sandbox.worktree_io import WorktreeIO

load_dotenv()

REPO_ROOT = Path(".").resolve()
DEFAULT_DSN = "postgresql://postgres:postgres@localhost:5432/auto_swe"

# Must match PgVectorMemoryStore.ensure_schema(dim=...) below.
EMBEDDING_DIM = 1536
EMBEDDING_MODEL = "gemini-embedding-001"


def _get_dsn() -> str:
    return os.getenv("POSTGRES_DSN", DEFAULT_DSN)


def _build_llm():
    from langchain_google_genai import ChatGoogleGenerativeAI

    api_key = os.getenv("GOOGLE_API_KEY") or os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("Missing GOOGLE_API_KEY / GEMINI_API_KEY in environment")
    return ChatGoogleGenerativeAI(model="gemini-2.5-flash", temperature=0, api_key=api_key)


def _embed_text(text: str) -> list[float]:
    """Embed text with the current Gemini embedding model.

    text-embedding-004 was retired from the Gemini API on 2026-01-14 and now
    returns 404 NOT_FOUND. gemini-embedding-001 is the replacement. It outputs
    3072 dims by default, so we pin output_dimensionality to EMBEDDING_DIM to
    match the pgvector column created by ensure_schema(dim=EMBEDDING_DIM).
    """
    from google import genai

    client = genai.Client()
    resp = client.models.embed_content(
        model=EMBEDDING_MODEL,
        contents=text,
        config={"output_dimensionality": EMBEDDING_DIM},
    )
    return list(resp.embeddings[0].values)


@asynccontextmanager
async def lifespan(app: FastAPI):
    dsn = _get_dsn()
    worktree_manager = WorktreeManager(REPO_ROOT)
    worktree_io = WorktreeIO(worktree_manager, base_branch="main")
    sandbox_runner = DockerSandboxRunner()
    memory_store = PgVectorMemoryStore(dsn)
    memory_store.ensure_schema(dim=EMBEDDING_DIM)

    llm = _build_llm()

    with PostgresSaver.from_conn_string(dsn) as checkpointer:
        checkpointer.setup()
        workflow_app = build_workflow(
            checkpointer,
            llm=llm,
            worktree_io=worktree_io,
            sandbox_runner=sandbox_runner,
            memory_store=memory_store,
            embed_fn=_embed_text,
        )

        app.state.workflow_app = workflow_app
        app.state.worktree_manager = worktree_manager
        yield


app = FastAPI(title="Auto-SWE Control Plane", version="0.1.0", lifespan=lifespan)


class CreateTaskRequest(BaseModel):
    task_prompt: str = Field(min_length=5)
    base_branch: str = "main"
    repo_map: dict[str, list[str]] = Field(default_factory=dict)


class ApprovalRequest(BaseModel):
    approved: bool
    reviewer_notes: str = ""


def _run_graph(workflow_app: Any, task_id: str, initial_state: GraphState) -> None:
    config = {"configurable": {"thread_id": task_id}}
    print(f"[task {task_id}] starting workflow", flush=True)
    try:
        workflow_app.invoke(initial_state, config=config)
        print(f"[task {task_id}] paused/finished", flush=True)
    except Exception as exc:
        msg = f"[API] Workflow failed: {type(exc).__name__}: {exc}"
        print(f"[task {task_id}] {msg}", flush=True)
        try:
            workflow_app.update_state(config, {"logs": [msg]})
        except Exception:
            pass


@app.post("/tasks", status_code=202)
def create_task(
    req: CreateTaskRequest,
    request: Request,
    background_tasks: BackgroundTasks,
) -> dict[str, Any]:
    workflow_app = request.app.state.workflow_app
    worktree_manager = request.app.state.worktree_manager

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

    background_tasks.add_task(_run_graph, workflow_app, task_id, initial_state)
    return {"task_id": task_id, "branch_name": branch_name, "status": "queued"}


@app.get("/tasks/{task_id}")
def get_task(task_id: str, request: Request) -> dict[str, Any]:
    workflow_app = request.app.state.workflow_app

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
def get_task_diff(
    task_id: str,
    request: Request,
    base_branch: str = "main",
) -> dict[str, str]:
    workflow_app = request.app.state.workflow_app
    worktree_manager = request.app.state.worktree_manager

    config = {"configurable": {"thread_id": task_id}}
    snapshot = workflow_app.get_state(config)
    if not snapshot.values:
        raise HTTPException(status_code=404, detail="Task not found")

    branch_name = snapshot.values["active_branch"]
    wt_path = worktree_manager.base_dir / branch_name.replace("/", "_")
    diff = worktree_manager.get_diff(wt_path, base_branch=base_branch)
    return {"task_id": task_id, "branch_name": branch_name, "diff": diff}


@app.post("/tasks/{task_id}/approve")
def approve_task(
    task_id: str,
    req: ApprovalRequest,
    request: Request,
) -> dict[str, Any]:
    workflow_app = request.app.state.workflow_app

    config = {"configurable": {"thread_id": task_id}}
    snapshot = workflow_app.get_state(config)
    if not snapshot.values:
        raise HTTPException(status_code=404, detail="Task not found")

    if "human_approval" not in snapshot.next:
        raise HTTPException(
            status_code=409,
            detail={
                "error": "Task is not awaiting human approval",
                "next_nodes": list(snapshot.next),
            },
        )

    logs = [f"[API] Human {'approved' if req.approved else 'rejected'} task."]
    if req.reviewer_notes:
        logs.append(f"[API] Reviewer notes: {req.reviewer_notes}")

    workflow_app.update_state(
        config,
        {"human_approved": req.approved, "logs": logs},
        as_node="human_approval",
    )

    # Defense in depth: the approval itself is already recorded in graph state
    # above. If resuming the graph fails (e.g. a transient embedding error in
    # the memory node), don't turn that into a 500 that hides the fact that
    # approval succeeded. Report 200 with the error appended to logs instead.
    try:
        final_state = workflow_app.invoke(None, config=config)
        error: str | None = None
    except Exception as exc:
        error = f"[API] Post-approval resume failed: {type(exc).__name__}: {exc}"
        print(error, flush=True)
        try:
            workflow_app.update_state(config, {"logs": [error]})
        except Exception:
            pass
        snapshot = workflow_app.get_state(config)
        final_state = snapshot.values or {}

    response: dict[str, Any] = {
        "task_id": task_id,
        "human_approved": final_state.get("human_approved"),
        "logs": final_state.get("logs", []),
    }
    if error is not None:
        response["error"] = error
    return response