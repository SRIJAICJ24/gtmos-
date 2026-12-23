# Changelog

All notable changes to GoPilot are listed here. Versions follow
[Semantic Versioning](https://semver.org).

## [Unreleased]

### Added

- **AI assistants can operate GoPilot.** `npx gopilot mcp` connects it to any MCP
  client, which can then add companies, research them, ask who to contact and
  why, flag a company, and export what you have approved. It cannot send
  anything, approve or read a draft, mark a company ready, or change a score.
- `GOPILOT_MCP_READ_ONLY=1` removes every tool that changes data.
- Support for the 2026-07-28 version of MCP, alongside the older ones.

### Fixed

- The MCP server reported every API error, such as an unknown company, as
  "could not reach the API".
- Company names with accents were garbled on Windows when sent by an assistant.

## [0.1.0] - 2026-11-22

The first public release.

### What it does

- Researches the companies you bring from their own official websites, with no
  search provider, data provider or API key.
- Checks that every piece of evidence really belongs to the company in
  question, and keeps lookalike and related companies' news out of the scores.
- Scores each company on Fit, Intent and Confidence with plain arithmetic.
  Missing information is shown as "Not determined", never as a zero.
- Writes a brief where every claim links to the passage it came from, plus a
  draft message only when the evidence supports one. Nothing is ever sent.
- Exports reviewed accounts to CSV, and works from AI agents through an MCP
  server.
- Runs in one command (`npx gopilot -y`) with six made-up demo companies, each
  showing a different outcome.

### Security

- Upgraded Next.js to 16.4.6, which fixes published remote-code-execution and
  cache-poisoning advisories in 16.3. `npm audit` reports no known
  vulnerabilities.
- The web dev server listens on `127.0.0.1` only, so the app is no longer
  reachable from other devices on your network.

### Fixed

- The "Agree and approve" button in the review panel was white text on a white
  background, and the review form's fields ran together on one line.
- `npx gopilot` failed with "Permission denied" on Linux and macOS.

[0.1.0]: https://github.com/SRIJAICJ24/gtmos-/releases/tag/v0.1.0
