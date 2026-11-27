import logging
from datetime import datetime, timezone

import numpy as np
from fastapi import HTTPException
from redis import Redis
from redis.exceptions import RedisError
from sqlalchemy import select

from .audit import record
from .calibration_models import Calibration
from .constants import CalibrationState, EntryState, TrialState
from .installation import require_probe
from .quantile_map import adjust
from .settings import CHANNEL, REDIS_URL
from .trial_models import BlindEntry, BlindPoint, BlindTrial

logger = logging.getLogger("light.trial")

FITTED = (CalibrationState.READY, CalibrationState.ACTIVE, CalibrationState.RETIRED)


def utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def moment(value):
    return value.isoformat() if value else None


def map_trial(row, versions=None, *, detail=False):
    revealed = row.state == TrialState.PUBLISHED
    data = {"id": row.id, "probe_id": row.probe_id, "mode": row.mode, "title": row.title,
            "state": row.state, "created_by": row.created_by, "unsealed_by": row.unsealed_by,
            "created_at": moment(row.created_at), "unsealed_at": moment(row.unsealed_at),
            "published_at": moment(row.published_at),
            "point_count": len(row.points), "entry_count": len(row.entries)}
    if detail:
        versions = versions or {}
        data["points"] = ([{"minute": p.minute, "raw_lux": p.raw_lux, "reference_lux": p.reference_lux}
                           for p in row.points] if revealed else None)
        data["entries"] = [{"id": e.id, "calibration_id": e.calibration_id,
                            "version": versions.get(e.calibration_id), "enrolled_by": e.enrolled_by,
                            "state": e.state if revealed else EntryState.PENDING,
                            "mae_lux": e.mae_lux if revealed else None} for e in row.entries]
    return data


def load_trial(db, trial_id, *, lock=False):
    query = select(BlindTrial).where(BlindTrial.id == trial_id)
    if lock:
        query = query.with_for_update()
    row = db.scalar(query)
    if row is None:
        raise HTTPException(404, "找不到该盲测批次。")
    return row


def create_trial(db, data, actor):
    probe = require_probe(db, data.probe_id, lock=True)
    if not probe.enabled:
        raise HTTPException(409, "暂停的探头不能登记封存批次。")
    row = BlindTrial(probe_id=data.probe_id, mode=data.mode, title=data.title,
                     state=TrialState.SEALING, created_by=actor,
                     points=[BlindPoint(**point.model_dump()) for point in data.points])
    db.add(row)
    record(db, actor, "seal_trial", f"{probe.code}/{data.mode}/{data.title}")
    db.commit()
    return row


def enroll(db, trial_id, data, actor):
    trial = load_trial(db, trial_id, lock=True)
    if trial.state != TrialState.SEALING:
        raise HTTPException(409, "该批次已揭封，报名名单不再变动。")
    calibration = db.get(Calibration, data.calibration_id)
    if calibration is None:
        raise HTTPException(404, "找不到换算候选。")
    if calibration.probe_id != trial.probe_id or calibration.mode != trial.mode:
        raise HTTPException(409, "仅同探头同档的版本可报名该批次。")
    if calibration.state not in FITTED or not calibration.model:
        raise HTTPException(409, "仅拟合通过的版本可报名盲测。")
    if any(e.calibration_id == calibration.id for e in trial.entries):
        raise HTTPException(409, "该版本已在报名名单内。")
    entry = BlindEntry(calibration_id=calibration.id, state=EntryState.PENDING, enrolled_by=actor)
    trial.entries.append(entry)
    db.add(entry)
    record(db, actor, "enroll_entry", f"{trial.id}:{calibration.version}")
    db.commit()
    return trial


def unseal(db, trial_id, actor):
    trial = load_trial(db, trial_id, lock=True)
    if trial.state != TrialState.SEALING:
        raise HTTPException(409, "该批次已揭封，名单与实测以揭封时为准。")
    if not trial.entries:
        raise HTTPException(409, "名单为空，不能揭封。")
    trial.state, trial.unsealed_by, trial.unsealed_at = TrialState.SCORING, actor, utcnow()
    record(db, actor, "unseal_trial", f"{trial.id}({len(trial.entries)}版/{len(trial.points)}点)")
    db.commit()
    try:
        Redis.from_url(REDIS_URL, socket_timeout=2, socket_connect_timeout=2).lpush(CHANNEL, trial.id)
    except RedisError:
        logger.warning("Redis unavailable; worker polls durable trial %s", trial.id)
    return trial


def score_entry(db, trial, entry):
    calibration = db.get(Calibration, entry.calibration_id)
    model = calibration.model
    low, high = model["raw_knots"][0], model["raw_knots"][-1]
    if any(not low <= point.raw_lux <= high for point in trial.points):
        entry.state, entry.mae_lux = EntryState.FAILED, None
    else:
        raws = [point.raw_lux for point in trial.points]
        reference = np.asarray([point.reference_lux for point in trial.points])
        mae = float(np.mean(np.abs(adjust(model, raws) - reference)))
        entry.state, entry.mae_lux = EntryState.PASSED, round(mae, 3)
    entry.scored_at = utcnow()
    return calibration


def try_score(db):
    trial = db.scalar(select(BlindTrial).where(BlindTrial.state == TrialState.SCORING)
                      .order_by(BlindTrial.id).limit(1).with_for_update(skip_locked=True))
    if trial is None:
        return False
    entry = next((e for e in trial.entries if e.state == EntryState.PENDING), None)
    if entry is not None:
        calibration = score_entry(db, trial, entry)
        record(db, "worker", "score_entry", f"{trial.id}:{calibration.version}")
    if all(e.state != EntryState.PENDING for e in trial.entries):
        trial.state, trial.published_at = TrialState.PUBLISHED, utcnow()
        record(db, "worker", "publish_trial", str(trial.id))
    db.commit()
    return True
