from pydantic import BaseModel, ConfigDict, Field, model_validator


class BillingSpan(BaseModel):
    """Validated billing time span with exact integer cent charge."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    start_sec: int = Field(ge=0)
    end_sec: int = Field(ge=0)
    charge_cents: int

    @model_validator(mode="after")
    def _validate_interval_order(self) -> "BillingSpan":
        if self.end_sec < self.start_sec:
            raise ValueError(
                f"Invalid billing span: end_sec ({self.end_sec}) must be >= start_sec ({self.start_sec})"
            )
        return self
