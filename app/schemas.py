"""API 请求响应模式。"""
import uuid
from datetime import date
from pydantic import BaseModel, ConfigDict, Field, model_validator


class LeaseCreate(BaseModel):
    tenant_id: uuid.UUID
    contract_id: uuid.UUID
    workstation_ids: list[uuid.UUID] = Field(min_length=1, max_length=100)
    start_date: date
    end_date: date

    @model_validator(mode="after")
    def valid_period_and_unique_stations(self):
        if self.end_date <= self.start_date:
            raise ValueError("end_date must be after start_date")
        if len(set(self.workstation_ids)) != len(self.workstation_ids):
            raise ValueError("workstation_ids must be unique")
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
