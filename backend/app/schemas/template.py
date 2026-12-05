from datetime import date, datetime
import re
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.core.sanitization import sanitize_plain_text
from app.schemas.intent import IntentParameters, IntentType, WorkflowStep


class TemplateCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    workflow_id: str = Field(min_length=1, max_length=100)
    name: str = Field(min_length=3, max_length=100)
    description: Optional[str] = Field(default=None, max_length=500)

    @field_validator("name")
    @classmethod
    def sanitize_name(cls, value: str) -> str:
        cleaned = sanitize_plain_text(value, allow_newlines=False)
        if len(cleaned) < 3:
            raise ValueError("Template name must contain at least 3 characters.")
        return cleaned

    @field_validator("description")
    @classmethod
    def sanitize_description(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        cleaned = sanitize_plain_text(value, allow_newlines=True)
        return cleaned or None


class TemplateInstantiateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    date_from: Optional[date] = None
    date_to: Optional[date] = None
    status: Optional[str] = None
    order_status: Optional[str] = None

    @field_validator("date_from", "date_to", mode="before")
    @classmethod
    def validate_iso_date(cls, value):
        if value is None:
            return None
        if isinstance(value, datetime):
            raise ValueError("Dates must use YYYY-MM-DD format.")
        if isinstance(value, date):
            return value
        if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            raise ValueError("Dates must use YYYY-MM-DD format.")
        return date.fromisoformat(value)

    @model_validator(mode="after")
    def validate_date_pair(self):
        if (self.date_from is None) != (self.date_to is None):
            raise ValueError("Both date_from and date_to must be provided together.")
        if self.date_from and self.date_to and self.date_from > self.date_to:
            raise ValueError("date_from cannot be later than date_to.")
        return self


class WorkflowTemplateRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    template_id: str
    owner_id: str
    name: str
    description: str
    intent: IntentType
    default_parameters: IntentParameters
    steps: list[WorkflowStep] = Field(max_length=10)
    risk_level: str
    requires_approval: bool = True
    version: str = "1.0.0"
    created_at: datetime
