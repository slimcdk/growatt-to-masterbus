#!/usr/bin/env python3
"""Render host-neutral MCP process configuration without installing anything."""

from __future__ import annotations

import argparse
import json
import os
import shlex
import subprocess
from pathlib import Path
from typing import Iterable


def _env_pairs(values: Iterable[str]) -> dict[str, str]:
    result: dict[str, str] = {}
    for value in values:
        if "=" not in value:
            raise ValueError(f"environment value must be KEY=VALUE: {value!r}")
        key, item = value.split("=", 1)
        if not key or any(character.isspace() for character in key):
            raise ValueError(f"invalid environment key: {key!r}")
        result[key] = item
    return result


def _toml_string(value: str) -> str:
    return json.dumps(value, ensure_ascii=False)


def render_json(name: str, command: str, args: list[str], env: dict[str, str]) -> str:
    server: dict[str, object] = {"command": command, "args": args}
    if env:
        server["env"] = env
    return json.dumps({"mcpServers": {name: server}}, indent=2, ensure_ascii=False) + "\n"


def render_toml(name: str, command: str, args: list[str], env: dict[str, str]) -> str:
    lines = [
        f"[mcp_servers.{json.dumps(name)}]",
        f"command = {_toml_string(command)}",
        "args = [" + ", ".join(_toml_string(item) for item in args) + "]",
    ]
    if env:
        lines.append("")
        lines.append(f"[mcp_servers.{json.dumps(name)}.env]")
        lines.extend(f"{json.dumps(key)} = {_toml_string(value)}" for key, value in env.items())
    return "\n".join(lines) + "\n"


def render_codex_command(
    name: str,
    command: str,
    args: list[str],
    env: dict[str, str],
    shell: str,
) -> str:
    pieces = ["codex", "mcp", "add", name]
    for key, value in env.items():
        pieces.extend(["--env", f"{key}={value}"])
    pieces.extend(["--", command, *args])
    if shell == "windows":
        return subprocess.list2cmdline(pieces) + "\n"
    return shlex.join(pieces) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--name", default="freecad")
    parser.add_argument("--command", required=True)
    parser.add_argument("--arg", action="append", default=[])
    parser.add_argument("--env", action="append", default=[])
    parser.add_argument("--format", choices=("json", "toml", "codex-command"), default="json")
    parser.add_argument("--shell", choices=("posix", "windows"), default="windows" if os.name == "nt" else "posix")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--force", action="store_true", help="allow replacing --output")
    options = parser.parse_args()

    try:
        env = _env_pairs(options.env)
    except ValueError as error:
        parser.error(str(error))

    if options.format == "json":
        rendered = render_json(options.name, options.command, options.arg, env)
    elif options.format == "toml":
        rendered = render_toml(options.name, options.command, options.arg, env)
    else:
        rendered = render_codex_command(options.name, options.command, options.arg, env, options.shell)

    if options.output:
        if options.output.exists() and not options.force:
            parser.error(f"output exists; pass --force to replace it: {options.output}")
        options.output.parent.mkdir(parents=True, exist_ok=True)
        options.output.write_text(rendered, encoding="utf-8")
        print(options.output)
    else:
        print(rendered, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
