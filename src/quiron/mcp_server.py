"""Quiron MCP server (stdio). Exposes the vault registry, notes, todos,
concepts, captures and native recall to any MCP client (Claude Code,
OpenCode, voice).

Run: `quiron-mcp` (or `uv run --directory <quiron> quiron-mcp`).
Register in Claude Code: `claude mcp add quiron -- uv run --directory <quiron> quiron-mcp`.
"""

from __future__ import annotations

from typing import Any

from mcp.server.mcpserver import MCPServer

from . import service

INSTRUCTIONS = (
    "Quiron manages learning vaults (Obsidian + knowledge model). Use overview to "
    "see what is due. For a quiz: review_next, ask ONE fresh question per item "
    "from its seed_cards without revealing answers, wait for the user's answer, "
    "then grade (1 again, 2 hard, 3 good, 4 easy). Use capture to save doubts or "
    "concepts the user mentions; never edit notes without asking."
)

server = MCPServer(name="quiron", instructions=INSTRUCTIONS)


@server.tool()
def list_vaults() -> Any:
    """Registered vaults (name, path, kind)."""
    return service.call(service.list_vaults)


@server.tool()
def overview(vault: str | None = None) -> Any:
    """Per vault: due reviews, new concepts, open doubts, todos, next_up. vault=None → all."""
    return service.call(service.overview, vault)


@server.tool()
def find(query: str, vault: str | None = None, limit: int = 50) -> Any:
    """Filter notes. Query terms (ANDed, '-' negates): status:learning tag:rl path:02-Topics
    doubts:>0 due:>0 todos:>0 understanding:encountered, plus free words."""
    return service.call(service.find, query, vault, limit)


@server.tool()
def todos(vault: str | None = None, query: str | None = None) -> Any:
    """Open '- [ ]' items across vaults, optionally filtered by text."""
    return service.call(service.todos, vault, query)


@server.tool()
def read_note(vault: str, path: str) -> Any:
    """Read one markdown note (vault-relative path)."""
    return service.call(service.read_note, vault, path)


@server.tool()
def search_concepts(vault: str, text: str) -> Any:
    """Concepts whose title or slug contains text."""
    return service.call(service.search_concepts, vault, text)


@server.tool()
def get_concept(vault: str, slug: str) -> Any:
    """Full concept: evidence, doubts, cards, recall state, understanding."""
    return service.call(service.get_concept, vault, slug)


@server.tool()
def add_doubt(vault: str, slug: str, question: str) -> Any:
    """Open a doubt on a concept."""
    return service.call(service.add_doubt, vault, slug, question)


@server.tool()
def capture(vault: str, text: str, kind: str = "duda") -> Any:
    """Save a thought to today's daily log as a callout (duda | concepto | aplicado)
    and scan it into the inbox for classification."""
    return service.call(service.capture, vault, text, kind)


@server.tool()
def review_next(vault: str | None = None, n: int = 5, voice: bool = False) -> Any:
    """Concepts to review now (due first, then new), interleaved, with seed cards.
    Never show seed answers before the user answers."""
    return service.call(service.review_next, vault, n, voice)


@server.tool()
def grade(vault: str, slug: str, rating: int, mode: str, question: str,
          answer: str = "", operation_id: str | None = None) -> Any:
    """Record a review: rating 1-4, mode recall|why|apply|explain|voice. Rating 1 opens a
    doubt; 3-4 on explain/apply adds evidence. Pass operation_id to make retries safe."""
    return service.call(service.grade, vault, slug, rating, mode, question, answer,
                        "llm", operation_id)


@server.tool()
def review_stats(vault: str) -> Any:
    """Recall stats: due, new, reviews today, average retrievability, lapses."""
    return service.call(service.review_stats, vault)


@server.tool()
def lint(vault: str | None = None) -> Any:
    """Semantic-lint candidates (duplicates, stale statuses, orphan notes) to judge."""
    return service.call(service.lint, vault)


def main() -> None:
    server.run("stdio")


if __name__ == "__main__":
    main()
