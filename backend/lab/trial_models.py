from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, Float, ForeignKey, Integer, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .database import Base


class BlindTrial(Base):
    __tablename__ = "blind_trials"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    probe_id: Mapped[int] = mapped_column(ForeignKey("probes.id"))
    mode: Mapped[str] = mapped_column(String(8))
    title: Mapped[str] = mapped_column(String(60))
    state: Mapped[str] = mapped_column(String(16), index=True)
    created_by: Mapped[str] = mapped_column(String(32))
    unsealed_by: Mapped[str | None] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    unsealed_at: Mapped[datetime | None] = mapped_column(DateTime)
    published_at: Mapped[datetime | None] = mapped_column(DateTime)
    points: Mapped[list["BlindPoint"]] = relationship(
        cascade="all, delete-orphan", order_by="BlindPoint.minute", lazy="selectin",
    )
    entries: Mapped[list["BlindEntry"]] = relationship(order_by="BlindEntry.id", lazy="selectin")


class BlindPoint(Base):
    """封存实测：只用于盲测评分，任何拟合路径都不得读取本表。"""
    __tablename__ = "blind_points"
    __table_args__ = (
        UniqueConstraint("trial_id", "minute", name="unique_blind_minute"),
        CheckConstraint("minute BETWEEN 0 AND 1439", name="valid_blind_minute"),
        CheckConstraint("raw_lux >= 0 AND reference_lux >= 0", name="valid_blind_lux"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    trial_id: Mapped[int] = mapped_column(ForeignKey("blind_trials.id"))
    minute: Mapped[int] = mapped_column(Integer)
    raw_lux: Mapped[float] = mapped_column(Float)
    reference_lux: Mapped[float] = mapped_column(Float)


class BlindEntry(Base):
    __tablename__ = "blind_entries"
    __table_args__ = (
        UniqueConstraint("trial_id", "calibration_id", name="unique_entry_version"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    trial_id: Mapped[int] = mapped_column(ForeignKey("blind_trials.id"))
    calibration_id: Mapped[int] = mapped_column(ForeignKey("calibrations.id"))
    state: Mapped[str] = mapped_column(String(16))
    mae_lux: Mapped[float | None] = mapped_column(Float)
    enrolled_by: Mapped[str] = mapped_column(String(32))
    scored_at: Mapped[datetime | None] = mapped_column(DateTime)
