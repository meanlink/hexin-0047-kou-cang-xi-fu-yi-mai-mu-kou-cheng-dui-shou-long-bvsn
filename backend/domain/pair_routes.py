from fastapi import APIRouter, Depends

from core.access import allow
from core.db import transaction
from core.jobs import enqueue
from domain.bags import PackForm, bag, pack, seal
from domain.catalog import box
from domain.sheets import report

router = APIRouter(tags=["Pair sheets and sale packets"])


@router.post("/boxes/{code}/pairs", status_code=202)
def queue_pairs(code: str, _user=Depends(allow("operator"))):
    with transaction() as conn:
        box(conn, code)
        return enqueue(conn, "sort_trim_box", {"box_code": code})


@router.get("/boxes/{code}/pairs")
def list_pairs(code: str, _user=Depends(allow())):
    with transaction() as conn:
        return report(conn, code)


@router.post("/boxes/{code}/bags", status_code=201)
def pack_pair(code: str, form: PackForm, user=Depends(allow("operator"))):
    with transaction() as conn:
        return pack(conn, code, form, user["username"])


@router.get("/bags/{code}")
def bag_history(code: str, _user=Depends(allow())):
    with transaction() as conn:
        return bag(conn, code)


@router.post("/bags/{code}/seal")
def release_bag(code: str, user=Depends(allow("admin"))):
    with transaction() as conn:
        return seal(conn, code, user["username"])
