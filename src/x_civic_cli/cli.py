"""Command-line interface for x-civic-cli."""

import json
import os
import sys
from pathlib import Path
from typing import List, Optional, Tuple

import click
import requests

from .audit import read_audit_events
from .client import XApiClient, XApiError
from .formatter import split_text_to_thread, validate_text, weighted_length
from .grok import GrokApiError, GrokDraftClient, validate_draft_artifact


def _confirm_publish(posts: List[str], yes: bool) -> None:
    """Display full preview with weighted lengths and require confirmation unless --yes is set."""
    click.echo("=== Publish Preview ===")
    for idx, post in enumerate(posts, start=1):
        click.echo(f"[{idx}/{len(posts)}] (weight={weighted_length(post)}/280): {post}")
    click.echo("=======================")

    if yes:
        return

    if not sys.stdin.isatty():
        click.echo(
            "Error: Non-interactive mode requires --yes to publish without --dry-run.",
            err=True,
        )
        sys.exit(1)

    if not click.confirm("Proceed with publishing to X?", default=False):
        click.echo("Cancelled.", err=True)
        sys.exit(1)


def _reserve_output_file(output_path: Path) -> int:
    """Atomically reserve a new output file (fails if it exists or parent is invalid)."""
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    return os.open(str(output_path), flags, 0o600)


@click.group()
@click.version_option(package_name="x-civic-cli")
def main() -> None:
    """Lightweight, rate-limit-aware CLI for X (Twitter) API v2."""


@main.command()
@click.argument("text")
@click.option("--reply-to", default=None, help="Tweet ID to reply to.")
@click.option("--dry-run", is_flag=True, help="Preview payload without calling X API.")
@click.option("--yes", is_flag=True, help="Skip interactive confirmation (required in non-TTY).")
def post(text: str, reply_to: Optional[str], dry_run: bool, yes: bool) -> None:
    """Publish a single post to X."""
    try:
        cleaned = validate_text(text)
        if not dry_run:
            _confirm_publish([cleaned], yes=yes)
        client = XApiClient.from_env()
        result = client.post_tweet(text=cleaned, reply_to_id=reply_to, dry_run=dry_run)
        click.echo(json.dumps(result, ensure_ascii=False, indent=2))
    except (ValueError, XApiError, requests.RequestException, OSError) as exc:
        click.echo(f"Error: {exc}", err=True)
        sys.exit(1)


@main.command()
@click.argument("posts", nargs=-1, required=True)
@click.option("--dry-run", is_flag=True, help="Preview thread payloads without calling X API.")
@click.option("--yes", is_flag=True, help="Skip interactive confirmation (required in non-TTY).")
def thread(posts: Tuple[str, ...], dry_run: bool, yes: bool) -> None:
    """Publish multiple posts as a connected thread."""
    try:
        cleaned_posts = [validate_text(p) for p in posts]
        if not dry_run:
            _confirm_publish(cleaned_posts, yes=yes)
        client = XApiClient.from_env()
        results = client.post_thread(cleaned_posts, dry_run=dry_run)
        click.echo(json.dumps(results, ensure_ascii=False, indent=2))
    except (ValueError, XApiError, requests.RequestException, OSError) as exc:
        click.echo(f"Error: {exc}", err=True)
        sys.exit(1)


@main.command("publish-file")
@click.argument("file_path", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option("--dry-run", is_flag=True, help="Preview split thread without calling X API.")
@click.option("--yes", is_flag=True, help="Skip interactive confirmation (required in non-TTY).")
def publish_file(file_path: Path, dry_run: bool, yes: bool) -> None:
    """Read a text/markdown file, split into a numbered thread, and publish."""
    try:
        content = file_path.read_text(encoding="utf-8")
        posts = split_text_to_thread(content)
        if not dry_run:
            _confirm_publish(posts, yes=yes)
        client = XApiClient.from_env()
        results = client.post_thread(posts, dry_run=dry_run)
        click.echo(json.dumps(results, ensure_ascii=False, indent=2))
    except (ValueError, XApiError, requests.RequestException, OSError) as exc:
        click.echo(f"Error: {exc}", err=True)
        sys.exit(1)


@main.command()
@click.argument("source_file", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option(
    "--output",
    "-o",
    "output_path",
    type=click.Path(dir_okay=False, path_type=Path),
    default=None,
    help="Path to save the generated JSON draft (required unless --dry-run).",
)
@click.option("--model", default=None, help="xAI Grok model ID (defaults to XAI_MODEL or grok-4.7).")
@click.option("--dry-run", is_flag=True, help="Show planned xAI API request without network calls.")
def draft(
    source_file: Path,
    output_path: Optional[Path],
    model: Optional[str],
    dry_run: bool,
) -> None:
    """Generate a reviewable X thread draft from a source file using xAI Grok (never publishes)."""
    reserved_fd: Optional[int] = None
    reserved_by_us = False
    try:
        source_text = source_file.read_text(encoding="utf-8")
        client = GrokDraftClient.from_env(model=model)

        if dry_run:
            result = client.generate_draft(
                source_text=source_text,
                source_name=source_file.name,
                dry_run=True,
            )
            click.echo(json.dumps(result, ensure_ascii=False, indent=2))
            return

        if output_path is None:
            raise ValueError("--output is required when saving a generated draft.")

        reserved_fd = _reserve_output_file(output_path)
        reserved_by_us = True

        result = client.generate_draft(
            source_text=source_text,
            source_name=source_file.name,
            dry_run=False,
        )

        payload_bytes = (json.dumps(result, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        view = memoryview(payload_bytes)
        total_written = 0
        while total_written < len(payload_bytes):
            written = os.write(reserved_fd, view[total_written:])
            if written <= 0:
                raise OSError("Failed to write complete draft payload (zero-byte progress).")
            total_written += written
        os.close(reserved_fd)
        reserved_fd = None

        click.echo(
            f"Draft saved to {output_path} ({len(result['posts'])} posts). "
            "Review it before running 'x-civic publish-draft'."
        )
    except (ValueError, FileExistsError, GrokApiError, requests.RequestException, OSError) as exc:
        if reserved_fd is not None:
            try:
                os.close(reserved_fd)
            except OSError:
                pass
        if reserved_by_us and output_path is not None:
            try:
                output_path.unlink(missing_ok=True)
            except OSError:
                pass
        click.echo(f"Error: {exc}", err=True)
        sys.exit(1)


@main.command("publish-draft")
@click.argument("draft_file", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option("--dry-run", is_flag=True, help="Preview draft thread payloads without calling X API.")
@click.option("--yes", is_flag=True, help="Skip interactive confirmation (required in non-TTY).")
def publish_draft(draft_file: Path, dry_run: bool, yes: bool) -> None:
    """Validate, preview, and publish a previously saved Grok draft JSON file."""
    try:
        artifact = json.loads(draft_file.read_text(encoding="utf-8"))
        posts = validate_draft_artifact(artifact)
        if not dry_run:
            _confirm_publish(posts, yes=yes)
        client = XApiClient.from_env()
        results = client.post_thread(posts, dry_run=dry_run)
        click.echo(json.dumps(results, ensure_ascii=False, indent=2))
    except (ValueError, json.JSONDecodeError, XApiError, requests.RequestException, OSError) as exc:
        click.echo(f"Error: {exc}", err=True)
        sys.exit(1)


@main.command()
@click.argument("username")
def user(username: str) -> None:
    """Look up a public X user profile by username."""
    try:
        client = XApiClient.from_env()
        result = client.get_user_by_username(username)
        click.echo(json.dumps(result, ensure_ascii=False, indent=2))
    except (ValueError, XApiError, requests.RequestException, OSError) as exc:
        click.echo(f"Error: {exc}", err=True)
        sys.exit(1)


@main.command()
@click.option("--limit", default=10, show_default=True, help="Number of recent events to show.")
def history(limit: int) -> None:
    """Show recent local audit log entries."""
    try:
        events = read_audit_events(limit=limit)
        click.echo(json.dumps(events, ensure_ascii=False, indent=2))
    except (ValueError, OSError) as exc:
        click.echo(f"Error: {exc}", err=True)
        sys.exit(1)


if __name__ == "__main__":
    main()
