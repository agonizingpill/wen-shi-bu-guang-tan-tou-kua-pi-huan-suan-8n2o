from pydantic import BaseModel, Field, model_validator

from .constants import Mode


class SealedPoint(BaseModel):
    minute: int = Field(ge=0, le=1439)
    raw_lux: float = Field(ge=0, le=100000, allow_inf_nan=False)
    reference_lux: float = Field(ge=0, le=100000, allow_inf_nan=False)


class TrialCreate(BaseModel):
    probe_id: int = Field(gt=0)
    mode: Mode
    title: str = Field(min_length=2, max_length=60)
    points: list[SealedPoint] = Field(min_length=4, max_length=120)

    @model_validator(mode="after")
    def check_minutes(self):
        if len({point.minute for point in self.points}) != len(self.points):
            raise ValueError("同一封存批次内测量时间不可重复。")
        return self


class EntryCreate(BaseModel):
    calibration_id: int = Field(gt=0)
