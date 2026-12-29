import os
import shutil
import uuid
from typing import List

from fastapi import Depends, FastAPI, File, HTTPException, UploadFile, status
from pydantic import BaseModel, Field

from .auth import (
    LoginRequest,
    RegisterRequest,
    TokenResponse,
    UserProfile,
    create_access_token,
    get_current_user,
    hash_password,
    verify_password,
)
from .db import (
    add_message,
    create_account,
    create_chat,
    create_document,
    delete_chat,
    delete_document_for_user,
    get_chat_for_user,
    get_document_for_user,
    get_user_by_email,
    get_user_by_id,
    init_db,
    list_chats_for_user,
    list_documents_for_user,
    list_messages_for_chat,
    rename_chat,
)
from .queue import enqueue_document_processing
from .rag import processor

app = FastAPI(title="AI Doc Assistant")

UPLOAD_DIR = "uploads"
os.makedirs(UPLOAD_DIR, exist_ok=True)
init_db()


class QueryRequest(BaseModel):
    query: str
    document_id: str
    chat_id: str = ""
    history: List[dict] = Field(default_factory=list)


class GrammarRequest(BaseModel):
    text: str


class CreateChatRequest(BaseModel):
    document_id: str
    title: str = "New chat"


class RenameChatRequest(BaseModel):
    title: str


def _user_profile(user: dict) -> UserProfile:
    return UserProfile(
        user_id=user["id"],
        email=user["email"],
        display_name=user.get("display_name") or "",
    )


def _token_response(user: dict) -> TokenResponse:
    return TokenResponse(
        access_token=create_access_token(user["id"]),
        user_id=user["id"],
        email=user["email"],
        display_name=user.get("display_name") or "",
    )


def _require_ready_document(doc: dict):
    doc_status = doc.get("status") or "ready"
    if doc_status == "ready":
        return
    if doc_status == "failed":
        detail = doc.get("error_message") or "Document processing failed."
        raise HTTPException(status_code=409, detail=detail)
    raise HTTPException(
        status_code=409,
        detail="Document is still processing. Please wait until it is ready.",
    )


@app.get("/")
def read_root():
    return {"message": "Backend AI RAG Ready!"}


@app.post("/auth/register", response_model=TokenResponse)
async def register(request: RegisterRequest):
    existing = get_user_by_email(request.email)
    if existing:
        raise HTTPException(status_code=409, detail="An account with this email already exists.")

    user = create_account(
        email=request.email,
        password_hash=hash_password(request.password),
        display_name=request.display_name,
    )
    if not user:
        raise HTTPException(status_code=500, detail="Failed to create account.")
    return _token_response(user)


@app.post("/auth/login", response_model=TokenResponse)
async def login(request: LoginRequest):
    user = get_user_by_email(request.email)
    if not user or not user.get("password_hash"):
        raise HTTPException(status_code=401, detail="Invalid email or password.")
    if not verify_password(request.password, user["password_hash"]):
        raise HTTPException(status_code=401, detail="Invalid email or password.")
    return _token_response(user)


@app.get("/auth/me", response_model=UserProfile)
async def get_me(user_id: str = Depends(get_current_user)):
    user = get_user_by_id(user_id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found.")
    return _user_profile(user)


@app.post("/upload", status_code=status.HTTP_202_ACCEPTED)
async def upload_document(
    file: UploadFile = File(...),
    user_id: str = Depends(get_current_user),
):
    document_id = uuid.uuid4().hex
    user_upload_dir = os.path.join(UPLOAD_DIR, user_id)
    os.makedirs(user_upload_dir, exist_ok=True)

    file_name = os.path.basename(file.filename)
    file_location = os.path.join(user_upload_dir, f"{document_id}_{file_name}")

    try:
        with open(file_location, "wb") as buffer:
            shutil.copyfileobj(file.file, buffer)

        create_document(
            document_id=document_id,
            user_id=user_id,
            filename=file_name,
            storage_path=file_location,
            status="pending",
        )
        enqueue_document_processing(document_id, user_id, file_location)
        return {
            "status": "pending",
            "filename": file_name,
            "document_id": document_id,
        }
    except Exception as e:
        if os.path.exists(file_location):
            os.remove(file_location)
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/chat")
async def chat(request: QueryRequest, user_id: str = Depends(get_current_user)):
    try:
        doc = get_document_for_user(request.document_id, user_id)
        if not doc:
            raise HTTPException(status_code=404, detail="Document not found for this account.")
        _require_ready_document(doc)

        chat_id = request.chat_id.strip()
        if chat_id:
            chat = get_chat_for_user(chat_id=chat_id, user_id=user_id)
            if not chat or chat["document_id"] != request.document_id:
                raise HTTPException(status_code=404, detail="Chat not found for this document.")
        else:
            chat_id = uuid.uuid4().hex
            create_chat(
                chat_id=chat_id,
                user_id=user_id,
                document_id=request.document_id,
                title="New chat",
            )

        add_message(chat_id=chat_id, role="user", content=request.query, sources=[])

        result = processor.ask_question(
            query=request.query,
            user_id=user_id,
            document_id=request.document_id,
            history=request.history,
        )
        add_message(
            chat_id=chat_id,
            role="assistant",
            content=result.get("answer", ""),
            sources=result.get("sources", []),
        )
        result["chat_id"] = chat_id
        return result
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/documents")
async def list_documents(user_id: str = Depends(get_current_user)):
    docs = list_documents_for_user(user_id)
    return {
        "documents": [
            {
                "document_id": doc["id"],
                "filename": doc["filename"],
                "status": doc.get("status") or "ready",
                "error_message": doc.get("error_message"),
            }
            for doc in docs
        ]
    }


@app.get("/documents/{document_id}/status")
async def get_document_status(document_id: str, user_id: str = Depends(get_current_user)):
    doc = get_document_for_user(document_id, user_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found for this account.")
    return {
        "document_id": doc["id"],
        "filename": doc["filename"],
        "status": doc.get("status") or "ready",
        "error_message": doc.get("error_message"),
        "message": doc.get("status_message"),
    }


@app.delete("/documents/{document_id}")
async def delete_document_endpoint(document_id: str, user_id: str = Depends(get_current_user)):
    doc = get_document_for_user(document_id, user_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found for this account.")

    storage_path = doc.get("storage_path")
    if not delete_document_for_user(document_id, user_id):
        raise HTTPException(status_code=404, detail="Document not found for this account.")

    if storage_path and os.path.exists(storage_path):
        os.remove(storage_path)

    processor.delete_document(user_id=user_id, document_id=document_id)
    return {"status": "deleted", "document_id": document_id}


@app.get("/chats")
async def list_chats(document_id: str = "", user_id: str = Depends(get_current_user)):
    chats = list_chats_for_user(user_id, document_id=document_id or None)
    return {"chats": chats}


@app.post("/chats")
async def create_chat_endpoint(request: CreateChatRequest, user_id: str = Depends(get_current_user)):
    doc = get_document_for_user(request.document_id, user_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found for this account.")
    _require_ready_document(doc)

    chat_id = uuid.uuid4().hex
    title = request.title.strip() or "New chat"
    create_chat(chat_id=chat_id, user_id=user_id, document_id=request.document_id, title=title)
    return {"chat_id": chat_id, "title": title, "document_id": request.document_id}


@app.patch("/chats/{chat_id}")
async def rename_chat_endpoint(
    chat_id: str,
    request: RenameChatRequest,
    user_id: str = Depends(get_current_user),
):
    chat = get_chat_for_user(chat_id=chat_id, user_id=user_id)
    if not chat:
        raise HTTPException(status_code=404, detail="Chat not found.")
    title = request.title.strip() or "New chat"
    rename_chat(chat_id=chat_id, user_id=user_id, title=title)
    return {"chat_id": chat_id, "title": title}


@app.delete("/chats/{chat_id}")
async def delete_chat_endpoint(chat_id: str, user_id: str = Depends(get_current_user)):
    chat = get_chat_for_user(chat_id=chat_id, user_id=user_id)
    if not chat:
        raise HTTPException(status_code=404, detail="Chat not found.")
    delete_chat(chat_id=chat_id, user_id=user_id)
    return {"status": "deleted", "chat_id": chat_id}


@app.get("/chats/{chat_id}/messages")
async def get_chat_messages(chat_id: str, user_id: str = Depends(get_current_user)):
    messages = list_messages_for_chat(chat_id=chat_id, user_id=user_id)
    return {"messages": messages}


@app.post("/grammar")
async def grammar_check(request: GrammarRequest, user_id: str = Depends(get_current_user)):
    try:
        analysis = processor.analyze_grammar(request.text)
        return {"analysis": analysis}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
