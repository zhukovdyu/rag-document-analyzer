import os
import threading
from typing import Callable

REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")
QUEUE_NAME = "documents"
JOB_TIMEOUT = os.getenv("DOCUMENT_JOB_TIMEOUT", "30m")


def _run_in_thread(task: Callable, *args) -> None:
    thread = threading.Thread(target=task, args=args, daemon=True)
    thread.start()


def enqueue_document_processing(document_id: str, user_id: str, file_path: str) -> None:
    from .tasks import process_document_task

    try:
        from redis import Redis
        from rq import Queue

        redis_conn = Redis.from_url(REDIS_URL)
        redis_conn.ping()
        queue = Queue(QUEUE_NAME, connection=redis_conn)
        queue.enqueue(
            process_document_task,
            document_id,
            user_id,
            file_path,
            job_timeout=JOB_TIMEOUT,
            failure_ttl=86400,
        )
    except Exception:
        _run_in_thread(process_document_task, document_id, user_id, file_path)
