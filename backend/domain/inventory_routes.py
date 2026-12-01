from fastapi import APIRouter, Depends, Query

from core.access import allow
from core.db import transaction
from domain.catalog import BoxForm, box, register
from domain.stock import ButtonForm, catalogue, contents

router = APIRouter(prefix="/boxes", tags=["Costume trim inventory"])


@router.get("")
def list_boxes(limit: int = Query(40, ge=1, le=100), _user=Depends(allow())):
    with transaction() as conn:
        return conn.execute("SELECT * FROM trim_boxes ORDER BY code LIMIT %s", (limit,)).fetchall()


@router.post("", status_code=201)
def add_box(form: BoxForm, _user=Depends(allow("admin"))):
    with transaction() as conn:
        return register(conn, form)


@router.get("/{code}/buttons")
def stock(code: str, _user=Depends(allow())):
    with transaction() as conn:
        return {**box(conn, code), "buttons": contents(conn, code)}


@router.post("/{code}/buttons", status_code=201)
def add_button(code: str, form: ButtonForm, _user=Depends(allow("operator"))):
    with transaction() as conn:
        return catalogue(conn, code, form)
