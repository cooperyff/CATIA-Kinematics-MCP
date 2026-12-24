"""Windows-only bootstrap. No system packages, policy changes or automatic CATIA startup."""
from __future__ import annotations

import argparse
from pathlib import Path
import os
import struct
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
ENV = ROOT / ".venv"
PY = ENV / "Scripts/python.exe"
LOCK = ROOT / "requirements-win-py312.lock"


def check_runtime():
    if os.name != "nt" or sys.version_info[:2] != (3, 12) or struct.calcsize("P") != 8:
        raise RuntimeError("Use 64-bit CPython 3.12 on Windows. See README.md.")
    if sys.implementation.name != "cpython":
        raise RuntimeError("CPython is required by pywin32.")
    if str(ROOT).startswith("\\\\") or ENV.is_symlink() or ENV.is_junction():
        raise RuntimeError("Use a local checkout with its own regular .venv directory.")


def run(*args):
    subprocess.run([str(PY), "-E", "-s", "-B", "-X", "utf8", "-u", *map(str, args)],
                   check=True, cwd=ROOT)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--register", action="store_true", help="Register after tests succeed")
    parser.add_argument("--check-only", action="store_true", help="Skip creation and installation")
    parser.add_argument("--wheelhouse", type=Path, help="Use only previously downloaded wheels")
    args = parser.parse_args()
    check_runtime()
    if not PY.is_file():
        if args.check_only:
            raise RuntimeError("No environment yet. Run setup.cmd.")
        if ENV.exists():
            raise FileExistsError("Found an incomplete .venv. Move it aside before running setup.")
        print("Creating a project-local Python environment...", flush=True)
        subprocess.run([sys.executable, "-I", "-B", "-m", "venv", str(ENV)], check=True, cwd=ROOT)
    run("-I", "-c", "import sys,struct,pathlib; "
        "sys.exit(0 if (sys.version_info[:2]==(3,12) and struct.calcsize('P')==8 and "
        "pathlib.Path(sys.prefix).resolve()==pathlib.Path('.venv').resolve()) else 'Bad virtual environment')")
    if not args.check_only:
        source = (["--no-index", "--find-links", str(args.wheelhouse.resolve())]
                  if args.wheelhouse else ["--index-url", "https://pypi.org/simple"])
        run("-I", "-m", "pip", "install", "--disable-pip-version-check", "--only-binary=:all:",
            "--require-hashes", *source, "-r", LOCK)
    run("-I", "-m", "pip", "check", "--disable-pip-version-check")
    run("-m", "unittest", "discover", "-s", "tests")
    run("tests/live_mcp.py")
    print("PASS: local tests and MCP stdio discovery. CATIA was not started.", flush=True)
    if args.register:
        run("codex_setup.py", "--register")
    else:
        print("To register in Codex, run setup.cmd --check-only --register")


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError, subprocess.CalledProcessError) as exc:
        print(f"Setup failed: {exc}", file=sys.stderr)
        sys.exit(1)
