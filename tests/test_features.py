"""Tests for weighted length, thread splitting, CLI confirmation, and error handling."""

from unittest.mock import MagicMock, patch

import pytest
import requests
from click.testing import CliRunner

from x_civic_cli import XApiClient
from x_civic_cli.audit import read_audit_events
from x_civic_cli.cli import main
from x_civic_cli.formatter import split_text_to_thread, validate_text, weighted_length


def test_weighted_length_cjk_url_emoji():
    assert weighted_length("abc") == 3
    assert weighted_length("你好") == 4
    assert weighted_length("https://example.com/very/long/path/with/query?a=1") == 23
    # Family ZWJ emoji counts as one grapheme cluster (weight 2)
    assert weighted_length("👨‍👩‍👧‍👦") == 2
    assert weighted_length("Hi 你好 https://x.com 👨‍👩‍👧‍👦") == 34


def test_validate_text():
    assert validate_text("  hello  ") == "hello"
    with pytest.raises(ValueError, match="empty"):
        validate_text("   ")
    with pytest.raises(ValueError, match="exceeds 280"):
        validate_text("你" * 141)


def test_split_text_to_thread_preserves_url_and_emoji():
    url = "https://example.com/some/long/release/notes/v1"
    text = " ".join(["开源发布"] * 20) + f" {url} " + "👨‍👩‍👧‍👦 " * 10
    parts = split_text_to_thread(text, max_chars=100)
    assert len(parts) > 1
    assert all(weighted_length(p) <= 100 for p in parts)
    assert any(url in p for p in parts)
    assert parts[0].endswith(f"(1/{len(parts)})")
    assert parts[-1].endswith(f"({len(parts)}/{len(parts)})")


@patch("x_civic_cli.client.time.sleep")
@patch("x_civic_cli.client.requests.post")
def test_retry_on_429(mock_post, mock_sleep, tmp_path):
    rate_limited = MagicMock()
    rate_limited.ok = False
    rate_limited.status_code = 429
    rate_limited.headers = {"x-rate-limit-remaining": "0"}
    rate_limited.text = "Too Many Requests"

    success = MagicMock()
    success.ok = True
    success.headers = {"x-rate-limit-remaining": "49"}
    success.json.return_value = {"data": {"id": "999", "text": "Recovered"}}

    mock_post.side_effect = [rate_limited, success]

    log_file = tmp_path / "audit.jsonl"
    client = XApiClient(
        api_key="k",
        api_secret="s",
        access_token="t",
        access_token_secret="ts",
        max_retries=1,
        backoff_seconds=0.1,
        audit_log_path=log_file,
    )
    res = client.post_tweet("Recovered")
    assert res["data"]["id"] == "999"
    mock_sleep.assert_called_once_with(0.1)

    events = read_audit_events(log_path=log_file)
    assert len(events) == 1
    assert events[0]["tweet_id"] == "999"


def test_cli_non_interactive_requires_yes():
    runner = CliRunner()
    result = runner.invoke(main, ["post", "Hello live"])
    assert result.exit_code == 1
    assert "requires --yes" in result.output


@patch("x_civic_cli.cli.XApiClient.from_env")
def test_cli_post_yes_handles_network_error(mock_from_env):
    mock_client = MagicMock()
    mock_client.post_tweet.side_effect = requests.ConnectionError("Network unreachable")
    mock_from_env.return_value = mock_client

    runner = CliRunner()
    result = runner.invoke(main, ["post", "Hello", "--yes"])
    assert result.exit_code == 1
    assert "Network unreachable" in result.output


def test_cli_publish_file_dry_run(tmp_path):
    note = tmp_path / "release.txt"
    note.write_text(" ".join(["update"] * 60), encoding="utf-8")

    runner = CliRunner()
    result = runner.invoke(main, ["publish-file", str(note), "--dry-run"])
    assert result.exit_code == 0
    assert '"dry_run": true' in result.output
