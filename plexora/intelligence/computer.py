"""This computer's tools in a conversation: a shell, its files, its Python environments.

The products' tools analyse data. What lies around them -- making a conda
environment or a venv, installing a package, reading a log, running software
that works before or beside the products -- needs the machine itself.
`ComputerTools` offers it, beside the home's tools and the guests', as
`computer.<tool>`:

    computer.environments     the Pythons, conda and its environments, venvs, pip and uv found here
    computer.run_command      one shell command, in the foreground or the background
    computer.jobs             the workspace's background commands, running or done
    computer.command_output   a background command's state and output
    computer.stop_command     stop a background command
    computer.read_file        a text file's lines, or an image
    computer.list_files       the paths a glob matches
    computer.search_files     the lines a regular expression matches
    computer.write_file       a text file, made or replaced
    computer.edit_file        one exact replacement in a text file

**Where.** A workspace has a folder of its own (folders.py): `results/` for
what the work produced, `system/` for what can be made again -- downloads,
the commands' logs. An environment is made where its own tool keeps them
(conda's by name, a venv in `venv_home`), and the workspace records each one
its commands made (`creates`), so deleting the workspace can delete them
too. A conversation's shell starts in the workspace's folder and keeps its
own from one command to the next, as a terminal does: the folder a command
ends in is where the next one starts, kept in the workspace's own directory
so a restart keeps it too. Relative paths in the file tools lead from it.

**Background commands outlive the app.** Each runs under a small shell that
writes its exit code beside its record when it ends, and is recorded in the
workspace's own directory, so after a restart `computer.jobs` still lists it
and `command_output` and `stop_command` still reach it.

**Who is asked.** These run in this process, so a call can wait for the
person's approval as a home's own does. A call's class is read off what it
would do (`classify`, `ComputerTools.permission`), and the person is asked
rarely -- about what reaches beyond the work:

    read                 looking: `ls`, `conda env list`, `pip show`, reading a file
    reversible_write     the routine: installing, making an environment, running a
                         script, writing a file, deleting inside a part of the
                         workspace's folder, a temporary folder or an environment
                         the workspace made
    source_file_write    changing an existing file of the person's outside the
                         workspace's folder
    destructive          deleting anywhere else, uninstalling from an environment
                         the workspace did not make, installing into the Python this
                         app runs in, sudo, killing a process, running a downloaded
                         script, changing a shell's startup files, writing where the
                         system lives, and reading a credential to the model

So in `auto` and `cowork` the routine runs unasked; `cowork` also asks before
a file of the person's is changed, `manual` before every change, and every
level before what is destructive. Nothing here has an Undo, so nothing here is
offered as one. The reading guards against mistakes, not against a command
written to slip past it: a command it cannot parse is routine unless a program
in it deletes, or a pattern in it is one of the destructive ones.

A command runs non-interactively (stdin closed; conda and pip answer yes) in
the person's bash or zsh without their profile, on a PATH that also holds the
conda found here (an app started from the desktop is given a short one), with
this app's own credentials left out of its environment. Its output comes back
with progress bars collapsed, cut to its head and tail when long, the whole of
it kept in a log under `system/logs`.

The prefix's section on these tools (`rules`) is the same bytes in every
conversation; what differs by machine or workspace is told by
`computer.environments`. `BIOCOGNIA_COMPUTER=0` leaves the tools out.
"""

from __future__ import annotations

import fnmatch
import inspect
import json
import logging
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path

log = logging.getLogger("plexora.intelligence.computer")

PROVIDER = "computer"
NAME = "This computer"

#: `BIOCOGNIA_COMPUTER=0` (or off, false, no) leaves these tools out of every conversation.
SWITCH = "BIOCOGNIA_COMPUTER"

#: A foreground command's time, by default and at most; a longer one runs in the background.
TIMEOUT_S = 120.0
MAX_TIMEOUT_S = 600.0
#: The longest `command_output` waits for a background command.
MAX_WAIT_S = 600.0
#: Characters of a command's output the model is given, and of those its head.
OUTPUT_CHARS = 30_000
HEAD_CHARS = 4_000
#: Lines `read_file` gives at once, and characters of one line.
READ_LINES = 2_000
LINE_CHARS = 2_000
#: Paths `list_files` gives, and matches `search_files` gives by default.
FILES = 500
MATCHES = 200
#: Background commands `computer.jobs` lists, newest first.
JOBS_SHOWN = 50
#: How long a listing or a search looks before it answers with what it found.
SEARCH_S = 20.0
#: A file larger than this is not searched.
SEARCH_BYTES = 5 * 1024 * 1024
#: An image `read_file` hands the model, at most.
IMAGE_BYTES = 5 * 1024 * 1024
IMAGES = {".png": "png", ".jpg": "jpeg", ".jpeg": "jpeg", ".gif": "gif", ".webp": "webp"}
#: Folders a listing or a search does not go into.
SKIP_DIRS = frozenset({".git", ".hg", ".svn", "node_modules", "__pycache__", ".venv", "venv", ".mypy_cache",
                       ".pytest_cache", ".ipynb_checkpoints", ".Trash"})

#: What a command's environment says so that nothing waits for a terminal.
NON_INTERACTIVE = {"CONDA_ALWAYS_YES": "true", "PIP_NO_INPUT": "1", "PIP_DISABLE_PIP_VERSION_CHECK": "1",
                   "GIT_TERMINAL_PROMPT": "0", "PYTHONUNBUFFERED": "1", "NO_COLOR": "1", "TERM": "dumb",
                   "PAGER": "cat", "GIT_PAGER": "cat", "MPLBACKEND": "Agg"}
#: This app's own credentials, never handed to a command: the family's tokens, keys and licences, and the model's key.
_APP_SECRET = re.compile(r"^(?:(?:BIOCOGNIA|SCIMAPPRO|SCIMAP|PLEXORA|SPATIALBRIDGE|SPATIALAGENTS)_\w*"
                         r"(?:TOKEN|KEY|SECRET|PASSWORD|LICEN[CS]E)\w*|ANTHROPIC_API_KEY|ANTHROPIC_AUTH_TOKEN)$")

# -- what a command does ----------------------------------------------------------------------

#: Programs every use of which only looks.
LOOKS = frozenset({
    "ls", "pwd", "cat", "head", "tail", "wc", "file", "stat", "du", "df", "which", "whereis", "type", "echo",
    "printf", "date", "uname", "hostname", "whoami", "id", "grep", "egrep", "fgrep", "rg", "tree", "sort",
    "uniq", "cut", "diff", "cmp", "nproc", "free", "nvidia-smi", "sw_vers", "lscpu", "lsb_release", "realpath",
    "readlink", "dirname", "basename", "md5sum", "md5", "shasum", "sha256sum", "true", "squeue", "sinfo", "sacct",
    "dir", "where", "findstr", "ver"})
#: Programs that only look with these words after them (`$`: and nothing more).
_CONDA_LOOKS = ("info", "list", "search", "env list", "config --show", "--version", "-V")
LOOKS_WITH = {
    "conda": _CONDA_LOOKS, "mamba": _CONDA_LOOKS, "micromamba": _CONDA_LOOKS,
    "pip": ("list", "show", "freeze", "check", "--version", "-V"),
    "python": ("--version", "-V"),
    "uv": ("--version", "pip list", "pip show", "pip freeze", "python list", "tree"),
    "git": ("status", "log", "diff", "show", "rev-parse", "ls-files", "remote -v", "branch$", "branch --list",
            "branch -a", "branch -v", "branch -vv"),
    "module": ("avail", "list", "spider", "show"),
    "brew": ("list", "info", "--version"),
}
#: Words that make a looking program write.
WRITES_WITH = {"sort": ("-o", "--output"), "git": ("--output",)}
#: `find` words that run or write something.
_FIND_ACTS = ("-exec", "-execdir", "-ok", "-okdir", "-delete", "-fprint", "-fls")
#: Redirections that send nothing anywhere.
_QUIET = re.compile(r"\s*(?:\d?>\s*/dev/null|2>&1)")
_SEPARATORS = ("|", "||", "&&", ";")
#: Redirections: the word after one is a file, not an argument.
_REDIRECTS = ("<", ">", ">>", ">|", "<<", "<<<", "&>", "&>>", "<>", ">&")
#: Programs that run the command after them (and the options they take a value for).
_WRAPPERS = {"command": (), "builtin": (), "exec": (), "nohup": (), "time": (), "caffeinate": (), "unbuffer": (),
             "nice": ("-n",), "stdbuf": ("-i", "-o", "-e"), "timeout": ("-s", "-k"), "env": ("-u",),
             "xargs": ("-n", "-I", "-P", "-L", "-s", "-d", "-E", "-a")}

#: Programs every use of which reaches beyond the work.
_ASKS_POSIX = ("sudo", "doas", "su", "dd", "mkfs", "wipefs", "fdisk", "diskutil", "shred", "srm", "launchctl",
               "crontab", "chown", "kill", "pkill", "killall", "truncate", "reboot", "shutdown", "halt", "systemctl",
               "passwd", "visudo")
_ASKS_WINDOWS = ("del", "erase", "rd", "rmdir", "format", "remove-item", "taskkill", "stop-process", "diskpart",
                 "runas", "reg")
#: Programs that delete what they are given: routine inside the workspace's folder.
_REMOVERS = ("rm", "rmdir", "unlink", "trash")
#: What reaches beyond the work wherever it appears in a command.
_ASKS_ANYWHERE = re.compile("|".join((
    # a script fetched and run unseen
    r"\b(?:curl|wget|fetch|iwr|irm|Invoke-WebRequest|Invoke-RestMethod)\b[^;&\n]*\|\s*(?:sudo\s+)?"
    r"(?:sh|bash|zsh|fish|dash|ksh|python[\d.]*|perl|ruby|node|iex|Invoke-Expression)\b",
    r"(?:<\(|\$\()\s*(?:curl|wget)\b",
    # every shell's startup
    r"\b(?:conda|mamba|micromamba)\s+(?:shell\s+)?init\b",
    r">>?\|?\s*[\"']?(?:~|\$HOME|\$\{HOME\})?[^\s;|&]*/\.(?:bashrc|bash_profile|bash_login|zshrc|zprofile|zshenv"
    r"|zlogin|profile)\b",
    # history that cannot be had back
    r"\bgit\s+(?:reset\s+--hard|clean\b|branch\s+-D\b|push\b[^|;&\n]*\s(?:-f|--force)\b)",
    # deleting from inside a program's own code, where the paths cannot be read
    r"\brmtree\b", r"\bos\.(?:remove|unlink|rmdir)\b", r"\.unlink\(", r"\bsend2trash\b",
)), re.IGNORECASE)
#: A command that reads a credential, or the environment it runs in, to the model.
_READS_SECRET = re.compile(r"\.ssh\b|\.aws\b|\.gnupg\b|\.kube\b|\.azure\b|\.netrc\b|\.pgpass\b|\.git-credentials"
                           r"|\bid_(?:rsa|dsa|ecdsa|ed25519)|\.pem\b|\bcredentials\b"
                           r"|(?:^|[;&|]\s*)(?:printenv|env|set)\s*(?:$|[;&|])")
#: `find` deleting what it finds.
_FIND_DELETES = re.compile(r"(?:^|\s)-delete\b|-(?:exec|execdir|ok|okdir)\s+(?:\S*/)?(?:rm|rmdir|unlink)\b")

_RANK = {"read": 0, "reversible_write": 1, "source_file_write": 2, "destructive": 3}


def _asks() -> tuple:
    return _ASKS_WINDOWS if os.name == "nt" else _ASKS_POSIX


def _words() -> re.Pattern:
    """Any program that asks or deletes, as a word: how a command that cannot be parsed is read."""
    words = (*_asks(), *_REMOVERS, r"mkfs\.\w+")
    return re.compile(r"(?:^|[^\w-])(?:[\w.~/\\:-]*[/\\])?(?:" + "|".join(words) + r")(?![\w-])", re.IGNORECASE)


_ASKS_WORDS = _words()


def _temp_dirs() -> tuple:
    found = {Path(tempfile.gettempdir()).resolve()}
    if os.name != "nt" and Path("/tmp").is_dir():
        found.add(Path("/tmp").resolve())
    return tuple(found)


class Scope:
    """What a command is judged against: the folder it starts in (`cwd`),
    the parts of the workspace's folder (`parts`), the files a conversation
    wrote, the environments the workspace made (`envs`), and the environment
    variables it runs with."""

    def __init__(self, cwd=None, *, parts=(), written=(), envs=(), env=None):
        self.cwd = Path(cwd).resolve() if cwd else None
        self.parts = tuple(Path(part).resolve() for part in parts if part)
        self.written = {Path(path) for path in written}
        self.envs = tuple(Path(made).resolve() for made in envs if made)
        self.temp = _temp_dirs()
        self.env = os.environ if env is None else env
        self.app = Path(sys.prefix).resolve()

    def deletable(self, path: Path | None) -> bool:
        """Whether deleting `path` is routine: inside a part of the workspace's
        folder or a temporary folder (never the part itself), an environment
        the workspace made or anything in it, or a file a conversation here
        wrote."""
        if path is None:
            return False
        if path in self.written or any(_under(path, made) for made in self.envs):
            return True
        return any(path != base and _under(path, base) for base in (*self.parts, *self.temp))

    def made_here(self, prefix: Path | None) -> bool:
        """Whether the environment at `prefix` is one the workspace made, or lies in its folder."""
        if prefix is None:
            return False
        return prefix in self.envs or any(prefix != part and _under(prefix, part) for part in self.parts)

    def named(self, name: str | None) -> Path | None:
        """The conda environment called `name` that the workspace made, if it made one."""
        return next((made for made in self.envs if name and made.name == name and (made / "conda-meta").is_dir()),
                    None)


def classify(command, scope: Scope | None = None) -> str:
    """The permission class of running `command` from `scope` (`policy.PERMISSIONS`)."""
    text = str(command or "").strip()
    scope = scope or Scope()
    if _READS_SECRET.search(text) or _ASKS_ANYWHERE.search(text):
        return "destructive"
    try:
        segments, plain = _commands(text)
    except ValueError:                        # unbalanced quotes: judged by its words alone
        return "destructive" if _ASKS_WORDS.search(text) else "reversible_write"
    told = {"find_deletes": bool(_FIND_DELETES.search(text)), "activates": "activate" in text}
    worst, cwd = 0, scope.cwd
    for argv in segments:
        verdict, cwd = _judge(argv, cwd, scope, told)
        worst = max(worst, _RANK[verdict])
    if worst == 0 and not plain:
        worst = 1
    return next(name for name, rank in _RANK.items() if rank == worst)


def _tokens(text: str) -> list:
    lexer = shlex.shlex(text, posix=os.name != "nt", punctuation_chars=True)
    lexer.whitespace_split = True
    return list(lexer)


def _commands(text: str) -> tuple:
    """`(simple commands, plain)`: each command's words, and whether nothing
    joins them but pipes, `;`, `&&` and `||` -- no redirection, substitution,
    subshell or background."""
    plain = not re.search(r"\$\(|`|\n|<\(|>\(", text)
    tokens = _tokens(_QUIET.sub(" ", text.replace("`", " ; ").replace("\n", " ; ")))
    segments, argv, skip = [], [], False
    for token in tokens:
        if skip:
            skip = False
            continue
        if token in _REDIRECTS:
            plain, skip = False, True
            continue
        if set(token) <= set("();<>|&$"):
            plain = plain and token in _SEPARATORS
            if argv:
                segments.append(argv)
            argv = []
            continue
        argv.append(token)
    if argv:
        segments.append(argv)
    return segments, plain


def _program(word: str) -> str:
    program = Path(str(word).lstrip("\\")).name.lower().removesuffix(".exe")
    if re.fullmatch(r"(?:python|pip)[\d.]*", program):
        return program.rstrip("0123456789.")
    return "mkfs" if program.startswith("mkfs.") else program


def _unwrapped(argv: list) -> tuple:
    """`(argv, from_input)`: the command a wrapper (`nohup`, `xargs`, `env`
    ...) and leading assignments run; `from_input` when its arguments come
    from its input (`xargs`), so its targets cannot be read."""
    from_input = False
    while argv:
        if re.fullmatch(r"[A-Za-z_]\w*=.*", argv[0]):
            argv = argv[1:]
            continue
        program = _program(argv[0])
        if program not in _WRAPPERS:
            break
        from_input = from_input or program == "xargs"
        takes, rest, i = _WRAPPERS[program], argv[1:], 0
        while i < len(rest) and (rest[i].startswith("-") or (program == "env" and "=" in rest[i])):
            i += 2 if rest[i] in takes else 1
        if program == "timeout" and i < len(rest):
            i += 1                            # the duration
        argv = rest[i:]
    return argv, from_input


def _judge(argv: list, cwd: Path | None, scope: Scope, told: dict) -> tuple:
    """`(class, cwd after it)` of one simple command."""
    argv, from_input = _unwrapped(list(argv))
    if not argv:
        return "read", cwd
    program, args = _program(argv[0]), argv[1:]
    if program == "cd":
        target = next((a for a in args if not a.startswith("-") or a == "-"), "~")
        return "read", None if target == "-" else _path(target, cwd)
    if program in _asks():
        return "destructive", cwd
    if program in _REMOVERS:
        return ("reversible_write" if not from_input and _all_deletable(args, cwd, scope) else "destructive"), cwd
    if program == "find":
        return _find(args, cwd, scope, told), cwd
    if program in ("conda", "mamba", "micromamba"):
        return _conda([program, *args], cwd, scope, told), cwd
    pip = _pip(argv)
    if pip is not None:
        return _installs(pip, cwd, scope, told), cwd
    return ("read" if _looking([program, *args]) else "reversible_write"), cwd


def _looking(argv: list) -> bool:
    program = _program(argv[0])
    if any(arg.startswith(word) for arg in argv[1:] for word in WRITES_WITH.get(program, ())):
        return False
    if program in LOOKS:
        return True
    rest = " ".join(argv[1:])
    return any(rest == word[:-1] if word.endswith("$") else rest == word or rest.startswith(word + " ")
               for word in LOOKS_WITH.get(program, ()))


def _path(word, cwd: Path | None) -> Path | None:
    """Where `word` leads from `cwd`, or None when it cannot be told (a
    variable, `~user`, a relative path with no folder known). A glob leads
    to a child of the folder before it."""
    word = str(word)
    if word.startswith("~"):
        if word != "~" and not word.startswith("~/"):
            return None
        word = str(Path.home()) + word[1:]
    for variable in ("$HOME", "${HOME}"):
        if word.startswith(variable):
            word = str(Path.home()) + word[len(variable):]
    if "$" in word or not word:
        return None
    parts = Path(word).parts
    glob = next((i for i, part in enumerate(parts) if any(c in part for c in "*?[")), None)
    path = Path(*parts[:glob], "*") if glob is not None else Path(word)
    if not path.is_absolute():
        if cwd is None:
            return None
        path = cwd / path
    return Path(os.path.normpath(path)).resolve()


def _operands(args: list) -> list:
    found, ended = [], False
    for arg in args:
        if not ended and arg == "--":
            ended = True
        elif ended or not arg.startswith("-") or arg == "-":
            found.append(arg)
    return found


def _all_deletable(args: list, cwd: Path | None, scope: Scope) -> bool:
    targets = _operands(args)
    return bool(targets) and all(scope.deletable(_path(target, cwd)) for target in targets)


def _find(args: list, cwd: Path | None, scope: Scope, told: dict) -> str:
    starts = []
    for arg in args:
        if arg.startswith("-") or arg in ("!", "(", ")"):
            break
        starts.append(arg)
    if told["find_deletes"]:
        # What it finds under each start may go: routine only when each start is a part, or inside one.
        inside = all(scope.deletable(_path(str(Path(start) / "*"), cwd)) for start in starts or ["."])
        return "reversible_write" if inside else "destructive"
    return "reversible_write" if any(arg in _FIND_ACTS for arg in args) else "read"


def _option(args: list, names: tuple) -> str | None:
    for i, arg in enumerate(args):
        for name in names:
            if arg == name and i + 1 < len(args):
                return args[i + 1]
            if name.startswith("--") and arg.startswith(name + "="):
                return arg.split("=", 1)[1]
    return None


def _conda(argv: list, cwd: Path | None, scope: Scope, told: dict) -> str:
    args = argv[1:]
    words = [arg for arg in args if not arg.startswith("-")]
    sub = words[0] if words else ""
    named = _option(args, ("-n", "--name"))
    prefix = _option(args, ("-p", "--prefix"))
    where = _path(prefix, cwd) if prefix else None
    if sub in ("remove", "uninstall") or (sub == "env" and len(words) > 1 and words[1] in ("remove", "delete")):
        return "reversible_write" if scope.made_here(where if prefix else scope.named(named)) else "destructive"
    if sub in ("install", "update", "upgrade") and not told["activates"]:
        if where is not None:
            target = where
        elif named:
            target = None if named != scope.app.name or scope.app.parent.name != "envs" else scope.app
        else:
            active = scope.env.get("CONDA_PREFIX")
            target = Path(active).resolve() if active else None
        if target == scope.app:
            return "destructive"
    return "read" if _looking(argv) else "reversible_write"


def _pip(argv: list):
    """`(program, its words after pip)` when `argv` runs pip, else None."""
    program = _program(argv[0])
    if program == "pip":
        return argv[0], argv[1:]
    if program == "python" and argv[1:3] == ["-m", "pip"]:
        return argv[0], argv[3:]
    if program == "uv" and argv[1:2] == ["pip"]:
        return "uv", argv[2:]
    return None


def _installs(pip: tuple, cwd: Path | None, scope: Scope, told: dict) -> str:
    program, args = pip
    sub = next((arg for arg in args if not arg.startswith("-")), "")
    if sub not in ("install", "uninstall"):
        looks = LOOKS_WITH["uv" if program == "uv" else "pip"]
        rest = " ".join((["pip"] if program == "uv" else []) + args)
        return "read" if any(rest == word or rest.startswith(word + " ") for word in looks) else "reversible_write"
    target = _environment_of(program, args, cwd, scope)
    if sub == "uninstall":
        return "reversible_write" if scope.made_here(target) else "destructive"
    return "destructive" if not told["activates"] and target == scope.app else "reversible_write"


def _environment_of(program: str, args: list, cwd: Path | None, scope: Scope) -> Path | None:
    """The environment a pip command installs into, when it can be told."""
    if program == "uv":
        chosen = _option(args, ("--python", "-p"))
        if chosen:
            if "/" not in chosen and "\\" not in chosen and not chosen.startswith(("~", ".")):
                return None                   # a version: uv chooses
            found = _executable(chosen, cwd)
            return found.resolve() if found is None or found.is_dir() else _prefix_of(found)
        venv = scope.env.get("VIRTUAL_ENV")
        if venv:
            return Path(venv).resolve()
        local = (cwd / ".venv") if cwd else None
        return local.resolve() if local is not None and local.is_dir() else None
    if any(arg in ("--target", "-t", "--prefix", "--root", "--user") or arg.startswith(("--target=", "--prefix="))
           for arg in args):
        return None
    if "/" in program or "\\" in program or program.startswith("~"):
        found = _executable(program, cwd)
    else:
        which = shutil.which(program, path=scope.env.get("PATH"))
        found = Path(os.path.abspath(which)) if which else None
    return _prefix_of(found) if found is not None else None


def _executable(word: str, cwd: Path | None) -> Path | None:
    """Where a program's path leads, its link not followed (a venv's python is one)."""
    word = os.path.expanduser(word)
    if os.path.isabs(word):
        return Path(os.path.normpath(word))
    return Path(os.path.normpath(cwd / word)) if cwd is not None else None


def _prefix_of(executable: Path) -> Path:
    """The environment a python or pip belongs to (its link is not followed: a venv's python is one)."""
    folder = Path(os.path.abspath(executable)).parent
    return (folder.parent if folder.name.lower() in ("bin", "scripts") else folder).resolve()


# -- the environments a command makes ----------------------------------------------------------

def venv_home(env=None) -> Path:
    """Where a venv is made by name: $WORKON_HOME, else ~/.virtualenvs, where editors look for them."""
    chosen = (os.environ if env is None else env).get("WORKON_HOME")
    return Path(chosen).expanduser() if chosen else Path.home() / ".virtualenvs"


def _envs_dirs() -> list:
    """Where conda, mamba or micromamba may put an environment made by name."""
    home = Path.home()
    dirs = [Path(found) for variable in ("CONDA_ENVS_PATH", "CONDA_ENVS_DIRS")
            for found in os.environ.get(variable, "").split(os.pathsep) if found]
    roots = [Path(os.environ["MAMBA_ROOT_PREFIX"])] if os.environ.get("MAMBA_ROOT_PREFIX") else []
    roots += [Path(manager["path"]).parent.parent for manager in managers() if manager["name"] != "uv"]
    dirs += [root / "envs" for root in (*roots, *_conda_roots())]
    dirs += [home / ".conda" / "envs", home / ".local" / "share" / "mamba" / "envs"]
    return list(dict.fromkeys(dirs))


def _registered() -> list:
    """The environments conda, mamba and micromamba have registered, wherever they put them."""
    try:
        lines = (Path.home() / ".conda" / "environments.txt").read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    return [Path(line.strip()) for line in lines if line.strip()]


def _named(name: str) -> set:
    """The conda environments called `name` here, as paths."""
    candidates = [folder / name for folder in _envs_dirs()] + [p for p in _registered() if p.name == name]
    return {str(path) for path in candidates if (path / "conda-meta").is_dir()}


#: The options of `python -m venv`, `virtualenv` and `uv venv` that take a value.
_VENV_VALUED = ("--prompt", "-p", "--python", "--creator", "--seeder", "--activators", "--app-data",
                "--extra-search-dir", "-i", "--index", "--index-url", "--extra-index-url", "--default-index",
                "--find-links", "-f", "--link-mode", "--cache-dir", "--directory", "--project", "--config-file",
                "--exclude-newer", "--index-strategy", "--keyring-provider", "--color")


def creates(command, cwd: Path | None) -> list:
    """The environments `command` would make, as candidates for `made`: a
    folder not there yet, `{"kind", "path"}`, or a conda environment made by
    name, `{"kind": "conda", "name", "known"}` with those of that name
    already here. Read off the command, so one a script makes is not seen."""
    try:
        segments, _ = _commands(str(command or ""))
    except ValueError:
        return []
    found = []
    for argv in segments:
        argv, _ = _unwrapped(list(argv))
        if not argv:
            continue
        program, args = _program(argv[0]), argv[1:]
        if program == "cd":
            target = next((a for a in args if not a.startswith("-") or a == "-"), "~")
            cwd = None if target == "-" else _path(target, cwd)
            continue
        found += _makes(program, args, cwd)
    return found


def _makes(program: str, args: list, cwd: Path | None) -> list:
    if program in ("conda", "mamba", "micromamba"):
        words = [arg for arg in args if not arg.startswith("-")]
        if words[:1] != ["create"] and words[:2] != ["env", "create"]:
            return []
        prefix = _option(args, ("-p", "--prefix"))
        if prefix:
            return _fresh_env("conda", _path(prefix, cwd))
        name = _option(args, ("-n", "--name"))
        if not name and words[:2] == ["env", "create"]:
            name = _yaml_name(_path(_option(args, ("-f", "--file")) or "environment.yml", cwd))
        return [{"kind": "conda", "name": name, "known": sorted(_named(name))}] if name else []
    if program == "python" and args[:2] == ["-m", "venv"]:
        targets = _positional(args[2:])
    elif program == "virtualenv":
        targets = _positional(args)[:1]
    elif program == "uv" and args[:1] == ["venv"]:
        targets = _positional(args[1:])[:1] or [".venv"]
    else:
        return []
    return [found for target in targets for found in _fresh_env("venv", _path(target, cwd))]


def _positional(args: list) -> list:
    found, skip = [], False
    for arg in args:
        if skip:
            skip = False
        elif arg in _VENV_VALUED:
            skip = True
        elif not arg.startswith("-"):
            found.append(arg)
    return found


def _fresh_env(kind: str, path: Path | None) -> list:
    """`path` as a candidate when it is not there yet: one there already is not this workspace's to delete."""
    return [{"kind": kind, "path": str(path)}] if path is not None and not path.exists() else []


def _yaml_name(path: Path | None) -> str | None:
    try:
        found = re.search(r"^name:\s*[\"']?([^\s\"'#]+)", path.read_text(encoding="utf-8"), re.MULTILINE)
    except (AttributeError, OSError, ValueError):
        return None
    return found.group(1) if found else None


def made(candidates) -> list:
    """The environments `candidates` (`creates`) came to be: `[(path, kind)]`."""
    from .folders import kind_of

    found = []
    for candidate in candidates or ():
        if candidate.get("path"):
            path = Path(candidate["path"])
            if kind_of(path):
                found.append((path, kind_of(path)))
        elif candidate.get("name"):
            known = set(candidate.get("known") or ())
            found += [(Path(path), "conda") for path in sorted(_named(candidate["name"])) if path not in known]
    return found


def settle(root, folder) -> None:
    """Record in `folder` the environments the workspace's background
    commands made, once each has ended."""
    if folder is None:
        return
    jobs = state_of(root) / "jobs"
    for record in _records(jobs):
        if not record.get("creates") or record.get("settled") or _status(record)[0] == "running":
            continue
        for path, kind in made(record["creates"]):
            folder.track(path, kind)
        record["settled"] = True
        _write_json(jobs / f"{record['job_id']}.json", record)


# -- where a write may not go unasked ----------------------------------------------------------

#: Under the home folder: where credentials live.
_SECRET_DIRS = (".ssh", ".aws", ".gnupg", ".kube", ".azure", ".docker", ".config/gcloud")
_SECRET_NAME = re.compile(r"^(?:id_(?:rsa|dsa|ecdsa|ed25519)\w*(?:\.pub)?|.*\.(?:pem|key|p12|pfx)|\.env(?:\.\w+)?"
                          r"|credentials(?:\.\w+)?|\.netrc|\.pgpass|\.git-credentials)$")
#: Under the home folder: what every shell or login runs.
_PROFILES = (".bashrc", ".bash_profile", ".zshrc", ".zprofile", ".zshenv", ".profile", ".config/fish",
             "Library/LaunchAgents")
_SYSTEM = (("C:\\Windows", "C:\\Program Files", "C:\\Program Files (x86)") if os.name == "nt" else
           ("/etc", "/usr", "/bin", "/sbin", "/System", "/Library", "/private/etc", "/opt/homebrew/Cellar"))


def _under(path: Path, folder) -> bool:
    try:
        path.relative_to(Path(folder))
        return True
    except ValueError:
        return False


def secret(path: Path) -> bool:
    """Whether `path` holds, or lies in a folder of, credentials."""
    home = Path.home()
    return bool(_SECRET_NAME.match(path.name)) or any(_under(path, home / folder) for folder in _SECRET_DIRS)


def protected(path: Path) -> bool:
    """Whether a write to `path` cannot be taken back without harm: a
    credential, a shell's profile, the system, the Python this app runs in
    (its conda environments apart)."""
    home = Path.home()
    if secret(path) or any(_under(path, home / name) for name in _PROFILES):
        return True
    if any(_under(path, folder) for folder in _SYSTEM):
        return True
    own = {Path(sys.prefix).resolve(), Path(sys.base_prefix).resolve()}
    return any(_under(path, prefix) and not _under(path, prefix / "envs") for prefix in own)


# -- the machine -------------------------------------------------------------------------------

def enabled(env=None) -> bool:
    """Whether conversations get these tools (`SWITCH`)."""
    value = str((os.environ if env is None else env).get(SWITCH, "")).strip().lower()
    return value not in ("0", "off", "false", "no")


def shell() -> list | None:
    """What a command runs under: the person's bash or zsh, else bash, else
    sh, as `[shell, "-c"]`; None on Windows, where it goes to cmd.exe."""
    if os.name == "nt":
        return None
    theirs = os.environ.get("SHELL") or ""
    if Path(theirs).name in ("bash", "zsh") and os.access(theirs, os.X_OK):
        return [theirs, "-c"]
    found = next((path for path in ("/bin/bash", "/bin/sh") if os.access(path, os.X_OK)), "/bin/sh")
    return [found, "-c"]


def _conda_roots() -> list:
    home = Path.home()
    names = ("miniforge3", "mambaforge", "miniconda3", "anaconda3", "micromamba")
    roots = [home / name for name in names]
    if os.name == "nt":
        for base in (os.environ.get("LOCALAPPDATA"), os.environ.get("ProgramData")):
            roots += [Path(base) / name for name in names] if base else []
    else:
        roots += [Path("/opt") / name for name in (*names, "conda")]
        roots += [Path("/opt/homebrew/Caskroom/miniforge/base"), Path("/usr/local/Caskroom/miniforge/base"),
                  Path("/usr/local/miniconda3"), Path("/usr/local/anaconda3")]
    return roots


def managers(path: str | None = None) -> list:
    """The environment managers found here: `[{"name", "path"}]`, conda,
    mamba and micromamba before pip and uv, each once. `path` is the PATH to
    look on (this process's)."""
    found, seen = [], set()

    def add(name, where):
        if where and Path(where).is_file() and name not in seen:
            seen.add(name)
            found.append({"name": name, "path": str(where)})

    for name, variable in (("conda", "CONDA_EXE"), ("mamba", "MAMBA_EXE")):
        add(name, os.environ.get(variable))
    for name in ("conda", "mamba", "micromamba"):
        add(name, shutil.which(name, path=path))
    suffix = ".bat" if os.name == "nt" else ""
    for root in _conda_roots():
        for name in ("conda", "mamba"):
            add(name, root / "condabin" / f"{name}{suffix}")
        add("micromamba", root / "bin" / "micromamba")
    add("uv", shutil.which("uv", path=path))
    return found


def _tool_dirs() -> list:
    """Folders a command's PATH also holds: where conda and its kin were found
    (`condabin` holds only them), and the usual homes of installed tools."""
    dirs = []
    for manager in managers():
        folder = Path(manager["path"]).parent
        # CONDA_EXE names <root>/bin/conda, beside the base environment's python and pip.
        dirs.append(str(folder.parent / "condabin" if (folder.parent / "condabin").is_dir() else folder))
    if sys.platform == "darwin":
        dirs += ["/opt/homebrew/bin", "/usr/local/bin"]
    dirs.append(str(Path.home() / ".local" / "bin"))
    return [folder for folder in dict.fromkeys(dirs) if Path(folder).is_dir()]


def child_env(base=None) -> dict:
    """The environment a command runs in: this one less the app's
    credentials, on a PATH that also holds `_tool_dirs`, told that nothing
    can answer a prompt."""
    env = {name: value for name, value in dict(os.environ if base is None else base).items()
           if not _APP_SECRET.match(name)}
    path = [part for part in env.get("PATH", "").split(os.pathsep) if part]
    env["PATH"] = os.pathsep.join(path + [folder for folder in _tool_dirs() if folder not in path])
    env.update(NON_INTERACTIVE)
    return env


def _app_dir() -> Path:
    """Where the records of commands go when a caller names no folder: the engine's own."""
    from . import paths

    return paths.home()


_ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07]*\x07")


def clean(raw: bytes) -> str:
    """A command's output as text: colours dropped, a progress bar's line
    kept only as it last stood."""
    text = _ANSI.sub("", raw.decode("utf-8", errors="replace")).replace("\r\n", "\n")
    return "\n".join(line.rsplit("\r", 1)[-1] for line in text.split("\n"))


def bounded(text: str) -> tuple:
    """`(text, cut)`: `text` within `OUTPUT_CHARS`, its head and its tail."""
    if len(text) <= OUTPUT_CHARS:
        return text, False
    tail = OUTPUT_CHARS - HEAD_CHARS
    cut = len(text) - OUTPUT_CHARS
    return f"{text[:HEAD_CHARS]}\n... [{cut} characters cut] ...\n{text[-tail:]}", True


#: After a foreground command: the folder it ended in, for the next one to start in.
_ENDS_IN = '\n__biocognia_status=$?\npwd -P >| "$BIOCOGNIA_CWD_FILE" 2>/dev/null\nexit $__biocognia_status'


def _spawn_flags() -> dict:
    """What every child is started with (`plexora._subprocess.popen_kwargs`): no console window flashing up
    on Windows."""
    from plexora._subprocess import popen_kwargs

    return dict(popen_kwargs())


def _own_group(flags: dict) -> dict:
    """The same on Windows, in a process group of its own, so the whole tree can be stopped."""
    return {**flags, "creationflags": flags.get("creationflags", 0) | subprocess.CREATE_NEW_PROCESS_GROUP}


def _spawn(command: str, *, cwd: Path, stdout, cwd_file: Path | None = None) -> subprocess.Popen:
    """`command` started in its own process group, so stopping it stops what
    it started; with `cwd_file`, the folder it ends in is written there."""
    prefix = shell()
    env = child_env()
    options = {"cwd": str(cwd), "env": env, "stdin": subprocess.DEVNULL, "stdout": stdout,
               "stderr": subprocess.STDOUT}
    if prefix is None:
        return subprocess.Popen(command, shell=True, **_own_group(_spawn_flags()), **options)
    if cwd_file is not None:
        env["BIOCOGNIA_CWD_FILE"] = str(cwd_file)
        command += _ENDS_IN
    return subprocess.Popen([*prefix, command], start_new_session=True, **_spawn_flags(), **options)


#: A background command's keeper: runs it in the person's shell, then writes its exit code (POSIX).
_KEEPER = '"$1" -c "$2"; status=$?; printf "%s" "$status" > "$3.tmp" && mv -f "$3.tmp" "$3"'


def _spawn_job(command: str, *, cwd: Path, stdout, exit_file: Path) -> subprocess.Popen:
    """A background command that writes its exit code to `exit_file` when it
    ends, whether or not this app is still running; the leader of its own
    process group."""
    prefix = shell()
    options = {"cwd": str(cwd), "env": child_env(), "stdin": subprocess.DEVNULL, "stdout": stdout,
               "stderr": subprocess.STDOUT}
    if prefix is None:
        line = f'{command} & call echo %^errorlevel% > "{exit_file}"'
        return subprocess.Popen(line, shell=True, **_own_group(_spawn_flags()), **options)
    return subprocess.Popen(["/bin/sh", "-c", _KEEPER, "biocognia-job", prefix[0], command, str(exit_file)],
                            start_new_session=True, **_spawn_flags(), **options)


def _stop(process: subprocess.Popen, grace: float = 3.0) -> None:
    """Stop `process` and its group: politely, then not."""
    if process.poll() is not None:
        return
    if os.name == "nt":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(process.pid)], capture_output=True, check=False, **_spawn_flags())
        return
    try:
        os.killpg(process.pid, signal.SIGTERM)
        process.wait(timeout=grace)
    except subprocess.TimeoutExpired:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass


class Refused(Exception):
    """A call that cannot run as asked: `code` from the runtime's `errors.known()`."""

    def __init__(self, code: str, message: str, *, detail=None):
        super().__init__(message)
        self.code = code
        self.detail = detail


# -- kept on disk: each conversation's folder, each background command ---------------------------

def _write_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    staging = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    staging.write_text(json.dumps(value, indent=1), encoding="utf-8")
    staging.replace(path)


def _read_json(path: Path, default=None):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


_shells_lock = threading.Lock()


def _shell_folder(state: Path, conversation: str) -> Path | None:
    kept = (_read_json(state / "shells.json", {}) or {}).get(conversation)
    return Path(kept) if isinstance(kept, str) and kept else None


def _keep_shell_folder(state: Path, conversation: str, folder: Path) -> None:
    with _shells_lock:
        kept = _read_json(state / "shells.json", {}) or {}
        kept[conversation] = str(folder)
        _write_json(state / "shells.json", kept)


_JOB_ID = re.compile(r"^cmd_[0-9a-f]{10}$")
#: The background commands this process started (so it reaps them), by id.
_children: dict = {}
_children_lock = threading.Lock()


def _records(jobs: Path) -> list:
    """The background commands recorded in `jobs`, newest first."""
    found = [_read_json(path) for path in jobs.glob("cmd_*.json")] if jobs.is_dir() else []
    return sorted((r for r in found if isinstance(r, dict) and r.get("job_id")),
                  key=lambda r: r.get("started_at") or 0, reverse=True)


def _ps(pid: int) -> tuple:
    """`(seconds it has run, state)` of process `pid`, as `ps` says; `(None,
    None)` when it cannot say. A state starting with Z is a zombie: ended."""
    try:
        done = subprocess.run(["ps", "-o", "etime=,stat=", "-p", str(pid)], capture_output=True, text=True,
                              timeout=5, check=False, **_spawn_flags())
    except (OSError, subprocess.TimeoutExpired):
        return None, None
    words = done.stdout.split()
    if len(words) < 2:
        return None, None
    days, _, clock = words[0].rpartition("-")
    try:
        seconds = 0
        for part in clock.split(":"):
            seconds = seconds * 60 + int(part)
        return seconds + (int(days) * 86400 if days else 0), words[1]
    except ValueError:
        return None, words[1]


def _alive(record: dict) -> bool:
    """Whether the command `record` names still runs: its process is there,
    has not ended (a zombie has), leads its own group, and started when the
    record says (a reused pid is another's)."""
    pid = int(record.get("pid") or 0)
    if pid <= 0:
        return False
    if os.name == "nt":
        found = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True,
                               check=False, **_spawn_flags())
        return str(pid) in found.stdout
    try:
        os.kill(pid, 0)
        if os.getpgid(pid) != pid:
            return False
    except OSError:
        return False
    elapsed, state = _ps(pid)
    if state is not None and state.startswith("Z"):
        return False
    return elapsed is None or abs(time.time() - elapsed - float(record.get("started_at") or 0)) < 30


def _exit_code(record: dict) -> int | None:
    try:
        return int(Path(record["exit_file"]).read_text(encoding="utf-8").strip())
    except (KeyError, OSError, ValueError):
        return None


def _status(record: dict) -> tuple:
    """`(status, exit_code)`: running, exited, stopped, or ended (without an
    exit code: stopped from outside, or the computer restarted)."""
    with _children_lock:
        process = _children.get(record["job_id"])
    running = process.poll() is None if process is not None else _alive(record)
    if running:
        return "running", None
    code = _exit_code(record)
    if record.get("stopped_at"):
        return "stopped", code
    return ("exited", code) if code is not None else ("ended", None)


def _stop_job(record: dict, jobs: Path, grace: float = 3.0) -> None:
    """Stop a running background command and everything it started, and say so in its record."""
    record["stopped_at"] = time.time()
    _write_json(jobs / f"{record['job_id']}.json", record)
    with _children_lock:
        process = _children.get(record["job_id"])
    pid = int(record.get("pid") or 0)
    if os.name == "nt":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(pid)], capture_output=True, check=False, **_spawn_flags())
        return
    ended = (lambda: process.poll() is not None) if process is not None else (lambda: not _alive(record))
    try:
        os.killpg(pid, signal.SIGTERM)
        deadline = time.monotonic() + grace
        while time.monotonic() < deadline and not ended():
            time.sleep(0.1)
        if not ended():
            os.killpg(pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    if process is not None:
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            pass


def state_of(root) -> Path:
    """Where this computer's tools keep a workspace's state: in its own directory, else the app's."""
    return Path(root) / "computer" if root else _app_dir() / "computer"


def stop_all(root) -> int:
    """Stop every background command of the workspace whose own directory is
    `root`, before it is deleted; how many were running."""
    jobs = state_of(root) / "jobs"
    stopped = 0
    for record in _records(jobs):
        if _status(record)[0] == "running":
            _stop_job(record, jobs)
            stopped += 1
    return stopped


# -- the tools ---------------------------------------------------------------------------------

def _schema(properties: dict, required=()) -> dict:
    return {"type": "object", "properties": properties, "required": list(required), "additionalProperties": False}


_STR = {"type": "string"}

#: Each tool: its catalog class, whether a read-only conversation has it, its description, its input schema.
#: A call's own class is read off its arguments (`ComputerTools.permission`); the catalog's is its usual one.
TOOLS = {
    "environments": ("read", True, """
        Where software can be installed and run on this computer: the workspace's folder, the environments its
        work made and the name and place for a new one, the Python this app runs in, conda, mamba or micromamba
        and their environments, the python3 a venv is made from, uv, and the shell commands run in.

        Call it before making an environment or installing a package. The Python this app runs in is listed so
        that nothing is installed into it by mistake: a package there can break the app.""", _schema({})),
    "run_command": ("read", True, """
        Run one shell command on this computer, as the person, and return its exit code and output.

        It runs non-interactively with no terminal -- stdin is closed, and conda and pip answer yes -- so never
        wait for input; pass -y where a program asks. It runs in this conversation's shell folder, the
        workspace's folder at first, and a `cd` carries over to the next command, as in a terminal; `cwd` runs
        it elsewhere (and the shell stays there). An activated environment does not carry over: use
        `conda run -n <name> <command>`, or the environment's own python and pip.

        Make an environment where its own tool keeps them, named as computer.environments suggests --
        `conda create -y -n <name> python=3.12 <packages>`, or `uv venv <venv folder>/<name>` or
        `python3 -m venv <venv folder>/<name>` -- and install into it with `conda install -n <name>` or its
        own pip (`<env>/bin/pip install ...`). The workspace records each environment its commands make, and
        deleting the workspace offers to delete them. Never install into the Python this app runs in
        (computer.environments names it).

        A command that runs longer than `timeout_s` (default 120, at most 600) is stopped: give a longer one
        `background: true`, which answers at once with a job_id to follow with computer.command_output. A
        background command runs on when the app closes.

        Routine work runs unasked: installing, making environments, running scripts, writing, deleting inside
        the workspace's folder or an environment it made. The person is asked first about deleting anywhere else, uninstalling from an
        environment the workspace did not make, installing into this app's Python, sudo, killing a process,
        running a downloaded script and reading a credential. Say in `description`, in a few plain words, what
        the command does: the person sees it.""", _schema({
        "command": {"type": "string", "description": "The command, as typed at a shell prompt."},
        "description": {"type": "string", "description": "What it does, in a few words, for the person."},
        "cwd": {"type": "string", "description": "The folder it runs in (default: the shell's)."},
        "timeout_s": {"type": "number", "description": "At most this long in the foreground (default 120, "
                                                       "at most 600)."},
        "background": {"type": "boolean", "description": "Answer at once with a job_id; it runs on."},
    }, ["command"])),
    "jobs": ("read", True, """
        The workspace's background commands, newest first: each one's job_id, command, status (running, exited,
        stopped, or ended without an exit code) and exit code. A command started before the app last restarted
        is here too, and computer.command_output still follows it.""", _schema({})),
    "command_output": ("read", True, """
        A background command's state -- running, exited, stopped or ended, and its exit code -- and its output:
        the last 30,000 characters, or from `offset` (the next_offset an earlier call gave) on.

        `wait_s` waits up to that long (at most 600) for it to finish first.""", _schema({
        "job_id": _STR,
        "wait_s": {"type": "number", "description": "Wait up to this long for it to finish (default 0)."},
        "offset": {"type": "integer", "description": "Output from here on: an earlier call's next_offset."},
    }, ["job_id"])),
    "stop_command": ("reversible_write", False, """
        Stop a background command the workspace started, and everything it started.""",
                     _schema({"job_id": _STR}, ["job_id"])),
    "read_file": ("read", True, """
        A text file's lines, numbered from 1, or an image file (PNG, JPEG, GIF, WebP) as an image.

        `offset` is the first line and `limit` how many (default 2000). A binary file (.h5ad, .zarr, .parquet,
        .tif) is not text: read what you need from it with a short script in an environment that has its
        reader. Reading a credential always waits for the person.""", _schema({
        "path": {"type": "string", "description": "Absolute, ~, or relative to the shell's folder."},
        "offset": {"type": "integer", "description": "The first line, from 1."},
        "limit": {"type": "integer", "description": "How many lines (default 2000)."},
    }, ["path"])),
    "list_files": ("read", True, """
        The files and folders under `path` (the shell's folder by default) that a glob `pattern` matches:
        `*.csv`, `**/*.py` at any depth. At most 500, in name order; .git, node_modules, caches and virtual
        environments are not gone into.""", _schema({
        "pattern": {"type": "string", "description": "A glob (default *)."},
        "path": {"type": "string", "description": "The folder to look under."},
    })),
    "search_files": ("read", True, """
        The lines of the text files under `path` (a file or a folder; the shell's folder by default) that a
        Python regular expression `pattern` matches, as `file:line: text`; `glob` keeps only the files whose
        name it matches (`*.py`). At most `limit` (default 200).""", _schema({
        "pattern": {"type": "string", "description": "A Python regular expression."},
        "path": _STR, "glob": _STR, "ignore_case": {"type": "boolean"}, "limit": {"type": "integer"},
    }, ["pattern"])),
    "write_file": ("reversible_write", False, """
        Write `content` to a text file, making it and its folders when they are not there.

        Writing in the workspace's folder, or a new file anywhere, runs unasked. Replacing a file of the
        person's elsewhere waits for them unless their autonomy is automatic; change an existing file with
        computer.edit_file instead. There is no Undo.""", _schema({
        "path": _STR, "content": _STR}, ["path", "content"])),
    "edit_file": ("reversible_write", False, """
        Replace `old_string` with `new_string` in a text file: exactly once, unless `replace_all`.

        `old_string` must be the file's own text, whitespace included, and found once; read the file first.
        Editing a file of the person's outside the workspace's folder waits for them unless their autonomy is
        automatic.""",
                  _schema({"path": _STR, "old_string": _STR, "new_string": _STR,
                           "replace_all": {"type": "boolean"}}, ["path", "old_string", "new_string"])),
}

#: What a conversation is told about these tools, after its catalogue: the same bytes everywhere.
RULES = (
    "THIS COMPUTER -- a tool named computer.<tool> acts on the machine this app runs on, as the person, outside "
    "every product: it runs shell commands and scripts, makes conda environments and Python venvs, installs "
    "packages, and reads and writes files. For analysis prefer the products' tools, whose results are recorded "
    "and can carry a claim; a command's output carries none. Each workspace has a folder of its own "
    "(computer.environments says where); a conversation's shell starts in it and keeps its folder from one "
    "command to the next. Put what the work produces -- figures, tables, AnnData objects, scripts -- under its "
    "results/ folder, in a subfolder named for the step, and downloaded data under system/downloads. Make an "
    "environment where its own tool keeps them, named as computer.environments suggests: conda create -n "
    "<name>, or a venv in the venv folder it names (uv venv or python3 -m venv). The workspace records the "
    "environments it makes, and deleting it offers to delete them. Never install into the Python this app runs "
    "in. An activated environment does not carry over between commands: use conda run -n <name>, or the "
    "environment's own python and pip. Say in a line "
    "what a change will do before it runs. Routine work runs unasked; the person is asked before what reaches "
    "beyond the work -- deleting outside the workspace's folder, uninstalling from an environment it did not "
    "make, sudo, killing a process, running a downloaded script, reading a credential -- and, unless their "
    "autonomy is automatic, before a file of theirs outside the workspace's folder is changed. Nothing here has "
    "an Undo.")


def _number(value, default: float, low: float, high: float) -> float:
    try:
        found = float(value) if value is not None else default
    except (TypeError, ValueError):
        raise Refused("invalid_input", f"{value!r} is not a number") from None
    return max(low, min(found, high))


class ComputerTools:
    """This computer's tools in the conversations of one workspace.

    `root` is the workspace's own directory, where these tools keep what they
    remember (`state`); `folder` its `WorkspaceFolder` (folders.py), where a
    shell starts and the work's files go -- without one, the shell starts in
    `root` (else the home folder). `for_conversation` gives one
    conversation's view, whose shell keeps its folder; `reading` a
    sub-agent's, which looks and never changes anything."""

    provider = PROVIDER
    name = NAME

    def __init__(self, root=None, *, folder=None, reads_only: bool = False, conversation: str | None = None):
        self.root = Path(root).expanduser() if root else None
        self.workspace_folder = folder
        self.reads_only = reads_only
        self.conversation = conversation
        #: The files a conversation here wrote: replacing one again is routine.
        self.written: set = set()
        self.tools = {f"{PROVIDER}.{tool}": spec for tool, spec in TOOLS.items()}

    def owns(self, tool: str) -> bool:
        return tool in self.tools

    def _copy(self, **changes) -> "ComputerTools":
        options = {"folder": self.workspace_folder, "reads_only": self.reads_only,
                   "conversation": self.conversation, **changes}
        copy = ComputerTools(self.root, **options)
        copy.written = self.written
        return copy

    def for_conversation(self, conversation_id: str | None) -> "ComputerTools":
        """These tools for one conversation: its shell keeps its own folder."""
        return self._copy(conversation=conversation_id)

    def reading(self) -> "ComputerTools":
        """These tools for a sub-agent working on a private copy: looking only."""
        return self._copy(reads_only=True)

    # -- what the conversation is told ------------------------------------------------------

    def catalog(self, policy) -> list[dict]:
        writes = policy.allow_writes and not self.reads_only
        return [{"tool": tool, "capability": tool, "permission": spec[0], "purpose": self._first(spec[2])}
                for tool, spec in self.tools.items() if spec[1] or writes]

    def definition(self, tool: str) -> dict:
        _, _, text, schema = self.tools[tool]
        return {"name": tool, "description": inspect.cleandoc(text), "input_schema": schema}

    def purpose(self, tool: str) -> str:
        spec = self.tools.get(tool)
        return f"{NAME}: {self._first(spec[2])}" if spec else ""

    @staticmethod
    def _first(text: str) -> str:
        return " ".join(inspect.cleandoc(text).split("\n\n", 1)[0].split())

    def rules(self) -> str:
        return RULES

    def info(self) -> dict:
        """These tools in `server_info`."""
        return {"provider": PROVIDER, "name": NAME, "tools": len(self.tools), "reads_only": self.reads_only,
                "folder": str(self.start()), "shell_folder": str(self.cwd())}

    # -- where -------------------------------------------------------------------------------

    def state(self) -> Path:
        found = state_of(self.root)
        found.mkdir(parents=True, exist_ok=True)
        return found

    def _jobs_dir(self) -> Path:
        return self.state() / "jobs"

    def _parts(self) -> list:
        folder = self.workspace_folder.path if self.workspace_folder is not None else None
        return [folder / "results", folder / "system"] if folder is not None else []

    def start(self) -> Path:
        """Where a conversation's shell starts: the workspace's folder, else its own directory, else home."""
        folder = self.workspace_folder.ensure() if self.workspace_folder is not None else None
        if folder is not None:
            return folder
        return self.root if self.root is not None and self.root.is_dir() else Path.home()

    def cwd(self) -> Path:
        """Where this conversation's shell is: the folder its last command ended in, else where it starts."""
        kept = _shell_folder(state_of(self.root), self.conversation or "")
        return kept if kept is not None and kept.is_dir() else self.start()

    def logs(self) -> Path:
        folder = self.workspace_folder.ensure() if self.workspace_folder is not None else None
        found = folder / "system" / "logs" if folder is not None else self.state() / "logs"
        found.mkdir(parents=True, exist_ok=True)
        return found

    def path(self, value) -> Path:
        if not str(value or "").strip():
            raise Refused("invalid_input", "a path is needed")
        path = Path(str(value)).expanduser()
        return (path if path.is_absolute() else self.cwd() / path).resolve()

    def _directory(self, value) -> Path:
        found = self.path(value) if value else self.cwd()
        if not found.is_dir():
            raise Refused("invalid_input", f"{found} is not a folder")
        return found

    def _in_workspace(self, path: Path) -> bool:
        folder = self.workspace_folder.path if self.workspace_folder is not None else None
        bases = [*([folder.resolve()] if folder is not None else []), *_temp_dirs()]
        return any(_under(path, base) for base in bases)

    def scope(self, cwd=None) -> Scope:
        """What a command from this conversation is judged against (`classify`)."""
        start = self.cwd()
        if cwd:
            start = _path(str(cwd), start) or start
        envs = [env["path"] for env in self.made_environments()]
        return Scope(start, parts=self._parts(), written=self.written, envs=envs, env=child_env())

    def made_environments(self) -> list:
        """The environments the workspace's commands made that are still there (folders.py)."""
        if self.workspace_folder is None:
            return []
        settle(self.root, self.workspace_folder)
        return self.workspace_folder.environments()

    def _keep_made(self, candidates) -> None:
        for path, kind in made(candidates):
            self.workspace_folder.track(path, kind)

    # -- a call's class -----------------------------------------------------------------------

    def permission(self, tool: str, arguments: dict) -> str:
        """This call's class, read off its arguments; never raises."""
        spec = self.tools.get(tool)
        if spec is None:
            return "source_file_write"
        arguments = dict(arguments or {})
        short = tool.partition(".")[2]
        try:
            if short == "run_command":
                return classify(arguments.get("command"), self.scope(arguments.get("cwd")))
            if short == "read_file":
                return "destructive" if secret(self.path(arguments.get("path"))) else "read"
            if short in ("write_file", "edit_file"):
                path = self.path(arguments.get("path"))
                if protected(path):
                    return "destructive"
                if path in self.written or self._in_workspace(path) or not path.exists():
                    return "reversible_write"
                return "source_file_write"
        except Refused:                       # no path: the call is refused before it runs
            return spec[0]
        except (OSError, RuntimeError, ValueError):     # a path that cannot be resolved cannot be judged
            return "destructive"
        return spec[0]

    # -- a call -------------------------------------------------------------------------------

    def invoke(self, tool: str, arguments: dict, *, policy, approved: bool = False) -> dict:
        """Run one call under `policy`; an outcome, never an exception. An
        approved call's policy carries the flag its class needs (`policy.elevated`)."""
        from spatialagents.backend import failed, ok

        if tool not in self.tools:
            return failed("unknown_capability", f"no tool {tool!r} in this conversation")
        arguments = dict(arguments or {})
        needed = self.permission(tool, arguments)
        if needed != "read":
            if not policy.allow_writes:
                return failed("permission_required", f"{tool} would change this computer, and this conversation "
                                                     "reads only.")
            if self.reads_only:
                return failed("permission_required", f"{tool} would change this computer, and a sub-agent only "
                                                     "looks: ask the main conversation to run it.")
            if needed == "source_file_write" and not policy.allow_source_writes \
                    or needed == "destructive" and not policy.allow_destructive:
                return failed("permission_required", f"{tool} needs the person's approval.",
                              detail={"permission": needed})
        method = getattr(self, "_" + tool.partition(".")[2])
        try:
            inspect.signature(method).bind(**arguments)
        except TypeError as problem:
            return failed("invalid_input", f"{tool}: {problem}")
        try:
            return ok(method(**arguments))
        except Refused as problem:
            return failed(problem.code, str(problem), detail=problem.detail)
        except OSError as problem:
            return failed("invalid_input", f"{tool}: {problem.strerror or problem}",
                          detail={"path": problem.filename} if problem.filename else None)
        except Exception as problem:  # noqa: BLE001 -- a failure is an outcome the model reads
            log.warning("%s failed", tool, exc_info=True)
            return failed("internal_error", f"{tool} failed: {problem}", detail={"type": type(problem).__name__})

    # -- the tools ------------------------------------------------------------------------------

    def _environments(self) -> dict:
        import importlib.util

        from .folders import synced

        prefix = Path(sys.prefix)
        if any(os.environ.get(name) for name in ("SCIMAPPRO_DESKTOP", "PLEXORA_DESKTOP")):
            kind, note = "desktop", ("inside a desktop application, whose installer updates it: never install "
                                     "here; make an environment of its own")
        else:
            kind = "conda" if (prefix / "conda-meta").is_dir() else "venv" if sys.prefix != sys.base_prefix \
                else "system"
            note = "this app runs in it: install here only when the person asks for exactly that"
        env = child_env()
        found = managers()
        out = {"shell_folder": str(self.cwd())}
        folder = self.start() if self.workspace_folder is not None else None
        name = f"{folder.name.lower()}-<purpose>" if folder is not None else "<name>"
        out["new_environment"] = {"name": name, "conda": f"conda create -y -n {name} python=3.12 <packages>",
                                  "venv": f"uv venv {venv_home(env) / name}", "venv_folder": str(venv_home(env))}
        if folder is not None:
            out["workspace_folder"] = {"path": str(folder), "results": str(folder / "results"),
                                       "system": str(folder / "system"), "downloads": str(folder / "system" /
                                                                                          "downloads")}
            out["workspace_environments"] = [{**made_env, "python": str(_python_of(Path(made_env["path"]),
                                                                                   made_env["kind"]))}
                                              for made_env in self.made_environments()]
            if synced(folder):
                out["workspace_folder"]["note"] = ("it syncs to the cloud: keep large downloads elsewhere (ask the "
                                                   "person where)")
        venv_python = shutil.which("python3", path=env.get("PATH")) or shutil.which("python", path=env.get("PATH"))
        out.update({"app_python": {"path": sys.executable, "version": sys.version.split()[0], "prefix": str(prefix),
                                   "kind": kind, "pip": importlib.util.find_spec("pip") is not None, "note": note},
                    "managers": found, "venv_python": venv_python, "shell": (shell() or ["cmd.exe"])[0],
                    "platform": sys.platform})
        conda = next((m["path"] for m in found if m["name"] in ("conda", "mamba", "micromamba")), None)
        if conda:
            out["conda_environments"] = self._conda_envs(conda)
        else:
            out["hint"] = ("no conda here: Miniforge (https://conda-forge.org/download) installs it into the "
                           "home folder without an administrator; uv venv or python3 -m venv makes a plain Python "
                           "environment")
        return out

    @staticmethod
    def _conda_envs(conda: str):
        try:
            done = subprocess.run([conda, "env", "list", "--json"], capture_output=True, timeout=30,
                                  env=child_env(), stdin=subprocess.DEVNULL, check=False, **_spawn_flags())
            paths = json.loads(done.stdout.decode("utf-8", errors="replace") or "{}").get("envs") or []
        except (OSError, subprocess.TimeoutExpired, ValueError) as problem:
            return {"error": f"{conda} env list failed: {problem}"}
        return [{"name": "base" if not (Path(p).parent.name == "envs") else Path(p).name, "path": p}
                for p in paths]

    def _run_command(self, command: str, description: str = "", cwd: str | None = None,
                     timeout_s: float | None = None, background: bool = False) -> dict:
        command = str(command or "").strip()
        if not command:
            raise Refused("invalid_input", "an empty command")
        before = self.cwd()
        where = self._directory(cwd) if cwd else before
        making = creates(command, where) if self.workspace_folder is not None else []
        if background:
            return self._background(command, str(description or ""), where, making)
        timeout = _number(timeout_s, TIMEOUT_S, 1.0, MAX_TIMEOUT_S)
        started = time.monotonic()
        marker = self.state() / f"cwd-{uuid.uuid4().hex[:10]}"
        process = _spawn(command, cwd=where, stdout=subprocess.PIPE, cwd_file=marker)
        timed_out = False
        try:
            raw, _ = process.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            _stop(process)
            try:
                raw, _ = process.communicate(timeout=5)
            except subprocess.TimeoutExpired:  # something it started still holds the pipe
                raw = b""
        if making:
            self._keep_made(making)
        text = clean(raw or b"")
        shown, cut = bounded(text)
        out = {"command": command, "cwd": str(where), "exit_code": process.returncode,
               "seconds": round(time.monotonic() - started, 2), "output": shown}
        ended_in = self._ended_in(marker)
        if ended_in is not None and ended_in != before:
            out["now_in"] = str(ended_in)
        if cut:
            whole = self.logs() / f"cmd_{uuid.uuid4().hex[:10]}.log"
            whole.write_text(text, encoding="utf-8")
            out["log"] = str(whole)
            out["note"] = "the output was cut; computer.read_file or computer.search_files reads the whole log"
        if timed_out:
            out["timed_out"] = True
            out["note"] = (f"stopped after {timeout:g} s; run it again with background: true and follow it with "
                           "computer.command_output")
        return out

    def _ended_in(self, marker: Path) -> Path | None:
        """The folder a command ended in (kept for the next one), when it said."""
        try:
            found = Path(marker.read_text(encoding="utf-8").strip())
        except OSError:
            return None
        finally:
            marker.unlink(missing_ok=True)
        if not found.is_absolute() or not found.is_dir():
            return None
        _keep_shell_folder(self.state(), self.conversation or "", found)
        return found

    def _background(self, command: str, description: str, where: Path, making=()) -> dict:
        job_id = f"cmd_{uuid.uuid4().hex[:10]}"
        jobs = self._jobs_dir()
        jobs.mkdir(parents=True, exist_ok=True)
        log_path = self.logs() / f"{job_id}.log"
        exit_file = jobs / f"{job_id}.exit"
        with open(log_path, "wb") as handle:  # the command holds its own copy of the file
            process = _spawn_job(command, cwd=where, stdout=handle, exit_file=exit_file)
        record = {"job_id": job_id, "command": command, "description": description, "cwd": str(where),
                  "pid": process.pid, "log": str(log_path), "exit_file": str(exit_file), "started_at": time.time(),
                  "conversation": self.conversation, "stopped_at": None}
        if making:
            record["creates"] = list(making)  # recorded once it ends (`settle`)
        with _children_lock:
            _children[job_id] = process
        _write_json(jobs / f"{job_id}.json", record)
        return {"job_id": job_id, "command": command, "cwd": str(where), "status": "running", "log": str(log_path),
                "note": "computer.command_output with this job_id gives its output and, once done, its exit code"}

    def _job(self, job_id: str) -> dict:
        job_id = str(job_id or "")
        record = _read_json(self._jobs_dir() / f"{job_id}.json") if _JOB_ID.match(job_id) else None
        if not isinstance(record, dict):
            raise Refused("not_found", f"no background command {job_id!r} in this workspace: computer.jobs lists "
                                       "them")
        return record

    def _jobs(self) -> dict:
        settle(self.root, self.workspace_folder)
        records = _records(self._jobs_dir())
        rows = []
        for record in records[:JOBS_SHOWN]:
            status, code = _status(record)
            rows.append({"job_id": record["job_id"], "command": record.get("command"),
                         "description": record.get("description") or "", "status": status, "exit_code": code,
                         "started": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(record.get("started_at") or 0)),
                         "cwd": record.get("cwd")})
        out = {"jobs": rows}
        if len(records) > JOBS_SHOWN:
            out["more"] = f"{len(records) - JOBS_SHOWN} older ones are not listed"
        return out

    def _command_output(self, job_id: str, wait_s: float | None = None, offset: int | None = None) -> dict:
        record = self._job(job_id)
        wait = _number(wait_s, 0.0, 0.0, MAX_WAIT_S)
        if wait:
            with _children_lock:
                process = _children.get(record["job_id"])
            if process is not None:
                try:
                    process.wait(timeout=wait)
                except subprocess.TimeoutExpired:
                    pass
            else:
                deadline = time.monotonic() + wait
                while time.monotonic() < deadline and _alive(record):
                    time.sleep(0.5)
        status, code = _status(record)
        if status != "running" and record.get("creates"):
            settle(self.root, self.workspace_folder)
        log_path = Path(record.get("log") or "")
        raw = log_path.read_bytes() if log_path.is_file() else b""
        start = 0 if offset is None else max(0, min(int(offset), len(raw)))
        shown, cut = bounded(clean(raw[start:]))
        try:
            ended = Path(record["exit_file"]).stat().st_mtime if status == "exited" else None
        except OSError:
            ended = None
        seconds = (ended if ended is not None else time.time()) - float(record.get("started_at") or time.time())
        out = {"job_id": record["job_id"], "command": record.get("command"), "status": status, "exit_code": code,
               "seconds": round(seconds, 2) if status in ("running", "exited") else None, "output": shown,
               "next_offset": len(raw)}
        if cut:
            out["log"] = str(log_path)
        if status == "ended":
            out["note"] = "it ended without an exit code: it was stopped from outside, or the computer restarted"
        return out

    def _stop_command(self, job_id: str) -> dict:
        record = self._job(job_id)
        if _status(record)[0] == "running":
            _stop_job(record, self._jobs_dir())
        status, code = _status(record)
        return {"job_id": record["job_id"], "status": status, "exit_code": code}

    def _read_file(self, path: str, offset: int | None = None, limit: int | None = None) -> dict:
        found = self.path(path)
        if found.is_dir():
            raise Refused("invalid_input", f"{found} is a folder: computer.list_files lists it")
        if not found.is_file():
            raise Refused("not_found", f"no file {found}")
        size = found.stat().st_size
        image = IMAGES.get(found.suffix.lower())
        if image:
            if size > IMAGE_BYTES:
                raise Refused("too_large", f"{found} is {size} bytes; an image is read up to {IMAGE_BYTES}")
            return {"path": str(found), "bytes": size, "_images": [{"data": found.read_bytes(), "format": image}]}
        with open(found, "rb") as handle:
            if b"\0" in handle.read(8192):
                raise Refused("invalid_input", f"{found} is a binary file, not text: read what you need from it "
                                               "with a short script")
        first = max(1, int(offset or 1))
        count = max(1, min(int(limit or READ_LINES), READ_LINES))
        lines, more = [], False
        with open(found, encoding="utf-8", errors="replace") as handle:
            for number, line in enumerate(handle, 1):
                if number < first:
                    continue
                if len(lines) == count:
                    more = True
                    break
                line = line.rstrip("\n")
                if len(line) > LINE_CHARS:
                    line = line[:LINE_CHARS] + f" ... [{len(line) - LINE_CHARS} characters cut]"
                lines.append(f"{number:>6}\t{line}")
        out = {"path": str(found), "bytes": size, "first_line": first, "lines": "\n".join(lines)}
        if more:
            out["more"] = f"the file goes on: offset {first + count} reads the next lines"
        return out

    def _list_files(self, pattern: str = "*", path: str | None = None) -> dict:
        base = self._directory(path)
        pattern = str(pattern or "*")
        if Path(pattern).is_absolute():
            raise Refused("invalid_input", "the pattern is relative to `path`: give the folder as `path`")
        deadline = time.monotonic() + SEARCH_S
        found, more = [], False
        for match in base.glob(pattern):
            if time.monotonic() > deadline:
                more = True
                break
            if any(part in SKIP_DIRS for part in match.relative_to(base).parts[:-1]):
                continue
            if len(found) == FILES:
                more = True
                break
            found.append(str(match.relative_to(base)) + ("/" if match.is_dir() else ""))
        out = {"path": str(base), "pattern": pattern, "paths": sorted(found)}
        if more:
            out["more"] = f"more match; at most {FILES} are listed: narrow the pattern or the folder"
        return out

    def _search_files(self, pattern: str, path: str | None = None, glob: str | None = None,
                      ignore_case: bool = False, limit: int | None = None) -> dict:
        try:
            expression = re.compile(str(pattern), re.IGNORECASE if ignore_case else 0)
        except re.error as problem:
            raise Refused("invalid_input", f"{pattern!r} is not a regular expression: {problem}") from None
        base = self.path(path) if path else self.cwd()
        if not base.exists():
            raise Refused("not_found", f"no file or folder {base}")
        most = max(1, min(int(limit or MATCHES), 2000))
        deadline = time.monotonic() + SEARCH_S
        matches, more, files = [], False, 0
        for file in self._files(base, glob):
            if time.monotonic() > deadline or len(matches) >= most:
                more = True
                break
            files += 1
            for number, line in self._lines(file):
                if expression.search(line):
                    name = file.name if base.is_file() else str(file.relative_to(base))
                    matches.append(f"{name}:{number}: {line[:LINE_CHARS]}")
                    if len(matches) >= most:
                        break
        out = {"path": str(base), "pattern": pattern, "files_searched": files, "matches": matches}
        if more:
            out["more"] = "there may be more: narrow the folder, the glob or the pattern, or raise limit"
        return out

    @staticmethod
    def _files(base: Path, glob: str | None):
        if base.is_file():
            yield base
            return
        for folder, dirs, names in os.walk(base):
            dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
            for name in sorted(names):
                if glob and not fnmatch.fnmatch(name, glob):
                    continue
                yield Path(folder) / name

    @staticmethod
    def _lines(file: Path):
        try:
            if file.stat().st_size > SEARCH_BYTES:
                return
            with open(file, "rb") as handle:
                if b"\0" in handle.read(8192):
                    return
            with open(file, encoding="utf-8", errors="replace") as handle:
                yield from enumerate((line.rstrip("\n") for line in handle), 1)
        except OSError:
            return

    def _write_file(self, path: str, content: str) -> dict:
        found = self.path(path)
        if found.is_dir():
            raise Refused("invalid_input", f"{found} is a folder")
        made = not found.exists()
        found.parent.mkdir(parents=True, exist_ok=True)
        found.write_text(str(content), encoding="utf-8")
        self.written.add(found)
        return {"path": str(found), "bytes": found.stat().st_size, "created": made}

    def _edit_file(self, path: str, old_string: str, new_string: str, replace_all: bool = False) -> dict:
        found = self.path(path)
        if not found.is_file():
            raise Refused("not_found", f"no file {found}")
        text = found.read_text(encoding="utf-8")
        count = text.count(str(old_string)) if old_string else 0
        if count == 0:
            raise Refused("invalid_input", f"old_string is not in {found}: read the file and copy its text exactly")
        if count > 1 and not replace_all:
            raise Refused("invalid_input", f"old_string is in {found} {count} times: give more of the text around "
                                           "it, or replace_all")
        found.write_text(text.replace(str(old_string), str(new_string), -1 if replace_all else 1), encoding="utf-8")
        return {"path": str(found), "replaced": count if replace_all else 1}


def _python_of(env: Path, kind: str) -> Path:
    """An environment's own python."""
    if os.name != "nt":
        return env / "bin" / "python"
    return env / ("python.exe" if kind == "conda" else "Scripts/python.exe")
