# src/auto_swe/graph/nodes/orchestrator.py
from langchain_core.prompts import ChatPromptTemplate
from auto_swe.graph.schemas import OrchestratorPlan
from auto_swe.graph.state import GraphState

ORCHESTRATOR_SYSTEM = """You are the Lead Software Architect & Orchestrator of an autonomous engineering system.

Your job is to analyze the repository structure, past architectural decisions (if provided), and the user's task, then produce a minimal, safe, dependency-ordered implementation plan.

Rules:
1. Ground every file path in the provided repository map. Do not invent paths unless creating a genuinely new module or test file.
2. Keep subtasks tightly scoped with non-overlapping `target_files` whenever possible so workers can operate safely.
3. Explicitly account for backward compatibility, database constraints, concurrency safety, and auditability when relevant.
4. Every subtask must include concrete, testable `acceptance_criteria`.
5. Flag security, race-condition, or regression risks in `risks`.
"""

def run(state: GraphState, llm) -> dict:
    prompt = ChatPromptTemplate.from_messages([
        ("system", ORCHESTRATOR_SYSTEM),
        ("human", (
            "Task:\n{task_prompt}\n\n"
            "Repository map:\n{repo_map}\n\n"
            "Relevant engineering memory:\n{memory_context}\n\n"
            "Produce the implementation plan."
        )),
    ])
    chain = prompt | llm.with_structured_output(OrchestratorPlan)
    plan: OrchestratorPlan = chain.invoke({
        "task_prompt": state["task_prompt"],
        "repo_map": state["repo_map"],
        "memory_context": state.get("memory_context", "None"),
    })

    subtasks = [
        {
            **t.model_dump(),
            "branch_name": f"agent/{t.role}-{t.id}",
            "status": "pending",
            "diff": "",
        }
        for t in plan.subtasks
    ]
    return {
        "plan": subtasks,
        "logs": [f"[Orchestrator] Planned {len(subtasks)} subtasks: {plan.summary}"],
    }