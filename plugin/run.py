#!/usr/bin/env python3
"""Run the plugin's Python with its packages: python3 scripts/run.py <python args>

The first run creates a virtual environment under the tracker's home directory
and installs requirements.txt into it. A changed requirements.txt gets a new
one. Needs Python 3.12-3.14, or uv to fetch 3.12; `python3` itself may be any
3.x.

stdout belongs to the program being run (the MCP server speaks JSON-RPC on it),
so everything printed here goes to stderr. Keep the syntax old enough for the
3.9 that macOS ships, or it cannot say what is missing.
"""

import fcntl
import hashlib
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REQUIREMENTS = ROOT / "requirements.txt"
# Preference order, 3.12 first: the source repo tests on it. The pinned packages
# have no prebuilt wheels outside these.
SUPPORTED = ((3, 12), (3, 13), (3, 14))
# An app started from the desktop may not have these on PATH.
EXTRA_DIRS = ("/opt/homebrew/bin", "/usr/local/bin", "~/.local/bin")
# $1 base python or empty, $2 venv, $3 requirements, $4 uv when $1 is empty
INSTALL = """\
if [ -n "$1" ]; then "$1" -m venv --clear "$2"
else "$4" venv --no-project --clear --seed --python 3.12 "$2"
fi &&
"$2/bin/python" -m pip install --quiet --disable-pip-version-check --only-binary=:all: --require-hashes -r "$3" &&
: > "$2/.installed"
"""


def fail(message):
    sys.exit("stock-tracker: " + message)


def search_path():
    return os.pathsep.join([os.environ.get("PATH", ""), *map(os.path.expanduser, EXTRA_DIRS)])


def find_python():
    """A supported interpreter on this machine, or None."""
    path = search_path()
    names = ["python%d.%d" % v for v in SUPPORTED] + ["python3"]
    for found in [shutil.which(n, path=path) for n in names] + [sys.executable]:
        if not found:
            continue
        probe = subprocess.run([found, "-c", "import sys; print(*sys.version_info[:2])"],
                               capture_output=True, text=True)
        if probe.returncode == 0 and tuple(map(int, probe.stdout.split())) in SUPPORTED:
            return found
    # uv may manage one that is not on PATH; using it needs no download.
    uv = shutil.which("uv", path=path)
    for version in SUPPORTED if uv else ():
        probe = subprocess.run([uv, "python", "find", "--system", "%d.%d" % version],
                               capture_output=True, text=True)
        if probe.returncode == 0:
            return probe.stdout.strip()
    return None


def environment():
    """The venv's python, creating the venv first if needed."""
    home = Path(os.environ.get("STOCK_TRACKER_HOME") or "~/.stock-tracker").expanduser().resolve()
    venv = home / ("venv-" + hashlib.sha256(REQUIREMENTS.read_bytes()).hexdigest()[:12])
    python, done = venv / "bin" / "python", venv / ".installed"
    # exists() follows the link, so a removed base interpreter also rebuilds.
    if done.exists() and python.exists():
        return str(python)
    home.mkdir(parents=True, exist_ok=True)
    with open(home / "venv.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)  # the server and the pre-flight can start together
        if done.exists() and python.exists():
            return str(python)
        base, uv = find_python(), ""
        if not base:
            uv = shutil.which("uv", path=search_path())
            if not uv:
                fail("no Python 3.12, 3.13 or 3.14 found. Install uv, which fetches it "
                     "(https://docs.astral.sh/uv/getting-started/installation/), or install "
                     "Python 3.12 (https://www.python.org/downloads/), then retry.")
        print("stock-tracker: installing Python packages into %s (first run only)" % venv, file=sys.stderr)
        # Its own session and a log file, not our stderr: a start timeout can kill
        # this process, and the install must still finish and mark itself done.
        # It holds the lock until then, so the next start waits for it.
        log = home / "install.log"
        with open(log, "w") as out:
            code = subprocess.run(["/bin/sh", "-c", INSTALL, "sh", base or "", str(venv), str(REQUIREMENTS), uv],
                                  stdout=out, stderr=out, pass_fds=[lock.fileno()],
                                  start_new_session=True).returncode
        if code:
            sys.stderr.write(log.read_text()[-4000:])
            fail("setting up %s failed; the log is %s" % (venv, log))
    return str(python)


def main():
    python = environment()
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join(filter(None, [str(ROOT), env.get("PYTHONPATH")]))
    os.chdir(ROOT)
    os.execve(python, [python, *sys.argv[1:]], env)


if __name__ == "__main__":
    main()
