"""Smoke-test an installed quiron wheel (run with the wheel's venv python).

Checks what only breaks when quiron is installed rather than run from the
repo: packaged templates (migrate), the CLI entry point and the MCP server.
"""

from __future__ import annotations

import asyncio
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

BIN = Path(sys.executable).parent


def run(*args: str) -> str:
    exe = shutil.which(args[0], path=str(BIN)) or args[0]
    out = subprocess.run([exe, *args[1:]], capture_output=True, text=True, encoding="utf-8")
    if out.returncode != 0:
        sys.exit(f"FAILED {' '.join(args)}\n{out.stdout}\n{out.stderr}")
    return out.stdout


async def mcp_handshake() -> int:
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    exe = shutil.which("quiron-mcp", path=str(BIN))
    assert exe, "quiron-mcp entry point missing"
    async with stdio_client(StdioServerParameters(command=exe, args=[])) as (r, w):
        async with ClientSession(r, w) as s:
            await s.initialize()
            return len((await s.list_tools()).tools)


def main() -> None:
    run("quiron", "--help")
    with tempfile.TemporaryDirectory() as tmp:
        vault = Path(tmp) / "vault"
        run("quiron", "migrate", "--vault", str(vault), "--dry-run=false", "--vault-kind", "course")
        for rel in ("quiron.toml", "00-Meta/progress.json", ".claude/commands/quiz-me.md"):
            assert (vault / rel).is_file(), f"migrate did not create {rel}"
        assert "quiron review" in (vault / ".claude/commands/quiz-me.md").read_text(encoding="utf-8")
        assert "clean: True" in run("quiron", "standard-check", "--vault", str(vault))
        # second pass: templates already in sync -> nothing to do, no conflicts
        out = run("quiron", "sync", "--vault", str(vault))
        assert "conflict" not in out and "update " not in out, out
        assert (vault / "00-Meta/quiron-managed.json").is_file()
    tools = asyncio.run(mcp_handshake())
    assert tools >= 13, f"expected >=13 MCP tools, got {tools}"
    print(f"wheel OK: migrate, standard-check, {tools} MCP tools")


if __name__ == "__main__":
    main()
