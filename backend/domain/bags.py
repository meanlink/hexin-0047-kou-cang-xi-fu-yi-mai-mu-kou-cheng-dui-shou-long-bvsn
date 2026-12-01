from pydantic import BaseModel, ConfigDict, Field

from core.errors import DomainError
from domain.stock import reserve_items


class PackForm(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    code: str = Field(pattern=r"^[A-Z][A-Z0-9-]{2,28}$")
    candidate_id: int = Field(gt=0)
    main_tag: str = Field(min_length=3, max_length=24)
    accent_tag: str = Field(min_length=3, max_length=24)


def bag(conn, code):
    row = conn.execute("SELECT * FROM sale_bags WHERE code=%s", (code,)).fetchone()
    if row is None:
        raise DomainError(404, "Sale packet not found")
    row["pieces"] = conn.execute(
        """SELECT b.*,s.shade,s.gap_mm FROM bag_buttons b JOIN wooden_buttons s ON s.code=b.button_code
           WHERE b.bag_code=%s ORDER BY b.side DESC""", (code,),
    ).fetchall()
    return row


def pack(conn, box_code, form, actor):
    candidate = conn.execute(
        "SELECT * FROM pair_candidates WHERE id=%s AND box_code=%s", (form.candidate_id, box_code),
    ).fetchone()
    if candidate is None:
        raise DomainError(404, "Pair candidate is not on this box's sheet")
    codes = [candidate[k] for k in ("main_code", "accent_code")]
    pieces = reserve_items(conn, codes)
    tags = [pieces[key]["color_tag"] for key in codes]
    if tags != [form.main_tag, form.accent_tag]:
        raise DomainError(409, "Scanned main and accent color tags must match their own paired slots")
    if conn.execute("SELECT 1 FROM bag_buttons WHERE button_code=ANY(%s)", (codes,)).fetchone():
        raise DomainError(409, "An individual button already belongs to a sale packet")
    conn.execute(
        "INSERT INTO sale_bags (code,candidate_id,packed_by) VALUES (%s,%s,%s)",
        (form.code, form.candidate_id, actor),
    )
    with conn.cursor() as cursor:
        cursor.executemany(
            """INSERT INTO bag_buttons (button_code,bag_code,side,confirmed_color_tag)
               VALUES (%s,%s,%s,%s)""",
            [(code, form.code, side, tag) for code, side, tag in zip(codes, ("main", "accent"), tags)],
        )
    return bag(conn, form.code)


def seal(conn, code, actor):
    row = conn.execute(
        "SELECT sealed_by FROM sale_bags WHERE code=%s FOR UPDATE", (code,),
    ).fetchone()
    if row is None:
        raise DomainError(404, "Sale packet not found")
    if row["sealed_by"] is None:
        conn.execute("UPDATE sale_bags SET sealed_by=%s WHERE code=%s", (actor, code))
    return bag(conn, code)
