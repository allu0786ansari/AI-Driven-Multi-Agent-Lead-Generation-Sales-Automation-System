"""The figures from before the lead desk, to compare with (Week 12, D-068; proposal Section 9).

Settings -> Before automation: what the business measured before (Phase 0 in the
proposal). Analytics shows them next to the same figures now. Every field is optional:
compare what you have.
"""

from __future__ import annotations

from datetime import date

from pydantic import BaseModel, Field, model_validator

from app.services.settings_store import SettingsSection


class BaselineFigures(BaseModel):
    measured_from: date | None = None
    measured_to: date | None = None
    first_response_minutes: float | None = Field(default=None, ge=0, le=60 * 24 * 14)
    reply_rate_pct: float | None = Field(default=None, ge=0, le=100)
    conversion_pct: float | None = Field(default=None, ge=0, le=100)  # leads that bought
    cost_per_qualified_lead_inr: float | None = Field(default=None, ge=0, le=1_000_000)
    leads_per_month: int | None = Field(default=None, ge=0, le=1_000_000)
    notes: str = Field(default="", max_length=1000)

    @model_validator(mode="after")
    def _order(self) -> BaselineFigures:
        if self.measured_from and self.measured_to and self.measured_from > self.measured_to:
            raise ValueError("measured_from must be on or before measured_to")
        return self


SECTION: SettingsSection[BaselineFigures] = SettingsSection(
    "baseline", BaselineFigures, title="Before automation"
)
