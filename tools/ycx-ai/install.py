# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Install the personal YCX MCP without replacing existing client registrations."""
import argparse
import getpass
import json
import os
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

SRC = Path(__file__).resolve().parent


def command(root, windows):
    python = root / "venv" / ("Scripts/python.exe" if windows else "bin/python")
    return {"command": str(python), "args": ["-X", "utf8", "-B", str(root / "ycx.py")]}


def merge(text, client, spec):
    config = (tomllib.loads(text) if client == "codex" else json.loads(text)) if text.strip() else {}
    key = "mcp_servers" if client == "codex" else "mcpServers"
    servers = config.setdefault(key, {})
    if "ycx-dev" in servers:
        if servers["ycx-dev"] != spec:
            raise ValueError(f"{client} 已有不同的 ycx-dev 配置，已保留原配置。请先检查已有路径。")
        return text
    if client == "codex":
        block = "\n[mcp_servers.ycx-dev]\n" + "".join(
            f"{name} = {json.dumps(value, ensure_ascii=False)}\n" for name, value in spec.items()
        )
        tomllib.loads(text + block)
        return text + block
    servers["ycx-dev"] = spec
    return json.dumps(config, ensure_ascii=False, indent=2) + "\n"


def write(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as file:
        file.write(content)
    try:
        os.replace(file.name, path)
    finally:
        Path(file.name).unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--client", choices=["codex", "cursor", "both"], default="both")
    args = parser.parse_args()
    home = Path.home()
    root = home / ".codex/ycx-dev"
    spec = command(root, os.name == "nt")
    changes = []
    for client, file, skills in [
        ("codex", ".codex/config.toml", ".agents/skills"),
        ("cursor", ".cursor/mcp.json", ".cursor/skills"),
    ]:
        if args.client not in ("both", client):
            continue
        path = home / file
        original = path.read_bytes() if path.exists() else b""
        text = original.decode("utf-8-sig")
        updated = merge(text, client, spec)
        if updated != text:
            changes.append((path, original, updated.encode()))
        changes.append((home / skills / "ycx-dev/SKILL.md", None, (SRC / "ycx-dev/SKILL.md").read_bytes()))
    subprocess.run([sys.executable, "-m", "venv", str(root / "venv")], check=True)
    python = spec["command"]
    subprocess.run([python, "-m", "pip", "install", "-r", str(SRC / "requirements.txt")], check=True)
    subprocess.run([python, "-c", "from mcp.server.fastmcp import FastMCP"], check=True)
    token = home / ".codex/plane-mcp/shensi.token"
    if not (token.exists() or os.getenv("YCX_TOKEN_FILE") or os.getenv("PLANE_API_KEY")):
        if not sys.stdin.isatty():
            raise ValueError("请在个人终端交互安装")
        key = getpass.getpass("Plane API Key: ").strip()
        if not key or not key.isascii() or not key.isprintable():
            raise ValueError("密钥格式错误")
        token.parent.mkdir(parents=True, exist_ok=True)
        with os.fdopen(os.open(token, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as file:
            file.write(key.encode())
    write(root / "ycx.py", (SRC / "ycx.py").read_bytes())
    for path, original, content in changes:
        if original is not None:
            if (path.read_bytes() if path.exists() else b"") != original:
                raise ValueError(f"{path} 安装期间已变化，请重试")
            if original:
                write(path.with_name(path.name + ".ycx-backup"), original)
        write(path, content)
    print("安装完成。请重新加载客户端并检查 ycx-dev 工具。")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        sys.exit(str(error))
