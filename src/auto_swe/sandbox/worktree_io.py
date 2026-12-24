from pathlib import Path
import subprocess

from auto_swe.graph.schemas import FileEdit
from auto_swe.sandbox.worktree import WorktreeManager


class PathBoundaryError(ValueError):
    """Raised when an edit escapes the worktree or violates target_files."""


class WorktreeIO:
    def __init__(self, manager: WorktreeManager, base_branch: str = "main") -> None:
        self.manager = manager
        self.base_branch = base_branch

    def _resolve_inside(self, wt_path: Path, rel_path: str) -> Path:
        root = wt_path.resolve()
        candidate = (root / rel_path).resolve()
        if candidate == root or root not in candidate.parents:
            raise PathBoundaryError(f"Path escapes worktree: {rel_path}")
        return candidate

    def read_files(self, branch_name: str, paths: list[str], max_chars: int = 20_000) -> str:
        wt_path = self.manager.base_dir / branch_name.replace("/", "_")
        chunks: list[str] = []
        for rel in paths:
            file_path = self._resolve_inside(wt_path, rel)
            if not file_path.exists():
                chunks.append(f"--- {rel} (does not exist yet) ---")
                continue
            text = file_path.read_text(encoding="utf-8")
            if len(text) > max_chars:
                text = text[:max_chars] + "\n... [truncated]"
            chunks.append(f"--- {rel} ---\n{text}")
        return "\n\n".join(chunks)

    def apply_edits_and_diff(
        self,
        branch_name: str,
        edits: list[FileEdit],
        allowed_files: set[str] | None = None,
    ) -> str:
        wt_path = self.manager.base_dir / branch_name.replace("/", "_")

        for edit in edits:
            norm = Path(edit.path).as_posix().lstrip("./")
            if allowed_files is not None and norm not in allowed_files:
                raise PathBoundaryError(f"Edit not in allowed target_files: {edit.path}")

            target = self._resolve_inside(wt_path, norm)
            if edit.action == "delete":
                if target.exists():
                    target.unlink()
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(edit.content, encoding="utf-8")

        subprocess.run(["git", "add", "-A"], cwd=wt_path, check=True)
        diff = subprocess.run(
            ["git", "diff", "--cached", self.base_branch],
            cwd=wt_path,
            check=True,
            capture_output=True,
            text=True,
        )
        return diff.stdout
    