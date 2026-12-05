# GROK_IMPLEMENTATION_REPORT.md

## Changed Files (Review Fix Round)
- `src/x_civic_cli/grok.py`
- `src/x_civic_cli/cli.py`
- `tests/test_grok.py`

*(Existing `client.py`, `rate_limit.py`, and `audit.py` reliability fixes remain untouched.)*

## How Each Review Counterexample Is Now Rejected

1. **Source validation bypass (`posts=['Download https://evil.example'], source_references=[]`)**
   - Every post in `posts` now has its URLs extracted and checked against `source_urls` independently of `source_references`.
   - `source_references` is now strictly required to be a non-empty `list[str]`, and each entry must be either an exact URL from `source_urls` or an exact substring of `source_text`.
   - Verified by `test_counterexample_1_post_url_bypass_with_empty_refs_rejected` and `test_counterexample_1_missing_or_empty_refs_rejected`.

2. **Type coercion (`posts=[None, {'x': 1}]`)**
   - Removed all `str()` coercions on `posts` and `source_references`.
   - Enforced `isinstance(item, str)` on every element and strict `dict` checks on the response envelope and parsed JSON.
   - Verified by `test_counterexample_2_type_coercion_rejected`.

3. **Completion status (`finish_reason='length'`, `'content_filter'`, `'tool_calls'`, `None`)**
   - `_parse_and_validate_response` now requires `choices[0].get("finish_reason") == "stop"` and raises `GrokApiError` otherwise.
   - Verified by `test_counterexample_3_non_stop_finish_reason_rejected`.

4. **Paid request before destination validation**
   - `draft` now validates `--output` presence and atomically reserves the destination via `os.open(..., os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)` **before** calling `GrokDraftClient.generate_draft`.
   - On API or write failure, only the reservation created by that invocation is unlinked; `--dry-run` remains zero-network without requiring `--output`.
   - Verified by `test_counterexample_4_invalid_destination_never_calls_api` and `test_cli_draft_cleans_up_reserved_file_on_api_failure`.

5. **Duplicate `draft` / `publish_draft` definitions in `cli.py`**
   - Deduplicated `cli.py` so every command is defined and registered exactly once.
   - Verified by AST and `main.commands` inspection in `test_cli_has_no_duplicate_command_definitions`.

## Verification
- Command: `python -m pytest -v` (in `D:/IndexTTS2/x-civic-cli`)
- Result: **38 passed** (all mocked; no live xAI or X API calls were made).
- A short-write counterexample is handled by looping until the complete JSON draft is written; zero-byte progress raises an error and cleans up the reserved destination. Regression coverage is in test_cli_draft_handles_short_write_and_zero_progress.
- **Live API Status**: **Real xAI API and X API integration remain unverified**. No live/paid API requests or X posts were performed; the GitHub publication step is separate from this test report.
