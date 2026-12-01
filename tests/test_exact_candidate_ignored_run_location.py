"""Independent acceptance: an ignored default run location still examines the exact candidate.

Authority: normative.

Stated item (public boundary ``harness.run_record.create`` then
``harness.validate_candidate.validate``): when Chiron is started at the ordinary
default run location inside a Git repository that ignores ``.factory``, an
ignore-aware project check must still find and examine the exact committed
candidate. Caller-owned uncommitted changes cannot stand in. Real discovery
fails on a pinned bad candidate and passes on a pinned corrected one; a check
that finds zero files is not a positive result. The retained evidence records
the commit and the observed result.

Oracle (direct, from that item; digests derived): the bytes the check must have
examined are the bytes Git holds for the test file at the pinned commit, so the
expected digest is computed from that commit's blob. No expected value is taken
from the product.

Kind and fidelity: behaviour test at the validate boundary. Real ``git``, a real
repository and commits, and a real ``unittest`` run of whatever was discovered.
The project check is the caller's command. Where a Git work tree encloses its
working directory it lists files through Git's own ignore rules; where none
does, no ignore rule applies and it discovers files directly. It digests and
runs each one and, like most ignore-aware tools, exits 0 when it finds nothing.
There is no double.

Red when the candidate is laid out where the project's ``.factory`` ignore rule
hides it (discovery finds nothing, so the bad candidate "passes" and the
corrected one passes unexamined), when the caller's working tree or HEAD stands
in for the pinned commit (wrong digest, an untracked failing test, or the wrong
verdict), or when the retained result names another commit.

Limits: ignore-awareness is exercised through Git's ignore evaluation only, and
the result is read from the returned exit code and the retained check output;
no field of ``result.json`` other than the commit it names is asserted.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from harness import run_record, validate_candidate

GIT = shutil.which("git")
TEST_FILE = "test_invoice_total.py"
REPORT = "PROJECT-CHECK-REPORT "

SOURCE = """\
import unittest


def invoice_total(lines):
    return {total}


class InvoiceTotal(unittest.TestCase):
    def test_total_is_the_sum_of_its_lines(self):
        self.assertEqual(invoice_total([2, 3]), 5)
"""

# The caller's project check. Zero discovered files exits 0, as such tools do.
PROJECT_CHECK = '''\
"""Discover test files through Git's ignore rules, then digest and run each one."""
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

GIT, PATTERN = sys.argv[1], "test_*.py"
if subprocess.run([GIT, "rev-parse", "--is-inside-work-tree"], capture_output=True).returncode:
    # No Git work tree encloses this directory, so no ignore rule applies: discover directly.
    paths = sorted(str(path) for path in Path(".").rglob(PATTERN))
else:
    listed = subprocess.run(
        [GIT, "ls-files", "--cached", "--others", "--exclude-standard", "-z", "--", PATTERN],
        capture_output=True,
        check=True,
    )
    paths = sorted(os.fsdecode(name) for name in listed.stdout.split(b"\\0") if name)
report = {"discovered": [], "failed": []}
for path in paths:
    digest = hashlib.sha256(Path(path).read_bytes()).hexdigest()
    report["discovered"].append({"path": path, "sha256": digest})
    if subprocess.run([sys.executable, "-B", "-m", "unittest", path]).returncode != 0:
        report["failed"].append(path)
print("PROJECT-CHECK-REPORT " + json.dumps(report, sort_keys=True), flush=True)
sys.exit(1 if report["failed"] else 0)
'''


def test_ignored_default_run_location_still_examines_the_exact_committed_candidate(
    tmp_path, monkeypatch
):
    assert GIT, "this acceptance test needs a real git on PATH"
    home = tmp_path / "home"
    home.mkdir()
    (home / ".gitconfig").write_text("")
    environment = {
        "PATH": os.environ.get("PATH", os.defpath),
        "HOME": str(home),
        "XDG_CONFIG_HOME": str(home / ".config"),
        "GIT_CONFIG_GLOBAL": str(home / ".gitconfig"),
        "GIT_CONFIG_SYSTEM": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_AUTHOR_NAME": "Fixture Author",
        "GIT_AUTHOR_EMAIL": "author@fixture.invalid",
        "GIT_COMMITTER_NAME": "Fixture Author",
        "GIT_COMMITTER_EMAIL": "author@fixture.invalid",
    }
    # Validation runs in this process: same synthetic Git view, started inside the project.
    for name in [name for name in os.environ if name.startswith("GIT_")]:
        monkeypatch.delenv(name)
    for name, value in environment.items():
        monkeypatch.setenv(name, value)
    repository = tmp_path / "project"
    repository.mkdir()
    monkeypatch.chdir(repository)

    def git(*arguments: str) -> bytes:
        done = subprocess.run(
            [GIT, *arguments], cwd=repository, env=environment, capture_output=True
        )
        assert done.returncode == 0, done.stderr.decode(errors="replace")
        return done.stdout

    def commit(name: str, text: str) -> str:
        (repository / name).write_text(text)
        git("add", "--", name)
        git("commit", "--quiet", "--message", f"Update {name}")
        return git("rev-parse", "HEAD").decode().strip()

    def validated(pinned: str) -> dict[str, object]:
        """What validating ``pinned`` returned and what it retained."""
        exit_code, evidence = validate_candidate.validate(
            runs, "exact-candidate", repository, pinned, command
        )
        log = (Path(evidence) / "output.log").read_text()
        return {
            "exit code": exit_code,
            "result": json.loads((Path(evidence) / "result.json").read_text()),
            "check reports": [
                json.loads(line.split(REPORT, 1)[1]) for line in log.splitlines() if REPORT in line
            ],
        }

    def examined(pinned: str) -> list[dict[str, str]]:
        """The test file as Git holds it at ``pinned``: the only thing a check may examine."""
        blob = git("cat-file", "blob", f"{pinned}:{TEST_FILE}")
        return [{"path": TEST_FILE, "sha256": hashlib.sha256(blob).hexdigest()}]

    git("init", "--quiet")
    commit(".gitignore", ".factory/\n")
    runs = repository / ".factory" / "runs"
    git("check-ignore", "--quiet", "--", ".factory/runs")  # the run location really is ignored
    check = tmp_path / "project_check.py"
    check.write_text(PROJECT_CHECK)
    command = [sys.executable, str(check), GIT]
    run_record.create(runs, "exact-candidate", repository, b"Make the invoice total right.\n")

    bad = commit(TEST_FILE, SOURCE.format(total="sum(lines) - 1"))
    corrected = commit(TEST_FILE, SOURCE.format(total="sum(lines)"))
    # Caller-owned state that matches neither pinned candidate: an uncommitted
    # breakage of the committed file and a failing test that was never committed.
    (repository / TEST_FILE).write_text(SOURCE.format(total="sum(lines) + 100"))
    (repository / "test_uncommitted_draft.py").write_text(SOURCE.format(total="0"))

    seen_bad = validated(bad)
    seen_corrected = validated(corrected)

    assert seen_bad["check reports"] == [{"discovered": examined(bad), "failed": [TEST_FILE]}]
    assert seen_bad["exit code"] != 0
    assert bad in json.dumps(seen_bad["result"])
    assert corrected not in json.dumps(seen_bad["result"])

    assert seen_corrected["check reports"] == [{"discovered": examined(corrected), "failed": []}]
    assert seen_corrected["exit code"] == 0
    assert corrected in json.dumps(seen_corrected["result"])
    assert bad not in json.dumps(seen_corrected["result"])
