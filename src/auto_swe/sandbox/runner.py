from dataclasses import dataclass
from pathlib import Path
import subprocess
import time


@dataclass
class CheckResult:
    exit_code: int
    duration_sec: float
    output: str

    @property
    def passed(self) -> bool:
        return self.exit_code == 0


class DockerSandboxRunner:
    def __init__(
        self,
        image: str = "auto-swe-python-runner:latest",
        timeout_sec: int = 180,
        memory_limit: str = "2g",
        cpus: str = "2.0",
    ) -> None:
        self.image = image
        self.timeout_sec = timeout_sec
        self.memory_limit = memory_limit
        self.cpus = cpus

    def run_checks(
        self,
        worktree_path: Path,
        extra_commands: list[str] | None = None,
    ) -> CheckResult:
        checks = [
            "ruff check .",
            "mypy src tests",
            "pytest -q --maxfail=5",
        ]
        if extra_commands:
            checks.extend(extra_commands)

        shell_cmd = " && ".join(checks)
        cmd = [
            "docker", "run", "--rm",
            "--network", "none",
            "--cap-drop", "ALL",
            "--security-opt", "no-new-privileges",
            "--memory", self.memory_limit,
            "--cpus", self.cpus,
            "-v", f"{worktree_path.resolve()}:/workspace:rw",
            "-w", "/workspace",
            "-e", "PYTHONDONTWRITEBYTECODE=1",
            "-e", "PIP_NO_INDEX=1",
            self.image,
            "sh", "-lc", shell_cmd,
        ]

        start = time.monotonic()
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=self.timeout_sec,
            )
            elapsed = time.monotonic() - start
            combined = (proc.stdout + "\n" + proc.stderr).strip()
            return CheckResult(exit_code=proc.returncode, duration_sec=elapsed, output=combined)
        except subprocess.TimeoutExpired as exc:
            elapsed = time.monotonic() - start
            partial = ((exc.stdout or "") + "\n" + (exc.stderr or "")).strip()
            return CheckResult(
                exit_code=124,
                duration_sec=elapsed,
                output=f"TIMEOUT after {self.timeout_sec}s\n{partial}".strip(),
            )