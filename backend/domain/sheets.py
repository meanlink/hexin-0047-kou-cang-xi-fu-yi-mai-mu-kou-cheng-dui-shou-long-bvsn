from hashlib import sha256
import json

from core.errors import DomainError
from domain.catalog import box
from domain.clustering import pairs
from domain.stock import contents


def report(conn, code):
    row = conn.execute("SELECT * FROM pair_sheets WHERE box_code=%s", (code,)).fetchone()
    if row is None:
        raise DomainError(404, "Box has no completed pair sheet")
    row["pairs"] = conn.execute(
        "SELECT * FROM pair_candidates WHERE box_code=%s ORDER BY group_no,main_code,accent_code", (code,),
    ).fetchall()
    return row


def generate(conn, code):
    box(conn, code, lock=True)
    if conn.execute("SELECT 1 FROM pair_sheets WHERE box_code=%s", (code,)).fetchone():
        return report(conn, code)
    inventory = contents(conn, code)
    if len(inventory) < 4 or len({item["side"] for item in inventory}) < 2:
        raise DomainError(409, "Pairing requires four measured buttons spanning both display roles")
    group_count, recommendations = pairs(inventory)
    digest = sha256(json.dumps(inventory, sort_keys=True, default=str).encode()).hexdigest()
    conn.execute(
        """INSERT INTO pair_sheets (box_code,inventory_digest,cluster_count,button_count)
           VALUES (%s,%s,%s,%s)""", (code, digest, group_count, len(inventory)),
    )
    with conn.cursor() as cursor:
        cursor.executemany(
            """INSERT INTO pair_candidates (box_code,main_code,accent_code,group_no,distance)
               VALUES (%s,%s,%s,%s,%s)""", [(code, *row) for row in recommendations],
        )
    return report(conn, code)
