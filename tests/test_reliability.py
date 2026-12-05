"""Regression coverage for ambiguous writes and partial publication."""
from unittest.mock import Mock, patch
import pytest
from x_civic_cli.client import XApiClient, XApiError, ThreadPublishError
from x_civic_cli.audit import read_audit_events
from x_civic_cli.rate_limit import retry_delay


def client(**kwargs):
    return XApiClient(api_key="k", api_secret="s", access_token="t",
                      access_token_secret="ts", audit_log_path=None, **kwargs)


def test_server_error_never_replays_write():
    response = Mock(ok=False, status_code=503, headers={})
    with patch("x_civic_cli.client.requests.post", return_value=response) as post:
        with pytest.raises(XApiError, match="unknown"):
            client().post_tweet("release")
        assert post.call_count == 1


def test_invalid_later_item_prevents_all_writes():
    with patch("x_civic_cli.client.requests.post") as post:
        with pytest.raises(ValueError):
            client().post_thread(["valid", " "])
        post.assert_not_called()


def test_partial_thread_exposes_completed_ids():
    c = client()
    with patch.object(c, "post_tweet", side_effect=[{"data": {"id": "123"}}, XApiError("denied")]):
        with pytest.raises(ThreadPublishError) as error:
            c.post_thread(["one", "two"])
    assert error.value.completed == [{"data": {"id": "123"}}]
    assert error.value.failed_index == 1


def test_success_survives_audit_failure():
    c = XApiClient(api_key="k", api_secret="s", access_token="t", access_token_secret="ts")
    response = Mock(ok=True, headers={})
    response.json.return_value = {"data": {"id": "123"}}
    with patch("x_civic_cli.client.requests.post", return_value=response), patch(
        "x_civic_cli.client.record_audit_event", side_effect=PermissionError
    ):
        result = c.post_tweet("release")
    assert result["data"]["id"] == "123"
    assert "audit_warning" in result


def test_wait_uses_latest_server_deadline():
    with patch("x_civic_cli.rate_limit.time.time", return_value=100):
        assert retry_delay({"Retry-After": "10", "X-Rate-Limit-Reset": "120"}, 1) == 21


def test_wait_budget_stops_without_early_retry():
    response = Mock(ok=False, status_code=429, headers={"Retry-After": "600"})
    with patch("x_civic_cli.client.requests.post", return_value=response) as post, patch("x_civic_cli.client.time.sleep") as sleep:
        with pytest.raises(XApiError, match="wait budget"):
            client().post_tweet("release")
        post.assert_called_once()
        sleep.assert_not_called()


def test_corrupt_audit_line_does_not_hide_valid_history(tmp_path):
    path = tmp_path / "audit.jsonl"
    path.write_text('{"tweet_id":"123"}\npartial', encoding="utf-8")
    with pytest.warns(RuntimeWarning):
        assert read_audit_events(log_path=path) == [{"tweet_id": "123"}]
