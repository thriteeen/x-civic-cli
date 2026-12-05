"""Mocked unit tests and regression counterexamples for xAI Grok draft & CLI."""

import ast
import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from click.testing import CliRunner

from x_civic_cli.cli import main
from x_civic_cli.grok import GrokApiError, GrokDraftClient, OFFICIAL_XAI_ENDPOINT


def _make_choice_response(content_obj, finish_reason="stop", model="grok-4.7"):
    resp = MagicMock()
    resp.ok = True
    resp.status_code = 200
    resp.json.return_value = {
        "model": model,
        "usage": {"prompt_tokens": 50, "completion_tokens": 30},
        "choices": [
            {
                "finish_reason": finish_reason,
                "message": {"content": json.dumps(content_obj)},
            }
        ],
    }
    return resp


def test_cli_has_no_duplicate_command_definitions():
    cli_path = Path(__file__).resolve().parents[1] / "src" / "x_civic_cli" / "cli.py"
    tree = ast.parse(cli_path.read_text(encoding="utf-8"))
    fn_names = [node.name for node in tree.body if isinstance(node, ast.FunctionDef)]
    assert len(fn_names) == len(set(fn_names)), f"Duplicate functions in cli.py: {fn_names}"
    assert sorted(main.commands.keys()) == [
        "draft",
        "history",
        "post",
        "publish-draft",
        "publish-file",
        "thread",
        "user",
    ]


def test_grok_rejects_non_official_endpoint():
    with pytest.raises(ValueError, match="official HTTPS xAI endpoint"):
        GrokDraftClient(api_key="xai-test", endpoint="https://evil.example.com/v1/chat/completions")


def test_grok_dry_run_zero_network_and_no_key():
    client = GrokDraftClient(api_key=None, model="grok-4.7")
    with patch("x_civic_cli.grok.requests.post") as mock_post:
        res = client.generate_draft("Release v0.2.0 https://github.com/example/repo", dry_run=True)
        mock_post.assert_not_called()
    assert res["dry_run"] is True
    assert res["endpoint"] == OFFICIAL_XAI_ENDPOINT
    assert res["model"] == "grok-4.7"
    assert res["payload"]["messages"][1]["content"].startswith("SOURCE TEXT:")


def test_grok_missing_api_key_raises():
    client = GrokDraftClient(api_key=None)
    with pytest.raises(GrokApiError, match="Missing XAI_API_KEY"):
        client.generate_draft("Release v0.2.0")


@patch("x_civic_cli.grok.requests.post")
def test_grok_valid_draft_and_source_ref_check(mock_post):
    mock_post.return_value = _make_choice_response(
        {
            "posts": ["v0.2.0 is out! https://github.com/example/repo"],
            "source_references": ["https://github.com/example/repo"],
        }
    )

    client = GrokDraftClient(api_key="xai-secret-key")
    artifact = client.generate_draft("Release v0.2.0 https://github.com/example/repo")
    assert artifact["posts"] == ["v0.2.0 is out! https://github.com/example/repo"]
    assert artifact["source_references"] == ["https://github.com/example/repo"]
    assert artifact["requires_operator_review"] is True
    assert mock_post.call_args.kwargs["allow_redirects"] is False


@patch("x_civic_cli.grok.requests.post")
def test_counterexample_1_post_url_bypass_with_empty_refs_rejected(mock_post):
    mock_post.return_value = _make_choice_response(
        {
            "posts": ["Download https://evil.example"],
            "source_references": [],
        }
    )
    client = GrokDraftClient(api_key="xai-secret-key")
    with pytest.raises(GrokApiError, match="Source validation failed"):
        client.generate_draft("Version 1 fixes a bug.")


@patch("x_civic_cli.grok.requests.post")
def test_counterexample_1_missing_or_empty_refs_rejected(mock_post):
    mock_post.return_value = _make_choice_response({"posts": ["Version 1 fixes a bug."]})
    client = GrokDraftClient(api_key="xai-secret-key")
    with pytest.raises(GrokApiError, match="missing required 'source_references'"):
        client.generate_draft("Version 1 fixes a bug.")


@patch("x_civic_cli.grok.requests.post")
def test_counterexample_2_type_coercion_rejected(mock_post):
    mock_post.return_value = _make_choice_response(
        {
            "posts": [None, {"x": 1}],
            "source_references": ["Version 1 fixes a bug."],
        }
    )
    client = GrokDraftClient(api_key="xai-secret-key")
    with pytest.raises(GrokApiError, match="must be a string"):
        client.generate_draft("Version 1 fixes a bug.")


@pytest.mark.parametrize("bad_reason", ["length", "content_filter", "tool_calls", None])
@patch("x_civic_cli.grok.requests.post")
def test_counterexample_3_non_stop_finish_reason_rejected(mock_post, bad_reason):
    mock_post.return_value = _make_choice_response(
        {
            "posts": ["Version 1 fixes a bug."],
            "source_references": ["Version 1 fixes a bug."],
        },
        finish_reason=bad_reason,
    )
    client = GrokDraftClient(api_key="xai-secret-key")
    with pytest.raises(GrokApiError, match="finish_reason"):
        client.generate_draft("Version 1 fixes a bug.")


@patch("x_civic_cli.grok.requests.post")
def test_grok_handles_malformed_and_refusal(mock_post):
    bad_json = MagicMock(ok=True, status_code=200)
    bad_json.json.return_value = {
        "choices": [{"finish_reason": "stop", "message": {"content": "not json"}}]
    }
    mock_post.return_value = bad_json

    client = GrokDraftClient(api_key="xai-secret-key")
    with pytest.raises(GrokApiError, match="Malformed structured output"):
        client.generate_draft("Release v0.2.0")

    refusal_resp = MagicMock(ok=True, status_code=200)
    refusal_resp.json.return_value = {
        "choices": [{"finish_reason": "stop", "message": {"refusal": "Policy refusal"}}]
    }
    mock_post.return_value = refusal_resp
    with pytest.raises(GrokApiError, match="Model refused request"):
        client.generate_draft("Release v0.2.0")


def test_counterexample_4_invalid_destination_never_calls_api(tmp_path):
    src = tmp_path / "notes.md"
    src.write_text("Release v0.2.0", encoding="utf-8")
    runner = CliRunner()

    with patch("x_civic_cli.cli.GrokDraftClient.generate_draft") as mock_gen:
        # Missing --output
        res_missing = runner.invoke(main, ["draft", str(src)])
        assert res_missing.exit_code == 1
        assert "--output is required" in res_missing.output

        # Pre-existing --output
        existing = tmp_path / "draft.json"
        existing.write_text("{}", encoding="utf-8")
        res_exists = runner.invoke(main, ["draft", str(src), "--output", str(existing)])
        assert res_exists.exit_code == 1

        # Invalid parent directory
        bad_parent = tmp_path / "no_such_dir" / "draft.json"
        res_parent = runner.invoke(main, ["draft", str(src), "--output", str(bad_parent)])
        assert res_parent.exit_code == 1

        mock_gen.assert_not_called()


def test_cli_draft_cleans_up_reserved_file_on_api_failure(tmp_path):
    src = tmp_path / "notes.md"
    src.write_text("Release v0.2.0", encoding="utf-8")
    out = tmp_path / "new_draft.json"
    runner = CliRunner()

    with patch("x_civic_cli.cli.GrokDraftClient.generate_draft", side_effect=GrokApiError("API down")):
        res = runner.invoke(main, ["draft", str(src), "--output", str(out)])
        assert res.exit_code == 1
        assert not out.exists()


def test_cli_publish_draft_dry_run_and_non_tty_guard(tmp_path):
    draft_file = tmp_path / "draft.json"
    draft_file.write_text(json.dumps({"posts": ["Hello from draft"]}), encoding="utf-8")

    runner = CliRunner()
    dry = runner.invoke(main, ["publish-draft", str(draft_file), "--dry-run"])
    assert dry.exit_code == 0
    assert '"dry_run": true' in dry.output

    live_no_yes = runner.invoke(main, ["publish-draft", str(draft_file)])
    assert live_no_yes.exit_code == 1
    assert "requires --yes" in live_no_yes.output


def test_cli_draft_handles_short_write_and_zero_progress(tmp_path):
    src = tmp_path / "notes.md"
    src.write_text("Release v0.2.0", encoding="utf-8")
    runner = CliRunner()

    import os as _os
    real_write = _os.write

    def short_write(fd, data):
        return real_write(fd, bytes(data[:5]))

    out_ok = tmp_path / "short_ok.json"
    with patch("x_civic_cli.cli.GrokDraftClient.generate_draft", return_value={"posts": ["v0.2.0"]}):
        with patch("x_civic_cli.cli.os.write", side_effect=short_write):
            res = runner.invoke(main, ["draft", str(src), "--output", str(out_ok)])
            assert res.exit_code == 0
            assert json.loads(out_ok.read_text(encoding="utf-8")) == {"posts": ["v0.2.0"]}

    out_fail = tmp_path / "zero_fail.json"
    with patch("x_civic_cli.cli.GrokDraftClient.generate_draft", return_value={"posts": ["v0.2.0"]}):
        with patch("x_civic_cli.cli.os.write", return_value=0):
            res_fail = runner.invoke(main, ["draft", str(src), "--output", str(out_fail)])
            assert res_fail.exit_code == 1
            assert not out_fail.exists()
