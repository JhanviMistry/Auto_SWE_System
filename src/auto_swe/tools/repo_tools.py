from pathlib import Path
import re

from mcp.server.fastmcp import FastMCP

from auto_swe.sandbox.runner import DockerSandboxRunner
from auto_swe.sandbox.worktree import WorktreeManager
from auto_swe.sandbox.worktree_io import WorktreeIO


def create_repo_mcp_server(repo_root: Path, runner: DockerSandboxRunner) -> FastMCP:
    mcp = FastMCP("auto-swe-repo-tools")
    manager = WorktreeManager(repo_root)
    io = WorktreeIO(manager)

    def _wt_path(branch_name: str) -> Path:
        path = (manager.base_dir / branch_name.replace("/", "_")).resolve()
        if manager.base_dir.resolve() not in path.parents:
            raise ValueError("Invalid worktree branch path")
        return path

    @mcp.tool()
    def list_files(branch_name: str, glob: str = "**/*.py") -> list[str]:
        """List repository files in a worktree matching a glob pattern."""
        root = _wt_path(branch_name)
        return sorted(
            p.relative_to(root).as_posix()
            for p in root.glob(glob)
            if p.is_file() and ".venv" not in p.parts
        )

    @mcp.tool()
    def read_file(branch_name: str, rel_path: str, max_chars: int = 20_000) -> str:
        """Read a single file safely inside a worktree."""
        return io.read_files(branch_name, [rel_path], max_chars=max_chars)

    @mcp.tool()
    def search_code(branch_name: str, pattern: str, max_matches: int = 50) -> list[str]:
        """Regex search across Python files in a worktree."""
        root = _wt_path(branch_name)
        regex = re.compile(pattern)
        hits: list[str] = []
        for path in sorted(root.rglob("*.py")):
            if ".venv" in path.parts:
                continue
            for idx, line in enumerate(path.read_text(encoding="utf-8", errors="ignore").splitlines(), 1):
                if regex.search(line):
                    hits.append(f"{path.relative_to(root).as_posix()}:{idx}: {line.strip()}")
                    if len(hits) >= max_matches:
                        return hits
        return hits

    @mcp.tool()
    def run_checks(branch_name: str, extra_commands: list[str] | None = None) -> dict:
        """Run ruff, mypy, and pytest inside the isolated Docker sandbox."""
        res = runner.run_checks(_wt_path(branch_name), extra_commands=extra_commands)
        return {
            "passed": res.passed,
            "exit_code": res.exit_code,
            "duration_sec": round(res.duration_sec, 2),
            "output": res.output[-12_000:],  # bound context size for LLMs
        }

    return mcp
