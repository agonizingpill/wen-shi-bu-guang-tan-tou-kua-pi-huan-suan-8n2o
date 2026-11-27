from fastapi import APIRouter
from sqlalchemy import select

from .auth import Current, Db, Supervisor, Technician
from .calibration_models import Calibration
from .trial_models import BlindTrial
from .trial_schema import EntryCreate, TrialCreate
from .trial_service import create_trial, enroll, load_trial, map_trial, unseal

router = APIRouter(prefix="/trials", tags=["封存盲测"])


def version_map(db, trial):
    ids = [entry.calibration_id for entry in trial.entries]
    rows = db.execute(select(Calibration.id, Calibration.version).where(Calibration.id.in_(ids)))
    return {calibration_id: version for calibration_id, version in rows}


@router.get("")
def trials(db: Db, _operator: Current, probe_id: int | None = None):
    query = select(BlindTrial).order_by(BlindTrial.id.desc())
    if probe_id is not None:
        query = query.where(BlindTrial.probe_id == probe_id)
    return [map_trial(row) for row in db.scalars(query.limit(80))]


@router.get("/{trial_id}")
def trial(trial_id: int, db: Db, _operator: Current):
    row = load_trial(db, trial_id)
    return map_trial(row, version_map(db, row), detail=True)


@router.post("", status_code=201)
def create(data: TrialCreate, db: Db, operator: Supervisor):
    return map_trial(create_trial(db, data, operator.username), detail=True)


@router.post("/{trial_id}/entries", status_code=201)
def register(trial_id: int, data: EntryCreate, db: Db, operator: Technician):
    row = enroll(db, trial_id, data, operator.username)
    return map_trial(row, version_map(db, row), detail=True)


@router.post("/{trial_id}/unseal")
def reveal(trial_id: int, db: Db, operator: Supervisor):
    row = unseal(db, trial_id, operator.username)
    return map_trial(row, version_map(db, row), detail=True)
