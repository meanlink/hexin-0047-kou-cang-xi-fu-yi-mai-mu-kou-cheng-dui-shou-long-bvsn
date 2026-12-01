from pydantic import BaseModel, ConfigDict, Field
from core.errors import DomainError


class BoxForm(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    code: str = Field(pattern=r"^[A-Z][A-Z0-9-]{2,23}$")
    sale_table: str = Field(min_length=3, max_length=60)


def box(conn, code, lock=False):
    sql = "SELECT * FROM trim_boxes WHERE code=%s"
    row = conn.execute(sql + (" FOR UPDATE" if lock else ""), (code,)).fetchone()
    if row is None:
        raise DomainError(404, "Costume trim box not found")
    return row


def register(conn, form):
    return conn.execute(
        "INSERT INTO trim_boxes (code,sale_table) VALUES (%(code)s,%(sale_table)s) RETURNING *",
        form.model_dump(),
    ).fetchone()
