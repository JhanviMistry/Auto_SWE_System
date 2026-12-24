from dataclasses import dataclass
import psycopg


@dataclass
class MemoryRecord:
    kind: Literal["adr", "bug", "convention"]
    title: str
    content: str
    repo_scope: str


class PgVectorMemoryStore:
    def __init__(self, dsn: str) -> None:
        self.dsn = dsn

    def ensure_schema(self, dim: int = 1536) -> None:
        with psycopg.connect(self.dsn) as conn:
            conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
            conn.execute(
                f"""
                CREATE TABLE IF NOT EXISTS engineering_memory (
                    id BIGSERIAL PRIMARY KEY,
                    kind TEXT NOT NULL,
                    title TEXT NOT NULL,
                    content TEXT NOT NULL,
                    repo_scope TEXT NOT NULL,
                    embedding vector({dim}),
                    created_at TIMESTAMPTZ DEFAULT NOW()
                )
                """
            )

    def add(self, record: MemoryRecord, embedding: list[float]) -> None:
        with psycopg.connect(self.dsn) as conn:
            conn.execute(
                """
                INSERT INTO engineering_memory (kind, title, content, repo_scope, embedding)
                VALUES (%s, %s, %s, %s, %s::vector)
                """,
                (record.kind, record.title, record.content, record.repo_scope, embedding),
            )

    def search(self, query_embedding: list[float], limit: int = 5) -> list[str]:
        with psycopg.connect(self.dsn) as conn:
            rows = conn.execute(
                """
                SELECT kind, title, content
                FROM engineering_memory
                ORDER BY embedding <=> %s::vector
                LIMIT %s
                """,
                (query_embedding, limit),
            ).fetchall()
        return [f"[{kind}] {title}: {content}" for kind, title, content in rows]