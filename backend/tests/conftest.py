import os
import signal
import subprocess
import sys
import time
import uuid

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.rows import dict_row


def _wait_redis_worker(up=True, timeout=10):
    import redis
    cache = redis.Redis.from_url(os.environ["REDIS_URL"], socket_connect_timeout=2)
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            if cache.ping():
                return
        except Exception:
            pass
        time.sleep(0.2)
    raise RuntimeError("redis stub unreachable")


@pytest.fixture(scope="session")
def worker():
    """会话内自带 worker，独立进程组，测试可 STOP/CONT 制造 pending 窗口。"""
    _wait_redis_worker()
    proc = subprocess.Popen(
        [sys.executable, "-m", "core.queue_worker"],
        cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        env=dict(os.environ),
        stdout=open("/home/node/harness/test-worker.log", "ab"),
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )
    os.environ["TEST_WORKER_PGID"] = str(proc.pid)
    # 等心跳起来
    import redis
    cache = redis.Redis.from_url(os.environ["REDIS_URL"])
    deadline = time.time() + 10
    while time.time() < deadline:
        if cache.exists(os.environ["PROJECT_ID"] + ":worker:heartbeat"):
            break
        time.sleep(0.2)
    yield proc
    os.killpg(proc.pid, signal.SIGTERM)
    proc.wait(timeout=10)


@pytest.fixture(scope="session")
def client(worker):
    os.environ.setdefault("SEED_DEMO", "false")
    from main import app  # 启动期执行迁移
    with TestClient(app) as c:
        yield c


@pytest.fixture(scope="session")
def tokens(client):
    def login(role):
        resp = client.post("/auth/login", json={"username": role, "password": f"{role}-hexin-demo"})
        assert resp.status_code == 200, resp.text
        return "Bearer " + resp.json()["access_token"]

    return {role: login(role) for role in ("admin", "operator", "viewer")}


def auth(tokens, role):
    return {"Authorization": tokens[role]}


def wait_job(client, tokens, job_id, timeout_s=20):
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        resp = client.get(f"/jobs/{job_id}", headers=auth(tokens, "viewer"))
        body = resp.json()
        if body["status"] in ("succeeded", "failed"):
            return body
        time.sleep(0.1)
    raise TimeoutError(job_id)


def unique_box(client, tokens):
    code = "BX-" + uuid.uuid4().hex[:10].upper()
    resp = client.post("/boxes", json={"code": code, "sale_table": "Remeasure test table"},
                       headers=auth(tokens, "admin"))
    assert resp.status_code == 201, resp.text
    return code


def add_buttons(client, tokens, box_code, specs):
    """specs: list of (short_code, side, shade, contour, gap, width)；
    实物代码与色签均加每盒唯一后缀，返回 short_code -> 实际代码 映射。"""
    suffix = uuid.uuid4().hex[:8].upper()
    mapping = {}
    for i, (short, side, shade, contour, gap, width) in enumerate(specs):
        code = f"{short}-{suffix}"
        mapping[short] = code
        tag = f"TG-{suffix}-{i}"
        resp = client.post(
            f"/boxes/{box_code}/buttons",
            json={"code": code, "color_tag": tag, "side": side, "shade": shade,
                  "contour": contour, "gap_mm": gap, "width_mm": width},
            headers=auth(tokens, "operator"),
        )
        assert resp.status_code == 201, resp.text
    return mapping


def remap_candidate(candidate, mapping):
    """把候选里的实物代码换回测试用的短名视图。"""
    return {
        **candidate,
        "main_code": next(short for short, code in mapping.items() if code == candidate["main_code"]),
        "accent_code": next(short for short, code in mapping.items() if code == candidate["accent_code"]),
        "_real_candidate": candidate,
    }


def first_sheet(client, tokens, box_code):
    resp = client.post(f"/boxes/{box_code}/pairs", headers=auth(tokens, "operator"))
    assert resp.status_code == 202, resp.text
    job = wait_job(client, tokens, resp.json()["id"])
    assert job["status"] == "succeeded", job
    resp = client.get(f"/boxes/{box_code}/pairs", headers=auth(tokens, "viewer"))
    assert resp.status_code == 200
    return resp.json()


def find_candidate(sheet, main_code, accent_code, mapping=None):
    def real(name):
        return mapping[name] if mapping else name
    for pair in sheet["pairs"]:
        if pair["main_code"] == real(main_code) and pair["accent_code"] == real(accent_code):
            return pair
    return None


def unique_bag_code(prefix="BAG"):
    return f"{prefix}-{uuid.uuid4().hex[:10].upper()}"


def make_bag(client, tokens, box_code, bag_prefix, candidate):
    bag_code = unique_bag_code(bag_prefix)
    buttons = client.get(f"/boxes/{box_code}/buttons", headers=auth(tokens, "viewer")).json()["buttons"]
    tags = {b["code"]: b["color_tag"] for b in buttons}
    resp = client.post(
        f"/boxes/{box_code}/bags",
        json={"code": bag_code, "candidate_id": candidate["id"],
              "main_tag": tags[candidate["main_code"]],
              "accent_tag": tags[candidate["accent_code"]]},
        headers=auth(tokens, "operator"),
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def db_conn():
    return psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row)
