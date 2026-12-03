"""What an outgoing message is, and the Send Gate's possible answers (used by every channel)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum

from app.db.enums import PricingCategory


class Decision(StrEnum):
    QUEUED = "queued"
    NEEDS_TEMPLATE = "needs_template"  # free-form not allowed now; caller must use a template
    BLOCKED = "blocked"


@dataclass(frozen=True)
class OutboundContent:
    text: str | None = None
    template_name: str | None = None
    template_params: list[str] = field(default_factory=list)
    template_category: PricingCategory = PricingCategory.MARKETING
    language: str | None = None
    # Instagram / Facebook comments (Week 3). `text` holds the message.
    private_reply_to: str | None = None  # comment ID: one private message to the commenter
    public_reply_to: str | None = None  # comment ID: visible reply under the comment
    comment_created_at: datetime | None = None

    @property
    def is_template(self) -> bool:
        return self.template_name is not None
