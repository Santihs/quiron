# Backlog

Ideas and chores not yet started. Design gaps live in `Quiron.md` → *Pending gaps*;
decisions already made live in `DECISIONS.md`.

## Next

- **Version releases.** Tag `v0.1.0` now and tag each release, so `quiron migrate`
  records which template version a vault got (today it reports `None`).
- **Clean up for other users.** Someone else may install quiron: document the
  full setup (vault + voice + Anki) end to end, and close or prune stale items in
  `Quiron.md` → *Pending gaps*.
- **Use quiron on quiron.** Track what is learned building quiron itself with
  quiron, the way karpathy-path and claude-devtalles already do. The untracked
  `00-Meta/` and `.quiron.lock` here are the start of that; decide whether they
  are committed.

## Later

- **MCP server for quiron.** Expose the knowledge model (concepts, evidence,
  doubts, coverage) to any AI client over MCP instead of only through
  Claude Code commands.
- **Inkdrop-style knowledge base** (reference: <https://www.inkdrop.app/>, by
  devaslife): see *Vision* below.

## Vision

A published tool (`uv tool install`) that works like Inkdrop, but driven by
talking: install it, start speaking with the AI, and it

- takes your notes and organizes them,
- captures what you know (concepts, evidence, doubts),
- links each note to its references and sources,
- asks you questions to check and strengthen what you learned.

Built from what exists: voice (`quiron-voice`), the knowledge model and
quizzing (`quiron`), Anki for scheduling, and the MCP server above as the
access layer.
