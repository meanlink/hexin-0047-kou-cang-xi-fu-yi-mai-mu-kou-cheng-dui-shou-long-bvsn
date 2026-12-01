from fastapi.encoders import jsonable_encoder
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field

from core.errors import DomainError
from domain.recalc import ensure_not_pending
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
    # 包号可查留袋、拆袋或先前盖章各自的依据
    row["basis_candidate"] = conn.execute(
        "SELECT * FROM pair_candidates WHERE id=%s", (row["candidate_id"],),
    ).fetchone()
    return row


def decide_unsealed_bags(conn, box_code, new_version, recommendations, decided_by=None):
    """重算落账时裁决未封袋：同对仍在新候选中（仍同群且符合原配对规则）则留袋，其余拆袋还库。"""
    # 调用方已持有盒子行锁；这里先按固定 code 顺序显式锁袋，与装袋/盖章保持同一加锁序，
    # 避免 FOR UPDATE 联接在并发下与其它事务形成锁序环。
    conn.execute(
        """SELECT b.code
             FROM sale_bags b
             JOIN pair_candidates c ON c.id=b.candidate_id
            WHERE c.box_code=%s AND b.sealed_by IS NULL
              AND b.status IN ('active','retained')
            ORDER BY b.code
            FOR UPDATE OF b""",
        (box_code,),
    ).fetchall()
    open_bags = conn.execute(
        """SELECT b.*, c.main_code, c.accent_code
             FROM sale_bags b
             JOIN pair_candidates c ON c.id=b.candidate_id
            WHERE c.box_code=%s AND b.sealed_by IS NULL
              AND b.status IN ('active','retained')
            ORDER BY b.code""",
        (box_code,),
    ).fetchall()
    new_pairs = {(main, accent) for main, accent, _group, _distance in recommendations}
    retained, unpacked = [], []
    for open_bag in open_bags:
        code = open_bag["code"]
        if (open_bag["main_code"], open_bag["accent_code"]) in new_pairs:
            conn.execute(
                """UPDATE sale_bags
                      SET status='retained', sheet_version=%s, decided_at=now(),
                          decided_by=%s, decision_reason='Same pair still recommended after recalculation'
                    WHERE code=%s""",
                (new_version, decided_by, code),
            )
            retained.append(code)
        else:
            # 两颗扣一并还库：释放独占；袋号与原推荐依据保留为拆档
            conn.execute("DELETE FROM bag_buttons WHERE bag_code=%s", (code,))
            conn.execute(
                """UPDATE sale_bags
                      SET status='unpacked', sheet_version=%s, decided_at=now(),
                          decided_by=%s,
                          decision_reason='Pair no longer recommended under corrected measurements'
                    WHERE code=%s""",
                (new_version, decided_by, code),
            )
            unpacked.append(code)
    return retained, unpacked


def pack(conn, box_code, form, actor):
    # 盒子行锁与补测/盖章排队，先落账者决定冻结顺序
    conn.execute("SELECT 1 FROM trim_boxes WHERE code=%s FOR UPDATE", (box_code,)).fetchone()
    ensure_not_pending(conn, box_code)
    candidate = conn.execute(
        "SELECT * FROM pair_candidates WHERE id=%s AND box_code=%s AND active",
        (form.candidate_id, box_code),
    ).fetchone()
    if candidate is None:
        raise DomainError(404, "Pair candidate is not on this box's active sheet")
    codes = [candidate[k] for k in ("main_code", "accent_code")]
    pieces = reserve_items(conn, codes)
    tags = [pieces[key]["color_tag"] for key in codes]
    if tags != [form.main_tag, form.accent_tag]:
        raise DomainError(409, "Scanned main and accent color tags must match their own paired slots")
    if conn.execute("SELECT 1 FROM bag_buttons WHERE button_code=ANY(%s)", (codes,)).fetchone():
        raise DomainError(409, "An individual button already belongs to a sale packet")
    conn.execute(
        """INSERT INTO sale_bags (code,candidate_id,packed_by,sheet_version,basis_candidate)
           VALUES (%s,%s,%s,%s,%s)""",
        (form.code, form.candidate_id, actor, candidate["version"],
         Jsonb(jsonable_encoder(candidate))),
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
        """SELECT b.sealed_by, b.status, c.box_code
             FROM sale_bags b JOIN pair_candidates c ON c.id=b.candidate_id
            WHERE b.code=%s""",
        (code,),
    ).fetchone()
    if row is None:
        raise DomainError(404, "Sale packet not found")
    # 统一加锁顺序：先盒子行后袋行，避免与重算（同样先盒后袋）形成死锁环；
    # 盖章与补测抢同一把盒子行锁，同时提交时以先落账者为准。
    conn.execute("SELECT 1 FROM trim_boxes WHERE code=%s FOR UPDATE", (row["box_code"],)).fetchone()
    ensure_not_pending(conn, row["box_code"])
    if row["status"] == "unpacked":
        raise DomainError(409, "An unpacked packet no longer holds its buttons")
    if row["sealed_by"] is None:
        conn.execute("UPDATE sale_bags SET sealed_by=%s WHERE code=%s", (actor, code))
    return bag(conn, code)
