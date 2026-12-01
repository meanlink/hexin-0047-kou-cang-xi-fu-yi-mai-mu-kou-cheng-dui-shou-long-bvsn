from fastapi import APIRouter, Depends

from core.access import allow
from core.db import transaction
from domain.catalog import box
from domain.recalc import recalc_state
from domain.remeasure import (
    RemeasureForm,
    list_entries,
    receive,
    rerun,
)

router = APIRouter(prefix="/boxes", tags=["Pre-sale remeasurements"])


@router.post("/{code}/remeasurements", status_code=202)
def accept_remeasurement(code: str, form: RemeasureForm, user=Depends(allow("operator"))):
    with transaction() as conn:
        return receive(conn, code, form, user["username"])


@router.get("/{code}/remeasurements")
def list_remeasurements(code: str, _user=Depends(allow())):
    with transaction() as conn:
        return {"box": box(conn, code), "recalculation": recalc_state(conn, code),
                "remeasurements": list_entries(conn, code)}


@router.post("/{code}/recalculation/rerun", status_code=202)
def retry_recalculation(code: str, user=Depends(allow("operator"))):
    with transaction() as conn:
        return rerun(conn, code, user["username"])
