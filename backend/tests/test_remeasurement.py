"""补测与整盒重算的端到端规则测试。"""
import os
import signal

from tests.conftest import (
    add_buttons,
    auth,
    db_conn,
    find_candidate,
    first_sheet,
    make_bag,
    unique_bag_code,
    unique_box,
    wait_job,
)

# 与演示盒同构：maple/round 组 MA-01/AC-01/AC-02/MA-04，walnut/oval 与 ebony/round 各一对
SPECS = [
    ("MA-01", "main", "maple", "round", 3.9, 24.2),
    ("AC-01", "accent", "maple", "round", 4.0, 24.3),
    ("AC-02", "accent", "maple", "round", 4.1, 24.1),
    ("MA-02", "main", "walnut", "oval", 5.0, 28.0),
    ("AC-03", "accent", "walnut", "oval", 5.2, 28.1),
    ("MA-03", "main", "ebony", "round", 5.4, 30.2),
    ("AC-04", "accent", "ebony", "round", 5.1, 30.2),
    ("MA-04", "main", "maple", "oval", 8.1, 33.2),
]


def prepare(client, tokens):
    box_code = unique_box(client, tokens)
    mapping = add_buttons(client, tokens, box_code, SPECS)
    sheet = first_sheet(client, tokens, box_code)
    assert sheet["version"] == 1
    assert sheet["recalculation"] is None
    return box_code, sheet, mapping


def remeasure(client, tokens, box_code, short, mapping, gap, width):
    return client.post(
        f"/boxes/{box_code}/remeasurements",
        json={"button_code": mapping[short], "gap_mm": gap, "width_mm": width},
        headers=auth(tokens, "operator"),
    )


def freeze_worker():
    os.killpg(int(os.environ["TEST_WORKER_PGID"]), signal.SIGSTOP)


def resume_worker():
    os.killpg(int(os.environ["TEST_WORKER_PGID"]), signal.SIGCONT)


def test_freeze_during_pending_recalculation(client, tokens):
    box_code, sheet, mapping = prepare(client, tokens)
    cand = find_candidate(sheet, "MA-01", "AC-01", mapping)

    resp = remeasure(client, tokens, box_code, "MA-01", mapping, 4.0, 24.2)
    assert resp.status_code == 202, resp.text
    job_id = resp.json()["recalculation"]["id"]

    # 重算落账前，装袋一律被冻结
    blocked = client.post(
        f"/boxes/{box_code}/bags",
        json={"code": unique_bag_code("BAG-FROZEN"), "candidate_id": cand["id"],
              "main_tag": "TAG-XXX", "accent_tag": "TAG-YYY"},
        headers=auth(tokens, "operator"),
    )
    assert blocked.status_code == 409
    assert "frozen" in blocked.json()["detail"]

    job = wait_job(client, tokens, job_id)
    assert job["status"] == "succeeded"
    fresh = client.get(f"/boxes/{box_code}/pairs", headers=auth(tokens, "viewer")).json()
    assert fresh["recalculation"]["status"] == "succeeded"
    assert fresh["version"] == 2


def test_retain_vs_unpack_and_restore_stock(client, tokens):
    box_code, sheet, mapping = prepare(client, tokens)
    keep = make_bag(client, tokens, box_code, "BAG-KEEP",
                    find_candidate(sheet, "MA-02", "AC-03", mapping))
    drop = make_bag(client, tokens, box_code, "BAG-DROP",
                    find_candidate(sheet, "MA-01", "AC-01", mapping))
    # 第三袋装好后立即盖章，封包不应受重算影响
    sealed_bag = make_bag(client, tokens, box_code, "BAG-SEAL",
                          find_candidate(sheet, "MA-03", "AC-04", mapping))
    r = client.post(f"/bags/{sealed_bag['code']}/seal", headers=auth(tokens, "admin"))
    assert r.status_code == 200 and r.json()["sealed_by"] == "admin"

    # 拉大 MA-01 物理距离使其与 AC-01 不再同群 -> drop 拆袋；其余两组不受影响
    resp = remeasure(client, tokens, box_code, "MA-01", mapping, 8.0, 33.0)
    job = wait_job(client, tokens, resp.json()["recalculation"]["id"])
    assert job["status"] == "succeeded", job
    outcome = job["result"]
    assert keep["code"] in outcome["retained_bags"]
    assert drop["code"] in outcome["unpacked_bags"]
    assert sealed_bag["code"] not in outcome["retained_bags"] + outcome["unpacked_bags"]

    kept = client.get(f"/bags/{keep['code']}", headers=auth(tokens, "viewer")).json()
    assert kept["status"] == "retained"
    assert {p["button_code"] for p in kept["pieces"]} == {mapping["MA-02"], mapping["AC-03"]}

    unpacked = client.get(f"/bags/{drop['code']}", headers=auth(tokens, "viewer")).json()
    assert unpacked["status"] == "unpacked"
    assert unpacked["pieces"] == []  # 两颗扣已还库
    assert unpacked["basis_candidate"]["main_code"] == mapping["MA-01"]  # 原推荐依据留档

    sealed_after = client.get(f"/bags/{sealed_bag['code']}", headers=auth(tokens, "viewer")).json()
    assert sealed_after["status"] == "active" and sealed_after["sealed_by"] == "admin"
    assert len(sealed_after["pieces"]) == 2

    # 重算后 MA-01/AC-01 不再被推荐；两颗扣已无袋占用
    sheet2 = client.get(f"/boxes/{box_code}/pairs", headers=auth(tokens, "viewer")).json()
    assert find_candidate(sheet2, "MA-01", "AC-01", mapping) is None
    with db_conn() as conn:
        occupied = conn.execute(
            "SELECT button_code FROM bag_buttons WHERE button_code = ANY(%s)",
            ([mapping["MA-01"], mapping["AC-01"]],),
        ).fetchall()
        assert occupied == []
        still = conn.execute(
            "SELECT count(*) AS n FROM bag_buttons WHERE bag_code=%s", (sealed_bag["code"],),
        ).fetchone()
        assert still["n"] == 2


def test_retained_bag_can_pack_and_seal_after_success(client, tokens):
    box_code, sheet, mapping = prepare(client, tokens)
    stay = make_bag(client, tokens, box_code, "BAG-STAY",
                    find_candidate(sheet, "MA-02", "AC-03", mapping))
    # MA-04 本就不出对，补测它不影响任何现有配对
    resp = remeasure(client, tokens, box_code, "MA-04", mapping, 8.2, 33.1)
    job = wait_job(client, tokens, resp.json()["recalculation"]["id"])
    assert job["status"] == "succeeded"
    assert stay["code"] in job["result"]["retained_bags"]

    # 重算成功后装袋与盖章恢复
    sheet2 = client.get(f"/boxes/{box_code}/pairs", headers=auth(tokens, "viewer")).json()
    make_bag(client, tokens, box_code, "BAG-NEW",
             find_candidate(sheet2, "MA-03", "AC-04", mapping))
    r = client.post(f"/bags/{stay['code']}/seal", headers=auth(tokens, "admin"))
    assert r.status_code == 200
    assert r.json()["status"] == "retained" and r.json()["sealed_by"] == "admin"


def test_multiple_corrections_all_applied_latest_wins(client, tokens):
    box_code, _, mapping = prepare(client, tokens)
    # 同扣连续三笔补测，重算消费全部，且取最后一笔
    job_id = None
    for gap, width in ((5.5, 25.0), (6.0, 26.0), (6.3, 26.4)):
        r = remeasure(client, tokens, box_code, "MA-01", mapping, gap, width)
        assert r.status_code == 202
        job_id = r.json()["recalculation"]["id"]
    job = wait_job(client, tokens, job_id)
    assert job["status"] == "succeeded"
    with db_conn() as conn:
        row = conn.execute(
            "SELECT gap_mm,width_mm FROM wooden_buttons WHERE code=%s", (mapping["MA-01"],),
        ).fetchone()
        assert float(row["gap_mm"]) == 6.3 and float(row["width_mm"]) == 26.4
        entries = conn.execute(
            "SELECT count(*) AS n FROM remeasurements WHERE box_code=%s", (box_code,),
        ).fetchone()
        assert entries["n"] == 3
        version = conn.execute(
            "SELECT version FROM pair_sheets WHERE box_code=%s", (box_code,),
        ).fetchone()
        assert version["version"] == 2


def test_corrections_accepted_while_worker_busy(client, tokens):
    """重算在途仍照收补测：先挂起 worker 制造 pending，再投递第二笔。"""
    box_code, _, mapping = prepare(client, tokens)
    freeze_worker()
    try:
        r1 = remeasure(client, tokens, box_code, "MA-01", mapping, 5.0, 25.0)
        assert r1.status_code == 202
        # pending 期间补测接口仍可接收并再次排队
        r2 = remeasure(client, tokens, box_code, "AC-01", mapping, 4.2, 24.4)
        assert r2.status_code == 202
        assert r2.json()["recalculation"]["id"] != r1.json()["recalculation"]["id"]
        # 冻结期间装袋被拦
        sheet = client.get(f"/boxes/{box_code}/pairs", headers=auth(tokens, "viewer")).json()
        cand = find_candidate(sheet, "MA-03", "AC-04", mapping)
        blocked = client.post(
            f"/boxes/{box_code}/bags",
            json={"code": unique_bag_code("BAG-FROZEN3"), "candidate_id": cand["id"],
                  "main_tag": "TAG-XXX", "accent_tag": "TAG-YYY"},
            headers=auth(tokens, "operator"),
        )
        assert blocked.status_code == 409
    finally:
        resume_worker()

    job = wait_job(client, tokens, r2.json()["recalculation"]["id"])
    assert job["status"] == "succeeded"
    # 旧作业被新作业取代，标记为跳过而非失败
    old_job = wait_job(client, tokens, r1.json()["recalculation"]["id"])
    assert old_job["status"] == "succeeded"
    assert old_job["result"].get("skipped")
    with db_conn() as conn:
        ma = conn.execute("SELECT gap_mm FROM wooden_buttons WHERE code=%s", (mapping["MA-01"],)).fetchone()
        ac = conn.execute("SELECT gap_mm FROM wooden_buttons WHERE code=%s", (mapping["AC-01"],)).fetchone()
        assert float(ma["gap_mm"]) == 5.0 and float(ac["gap_mm"]) == 4.2


def test_failed_recalculation_keeps_old_sheet_and_retry(client, tokens):
    box_code, _, mapping = prepare(client, tokens)
    # 正常补测一次成功，拿到基线版本
    r = remeasure(client, tokens, box_code, "MA-04", mapping, 8.0, 33.0)
    assert wait_job(client, tokens, r.json()["recalculation"]["id"])["status"] == "succeeded"
    sheet_before = client.get(f"/boxes/{box_code}/pairs", headers=auth(tokens, "viewer")).json()
    assert sheet_before["version"] == 2

    # 制造一次真实的 worker 失败：作业指向不存在的盒子
    with db_conn() as conn:
        job = conn.execute(
            "INSERT INTO jobs (kind,payload) VALUES ('recalc_trim_box', %s::jsonb) RETURNING id",
            ('{"box_code": "BX-GHOST-DOES-NOT-EXIST"}',),
        ).fetchone()
    failed = wait_job(client, tokens, job["id"])
    assert failed["status"] == "failed" and failed["error"]

    # 未失败状态下 rerun 被拒
    r = client.post(f"/boxes/{box_code}/recalculation/rerun", headers=auth(tokens, "operator"))
    assert r.status_code == 409

    # 手工把业务盒标记为 failed（模拟一次失败落账），旧候选仍可查且装袋仍冻结
    with db_conn() as conn:
        conn.execute(
            "UPDATE recalculations SET status='failed', last_error='simulated' WHERE box_code=%s",
            (box_code,),
        )
        old_candidates = conn.execute(
            "SELECT count(*) AS n FROM pair_candidates WHERE box_code=%s AND active", (box_code,),
        ).fetchone()
        assert old_candidates["n"] == 4
        conn.execute(
            """INSERT INTO remeasurements (box_code,button_code,gap_mm,width_mm,received_by)
               VALUES (%s,%s,4.0,24.2,'operator')""",
            (box_code, mapping["MA-01"]),
        )
    cand = find_candidate(
        client.get(f"/boxes/{box_code}/pairs", headers=auth(tokens, "viewer")).json(),
        "MA-03", "AC-04", mapping,
    )
    blocked = client.post(
        f"/boxes/{box_code}/bags",
        json={"code": unique_bag_code("BAG-FROZEN2"), "candidate_id": cand["id"],
              "main_tag": "TAG-XXX", "accent_tag": "TAG-YYY"},
        headers=auth(tokens, "operator"),
    )
    assert blocked.status_code == 409

    r = client.post(f"/boxes/{box_code}/recalculation/rerun", headers=auth(tokens, "operator"))
    assert r.status_code == 202, r.text
    job = wait_job(client, tokens, r.json()["id"])
    assert job["status"] == "succeeded", job
    sheet = client.get(f"/boxes/{box_code}/pairs", headers=auth(tokens, "viewer")).json()
    assert sheet["recalculation"]["status"] == "succeeded"
    assert sheet["version"] == 3


def test_pack_query_returns_basis_and_history_versions(client, tokens):
    box_code, sheet, mapping = prepare(client, tokens)
    cand = find_candidate(sheet, "MA-03", "AC-04", mapping)
    bag = make_bag(client, tokens, box_code, "BAG-BASIS", cand)
    assert bag["basis_candidate"]["id"] == cand["id"]
    assert bag["basis_candidate"]["version"] == 1

    r = remeasure(client, tokens, box_code, "MA-04", mapping, 8.0, 33.0)
    wait_job(client, tokens, r.json()["recalculation"]["id"])

    history = client.get(f"/bags/{bag['code']}", headers=auth(tokens, "viewer")).json()
    assert history["status"] == "retained"
    assert history["basis_candidate"]["version"] == 1  # 留档依据不随换版改变
    with db_conn() as conn:
        rows = conn.execute(
            "SELECT version,active,count(*) AS n FROM pair_candidates WHERE box_code=%s GROUP BY 1,2 ORDER BY 1,2",
            (box_code,),
        ).fetchall()
        counts = {(row["version"], row["active"]): row["n"] for row in rows}
        assert counts[(1, False)] >= 4 and counts[(2, True)] >= 4


def test_seal_blocked_while_pending_and_unpacked_seal_rejected(client, tokens):
    box_code, sheet, mapping = prepare(client, tokens)
    wait_bag = make_bag(client, tokens, box_code, "BAG-WAIT",
                        find_candidate(sheet, "MA-01", "AC-01", mapping))
    freeze_worker()
    try:
        r = remeasure(client, tokens, box_code, "MA-01", mapping, 8.0, 33.0)
        seal = client.post(f"/bags/{wait_bag['code']}/seal", headers=auth(tokens, "admin"))
        assert seal.status_code == 409 and "frozen" in seal.json()["detail"]
    finally:
        resume_worker()
    job = wait_job(client, tokens, r.json()["recalculation"]["id"])
    assert wait_bag["code"] in job["result"]["unpacked_bags"]
    again = client.post(f"/bags/{wait_bag['code']}/seal", headers=auth(tokens, "admin"))
    assert again.status_code == 409 and "unpacked" in again.json()["detail"]


def test_permissions_and_validation(client, tokens):
    box_code, _, mapping = prepare(client, tokens)
    # viewer 不能提交补测
    r = client.post(
        f"/boxes/{box_code}/remeasurements",
        json={"button_code": mapping["MA-01"], "gap_mm": 4.0, "width_mm": 24.2},
        headers=auth(tokens, "viewer"),
    )
    assert r.status_code == 403
    # 无凭证 401
    r = client.post(
        f"/boxes/{box_code}/remeasurements",
        json={"button_code": mapping["MA-01"], "gap_mm": 4.0, "width_mm": 24.2},
    )
    assert r.status_code == 401
    # 越界测量被校验拦截
    r = client.post(
        f"/boxes/{box_code}/remeasurements",
        json={"button_code": mapping["MA-01"], "gap_mm": 99.0, "width_mm": 24.2},
        headers=auth(tokens, "operator"),
    )
    assert r.status_code == 422
    # 不存在的扣
    r = client.post(
        f"/boxes/{box_code}/remeasurements",
        json={"button_code": "NO-SUCH-CODE", "gap_mm": 4.0, "width_mm": 24.2},
        headers=auth(tokens, "operator"),
    )
    assert r.status_code in (404, 422)

    # 补测登记可经盒查询接口读到
    r = client.get(f"/boxes/{box_code}/remeasurements", headers=auth(tokens, "viewer"))
    assert r.status_code == 200
    assert r.json()["remeasurements"] == []
