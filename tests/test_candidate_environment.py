"""Exact-candidate checks do not adopt the operator’s target environment."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from harness import run_record, validate_candidate

LOCK = "lockfileVersion: '9.0'\n"


def _commit(repository: Path, files: dict[str, str], message: str) -> str:
    for name, text in files.items():
        (repository / name).parent.mkdir(parents=True, exist_ok=True)
        (repository / name).write_text(text)
    subprocess.run(["git", "-C", str(repository), "add", "."], check=True)
    subprocess.run(["git", "-C", str(repository), "-c", "user.name=Fixture", "-c",
                    "user.email=fixture@example.invalid", "commit", "-qm", message], check=True)
    return subprocess.run(["git", "-C", str(repository), "rev-parse", "HEAD"], check=True,
                          capture_output=True, text=True).stdout.strip()


def _workspace(tmp_path: Path) -> tuple[Path, Path, str]:
    """A target with ignored dependencies and a dirty source checkout."""
    repository = tmp_path / "source"
    repository.mkdir()
    subprocess.run(["git", "init", "-q", str(repository)], check=True)
    files = {".gitignore": "node_modules/\n", "package.json": "{}\n", "pnpm-lock.yaml": LOCK,
             "packages/lib/package.json": "{}\n", "packages/lib/index.js": "BASE\n",
             "services/app/package.json": "{}\n"}
    _commit(repository, files, "base")
    commit = _commit(repository, {"packages/lib/index.js": "CANDIDATE\n"}, "candidate")
    # The install: a registry package, and a workspace link relative to where it sits.
    (repository / "node_modules/dep").mkdir(parents=True)
    (repository / "node_modules/dep/index.js").write_text("REGISTRY\n")
    (repository / "node_modules/lib").symlink_to("../packages/lib")
    (repository / "services/app/node_modules").mkdir(parents=True)
    (repository / "services/app/node_modules/lib").symlink_to("../../../packages/lib")
    # Uncommitted work in the source checkout must not stand in for the candidate's files.
    (repository / "packages/lib/index.js").write_text("SOURCE WORKTREE\n")
    runs = tmp_path / "runs"
    run_record.create(runs, "task", repository, b"Check the workspace")
    return runs, repository, commit


def _check(runs: Path, repository: Path, commit: str, script: str) -> tuple[int, dict, str]:
    code, result = validate_candidate.validate(runs, "task", repository, commit,
                                               ["sh", "-c", script])
    return (code, json.loads((result / "result.json").read_text()),
            (result / "output.log").read_text())


def test_check_uses_the_commit_without_adopting_host_dependencies(tmp_path, monkeypatch):
    runs, repository, commit = _workspace(tmp_path)
    for key in ("PNPM_HOME", "COREPACK_HOME", "NODE_EXTRA_CA_CERTS", "GITHUB_TOKEN"):
        monkeypatch.setenv(key, "host-only-fixture")
    code, result, output = _check(
        runs, repository, commit,
        'test ! -e node_modules && test ! -e services/app/node_modules'
        ' && test -z "$PNPM_HOME$COREPACK_HOME$NODE_EXTRA_CA_CERTS$GITHUB_TOKEN"'
        ' && cat packages/lib/index.js',
    )
    assert code == 0, output
    assert output == "CANDIDATE\n"
    assert "dependencies" not in result
    assert (repository / "packages/lib/index.js").read_text() == "SOURCE WORKTREE\n"


def test_supplied_command_can_bootstrap_before_the_check(tmp_path):
    runs, repository, commit = _workspace(tmp_path)
    code, _, output = _check(
        runs, repository, commit,
        "mkdir node_modules && cp packages/lib/index.js node_modules/fixture"
        " && cat node_modules/fixture",
    )
    assert code == 0, output
    assert output == "CANDIDATE\n"
    assert not (repository / "node_modules/fixture").exists()


def test_factory_run_honors_factory_runs_dir_and_keeps_the_default(tmp_path, monkeypatch):
    # FACTORY_RUNS_DIR, when set, names the runs directory; otherwise the default is unchanged.
    import subprocess as process

    from factory_runtime import cli

    started = []
    monkeypatch.setattr(process, "run", lambda command, **_: started.append(command)
                        or process.CompletedProcess(command, 0))
    monkeypatch.delenv("FACTORY_RUNS_DIR", raising=False)
    monkeypatch.chdir(tmp_path)
    repository = tmp_path / "repo"
    assert cli.main(["run", "task", "brief", "--repo", str(repository)]) == 0
    monkeypatch.setenv("FACTORY_RUNS_DIR", str(tmp_path / "env-runs"))
    assert cli.main(["run", "task", "brief", "--repo", str(repository)]) == 0
    assert cli.main(["run", "task", "brief", "--repo", str(repository), "--runs", "chosen"]) == 0
    chosen = [command[command.index("--runs") + 1] for command in started]
    assert chosen == [".factory/runs", str(tmp_path / "env-runs"), "chosen"]
