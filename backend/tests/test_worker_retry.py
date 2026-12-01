"""worker 死锁自动重试逻辑的单元测试（不依赖真实数据库连接）。"""
from unittest.mock import MagicMock, patch

import psycopg
import pytest

from core import queue_worker


class FakeTx:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def make_conn():
    conn = MagicMock()
    conn.transaction.return_value = FakeTx()
    return conn


def test_deadlock_then_success(monkeypatch):
    job = {"id": 7, "kind": "recalc_trim_box", "payload": {"box_code": "BX-1"}}
    conn = make_conn()
    # 取作业
    monkeypatch.setattr(queue_worker, "_claim_job", lambda c: job)

    calls = {"n": 0}

    def fake_run(c, kind, payload, j):
        calls["n"] += 1
        if calls["n"] == 1:
            raise psycopg.errors.DeadlockDetected("deadlock")
        return {"box_code": "BX-1", "version": 2}

    monkeypatch.setattr(queue_worker, "run", fake_run)
    monkeypatch.setattr(queue_worker.time, "sleep", lambda _s: None)

    # perform_one 内部用 transaction() 上下文管理器包裹连接
    with patch.object(queue_worker, "transaction") as tr:
        tr.return_value.__enter__.return_value = conn
        tr.return_value.__exit__.return_value = False
        assert queue_worker.perform_one() is True

    assert calls["n"] == 2  # 首次死锁、重试成功
    # 成功路径写回 succeeded，从未落 failed
    update_sqls = [call.args[0] for call in conn.execute.call_args_list]
    assert any("status='succeeded'" in q for q in update_sqls)
    assert not any("status='failed'" in q for q in update_sqls)


def test_repeated_deadlock_marks_failed(monkeypatch):
    job = {"id": 8, "kind": "recalc_trim_box", "payload": {"box_code": "BX-2"}}
    conn = make_conn()
    monkeypatch.setattr(queue_worker, "_claim_job", lambda c: job)

    def always_deadlock(c, kind, payload, j):
        raise psycopg.errors.DeadlockDetected("deadlock")

    monkeypatch.setattr(queue_worker, "run", always_deadlock)
    monkeypatch.setattr(queue_worker.time, "sleep", lambda _s: None)

    calls = {"n": 0}
    def counting(c, kind, payload, j):
        calls["n"] += 1
        return always_deadlock(c, kind, payload, j)
    monkeypatch.setattr(queue_worker, "run", counting)

    with patch.object(queue_worker, "transaction") as tr:
        tr.return_value.__enter__.return_value = conn
        tr.return_value.__exit__.return_value = False
        assert queue_worker.perform_one() is True

    # run 被调用 1 + DEADLOCK_RETRIES 次后才放弃
    assert calls["n"] == 1 + queue_worker.DEADLOCK_RETRIES
    failed_calls = [
        call for call in conn.execute.call_args_list
        if "status='failed'" in call.args[0]
    ]
    assert failed_calls and "deadlocked" in failed_calls[0].args[1][0]


def test_domain_error_marks_failed_without_retry(monkeypatch):
    from core.errors import DomainError
    job = {"id": 9, "kind": "recalc_trim_box", "payload": {"box_code": "BX-3"}}
    conn = make_conn()
    monkeypatch.setattr(queue_worker, "_claim_job", lambda c: job)

    calls = {"n": 0}

    def domain_fail(c, kind, payload, j):
        calls["n"] += 1
        raise DomainError(409, "Box has no pending recalculation")

    monkeypatch.setattr(queue_worker, "run", domain_fail)
    with patch.object(queue_worker, "transaction") as tr:
        tr.return_value.__enter__.return_value = conn
        tr.return_value.__exit__.return_value = False
        queue_worker.perform_one()

    assert calls["n"] == 1  # 业务错误不重试
    update_sqls = [call.args[0] for call in conn.execute.call_args_list]
    assert any("status='failed'" in q for q in update_sqls)
