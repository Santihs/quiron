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
  devaslife). Goal: well-organized, AI-readable context for learning, used
  across projects (ML from scratch, interview prep, courses). quiron already
  has the model; this is about the shape and the access layer.
