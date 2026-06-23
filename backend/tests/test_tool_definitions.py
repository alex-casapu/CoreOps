"""
Tests for the connector-aware tool definitions / tool summary.
"""

from caro.orchestrator.tool_definitions import get_tool_summary


def test_no_providers_shows_always_available() -> None:
    summary = get_tool_summary([])
    assert "## Available tools" in summary
    assert "memory_note" in summary
    assert "http_request" in summary
    assert "python_exec" in summary
    assert "No external accounts connected" in summary


def test_gmail_provider_adds_email_tools() -> None:
    summary = get_tool_summary(["gmail"])
    assert "email_read" in summary
    assert "email_send" in summary
    # Calendar tools should NOT appear (gmail doesn't provide them)
    assert "calendar_read" not in summary


def test_gcal_provider_adds_calendar_tools() -> None:
    summary = get_tool_summary(["gcal"])
    assert "calendar_read" in summary
    assert "calendar_create" in summary
    # Email tools should NOT appear
    assert "email_read" not in summary


def test_slack_provider_adds_messaging_tools() -> None:
    summary = get_tool_summary(["slack"])
    assert "slack_read" in summary
    assert "slack_send" in summary


def test_outlook_adds_email_and_calendar() -> None:
    summary = get_tool_summary(["outlook"])
    assert "email_read" in summary
    assert "calendar_read" in summary


def test_multiple_providers_no_duplicates() -> None:
    # gmail + outlook both provide email tools — should not duplicate
    summary = get_tool_summary(["gmail", "outlook"])
    # Count occurrences of email_send description
    assert summary.count("email_send") == 1


def test_always_available_tools_always_present() -> None:
    for providers in [[], ["gmail"], ["slack"], ["gcal", "slack"]]:
        summary = get_tool_summary(providers)
        assert "memory_note" in summary
        assert "http_request" in summary
        assert "python_exec" in summary


def test_imap_provider_adds_email_read_not_calendar() -> None:
    summary = get_tool_summary(["imap"])
    assert "email_read" in summary
    # imap does not have a send tool in the current definition
    assert "calendar_read" not in summary
