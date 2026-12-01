from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from core.errors import DomainError
from domain.catalog import box


class ButtonForm(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    code: str = Field(pattern=r"^[A-Z][A-Z0-9-]{2,24}$")
    color_tag: str = Field(pattern=r"^[A-Z][A-Z0-9-]{2,24}$")
    side: Literal["main", "accent"]
    shade: Literal["maple", "walnut", "ebony"]
    contour: Literal["round", "oval"]
    gap_mm: Decimal = Field(ge=2, le=12, decimal_places=2)
    width_mm: Decimal = Field(ge=10, le=45, decimal_places=2)


def contents(conn, code):
    return conn.execute(
        "SELECT * FROM wooden_buttons WHERE box_code=%s ORDER BY code", (code,),
    ).fetchall()


def catalogue(conn, code, form):
    box(conn, code, lock=True)
    if conn.execute("SELECT 1 FROM pair_sheets WHERE box_code=%s", (code,)).fetchone():
        raise DomainError(409, "The pairing sheet freezes measured stock for this box")
    if len(contents(conn, code)) >= 60:
        raise DomainError(409, "One trim box holds at most 60 button records")
    return conn.execute(
        """INSERT INTO wooden_buttons (code,box_code,color_tag,side,shade,contour,gap_mm,width_mm)
           VALUES (%(code)s,%(box)s,%(color_tag)s,%(side)s,%(shade)s,%(contour)s,%(gap_mm)s,%(width_mm)s)
           RETURNING *""", {**form.model_dump(), "box": code},
    ).fetchone()


def reserve_items(conn, codes):
    return {item["code"]: item for item in conn.execute(
        "SELECT * FROM wooden_buttons WHERE code=ANY(%s) ORDER BY code FOR UPDATE", (sorted(codes),),
    )}
