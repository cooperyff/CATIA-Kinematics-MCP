"""Configure the local stdio server. No dependency on another CATIA MCP installation."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tomllib

ROOT = Path(__file__).resolve().parent
NAME = "catia_kin_b32"


def cli():
    native = shutil.which("codex.exe")
    if native:
        return [native]
    npm = Path(os.environ["APPDATA"]) / "npm/node_modules/@openai/codex"
    node = shutil.which("node.exe")
    if node and (npm / "bin/codex.js").is_file():
        return [node, str(npm / "bin/codex.js")]
    raise RuntimeError("Codex CLI is not on PATH. See the manual configuration in README.md.")


def settings():
    py = ROOT / ".venv/Scripts/python.exe"
    server = ROOT / "src/server.py"
    if not py.is_file() or not server.is_file():
        raise FileNotFoundError("Run setup.cmd first.")
    return dict(command=str(py), args=["-E", "-s", "-B", "-X", "utf8", "-u", str(server)],
                cwd=str(ROOT), startup_timeout_sec=30, tool_timeout_sec=180)


def encode(value):
    return json.dumps(value, ensure_ascii=False)


def override():
    fields = ",".join(k + "=" + encode(v) for k, v in settings().items())
    return "mcp_servers." + NAME + "={" + fields + "}"


def config_block():
    return "[mcp_servers." + NAME + "]\n" + "".join(
        f"{k} = {encode(v)}\n" for k, v in settings().items()
    )


def parse(raw):
    return tomllib.loads(raw.decode("utf-8-sig"))


def register(home):
    """Validate the full TOML in memory, then append only our own table."""
    home = Path(home).expanduser().resolve()
    path = home / "config.toml"
    if path.is_symlink():
        raise ValueError("Config file is a symlink. Use --print to configure manually.")
    exists = path.exists()
    before = path.read_bytes() if exists else b""
    original = parse(before)
    servers = original.get("mcp_servers", {})
    if NAME in servers:
        current = servers[NAME]
        if (any(current.get(k) != v for k, v in settings().items()) or
                current.get("enabled", True) is not True):
            raise ValueError(f"{NAME} already exists with different settings. Left unchanged. See --print.")
        print("Already registered:", NAME)
        return path
    nl = "\r\n" if b"\r\n" in before else "\n"
    addition = (("\n\n" if before else "") + config_block()).replace("\n", nl).encode("utf-8")
    candidate = parse(before + addition)
    candidate["mcp_servers"].pop(NAME)
    if "mcp_servers" not in original:
        candidate.pop("mcp_servers")
    if candidate != original:
        raise ValueError("TOML validation failed. Config left unchanged.")
    home.mkdir(parents=True, exist_ok=True)
    if exists and (path.is_symlink() or path.read_bytes() != before):
        raise RuntimeError("Config has changed since validation. Retry.")
    with path.open("ab" if exists else "xb") as out:
        out.write(addition)
    if path.read_bytes() != before + addition:
        raise RuntimeError("Concurrent config edit. Check the file before retrying.")
    print("Registered:", NAME, path)
    return path


def check(temporary=False):
    args = [*cli(), *(["-c", override()] if temporary else []), "mcp", "get", NAME, "--json"]
    native = json.loads(subprocess.check_output(args, cwd=ROOT))
    transport = native["transport"]
    if (not native["enabled"] or Path(transport["command"]) != Path(settings()["command"]) or
            transport["args"] != settings()["args"] or Path(transport["cwd"]) != ROOT):
        raise RuntimeError("The current Codex profile resolved a different server.")
    print("Verified Codex configuration for", NAME)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--register", action="store_true", help="Append a user-level registration")
    action.add_argument("--check", action="store_true", help="Verify the registered paths with Codex CLI")
    action.add_argument("--print", action="store_true", dest="show", help="Print a TOML snippet without writing")
    action.add_argument("--temporary", action="store_true", help="Launch Codex CLI for this session only")
    opts = parser.parse_args()
    if opts.show:
        print(config_block(), end="")
    elif opts.temporary:
        raise SystemExit(subprocess.call([*cli(), "-c", override()], cwd=ROOT))
    elif opts.register:
        register(os.environ.get("CODEX_HOME") or Path.home()/".codex")
        print("Start a fresh Codex session. If needed, restart the desktop app.")
    else:
        check()


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as error:
        print(f"Setup failed: {error}", file=sys.stderr)
        sys.exit(1)
