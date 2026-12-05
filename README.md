# x-civic-cli

A lightweight, rate-limit-aware Python CLI and SDK starter for the **X (Twitter) API v2**, designed for transparent, compliant publishing, weighted length validation, and local auditability.

## Actual Capabilities

- **Official X API v2 Endpoints**: Supports OAuth 1.0a user-context posting (`/2/tweets`) and OAuth 2.0 Bearer Token public user lookups (`/2/users/by/username/:username`).
- **Local Length Preflight**: `weighted_length()` and `validate_text()` handle common CJK, ASCII, HTTP(S) URLs and emoji cases. This lightweight implementation is not a complete port of twitter-text or Unicode grapheme segmentation; unusual Unicode, bare domains and URL punctuation can differ from X. The API remains authoritative.
- **Thread Splitting**: Splits text into dynamically numbered `(i/N)` posts, preserving standalone HTTP(S) URL tokens and common ZWJ emoji. Review the complete preview before publishing, especially unusual Unicode or URLs adjacent to prose.
- **Preview & Explicit Confirmation**: Live publishing commands (`post`, `thread`, `publish-file`) display a full weighted-length preview and require interactive confirmation, or `--yes` in non-interactive environments.
- **Rate-Limit & Retry Handling**: Honors reset/Retry-After deadlines on retries. Defaults to two retries and a 60-second per-wait budget; longer required waits stop with an error. GET may retry 5xx; POST never automatically retries 5xx or network failures because publication may have succeeded. HTTP 429 can be retried within the budget.
- **Partial Thread Handling**: Validates every item before the first write. On failure, `ThreadPublishError` exposes `completed` results and `failed_index` (zero-based). Completed IDs also appear in the error message and successful audit records. Automatic resume and cross-process duplicate prevention are not implemented.
- **Dry-Run & Local Audit Log**: `--dry-run` previews payloads without network calls; actions are recorded locally in `.x_civic_audit.jsonl`.
- **Grok Draft Generation (`x-civic draft`)**: Uses the official xAI API (`https://api.x.ai/v1/chat/completions`) with `XAI_API_KEY` to convert local release notes or community updates into a reviewable JSON draft (`posts`, `source_references`, `model`, `generated_at`, `usage`). Draft generation **never publishes**.
- **Validated Draft Publishing (`x-civic publish-draft`)**: Validates saved draft JSON files, displays a full weighted-length preview, and requires explicit confirmation (or `--yes` in non-interactive mode) before calling X API.

## Privacy & Local Log Management

- **Credentials**: X API credentials (`X_API_KEY`, etc.) and xAI credentials (`XAI_API_KEY`) are kept strictly separate in `.env` (git-ignored) and are only sent to their respective official endpoints (`https://api.x.com/2` and `https://api.x.ai/v1/chat/completions`).
- **Source Text & Factual Review**: When running `x-civic draft` without `--dry-run`, the selected source file text is sent to xAI. Generated drafts are saved locally and **still require operator review** for factual accuracy before publishing.
- **No Guaranteed API Credits**: X/xAI consumer subscriptions (such as Ultra) do not guarantee xAI API credit allocation; check your xAI Console billing and model entitlements separately.
- **Official Documentation**:
  - X API v2 Docs: https://developer.x.com/en/docs/x-api
  - xAI API Docs: https://docs.x.ai/docs/api-reference
- **Local Audit Logs**: Post payloads, timestamps, and tweet IDs are appended locally to `.x_civic_audit.jsonl` (also git-ignored). You can inspect recent entries with `x-civic history` or delete `.x_civic_audit.jsonl` at any time. No telemetry or third-party analytics are collected.

## X Developer Portal & Public Utility Disclaimer

- **No Approval Guarantee**: Using this repository does **not** guarantee approval of an X Developer Account, elevated API access, or Public Utility status.
- **Program Eligibility**: This repository does not establish that a separate Public Utility program or entitlement is available. Confirm the exact program and current requirements in the official developer portal. X API access and Grok for Builders are different offerings.

## Operational boundaries

Logs remain until the operator removes them; there is no automatic retention policy. They contain post text, IDs, preview/success/failure status and operation IDs for live writes, but no credentials. Queries are not logged. Malformed JSONL records are skipped with a warning. This is a local troubleshooting log, not tamper-proof evidence or a transactional outbox; multiple writers are not coordinated. A successful remote post is still returned as successful if local audit writing fails, with `audit_warning` attached.

Use one operator/process per account. Verify uncertain writes in X before manually retrying, and never restart a partially published thread from its beginning. There is no global posting quota, duplicate-content filter or automatic scheduler. The CLI confirmation applies to CLI commands; SDK callers are responsible for user consent. Use only content you are authorized to publish and follow the [X automation rules](https://help.x.com/en/rules-and-policies/x-automation).

## Example use case

An operator reviews an open-source project's release notes, previews the resulting thread, and explicitly publishes approved announcements to an account they control. Public user lookup is an optional manual utility and only requests default user fields. Adapt this description to your actual account, sources and expected posting frequency; do not claim existing users or deployments that do not exist.

## Installation

```bash
git clone https://github.com/thriteeen/x-civic-cli.git
cd x-civic-cli
python -m pip install -e ".[dev]"
```

## Configuration

Copy `.env.example` to `.env` and fill in your credentials from the [X Developer Console](https://developer.x.com):

```bash
cp .env.example .env
```

## CLI Usage

```bash
# Preview a Grok draft request without network calls or XAI_API_KEY
x-civic draft examples/release_notes.md --dry-run

# Generate a reviewable draft JSON using xAI Grok (requires XAI_API_KEY)
x-civic draft examples/release_notes.md --output draft.json --model grok-4.7

# Preview and publish a saved draft
x-civic publish-draft draft.json --dry-run

# Preview a single post without calling the API
x-civic post "Hello X Developers!" --dry-run

# Publish a single post (interactive confirmation)
x-civic post "Release v0.1.0 is now live: https://example.com"

# Publish non-interactively (requires --yes)
x-civic post "Automated release note" --yes

# Split a Markdown/text file into a numbered thread (dry-run)
x-civic publish-file announcement.md --dry-run

# Look up a public user profile (requires X_BEARER_TOKEN)
x-civic user XDevelopers

# View recent local audit log entries
x-civic history --limit 10
```

## Running Tests

```bash
python -m pytest -v
```

## License

MIT
