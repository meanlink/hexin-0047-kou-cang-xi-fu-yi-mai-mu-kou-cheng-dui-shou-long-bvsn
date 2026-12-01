from fastapi.encoders import jsonable_encoder

from core.errors import DomainError
from domain.sheets import generate


def run(conn, kind, payload):
    if kind != "sort_trim_box":
        raise DomainError(400, "Worker action is unavailable")
    return jsonable_encoder(generate(conn, payload["box_code"]))
