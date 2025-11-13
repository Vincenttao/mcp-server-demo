# Repository Guidelines

## Project Structure & Module Organization
The workspace targets a FastMCP demo server and supporting client helpers. Source lives at repo root: `mcp_server_vision_violation.py` hosts the FastMCP server, `main.py` is a trivial CLI placeholder, and future modules should follow the `mcp_*` prefix to signal their transport role. `test_client.py` contains the async Streamable HTTP/SSE client and doubles as an integration sample; mirror additional clients under `test_*.py`. Keep product documentation (`PRD.md`) and contributor guides (`AGENTS.md`) in the root so reviewers see them without digging.

## Build, Test, and Development Commands
- `uv sync` — install the locked dependency set (`mcp[cli]>=1.21.0`) into `.venv`.
- `uv run python mcp_server_vision_violation.py --transport streamable-http --host 0.0.0.0 --port 8000` — run the FastMCP server over HTTP for local testing.
- `uv run python mcp_server_vision_violation.py --transport stdio` — start the server for MCP dev/attach workflows.
- `uv run python test_client.py` — exercise the server via JSON-RPC/SSE; edit the image URL or arguments to simulate real calls.

## Coding Style & Naming Conventions
Target Python 3.12, keep modules and functions snake_case, and prefer explicit type hints as shown in `mcp_server_vision_violation.py`. Follow PEP 8/PEP 257, wrap lines near 100 chars, and keep docstrings bilingual only when needed for operator clarity. Structured schemas should extend `pydantic.BaseModel`; place constants such as `VIOLATION_TYPES` in uppercase near the top of each module. Formatting is manual today—configure and run `uv run ruff format` / `uv run ruff check` once Ruff is added to ensure reproducible diffs.

## Testing Guidelines
There is no pytest suite yet, so treat `test_client.py` as the canonical integration test. Add new test clients or harnesses under `test_*.py` and make them runnable via `uv run python <file>`. When you introduce pytest, mirror server modules with `tests/test_<module>.py`, name test coroutines `test_...`, and target coverage on schema validation, transport options, and randomization boundaries. Before opening a PR, capture the exact command/output used to validate changes.

## Commit & Pull Request Guidelines
No commits exist yet, so start with Conventional Commits (for example, `feat: add SSE reconnect logic`) to keep history searchable. Each PR should include: purpose summary, reference to any PRD sections or issues, CLI logs for the commands above, and screenshots or JSON snippets whenever server output changes. Keep diffs focused; split transport, schema, and documentation updates into separate commits so reviewers can reason about them independently.
