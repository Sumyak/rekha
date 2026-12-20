"""Reading a shell command and git's own arguments (plan 04 T2)."""

from __future__ import annotations

import tomllib
from pathlib import Path

import pytest

from guard.gitargs import GitCall, parse_git
from guard.shell import Command, Unparseable, inline_code, may_run, mentions, split_commands

TABLE = tomllib.loads((Path(__file__).parent / "tables" / "shell.toml").read_text())["case"]


@pytest.mark.parametrize("case", TABLE, ids=[c["input"][:50] for c in TABLE])
def test_split_table(case):
    if case.get("unparseable"):
        with pytest.raises(Unparseable) as e:
            split_commands(case["input"])
        assert e.value.reason
    else:
        assert [c.argv for c in split_commands(case["input"])] == case["expect"]


def test_wrapped_and_unparseable():
    forms = [
        "git push -f",
        "env X=1 git push -f",
        "X=1 git push -f",
        "sudo git push -f",
        "command git push -f",
        "time git push -f",
        "nohup git push -f",
        "bash -c 'git push -f'",
        'sh -c "git push -f"',
        "eval 'git push -f'",
        "echo $(git push -f)",
        "echo `git push -f`",
        "xargs git push -f",
        "true && git push -f",
        "true; git push -f",
        "true | git push -f",
        "(git push -f)",
    ]
    for form in forms:
        assert ["git", "push", "-f"] in [c.argv for c in split_commands(form)], form
    for text in ["cat <<EOF\ngit push -f\nEOF", "echo 'git push -f' | sh", "$G push -f"]:
        with pytest.raises(Unparseable):
            split_commands(text)
        assert mentions(text, {"git"}) or text.startswith("$G")


def test_quoted_flag_lookalikes_stay_arguments():
    (cmd,) = split_commands('git commit -m "explain --no-verify and --force"')
    assert cmd.argv == ["git", "commit", "-m", "explain --no-verify and --force"]
    (cmd,) = split_commands("echo 'git push --force; rm -rf /'")
    assert cmd.argv == ["echo", "git push --force; rm -rf /"]


def test_env_assignments_are_kept():
    (cmd,) = split_commands("A=1 B='two words' env C=3 git status")
    assert cmd.argv == ["git", "status"] and cmd.env == {"A": "1", "B": "two words", "C": "3"}


def test_cd_is_tracked_through_chains_but_not_out_of_subshells_or_pipes():
    cmds = split_commands("cd a && git status; (cd b && git log); git diff | cd c; git show")
    by_argv = {tuple(c.argv): c.cd for c in cmds}
    assert by_argv[("git", "status")] == ("a",)
    assert by_argv[("git", "log")] == ("a", "b")
    assert by_argv[("git", "diff")] == ("a",)
    assert by_argv[("git", "show")] == ("a",)  # `cd c` ran inside a pipe
    (_, cmd) = split_commands("cd $DIR && git commit -m x")
    assert cmd.cd == (None,)  # a folder known only at run time
    (cmd,) = split_commands("env -C sub git commit -m x")
    assert cmd.cd == ("sub",)
    cmds = split_commands("pushd w && git commit -m x")
    assert cmds[-1].cd == ("w",)


def test_redirects_are_recorded_not_arguments():
    (cmd,) = split_commands("echo x > a.txt 2>> b.log < in.txt &> c.out 2>&1")
    assert cmd.argv == ["echo", "x"]
    assert cmd.redirects == ((">", "a.txt"), (">>", "b.log"), ("<", "in.txt"), ("&>", "c.out"), (">&", "1"))
    (cmd,) = split_commands("echo x 2 > a.txt")  # `2` is an argument when a space separates it
    assert cmd.argv == ["echo", "x", "2"]


def test_run_time_values_are_marked_unknown():
    *_, cmd = split_commands('git push origin "$BRANCH" fixed ${X} "a$(date)"')
    assert cmd.argv[3] == "$BRANCH" and cmd.unknown == frozenset({3, 5, 6})
    (cmd,) = split_commands("git push origin '$BRANCH'")
    assert cmd.unknown == frozenset()


def test_xargs_marks_open_arguments():
    (_, cmd) = split_commands("echo --force | xargs git push")
    assert cmd.argv == ["git", "push"] and cmd.open_args


def test_deep_nesting_is_unparseable():
    with pytest.raises(Unparseable):
        split_commands("eval " + " ".join(["eval"] * 30) + " git push")


def test_huge_input_is_unparseable():
    with pytest.raises(Unparseable):
        split_commands("echo " + "x " * 200_000)


def test_mentions():
    assert mentions("cat <<EOF\ngit push\nEOF", {"git"})
    assert mentions("/usr/bin/git push", {"git"})
    assert mentions("subprocess.run(['git', 'push'])", {"git"})
    assert mentions("GIT push", {"git"})  # a case-insensitive disk runs it
    assert not mentions("cat .git/HEAD", {"git"})
    assert not mentions("pip install gitpython", {"git"})
    assert not mentions("open https://github.com", {"git"})
    assert not mentions("my_git_tool", {"git"})
    assert mentions("npx x", {"npx", "npm"}) and not mentions("npxtool", {"npx"})


def test_inline_code():
    (cmd,) = split_commands("python3 -c 'import os; os.system(\"git push -f\")'")
    assert inline_code(cmd) == 'import os; os.system("git push -f")'
    (cmd,) = split_commands("node -e 'console.log(1)'")
    assert inline_code(cmd) == "console.log(1)"
    (cmd,) = split_commands("python script.py -c x")
    assert inline_code(cmd) is None


def test_parse_git_global_options(tmp_path):
    cwd = tmp_path
    g = parse_git(["git", "-C", "other", "-c", "core.hooksPath=/dev/null", "push", "--force"], cwd)
    assert g is not None
    assert (g.subcommand, g.cwd, g.config) == ("push", cwd / "other", {"core.hooksPath": "/dev/null"})
    assert g.args == ["--force"]


def test_parse_git_more_global_options(tmp_path):
    g = parse_git(
        ["/usr/bin/git", "-C", "a", "-C", "b", "--no-pager", "--git-dir=x/.git", "--work-tree", "w", "log"], tmp_path
    )
    assert g == GitCall(
        "log",
        [],
        tmp_path / "a" / "b",
        {},
        git_dir=tmp_path / "a" / "b" / "x/.git",
        work_tree=tmp_path / "a" / "b" / "w",
    )
    g = parse_git(["git", "-C", "/abs", "status"], tmp_path)
    assert g is not None and g.cwd == Path("/abs")
    g = parse_git(["git", "--config-env=core.hooksPath=HOOKS", "commit"], tmp_path)
    assert g is not None and g.config == {"core.hooksPath": "$HOOKS"}
    g = parse_git(["git", "-c", "alias.x"], tmp_path)
    assert g is not None and g.subcommand == "" and g.config == {"alias.x": "true"}
    assert parse_git(["git"], tmp_path) == GitCall("", [], tmp_path, {})
    assert parse_git(["gitk"], tmp_path) is None and parse_git([], tmp_path) is None


def test_parse_git_unknown_global_option_is_unparseable(tmp_path):
    with pytest.raises(Unparseable):
        parse_git(["git", "--new-thing", "push"], tmp_path)
    with pytest.raises(Unparseable):
        parse_git(["git", "-C"], tmp_path)


def test_command_is_plain_data():
    assert Command(["a"]) == Command(["a"], {}, (), (), frozenset(), False)


def test_a_wildcard_program_names_what_it_may_run():
    with pytest.raises(Unparseable) as e:
        split_commands("/usr/bin/g?t push -f")
    assert "git" in e.value.programs and may_run("/usr/bin/g?t push -f", e.value, {"git"})
    with pytest.raises(Unparseable) as e:
        split_commands("cat <<EOF\nnothing here\nEOF")
    assert not may_run("cat <<EOF\nnothing here\nEOF", e.value, {"git"})


def test_too_many_brace_words_is_unparseable():
    with pytest.raises(Unparseable):
        split_commands("echo " + "{a,b}" * 12)


# --- 04-review -------------------------------------------------------------------------------------


def test_a_redirect_with_no_command_of_its_own_is_kept():
    *_, last = split_commands("{ echo x; } > out.txt")
    assert last.argv == [] and last.redirects == ((">", "out.txt"),)
    *_, last = split_commands('while read l; do echo "$l"; done < in.txt')
    assert last.argv == [] and last.redirects == (("<", "in.txt"),)
    (only,) = split_commands("> out.txt")
    assert only.argv == [] and only.redirects == ((">", "out.txt"),)


def test_a_bare_assignment_is_kept_with_its_value():
    first, second = split_commands("F=secret.txt; cat $F")
    assert first.argv == [] and first.env == {"F": "secret.txt"}
    assert second.argv == ["cat", "$F"]


def test_env_records_what_it_unsets_and_clears():
    (cmd,) = split_commands("env -u GH_TOKEN --unset=GH_CONFIG_DIR gh api user")
    assert cmd.argv == ["gh", "api", "user"] and cmd.env == {"GH_TOKEN": "", "GH_CONFIG_DIR": ""}
    (cmd,) = split_commands("env -i PATH=/bin git push")
    assert cmd.argv == ["git", "push"] and cmd.env == {"*": "", "PATH": "/bin"}


def test_text_run_by_a_shell_the_guard_cannot_see_may_run_anything():
    for text in [
        "echo Z2l0IHB1c2g= | base64 -d | sh",
        'eval "$(echo Z2l0IHB1c2g= | base64 -d)"',
        'sh -c "$CMD"',
        "printf 'x' | xargs -I{} sh -c {}",
        "printf 'x' | xargs sh -c",
        "source <(echo x)",
        "bash <(echo x)",
        'trap "$CMD" EXIT',
        "echo x | python3",
    ]:
        with pytest.raises(Unparseable) as e:
            split_commands(text)
        assert may_run(text, e.value, {"git"}) and may_run(text, e.value, {"pnpm"}), text


def test_cd_into_the_home_variable_is_a_known_folder():
    (_, cmd) = split_commands("cd $HOME && cat x")
    assert cmd.cd == ("$HOME",)
    (_, cmd) = split_commands('cd "${HOME}/sub" && cat x')
    assert cmd.cd == ("${HOME}/sub",)
    (_, cmd) = split_commands("cd $HOME/$X && cat x")
    assert cmd.cd == (None,)


def test_inline_code_also_reads_here_strings_awk_and_expect():
    (cmd,) = split_commands("python3 <<< \"import os; os.system('git push -f')\"")
    assert "git push -f" in (inline_code(cmd) or "")
    (cmd,) = split_commands("awk 'BEGIN{system(\"git push -f\")}'")
    assert "git push -f" in (inline_code(cmd) or "")
    (cmd,) = split_commands("awk -F: '/git push/ {print $1}' notes.txt")
    assert inline_code(cmd) is None  # a pattern, nothing is run
    (cmd,) = split_commands("expect -c 'spawn git push -f'")
    assert inline_code(cmd) == "spawn git push -f"


def test_what_an_outer_command_sets_the_commands_inside_see():
    redirect, push, ls = split_commands("GIT_DIR=/tmp/x/.git sh -c 'git push; ls' > out.txt")
    assert redirect.argv == [] and redirect.redirects == ((">", "out.txt"),)
    assert push.argv == ["git", "push"] and push.env == {"GIT_DIR": "/tmp/x/.git"}
    assert ls.env == {"GIT_DIR": "/tmp/x/.git"}
    (cmd,) = split_commands("A=1 eval 'B=2 git status'")
    assert cmd.argv == ["git", "status"] and cmd.env == {"A": "1", "B": "2"}
    (cmd,) = split_commands("F=notes.txt bash run.sh")
    assert cmd.argv == ["bash", "run.sh"] and cmd.env == {"F": "notes.txt"}
