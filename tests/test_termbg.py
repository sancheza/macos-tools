"""Tests for scripts/termbg.sh, with a stand-in osascript so Terminal is not touched."""

import os
from pathlib import Path
import subprocess

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "termbg.sh"
COLOR = "19643, 19611, 2314"


@pytest.fixture(name="run")
def fixture_run(tmp_path):
    """Returns a function that runs termbg with a temporary store and fake osascript."""
    fake = tmp_path / "bin" / "osascript"
    fake.parent.mkdir()
    fake.write_text('#!/bin/bash\necho "$2" >>"$CALLS"\n'
                    '[[ "$2" == *" get "* ]] && echo "%s"\nexit 0\n' % COLOR)
    fake.chmod(0o755)
    env = dict(os.environ, PATH=f"{fake.parent}:{os.environ['PATH']}",
               TERMBG_DIR=str(tmp_path / "store"), CALLS=str(tmp_path / "calls"))

    def run(*args):
        return subprocess.run([str(SCRIPT), *args], env=env, capture_output=True,
                              text=True, check=False)

    run.store = tmp_path / "store"
    run.calls = tmp_path / "calls"
    return run


def test_save_list_load_remove(run):
    assert run("save", "dark olive").returncode == 0
    assert (run.store / "dark olive").read_text() == COLOR + "\n"
    assert "dark olive" in run("list").stdout
    assert run("load", "dark olive").returncode == 0
    assert "to {%s}" % COLOR in run.calls.read_text()
    assert run("rm", "dark olive").returncode == 0
    assert "no saved colors" in run("list").stdout


def test_dry_run_changes_nothing(run):
    assert "would save" in run("--dry-run", "save", "a").stdout
    assert not run.store.exists()
    run("save", "a")
    run.calls.unlink()
    assert "would set" in run("load", "a", "-n").stdout
    assert not run.calls.exists()
    assert "would remove" in run("-n", "rm", "a").stdout
    assert (run.store / "a").exists()


def test_help_and_version(run):
    for flag in ("-h", "--help"):
        result = run(flag)
        assert result.returncode == 0
        assert str(run.store) in result.stdout
        assert "TERMBG_DIR" in result.stdout
    for flag in ("-v", "--version"):
        assert run(flag).stdout.startswith("termbg ")


@pytest.mark.parametrize("args", [(), ("bogus",), ("save",), ("save", "../x"), ("save", ".x"),
                                  ("save", "a", "b"), ("list", "a"), ("--nope",)])
def test_wrong_usage_exits_2(run, args):
    result = run(*args)
    assert result.returncode == 2
    assert result.stderr.startswith("termbg: ")


@pytest.mark.parametrize("command", ["load", "rm"])
def test_unknown_name_exits_1(run, command):
    assert run(command, "nope").returncode == 1


def test_file_without_a_color_is_not_sent_to_terminal(run):
    run.store.mkdir()
    (run.store / "bad").write_text('0, 0, 0}\ndo shell script "id"\n')
    assert run("load", "bad").returncode == 1
    assert not run.calls.exists()
