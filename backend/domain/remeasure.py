"""义卖前补测：接收更正测量并以整盒实测重新分群。"""
from decimal import Decimal
from hashlib import sha256
import json

from pydantic import BaseModel, ConfigDict, Field

from core.errors import DomainError
from domain.bags import decide_unsealed_bags
from domain.catalog import box
from domain.clustering import pairs
from domain.recalc import (
    latest_corrections,
    queue_recalculation,
    recalc_state,
)
from domain.sheets import report
from domain.stock import contents


class RemeasureForm(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    button_code: str = Field(pattern=r"^[A-Z][A-Z0-9-]{2,24}$")
    gap_mm: Decimal = Field(ge=2, le=12, decimal_places=2)
    width_mm: Decimal = Field(ge=10, le=45, decimal_places=2)


def receive(conn, box_code, form, actor):
    box(conn, box_code, lock=True)
    if conn.execute(
        "SELECT 1 FROM pair_sheets WHERE box_code=%s", (box_code,),
    ).fetchone() is None:
        raise DomainError(409, "Complete the first pairing sheet before correcting measurements")
    button = conn.execute(
        "SELECT code FROM wooden_buttons WHERE box_code=%s AND code=%s FOR UPDATE",
        (box_code, form.button_code),
    ).fetchone()
    if button is None:
        raise DomainError(404, "Button is not registered in this box")
    record = conn.execute(
        """INSERT INTO remeasurements (box_code,button_code,gap_mm,width_mm,received_by)
           VALUES (%s,%s,%s,%s,%s) RETURNING *""",
        (box_code, form.button_code, form.gap_mm, form.width_mm, actor),
    ).fetchone()
    # 收下补测即暂停该盒装袋和盖章：无论是否已有重算在途，都以最新一笔重新排队。
    record["recalculation"] = queue_recalculation(conn, box_code, actor)
    return record


def list_entries(conn, box_code):
    box(conn, box_code)
    return conn.execute(
        "SELECT * FROM remeasurements WHERE box_code=%s ORDER BY id", (box_code,),
    ).fetchall()


def rerun(conn, box_code, actor):
    box(conn, box_code, lock=True)
    state = recalc_state(conn, box_code)
    if state is None or state["status"] != "failed":
        raise DomainError(409, "Only a failed recalculation can be retried")
    if conn.execute(
        "SELECT 1 FROM remeasurements WHERE box_code=%s LIMIT 1", (box_code,),
    ).fetchone() is None:
        raise DomainError(409, "No corrected measurement is queued for this box")
    return queue_recalculation(conn, box_code, actor)


def recalculate(conn, box_code, job_id=None):
    box(conn, box_code, lock=True)
    state = conn.execute(
        "SELECT * FROM recalculations WHERE box_code=%s FOR UPDATE", (box_code,),
    ).fetchone()
    if state is None or state["status"] != "pending":
        raise DomainError(409, "Box has no pending recalculation")
    # 在途期间又收到补测会换发新作业：陈旧作业跳过，由最新作业统一消费全部更正
    if job_id is not None and state["job_id"] != job_id:
        return {"box_code": box_code, "skipped": "superseded by a newer remeasurement job"}
    sheet = conn.execute(
        "SELECT * FROM pair_sheets WHERE box_code=%s", (box_code,),
    ).fetchone()
    if sheet is None:
        raise DomainError(409, "Box has no completed pair sheet")

    corrections = latest_corrections(conn, box_code)
    with conn.cursor() as cursor:
        cursor.executemany(
            "UPDATE wooden_buttons SET gap_mm=%s, width_mm=%s WHERE box_code=%s AND code=%s",
            [(gap, width, box_code, code) for code, (gap, width) in corrections.items()],
        )

    inventory = contents(conn, box_code)
    group_count, recommendations = pairs(inventory)
    new_version = sheet["version"] + 1
    # 旧候选不删除：连同封包身份一起留档，新候选另起版本。
    conn.execute("UPDATE pair_candidates SET active=false WHERE box_code=%s", (box_code,))
    with conn.cursor() as cursor:
        cursor.executemany(
            """INSERT INTO pair_candidates
                   (box_code,main_code,accent_code,group_no,distance,version,active)
               VALUES (%s,%s,%s,%s,%s,%s,true)""",
            [(box_code, *row, new_version) for row in recommendations],
        )

    retained, unpacked = decide_unsealed_bags(
        conn, box_code, new_version, recommendations, state["queued_by"],
    )

    digest = sha256(
        json.dumps(inventory, sort_keys=True,
                   default=lambda o: str(o) if isinstance(o, Decimal) else o).encode()
    ).hexdigest()
    conn.execute(
        """UPDATE pair_sheets
              SET inventory_digest=%s, cluster_count=%s, button_count=%s,
                  version=%s, recalculated_at=now()
            WHERE box_code=%s""",
        (digest, group_count, len(inventory), new_version, box_code),
    )
    conn.execute(
        "UPDATE recalculations SET status='succeeded', last_error=NULL, updated_at=now() WHERE box_code=%s",
        (box_code,),
    )
    outcome = report(conn, box_code)
    outcome["retained_bags"] = retained
    outcome["unpacked_bags"] = unpacked
    return outcome
