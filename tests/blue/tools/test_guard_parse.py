"""The guard's pure string functions (task 2.1): normalisation, the read-only shell classifier
and the build-family detector. Total functions: a fuzz of random commands never raises."""

from __future__ import annotations

import random
import string

import pytest

from ares.blue.tools.guard import (
    FAMILIES,
    command_families,
    env_signature,
    is_read_only,
    masks_exit_status,
    normalise_command,
    normalise_selector,
    output_reports_failure,
    parse_shell,
    single_family,
)

# --- normalisation -------------------------------------------------------------------


@pytest.mark.parametrize("raw,want", [
    ("dotnet   build  App.sln", "dotnet build App.sln"),
    ("  dotnet build\t\tApp.sln  ", "dotnet build App.sln"),
    ("dotnet build 2>&1", "dotnet build"),
    ("dotnet build 2>&1 | tail -20", "dotnet build"),
    ("dotnet build | head -5", "dotnet build"),
    ("dotnet build 2>&1 | head -n 30", "dotnet build"),
    ("dotnet build | tail -n30", "dotnet build"),
    ("dotnet build | tail --lines=10 2>&1", "dotnet build"),
    ("dotnet build 2>&1|tail -3", "dotnet build"),
    ("echo 'a  b'   c", "echo 'a  b' c"),
    ('grep "x   y"  f', 'grep "x   y" f'),
])
def test_normalisation_cases(raw: str, want: str) -> None:
    assert normalise_command(raw) == want


@pytest.mark.parametrize("a,b", [
    ("dotnet build App.sln", "dotnet test App.sln"),     # a different argument
    ("dotnet build", "dotnet build -c Release"),
    ("ls | wc -l", "ls"),                                # only head/tail pipes are trimmed
    ("echo a\necho b", "echo a echo b"),                 # a newline separates commands
])
def test_a_different_command_keeps_a_different_signature(a: str, b: str) -> None:
    assert normalise_command(a) != normalise_command(b)


def test_selector_normalisation_collapses_whitespace_only() -> None:
    assert normalise_selector(" tests/a.py::t   -x ") == "tests/a.py::t -x"
    assert normalise_selector("tests/a.py") != normalise_selector("tests/b.py")


# --- the read-only classifier --------------------------------------------------------


@pytest.mark.parametrize("cmd", [
    "ls", "ls -la src", "cat app.py", "head -20 a.py | tail -5", "grep -rn foo . | wc -l",
    "rg foo src", "find . -name '*.py'", "find . -type f | head", "pwd", "sed -n '1,20p' app.py",
    "sed -n '$p' f", "cd src && ls", "ls nonexistent 2>/dev/null", "cat a 2>&1",
    "FOO=1 ls", "env FOO=1 ls", "git status", "git diff", "echo hello", "printf '%s' x",
    "sort a.txt", "wc -l a b", "stat app.py", "ls; pwd", "cd x && grep y z | head -3",
])
def test_read_only_allowlist(cmd: str) -> None:
    assert is_read_only(cmd), cmd


@pytest.mark.parametrize("cmd", [
    "find . -name '*.pyc' -exec rm {} \\;", "find . -delete", "find . -execdir sh -c x ;",
    "find . -fprint out.txt", "echo hi > out.txt", "cat a >> b", "ls > /tmp/x",
    "ls &> out", "cat a 1>out", "echo x >file", "echo $(rm -rf x)", "echo `id`",
    "cat <<EOF\nhi\nEOF", "sed -i 's/a/b/' f", "sed -n 'w out' f", "sed 's/a/b/' f",
    "sed -n -e p f", "sort -o out a", "sort --output=out a", "rg --pre ./x foo",
    "dotnet build", "make", "pytest -q", "python x.py", "rm -rf x", "mv a b", "touch f",
    "tee out", "curl x", "git commit -am x", "git checkout .", "bash -c 'ls'", "ls | tee f",
    "ls && rm x", "ls; make", "echo 'unterminated", "(ls)", "cat <(ls)", "cp a b",
    "pip install x", "npm test", "awk '{print > \"f\"}' x",
])
def test_everything_else_is_not_read_only(cmd: str) -> None:
    assert not is_read_only(cmd), cmd


def test_redirection_to_devnull_or_an_fd_is_not_a_write() -> None:
    assert parse_shell("ls 2>/dev/null").writes is False
    assert parse_shell("ls 2>&1").writes is False
    assert parse_shell("ls >&2").writes is False
    assert parse_shell("ls > out.txt").writes is True
    assert parse_shell("ls &> out.txt").writes is True


def test_a_quoted_operator_is_not_an_operator() -> None:
    parsed = parse_shell("echo 'a > b' \"c | d\"")
    assert parsed.writes is False and parsed.stages == [["echo", "a > b", "c | d"]]
    assert is_read_only("echo 'a > b'")


# --- the build-family detector -------------------------------------------------------


@pytest.mark.parametrize("cmd,want", [
    ("cargo build --locked", ["cargo"]),
    ("cd src && cargo test", ["cargo"]),
    ("env CARGO_HOME=/tmp cargo fetch", ["cargo"]),
    ("CARGO_TERM_COLOR=never cargo build", ["cargo"]),
    ("cd a && env X=1 Y=2 mvn -q package", ["mvn"]),
    ("./mvnw package", ["mvn"]), ("/usr/bin/cargo build", ["cargo"]),
    ("gradlew build", ["gradle"]), ("timeout 60 cargo build", ["cargo"]),
    ("bash -lc 'cd x && cargo build'", ["cargo"]),
    ("cargo fetch && cargo build", ["cargo", "cargo"]),
    ("go build ./... | tail -5", ["go"]), ("cargo build", ["cargo"]), ("make test", ["make"]),
    ("ls", []), ("cd src", []), ("echo cargo", []), ("python -m cargo", []),
    # a family is only a candidate: an error SIGNATURE in the output closes it (never a duration)
    ("pytest -q", ["pytest"]), ("npm test", ["npm"]), ("pip3 install x", ["pip"]),
    ("dotnet build App.sln", ["dotnet"]), ("cd src && dotnet test", ["dotnet"]),
    ("dotnet restore", ["dotnet"]),
])
def test_family_detection(cmd: str, want: list[str]) -> None:
    assert command_families(cmd) == want


def test_a_command_with_two_families_is_ambiguous() -> None:
    assert single_family("cargo build && make") is None
    assert single_family("cargo fetch && cargo build") == "cargo"
    assert single_family("ls") is None


def test_the_family_list_is_the_toolchains_a_signature_can_close() -> None:
    assert {"dotnet", "msbuild", "mvn", "gradle", "go", "cargo", "make", "npm", "pnpm", "yarn",
            "pip", "pytest"} <= set(FAMILIES)
    assert not {"ls", "cat", "python", "bash", "git", "grep"} & set(FAMILIES)


# --- exit status hidden by a pipe, and failure text in the output --------------------------


@pytest.mark.parametrize("cmd,want", [
    ("dotnet build 2>&1 | tail -5", True), ("dotnet build | head", True),
    ("dotnet build || true", True), ("dotnet build; echo done", True),
    ("dotnet build\necho done", True), ("make 2>&1 |& tail", True),
    ("dotnet build", False), ("dotnet build 2>&1", False), ("cd src && dotnet build", False),
    ("dotnet build &", False), ("echo 'a | b; c'", False), ('echo "a || b"', False),
    ("dotnet build\n", False), ("python - <<'EOF'\nprint(1)\nprint(2)\nEOF", False),
    ("grep -r 'x' . | wc -l", True), ("", False),
])
def test_masks_exit_status(cmd: str, want: bool) -> None:
    assert masks_exit_status(cmd) is want


@pytest.mark.parametrize("body,want", [
    ("Build FAILED.\n    1 Error(s)\n", True),
    ("/w/P.cs(1,31): error CS1002: ; expected [/w/A.csproj]\n", True),
    ("bash: line 1: mvn: command not found\n", True),
    ("Traceback (most recent call last):\n  File x\nValueError\n", True),
    ("npm ERR! code ENOTFOUND\n", True), ("error[E0308]: mismatched types\n", True),
    ("make: *** [all] Error 2\n", True), ("FAILED tests/test_a.py::test_x - assert\n", True),
    ("=== 2 failed, 5 passed in 0.3s ===\n", True), ("SyntaxError: invalid syntax\n", True),
    ("FAIL\texample.com/pkg\t0.01s\n", True), ("ENOTFOUND registry.npmjs.org\n", True),
    ("Build succeeded.\n    0 Warning(s)\n    0 Error(s)\n", False),
    ("=== 7 passed, 0 failed in 0.3s ===\n", False), ("", False),
    ("the word failed alone, and an error: mid-line\n", False),
])
def test_output_reports_failure(body: str, want: bool) -> None:
    assert output_reports_failure(body) is want


def test_indentation_is_part_of_a_multi_line_signature() -> None:
    """A here-document script whose lines differ only in indentation is a different command
    (Python: the statement moves out of the loop); runs of blanks between words still collapse."""
    inside = "python - <<'EOF'\nfor i in range(3):\n    print(i)\nEOF"
    outside = "python - <<'EOF'\nfor i in range(3):\nprint(i)\nEOF"
    deeper = "python - <<'EOF'\nfor i in range(3):\n        print(i)\nEOF"
    assert len({normalise_command(c) for c in (inside, outside, deeper)}) == 3
    assert normalise_command(inside) == normalise_command(inside.replace("print(i)", "print(i)  "))
    assert normalise_command("python  -   <<'EOF'\nx  =  1\nEOF") == "python - <<'EOF'\nx = 1\nEOF"
    assert normalise_command("a  \n  b   c \n\n  d") == "a\n  b c\n\n  d"


# --- totality ------------------------------------------------------------------------


def test_a_fuzz_of_random_commands_never_raises() -> None:
    rng = random.Random(0)  # noqa: S311 - a fuzz seed, not a secret
    alphabet = string.ascii_letters + string.digits + " \t\n'\"\\|&;<>()$`{}[]*?=-_./~!#"
    words = ["ls", "dotnet", "build", "cd", "&&", "||", "|", ">", "2>&1", "'", '"', "$(", "`",
             "<<", "env", "X=1", "sed", "-n", "'1p'", "find", "-exec", "tail", "-5"]
    for i in range(200):
        if i % 2:
            cmd = "".join(rng.choice(alphabet) for _ in range(rng.randint(0, 80)))
        else:
            cmd = " ".join(rng.choice(words) for _ in range(rng.randint(0, 12)))
        normalise_command(cmd)
        is_read_only(cmd)
        command_families(cmd)
        single_family(cmd)
        parse_shell(cmd)
        masks_exit_status(cmd)
        output_reports_failure(cmd)
        env_signature("cargo", cmd, 127, cmd)


@pytest.mark.parametrize("cmd", ["", " ", "\n", "|", "&&", ";;", ">", "\\", "'", '"', "$(", "`"])
def test_degenerate_inputs_are_handled(cmd: str) -> None:
    normalise_command(cmd)
    assert isinstance(is_read_only(cmd), bool)
    assert command_families(cmd) == [] or isinstance(command_families(cmd), list)
