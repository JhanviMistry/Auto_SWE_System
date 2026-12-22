# src/auto_swe/graph/nodes/verifier.py
from langchain_core.prompts import ChatPromptTemplate
from auto_swe.graph.schemas import VerifierJudgement
from auto_swe.graph.state import GraphState

VERIFIER_SYSTEM = """You are an independent Staff Engineer & Security Reviewer acting as the final gatekeeper before human review.

Evaluate ONLY the objective evidence provided: the original task, acceptance criteria, git diff, and automated tool outputs (pytest, ruff, mypy).

Scoring rubric (1–5):
- correctness: Meets all acceptance criteria; tests pass; edge cases handled.
- architecture_consistency: Follows repo conventions, keeps changes minimal, preserves backward compatibility.
- security_and_safety: Prevents race conditions, duplicate transactions, injection, auth bypass, and data loss.
- test_coverage: Includes meaningful unit/integration/concurrency tests for the new behavior.

Strict gating rule:
- Set `passed = True` ONLY if automated tests passed (exit code 0) AND every rubric score is >= 4 AND `blocking_issues` is empty.
- Be specific in `blocking_issues` and `suggested_fixes` so a worker can fix them in one pass.
"""

def run(state: GraphState, llm, sandbox_runner) -> dict:
    test_results = sandbox_runner.run_checks(state["active_branch"])
    combined_diff = "\n\n".join(t["diff"] for t in state["plan"] if t.get("diff"))

    prompt = ChatPromptTemplate.from_messages([
        ("system", VERIFIER_SYSTEM),
        ("human", (
            "Original task:\n{task_prompt}\n\n"
            "Git diff:\n{diff}\n\n"
            "Automated checks (pytest / ruff / mypy):\n{test_results}"
        )),
    ])
    chain = prompt | llm.with_structured_output(VerifierJudgement)
    verdict: VerifierJudgement = chain.invoke({
        "task_prompt": state["task_prompt"],
        "diff": combined_diff,
        "test_results": test_results,
    })

    return {
        "test_results": test_results,
        "review": {
            "passed": verdict.passed,
            "rubric_scores": verdict.scores.model_dump(),
            "issues": verdict.blocking_issues + verdict.suggested_fixes,
        },
        "logs": [f"[Verifier] passed={verdict.passed} scores={verdict.scores.model_dump()} — {verdict.summary}"],
    }