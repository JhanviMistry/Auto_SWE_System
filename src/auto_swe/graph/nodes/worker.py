# src/auto_swe/graph/nodes/worker.py
from langchain_core.prompts import ChatPromptTemplate
from auto_swe.graph.schemas import WorkerOutput
from auto_swe.graph.state import GraphState

WORKER_SYSTEM = """You are a specialized Senior Software Engineer executing a single subtask inside an isolated Git worktree.

Rules:
1. Only create, modify, or delete files listed in your assigned `target_files` (plus directly required test files).
2. Return complete file contents for every `create` or `modify` edit—no placeholders, no `...`, no omitted code.
3. Preserve existing coding conventions, type hints, and API contracts unless the subtask explicitly requires changing them.
4. Handle edge cases explicitly (e.g., idempotency keys, concurrent duplicate requests, DB transaction rollback, clear error handling).
5. If previous review feedback or test failures are provided, address every blocking issue directly.
"""

def run(state: GraphState, llm, worktree_io) -> dict:
    # Phase 1: grab the first pending/failed subtask
    subtask = state["plan"][0]
    current_files = worktree_io.read_files(state["active_branch"], subtask["target_files"])
    prior_review = state.get("review")
    feedback = (
        f"Previous verdict: {prior_review['issues']}\nTest output:\n{state.get('test_results', '')}"
        if prior_review else "First attempt."
    )

    prompt = ChatPromptTemplate.from_messages([
        ("system", WORKER_SYSTEM),
        ("human", (
            "Role: {role}\n"
            "Subtask: {description}\n"
            "Allowed target files: {target_files}\n"
            "Acceptance criteria:\n{criteria}\n\n"
            "Current file contents:\n{current_files}\n\n"
            "Feedback from previous attempt:\n{feedback}"
        )),
    ])
    chain = prompt | llm.with_structured_output(WorkerOutput)
    output: WorkerOutput = chain.invoke({
        "role": subtask["role"],
        "description": subtask["description"],
        "target_files": subtask["target_files"],
        "criteria": "\n".join(f"- {c}" for c in subtask["acceptance_criteria"]),
        "current_files": current_files,
        "feedback": feedback,
    })

    diff = worktree_io.apply_edits_and_diff(state["active_branch"], output.edits)
    updated_plan = [{**subtask, "status": "completed", "diff": diff}, *state["plan"][1:]]
    return {
        "plan": updated_plan,
        "retry_count": state.get("retry_count", 0) + (1 if prior_review else 0),
        "logs": [f"[Worker:{subtask['role']}] Applied {len(output.edits)} edit(s). {output.notes}"],
    }