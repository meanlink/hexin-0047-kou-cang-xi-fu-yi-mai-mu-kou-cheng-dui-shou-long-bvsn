from fastapi.encoders import jsonable_encoder

from core.errors import DomainError
from domain.recalc import RECALC_JOB
from domain.remeasure import recalculate
from domain.sheets import generate


def run(conn, kind, payload, job=None):
    if kind == "sort_trim_box":
        result = generate(conn, payload["box_code"])
    elif kind == RECALC_JOB:
        result = recalculate(conn, payload["box_code"], job["id"] if job else None)
    else:
        raise DomainError(400, "Worker action is unavailable")
    return jsonable_encoder(result)
