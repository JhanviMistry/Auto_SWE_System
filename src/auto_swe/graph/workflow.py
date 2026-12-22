# src/auto_swe/graph/workflow.py
from langgraph.graph import StateGraph, END
from langgraph.checkpoint.postgres import PostgresSaver
from auto_swe.graph.state import GraphState
from auto_swe.graph.nodes import orchestrator, worker, verifier, memory

def should_retry_or_approve(state: GraphState) -> str:
    if state["review"] and state["review"]["passed"]:
        return "human_approval"
    if state["retry_count"] >= 3:
        return "human_approval"  # Escalate to human on max retries
    return "worker"

def after_human_approval(state: GraphState) -> str:
    return "memory" if state.get("human_approved") else END

def build_workflow(checkpointer: PostgresSaver):
    graph = StateGraph(GraphState)

    graph.add_node("orchestrator", orchestrator.run)
    graph.add_node("worker", worker.run)
    graph.add_node("verifier", verifier.run)
    graph.add_node("human_approval", lambda s: s)  # Paused via interrupt_before
    graph.add_node("memory", memory.run)

    graph.set_entry_point("orchestrator")
    graph.add_edge("orchestrator", "worker")
    graph.add_edge("worker", "verifier")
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
        interrupt_before=["human_approval"],  # Native HITL pause for Phase 5
    )