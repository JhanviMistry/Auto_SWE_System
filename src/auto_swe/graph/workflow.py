from functools import partial
from typing import Callable

from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.graph import END, StateGraph

from auto_swe.graph.nodes import memory, orchestrator, verifier, worker
from auto_swe.graph.state import GraphState
from auto_swe.memory.store import PgVectorMemoryStore
from auto_swe.sandbox.runner import DockerSandboxRunner
from auto_swe.sandbox.worktree_io import WorktreeIO


def all_subtasks_done(state: GraphState) -> str:
    plan = state.get("plan", [])
    if plan and all(t.get("status") == "completed" for t in plan):
        return "verifier"
    return "worker"


def should_retry_or_approve(state: GraphState) -> str:
    if state["review"] and state["review"]["passed"]:
        return "human_approval"
    if state["retry_count"] >= 3:
        return "human_approval"
    return "worker"


def after_human_approval(state: GraphState) -> str:
    return "memory" if state.get("human_approved") else END


def build_workflow(
    checkpointer: PostgresSaver,
    *,
    llm,
    worktree_io: WorktreeIO,
    sandbox_runner: DockerSandboxRunner,
    memory_store: PgVectorMemoryStore,
    embed_fn: Callable[[str], list[float]],
):
    graph = StateGraph(GraphState)

    graph.add_node("orchestrator", partial(orchestrator.run, llm=llm))
    graph.add_node("worker", partial(worker.run, llm=llm, worktree_io=worktree_io))
    graph.add_node(
        "verifier",
        partial(verifier.run, llm=llm, sandbox_runner=sandbox_runner, worktree_io=worktree_io),
    )
    graph.add_node("human_approval", lambda s: s)
    graph.add_node(
        "memory",
        partial(
            memory.run,
            store=memory_store,
            embed_fn=embed_fn,
        ),
    )

    graph.set_entry_point("orchestrator")
    graph.add_edge("orchestrator", "worker")
    graph.add_conditional_edges(
        "worker",
        all_subtasks_done,
        {"worker": "worker", "verifier": "verifier"},
    )

    graph.add_conditional_edges(
        "verifier",
        should_retry_or_approve,
        {"worker": "worker", "human_approval": "human_approval"},
    )
    graph.add_conditional_edges(
        "human_approval",
        after_human_approval,
        {"memory": "memory", END: END},
    )
    graph.add_edge("memory", END)

    return graph.compile(
        checkpointer=checkpointer,
        interrupt_before=["human_approval"],
    )