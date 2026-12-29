import os

from .db import init_db, update_document_status
from .rag import DocumentProcessor

_processor = None


def _get_processor() -> DocumentProcessor:
    global _processor
    if _processor is None:
        init_db()
        _processor = DocumentProcessor()
    return _processor


def process_document_task(document_id: str, user_id: str, file_path: str) -> str:
    update_document_status(document_id, user_id, "processing")
    try:
        message = _get_processor().process_document(
            file_path=file_path,
            user_id=user_id,
            document_id=document_id,
        )
        update_document_status(document_id, user_id, "ready", status_message=message)
        return message
    except Exception as exc:
        update_document_status(document_id, user_id, "failed", error_message=str(exc))
        if os.path.exists(file_path):
            pass
        raise
