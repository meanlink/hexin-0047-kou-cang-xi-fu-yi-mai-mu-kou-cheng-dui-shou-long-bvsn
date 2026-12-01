"""整盒重算的共享状态：补测冻结、排队、失败落账。"""
from core.jobs import enqueue
from core.errors import DomainError

RECALC_JOB = "recalc_trim_box"
FROZEN_DETAIL = "Box packing and sealing are frozen until the recalculation finishes"


def ensure_not_pending(conn, box_code):
    state = conn.execute(
        "SELECT status FROM recalculations WHERE box_code=%s", (box_code,),
    ).fetchone()
    if state is not None and state["status"] == "pending":
        raise DomainError(409, FROZEN_DETAIL)


def recalc_state(conn, box_code):
    return conn.execute(
        "SELECT box_code,status,job_id,queued_by,last_error,created_at,updated_at "
        "FROM recalculations WHERE box_code=%s", (box_code,),
    ).fetchone()


def queue_recalculation(conn, box_code, actor):
    job = enqueue(conn, RECALC_JOB, {"box_code": box_code})
    conn.execute(
        """INSERT INTO recalculations (box_code,status,job_id,queued_by,last_error,updated_at)
           VALUES (%s,'pending',%s,%s,NULL,now())
           ON CONFLICT (box_code) DO UPDATE SET
               status='pending', job_id=EXCLUDED.job_id, queued_by=EXCLUDED.queued_by,
               last_error=NULL, updated_at=now()""",
        (box_code, job["id"], actor),
    )
    return job


def latest_corrections(conn, box_code):
    """同扣多笔补测以最后接收的一笔为准，候选因此包含全部已收更正。"""
    rows = conn.execute(
        """SELECT DISTINCT ON (button_code) button_code, gap_mm, width_mm
           FROM remeasurements WHERE box_code=%s ORDER BY button_code, id DESC""",
        (box_code,),
    ).fetchall()
    return {row["button_code"]: (row["gap_mm"], row["width_mm"]) for row in rows}


def mark_failure(conn, job, detail):
    """Worker 落账失败状态：重算失败后旧候选继续可用，装袋仍保持冻结直到重试成功。"""
    if job["kind"] == RECALC_JOB:
        conn.execute(
            """UPDATE recalculations SET status='failed', last_error=%s, updated_at=now()
               WHERE box_code=%s AND status='pending'""",
            (detail, job["payload"].get("box_code")),
        )
