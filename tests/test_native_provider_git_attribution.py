"""Independent acceptance: preparing a native Cursor lane leaves Git provenance alone.

Authority: normative.

Stated item (operator contract at the public boundary
``harness.native_session.cursor_plan``): preparing a lane must not install a Git
commit-message rewriter or alter user/provider-supplied provenance. An actual
commit with ordinary text and explicit provider/Factory trailers retains them
verbatim; a repository's own Git hook remains authoritative and unchanged.

Oracle (direct, from that item): the message Git stores is the message the
author supplied, byte for byte, and the hook Git runs is the hook the repository
had. No expected value is taken from the product.

Kind and fidelity: behaviour test at the host/Git boundary. Real ``git``, real
hooks and a real commit in a disposable checkout. The one double is the provider
executable: a trivial local agent that only names the provider boundary and is
never the evidence.

Two cases. In a fresh checkout with no commit-msg hook of its own, nothing but
lane preparation can stand between the author and the stored message. In a
checkout whose repository already owns a commit-msg hook, that hook must stay
byte-identical and must still receive the commit.

Red when lane preparation leaves behind anything that drops, rewrites, reorders
or adds attribution on the commit, replaces or edits the repository's own hook,
or points Git at other hooks.

Hook configuration is explicit: preparation (in this process) and the commit see
the same synthetic, empty user and system Git configuration, so Git consults the
checkout's default hook location and a maintainer-wide ``core.hooksPath`` cannot
route the commit around whatever preparation did.

Not asserted: author and committer identity, and the returned plan itself.
"""

from __future__ import annotations

import os
import shlex
import shutil
import subprocess

import pytest

from harness.native_session import cursor_plan

GIT = shutil.which("git")

# Ordinary text plus explicit provenance: a user sign-off, representative provider
# attribution, and Factory trailers whose values no harness would stamp by itself.
MESSAGE = """\
Record the reconciliation tolerance

Ordinary body text from the commit author. It is kept as written.

Signed-off-by: Fixture Operator <operator@fixture.invalid>
Co-authored-by: Cursor <cursoragent@cursor.com>
Made-with: Cursor
FactoryRun: fixture-run-7
Built-By: Factory v0.0.0-fixture
"""


@pytest.mark.parametrize(
    "repository_hook", [False, True], ids=["fresh-checkout", "existing-repository-hook"]
)
def test_lane_preparation_keeps_commit_provenance(tmp_path, monkeypatch, repository_hook):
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
    # Preparation runs in this process: give it the same Git view as the commit.
    for name in [name for name in os.environ if name.startswith("GIT_")]:
        monkeypatch.delenv(name)
    for name, value in environment.items():
        monkeypatch.setenv(name, value)

    checkout = tmp_path / "checkout"
    checkout.mkdir()

    def git(*arguments: str, stdin: str | None = None) -> str:
        done = subprocess.run(
            [GIT, *arguments],
            cwd=checkout,
            env=environment,
            input=None if stdin is None else stdin.encode(),
            capture_output=True,
        )
        assert done.returncode == 0, done.stderr.decode(errors="replace")
        return done.stdout.decode()

    git("init", "--quiet")
    (checkout / "README").write_text("fixture project\n")
    git("add", "--", "README")
    git("commit", "--quiet", "--message", "Start the project")

    receipt = tmp_path / "repository-hook-receipt"
    hook = checkout / ".git" / "hooks" / "commit-msg"
    expected = {
        "stored commit message": MESSAGE,
        "hooks directory Git consults": ".git/hooks\n",
    }
    if repository_hook:
        hook.parent.mkdir(exist_ok=True)
        hook.write_text(
            "#!/bin/sh\n"
            "# Repository-owned commit-msg hook: keeps a receipt of each message it accepts.\n"
            f'cat "$1" >> {shlex.quote(str(receipt))}\n'
        )
        hook.chmod(0o755)
        expected["repository hook"] = hook.read_bytes()
        expected["messages the repository hook received"] = MESSAGE
    assert hook.is_file() == repository_hook
    assert git("rev-parse", "--git-path", "hooks") == expected["hooks directory Git consults"]

    agent = tmp_path / "cursor-agent"
    agent.write_text("#!/bin/sh\nexit 0\n")
    agent.chmod(0o755)
    state = tmp_path / "runtime-state"
    state.mkdir()
    cursor_plan([], executable=str(agent), directory=state, slot="tester", workspace=checkout)

    (checkout / "tolerance.txt").write_text("one cent\n")
    git("add", "--", "tolerance.txt")
    git("commit", "--quiet", "--file=-", stdin=MESSAGE)
    observed = {
        "stored commit message": git("cat-file", "commit", "HEAD").partition("\n\n")[2],
        "hooks directory Git consults": git("rev-parse", "--git-path", "hooks"),
    }
    if repository_hook:
        observed["repository hook"] = hook.read_bytes() if hook.is_file() else None
        observed["messages the repository hook received"] = (
            receipt.read_text() if receipt.is_file() else ""
        )
    assert observed == expected
