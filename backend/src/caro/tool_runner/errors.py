"""
Tool-level errors that cross the handler → orchestrator boundary.

These are intentional signals, not unexpected failures — they carry structured
information that the orchestrator uses to guide the user through setup.
"""

from __future__ import annotations


class ConnectorMissingError(Exception):
    """
    Raised when the current user has no active connector for the required integration.

    This is NOT an error in the usual sense — it means the orchestrator should stop
    trying to run tools and instead tell the user to connect their account.

    Attributes:
        category:  broad integration category
                   "email" | "calendar" | "messaging"
        providers: provider slugs that can satisfy this category, in preference order
                   e.g. ["gmail", "outlook", "imap"] for email
    """

    def __init__(self, category: str, providers: list[str]) -> None:
        self.category = category
        self.providers = providers
        super().__init__(f"No {category} connector configured (providers tried: {providers})")
