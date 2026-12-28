"""Tests for scripts/termbg.sh, with a stand-in osascript so Terminal is not touched."""

import os
from pathlib import Path
import subprocess

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "termbg.sh"
COLOR = "19643, 19611, 2314"
SAVED = (f"profile=Apple // Green\nbackground={COLOR}\ntext=0, 65535, 0\nbold=1, 65535, 1\n"
         "font=PrintChar21\nsize=16\n")


@pytest.fixture(name="run")
def fixture_run(tmp_path):
    """Returns a function that runs termbg with a temporary store and fake osascript."""
    fake = tmp_path / "bin" / "osascript"
    fake.parent.mkdir()
    fake.write_text(f"""#!/bin/bash
printf '%s\\n' "$@" >>"$CALLS"
case "$2" in
  *"get name of current settings"*) echo "Apple // Green" ;;
  *"get background color"*) echo "{COLOR}" ;;
  *"get normal text color"*) echo "0, 65535, 0" ;;
  *"get bold text color"*) echo "1, 65535, 1" ;;
  *"get font name"*) echo "PrintChar21" ;;
  *"get font size"*) echo "16" ;;
esac
""")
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
    assert (run.store / "dark olive").read_text() == SAVED
    assert "dark olive" in run("list").stdout
    (run.store / "dark olive").write_text(SAVED.replace("0, 65535, 0", "0, 40000, 0")
                                          .replace("1, 65535, 1", "1, 40000, 1")
                                          .replace(COLOR, "1, 2, 3"))
    assert run("load", "dark olive").returncode == 0
    calls = run.calls.read_text()
    for setting in ("background color", "normal text color", "bold text color"):
        assert f"set {setting} of" in calls
    assert 'to "PrintChar21"' in calls
    profile = 'set current settings of selected tab of front window to settings set "Apple // Green"'
    assert calls.index(profile) < calls.index("set background color")
    assert "set font size of selected tab of front window to 16" in calls
    assert run("rm", "dark olive").returncode == 0
    assert "nothing saved" in run("list").stdout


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


def test_file_from_an_older_version_loads_background_only(run):
    run.store.mkdir()
    (run.store / "old").write_text(COLOR + "\n")
    assert run("load", "old").returncode == 0
    calls = run.calls.read_text()
    assert "set background color" not in calls  # already that color
    assert "font" not in calls and "text color" not in calls


@pytest.mark.parametrize("line", ['font=a" & (do shell script "id") & "', "size=1}", "x=1", 'profile=a" & (do shell script "id") & "'])
def test_bad_setting_is_not_sent_to_terminal(run, line):
    run.store.mkdir()
    (run.store / "bad").write_text(line + "\n")
    assert run("load", "bad").returncode == 1
    assert not run.calls.exists()


def test_matching_color_is_not_set_again(run):
    run("save", "a")
    run.calls.unlink()
    assert run("load", "a").returncode == 0
    calls = run.calls.read_text()
    assert "set current settings" in calls
    for setting in ("background color", "normal text color", "bold text color"):
        assert f"set {setting}" not in calls
