from typing import Callable
from auto_swe.graph.state import GraphState
from auto_swe.memory.store import MemoryRecord, PgVectorMemoryStore


def run(
    state: GraphState,
    store: PgVectorMemoryStore,
    embed_fn: Callable[[str], list[float]],
) -> dict:
    if not state.get("human_approved"):
        return {
            "logs": ["[Memory] Skipped persistence because changes were not approved."],
        }

    review = state.get("review") or {}
    issues = review.get("issues", [])
    diffs = [t["diff"] for t in state.get("plan", []) if t.get("diff")]
    diff_summary = "\n\n".join(diffs)[:4_000]

    records: list[tuple[MemoryRecord, str]] = [
        (
            MemoryRecord(
                kind="adr",
                title=state["task_prompt"][:120],
                content=(
                    f"Approved changes on branch {state['active_branch']}.\n"
                    f"Scores: {review.get('rubric_scores', {})}\n"
                    f"Diff excerpt:\n{diff_summary}"
                ),
                repo_scope=state["repo_path"],
            ),
            f"{state['task_prompt']} {diff_summary}",
        )
    ]

    if issues:
        bug_text = "Resolved issues during verification:\n- " + "\n- ".join(issues)
        records.append(
            (
                MemoryRecord(
                    kind="bug",
                    title=f"Issues caught: {state['task_prompt'][:90]}",
                    content=bug_text,
                    repo_scope=state["repo_path"],
                ),
                bug_text,
            )
        )

    for record, text_to_embed in records:
        embedding = embed_fn(text_to_embed)
        store.add(record, embedding)

    return {
        "logs": [f"[Memory] Stored {len(records)} record(s) in pgvector."],
    }