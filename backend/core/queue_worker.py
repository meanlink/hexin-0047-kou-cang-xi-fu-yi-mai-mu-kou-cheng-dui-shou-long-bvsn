import logging
import signal
import threading
import time

import psycopg
from psycopg.types.json import Jsonb

from core.db import transaction
from core.errors import DomainError
from core.readiness import heartbeat
from domain.tasks import run

log = logging.getLogger(__name__)
stop = threading.Event()
DEADLOCK_RETRIES = 2


def publish_heartbeat():
    while not stop.is_set():
        try:
            heartbeat()
        except Exception:
            log.exception("Cannot update heartbeat")
        stop.wait(3)


def _claim_job(conn):
    return conn.execute(
        "SELECT id, kind, payload FROM jobs WHERE status='queued' "
        "ORDER BY id LIMIT 1 FOR UPDATE SKIP LOCKED"
    ).fetchone()


def _mark_failed(conn, job, detail):
    """重算作业失败也要在同一事务内落账，盒子保持冻结、旧候选继续可查。"""
    from domain.recalc import mark_failure
    mark_failure(conn, job, detail)
    conn.execute(
        "UPDATE jobs SET status='failed', error=%s, completed_at=now() WHERE id=%s",
        (detail, job["id"]),
    )


def _execute_job(conn, job):
    with conn.transaction():
        result = Jsonb(run(conn, job["kind"], job["payload"], job))
        conn.execute(
            "UPDATE jobs SET status='succeeded', result=%s, completed_at=now() WHERE id=%s",
            (result, job["id"]),
        )


def perform_one() -> bool:
    with transaction() as conn:
        job = _claim_job(conn)
        if job is None:
            return False
        attempt = 0
        while True:
            try:
                _execute_job(conn, job)
                break
            except DomainError as exc:
                with conn.transaction():
                    _mark_failed(conn, job, exc.detail)
                break
            except psycopg.errors.DeadlockDetected:
                # 死锁是可安全重试的瞬时锁冲突；重算幂等，用新事务重放即可
                if attempt >= DEADLOCK_RETRIES:
                    log.exception("Job %s deadlocked after retries", job["id"])
                    with conn.transaction():
                        _mark_failed(conn, job, "Recalculation deadlocked; please retry")
                    break
                attempt += 1
                log.warning("Job %s deadlocked, retry %s/%s", job["id"], attempt, DEADLOCK_RETRIES)
                time.sleep(0.2 * attempt)
            except Exception:
                log.exception("Job %s failed", job["id"])
                with conn.transaction():
                    _mark_failed(conn, job, "Internal calculation error")
                break
        return True


def main():
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    logging.basicConfig(level=logging.INFO)
    with transaction() as conn:
        conn.execute("SELECT 1 FROM jobs LIMIT 1")
    threading.Thread(target=publish_heartbeat, daemon=True).start()
    while not stop.is_set():
        try:
            if not perform_one():
                stop.wait(0.25)
        except Exception:
            log.exception("Worker could not transact")
            time.sleep(1)


if __name__ == "__main__":
    main()
