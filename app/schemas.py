"""API 请求响应模式。"""
import uuid
from datetime import date
from pydantic import BaseModel, ConfigDict, Field, model_validator


class LeaseCreate(BaseModel):
    tenant_id: uuid.UUID
    contract_id: uuid.UUID
    workstation_ids: list[uuid.UUID] = Field(min_length=1)
    start_date: date
    end_date: date

    @model_validator(mode="after")
    def valid_period_and_unique_stations(self):
        if self.end_date <= self.start_date:
            raise ValueError("end_date must be after start_date")
        # Normalize duplicate UUIDs before enforcing the distinct-station limit.
        self.workstation_ids = list(dict.fromkeys(self.workstation_ids))
        if len(self.workstation_ids) > 100:
            raise ValueError("workstation_ids must contain at most 100 unique IDs")
        return self


class LeaseOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    tenant_id: uuid.UUID
    contract_id: uuid.UUID
    workstation_ids: list[uuid.UUID]
    start_date: date
    end_date: date
    status: str


class ConflictOut(BaseModel):
    detail: str
    conflict_workstation_ids: list[uuid.UUID]
