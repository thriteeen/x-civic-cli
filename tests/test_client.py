"""Unit tests for x-civic-cli (no live X API credentials required)."""

from unittest.mock import MagicMock, patch

import pytest
from click.testing import CliRunner

from x_civic_cli import XApiClient, XApiError, parse_rate_limit_headers
from x_civic_cli.cli import main


def test_parse_rate_limit_headers():
    headers = {
        "X-Rate-Limit-Limit": "50",
        "X-Rate-Limit-Remaining": "0",
        "X-Rate-Limit-Reset": "1733370000",
    }
    info = parse_rate_limit_headers(headers)
    assert info.limit == 50
    assert info.remaining == 0
    assert info.reset_epoch == 1733370000
    assert info.is_exhausted is True


def test_post_tweet_dry_run():
    client = XApiClient()
    res = client.post_tweet("Hello X Developers!", dry_run=True)
    assert res["dry_run"] is True
    assert res["payload"] == {"text": "Hello X Developers!"}


def test_post_tweet_validation():
    client = XApiClient()
    with pytest.raises(ValueError, match="empty"):
        client.post_tweet("   ")
    with pytest.raises(ValueError, match="280"):
        client.post_tweet("a" * 281)


def test_post_thread_dry_run():
    client = XApiClient()
    res = client.post_thread(["First post", "Second post"], dry_run=True)
    assert len(res) == 2
    assert res[0]["payload"] == {"text": "First post"}
    assert res[1]["payload"] == {
        "text": "Second post",
        "reply": {"in_reply_to_tweet_id": "dry-run-id-1"},
    }


def test_post_tweet_missing_credentials():
    client = XApiClient()
    with pytest.raises(XApiError, match="Missing OAuth 1.0a credentials"):
        client.post_tweet("Hello")


@patch("x_civic_cli.client.requests.post")
def test_post_tweet_live_mock(mock_post):
    mock_resp = MagicMock()
    mock_resp.ok = True
    mock_resp.headers = {"x-rate-limit-remaining": "49"}
    mock_resp.json.return_value = {"data": {"id": "12345", "text": "Test"}}
    mock_post.return_value = mock_resp

    client = XApiClient(
        api_key="k",
        api_secret="s",
        access_token="t",
        access_token_secret="ts",
    )
    res = client.post_tweet("Test")
    assert res["data"]["id"] == "12345"
    assert client.last_rate_limit is not None
    assert client.last_rate_limit.remaining == 49


def test_cli_post_dry_run():
    runner = CliRunner()
    result = runner.invoke(main, ["post", "Hello CLI", "--dry-run"])
    assert result.exit_code == 0
    assert '"dry_run": true' in result.output
