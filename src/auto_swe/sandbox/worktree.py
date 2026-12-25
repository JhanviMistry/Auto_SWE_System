import subprocess
from pathlib import Path


class WorktreeManager:
    def __init__(self, repo_path: Path, base_dir: Path = Path(".worktrees")) -> None:
        self.repo_path = repo_path
        self.base_dir = repo_path / base_dir
        self.base_dir.mkdir(parents=True, exist_ok=True)

    def create(self, branch_name: str, base_branch: str = "main") -> Path:
        wt_path = self.base_dir / branch_name.replace("/", "_")
        subprocess.run(
            ["git", "worktree", "add", "-b", branch_name, str(wt_path), base_branch],
            cwd=self.repo_path,
            check=True,
            capture_output=True,
            text=True,
        )
        return wt_path

    def get_diff(self, wt_path: Path, base_branch: str = "main") -> str:
        result = subprocess.run(
            ["git", "diff", base_branch],
            cwd=wt_path,
            check=True,
            capture_output=True,
            text=True,
        )
        return result.stdout

    def remove(self, wt_path: Path) -> None:
        subprocess.run(
            ["git", "worktree", "remove", "--force", str(wt_path)],
            cwd=self.repo_path,
            check=True,
            capture_output=True,
            text=True,
        )