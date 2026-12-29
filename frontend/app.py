import streamlit as st
import requests
import os
import time

st.set_page_config(page_title="AI Doc Assistant", layout="wide", page_icon="🤖")

API_URL = os.getenv("API_URL", "http://127.0.0.1:8000")

if "access_token" not in st.session_state:
    st.session_state.access_token = None

if "user" not in st.session_state:
    st.session_state.user = None

if "messages" not in st.session_state:
    st.session_state.messages = []

if "current_document_id" not in st.session_state:
    st.session_state.current_document_id = None

if "documents" not in st.session_state:
    st.session_state.documents = []

if "current_chat_id" not in st.session_state:
    st.session_state.current_chat_id = None

if "chats" not in st.session_state:
    st.session_state.chats = []


def auth_headers():
    return {"Authorization": f"Bearer {st.session_state.access_token}"}


def clear_user_data():
    st.session_state.messages = []
    st.session_state.current_document_id = None
    st.session_state.documents = []
    st.session_state.current_chat_id = None
    st.session_state.chats = []


def format_api_error(res):
    try:
        detail = res.json().get("detail", res.text)
        if isinstance(detail, list):
            return "; ".join(str(item.get("msg", item)) for item in detail)
        return str(detail)
    except Exception:
        return res.text or "Request failed."


def handle_auth_response(res):
    if res.status_code not in (200, 201):
        return format_api_error(res)
    data = res.json()
    st.session_state.access_token = data["access_token"]
    st.session_state.user = {
        "user_id": data["user_id"],
        "email": data["email"],
        "display_name": data.get("display_name", ""),
    }
    clear_user_data()
    return None


def fetch_documents():
    try:
        res = requests.get(f"{API_URL}/documents", headers=auth_headers())
        if res.status_code == 401:
            st.session_state.access_token = None
            st.session_state.user = None
            return
        if res.status_code == 200:
            st.session_state.documents = res.json().get("documents", [])
    except Exception:
        return


def fetch_chat_messages(chat_id: str):
    try:
        res = requests.get(f"{API_URL}/chats/{chat_id}/messages", headers=auth_headers())
        if res.status_code == 200:
            rows = res.json().get("messages", [])
            st.session_state.messages = [
                {
                    "role": r["role"],
                    "content": r["content"],
                    "sources": r.get("sources", []),
                }
                for r in rows
            ]
    except Exception:
        return


def fetch_chats(document_id: str):
    try:
        res = requests.get(
            f"{API_URL}/chats",
            params={"document_id": document_id},
            headers=auth_headers(),
        )
        if res.status_code == 200:
            st.session_state.chats = res.json().get("chats", [])
    except Exception:
        return


def format_document_label(doc: dict) -> str:
    filename = doc["filename"]
    doc_status = doc.get("status") or "ready"
    if doc_status == "ready":
        return filename
    if doc_status == "failed":
        return f"{filename} (failed)"
    return f"{filename} ({doc_status})"


def wait_for_document_processing(document_id: str, timeout_seconds: int = 900):
    started = time.time()
    while time.time() - started < timeout_seconds:
        res = requests.get(
            f"{API_URL}/documents/{document_id}/status",
            headers=auth_headers(),
            timeout=30,
        )
        if res.status_code != 200:
            return False, format_api_error(res)
        payload = res.json()
        doc_status = payload.get("status")
        if doc_status == "ready":
            return True, payload.get("message") or "Document ready."
        if doc_status == "failed":
            return False, payload.get("error_message") or "Document processing failed."
        time.sleep(2)
    return False, "Document processing timed out."


def current_document_is_ready() -> bool:
    if not st.session_state.current_document_id:
        return False
    for doc in st.session_state.documents:
        if doc["document_id"] == st.session_state.current_document_id:
            return (doc.get("status") or "ready") == "ready"
    return False


AUTH_FIELD_CHARS = 25

AUTH_FIELD_CSS = f"""
<style>
    form[data-testid="stForm"] [data-testid="stTextInput"] {{
        width: {AUTH_FIELD_CHARS}ch !important;
        max-width: {AUTH_FIELD_CHARS}ch !important;
        flex: 0 0 {AUTH_FIELD_CHARS}ch !important;
    }}
    form[data-testid="stForm"] [data-testid="stTextInput"] > div,
    form[data-testid="stForm"] [data-testid="stTextInput"] > div > div,
    form[data-testid="stForm"] [data-testid="stTextInput"] > div > div > div {{
        width: {AUTH_FIELD_CHARS}ch !important;
        max-width: {AUTH_FIELD_CHARS}ch !important;
    }}
    form[data-testid="stForm"] [data-testid="stTextInput"] input {{
        width: {AUTH_FIELD_CHARS}ch !important;
        max-width: {AUTH_FIELD_CHARS}ch !important;
        min-width: {AUTH_FIELD_CHARS}ch !important;
        box-sizing: border-box;
    }}
    form[data-testid="stForm"] [data-testid="stFormSubmitButton"] {{
        width: {AUTH_FIELD_CHARS}ch !important;
        max-width: {AUTH_FIELD_CHARS}ch !important;
    }}
    form[data-testid="stForm"] [data-testid="stFormSubmitButton"] button {{
        width: {AUTH_FIELD_CHARS}ch !important;
        max-width: {AUTH_FIELD_CHARS}ch !important;
    }}
</style>
"""


def _auth_text_input(label: str, key: str, **kwargs):
    return st.text_input(label, key=key, max_chars=AUTH_FIELD_CHARS, **kwargs)


def render_auth_screen():
    st.title("🤖 AI Document Assistant")
    st.caption("Create an account or sign in to upload documents and chat.")

    tab_register, tab_login = st.tabs(["Create account", "Sign in"])

    with tab_register:
        _, form_col, _ = st.columns([1, 2, 1])
        with form_col:
            st.markdown(AUTH_FIELD_CSS, unsafe_allow_html=True)
            with st.form("register_form"):
                reg_email = _auth_text_input("Email", key="reg_email")
                reg_name = _auth_text_input("Display name (optional)", key="reg_name")
                reg_password = _auth_text_input("Password", type="password", key="reg_password")
                reg_password2 = _auth_text_input(
                    "Confirm password", type="password", key="reg_password2"
                )
                submitted = st.form_submit_button("Create account", type="primary")
            if submitted:
                if not reg_email or not reg_password:
                    st.error("Email and password are required.")
                elif reg_password != reg_password2:
                    st.error("Passwords do not match.")
                elif len(reg_password) < 8:
                    st.error("Password must be at least 8 characters.")
                else:
                    try:
                        res = requests.post(
                            f"{API_URL}/auth/register",
                            json={
                                "email": reg_email,
                                "password": reg_password,
                                "display_name": reg_name,
                            },
                        )
                        err = handle_auth_response(res)
                        if err:
                            st.error(err)
                        else:
                            st.rerun()
                    except Exception as e:
                        st.error(f"Connection error: {e}")

    with tab_login:
        _, form_col, _ = st.columns([1, 2, 1])
        with form_col:
            st.markdown(AUTH_FIELD_CSS, unsafe_allow_html=True)
            with st.form("login_form"):
                login_email = _auth_text_input("Email", key="login_email")
                login_password = _auth_text_input("Password", type="password", key="login_password")
                submitted = st.form_submit_button("Sign in", type="primary")
            if submitted:
                if not login_email or not login_password:
                    st.error("Email and password are required.")
                else:
                    try:
                        res = requests.post(
                            f"{API_URL}/auth/login",
                            json={"email": login_email, "password": login_password},
                        )
                        err = handle_auth_response(res)
                        if err:
                            st.error(err)
                        else:
                            st.rerun()
                    except Exception as e:
                        st.error(f"Connection error: {e}")


if not st.session_state.access_token or not st.session_state.user:
    render_auth_screen()
    st.stop()

st.markdown(
    """
<style>
    .stChatMessage {
        padding: 1rem;
        border-radius: 0.5rem;
        margin-bottom: 1rem;
    }
</style>
""",
    unsafe_allow_html=True,
)

st.title("🤖 AI Document Assistant")
display = st.session_state.user.get("display_name") or st.session_state.user["email"]
st.caption(f"Signed in as **{display}** · Powered by RAG + DeepSeek + Local Embeddings")

with st.sidebar:
    if st.button("Sign out"):
        st.session_state.access_token = None
        st.session_state.user = None
        clear_user_data()
        st.rerun()

    st.header("📂 Upload Document")
    uploaded_file = st.file_uploader("Upload PDF / DOCX / TXT", type=["pdf", "docx", "txt"])
    fetch_documents()

    if st.session_state.documents:
        labels = {d["document_id"]: format_document_label(d) for d in st.session_state.documents}
        selected_doc = st.selectbox(
            "Select document",
            options=list(labels.keys()),
            format_func=lambda d_id: labels[d_id],
            index=0
            if st.session_state.current_document_id is None
            else list(labels.keys()).index(st.session_state.current_document_id)
            if st.session_state.current_document_id in labels
            else 0,
        )

        if selected_doc != st.session_state.current_document_id:
            st.session_state.current_document_id = selected_doc
            st.session_state.current_chat_id = None
            st.session_state.messages = []
            fetch_chats(selected_doc)

        if st.session_state.current_document_id and st.button("Delete Document"):
            res = requests.delete(
                f"{API_URL}/documents/{st.session_state.current_document_id}",
                headers=auth_headers(),
            )
            if res.status_code == 200:
                st.session_state.current_document_id = None
                st.session_state.current_chat_id = None
                st.session_state.messages = []
                st.session_state.chats = []
                fetch_documents()
                st.rerun()
            else:
                st.error(format_api_error(res))

    if st.session_state.current_document_id:
        if not st.session_state.chats:
            fetch_chats(st.session_state.current_document_id)

        if st.session_state.chats:
            chat_labels = {c["id"]: c.get("title", "New chat") for c in st.session_state.chats}
            selected_chat = st.selectbox(
                "Select chat",
                options=list(chat_labels.keys()),
                format_func=lambda c_id: chat_labels[c_id],
                index=0
                if st.session_state.current_chat_id is None
                else list(chat_labels.keys()).index(st.session_state.current_chat_id)
                if st.session_state.current_chat_id in chat_labels
                else 0,
            )
            if selected_chat != st.session_state.current_chat_id:
                st.session_state.current_chat_id = selected_chat
                fetch_chat_messages(selected_chat)

            chat_id = st.session_state.current_chat_id
            with st.form(key=f"rename_chat_{chat_id}"):
                new_title = st.text_input(
                    "Rename current chat",
                    value=chat_labels.get(chat_id, "New chat"),
                )
                if st.form_submit_button("Rename Chat"):
                    title = (new_title or "").strip() or "New chat"
                    res = requests.patch(
                        f"{API_URL}/chats/{chat_id}",
                        json={"title": title},
                        headers=auth_headers(),
                    )
                    if res.status_code == 200:
                        fetch_chats(st.session_state.current_document_id)
                        st.rerun()
                    else:
                        st.error(format_api_error(res))

            if st.button("Delete Chat"):
                requests.delete(
                    f"{API_URL}/chats/{st.session_state.current_chat_id}",
                    headers=auth_headers(),
                )
                st.session_state.current_chat_id = None
                st.session_state.messages = []
                fetch_chats(st.session_state.current_document_id)
                st.rerun()

        if st.button("New Chat"):
            res = requests.post(
                f"{API_URL}/chats",
                json={"document_id": st.session_state.current_document_id, "title": "New chat"},
                headers=auth_headers(),
            )
            if res.status_code == 200:
                st.session_state.current_chat_id = res.json().get("chat_id")
                st.session_state.messages = []
                fetch_chats(st.session_state.current_document_id)

    if uploaded_file and st.button("Process Document"):
        files = {"file": (uploaded_file.name, uploaded_file, uploaded_file.type)}
        try:
            res = requests.post(
                f"{API_URL}/upload",
                files=files,
                headers=auth_headers(),
                timeout=120,
            )
            if res.status_code not in (200, 202):
                st.error(format_api_error(res))
            else:
                payload = res.json()
                document_id = payload.get("document_id")
                st.session_state.current_document_id = document_id
                st.session_state.current_chat_id = None
                st.session_state.messages = []
                fetch_documents()

                with st.spinner("Upload received. Processing document in background..."):
                    ok, message = wait_for_document_processing(document_id)
                if ok:
                    st.success(f"✅ {message}")
                    fetch_documents()
                    fetch_chats(document_id)
                    st.rerun()
                else:
                    st.error(message)
                    fetch_documents()
        except Exception as e:
            st.error(f"Connection Error: {e}")

    st.divider()
    mode = st.radio("Select the mode:", ["💬 Chat with Document", "📝 Check Grammar"])

if mode == "💬 Chat with Document":
    if not st.session_state.current_document_id:
        st.info("Upload and process a document first to start chatting.")
    elif not current_document_is_ready():
        st.warning("Selected document is still processing. Please wait until it is ready.")
    elif st.session_state.current_chat_id and not st.session_state.messages:
        fetch_chat_messages(st.session_state.current_chat_id)

    for message in st.session_state.messages:
        with st.chat_message(message["role"]):
            st.markdown(message["content"])

            if "sources" in message and message["sources"]:
                with st.expander("📚 Reference sources (History)"):
                    for s in message["sources"]:
                        st.caption(f"• {s}")

    prompt = st.chat_input(
        "Ask me something...",
        disabled=not current_document_is_ready(),
    )
    if prompt:
        st.session_state.messages.append({"role": "user", "content": prompt})
        with st.chat_message("user"):
            st.markdown(prompt)

        with st.chat_message("assistant"):
            with st.spinner("AI remembers the context and reads..."):
                try:
                    clean_history = [
                        {"role": m["role"], "content": m["content"]}
                        for m in st.session_state.messages
                    ]

                    payload = {
                        "query": prompt,
                        "document_id": st.session_state.current_document_id,
                        "chat_id": st.session_state.current_chat_id or "",
                        "history": clean_history,
                    }
                    res = requests.post(
                        f"{API_URL}/chat",
                        json=payload,
                        headers=auth_headers(),
                    )

                    if res.status_code == 200:
                        data = res.json()
                        if not st.session_state.current_chat_id:
                            st.session_state.current_chat_id = data.get("chat_id")
                            fetch_chats(st.session_state.current_document_id)
                        answer_text = data.get("answer", "Sorry, no answer.")
                        sources = data.get("sources", [])

                        st.markdown(answer_text)

                        if sources:
                            with st.expander("📚 Reference sources"):
                                for s in sources:
                                    st.caption(f"• {s}")

                        st.session_state.messages.append(
                            {
                                "role": "assistant",
                                "content": answer_text,
                                "sources": sources,
                            }
                        )
                    elif res.status_code == 401:
                        st.error("Session expired. Please sign in again.")
                        st.session_state.access_token = None
                        st.session_state.user = None
                    else:
                        st.error(f"⚠️ Error from Backend: {res.text}")
                except Exception as e:
                    st.error(f"🔌 Failed to connect to Backend. Error: {e}")

elif mode == "📝 Check Grammar":
    st.subheader("Grammar Analysis")
    text = st.text_area("Enter text:", height=150)
    if st.button("Check"):
        if text:
            with st.spinner("Analyze..."):
                res = requests.post(
                    f"{API_URL}/grammar",
                    json={"text": text},
                    headers=auth_headers(),
                )
                if res.status_code == 200:
                    st.info(res.json()["analysis"])
                elif res.status_code == 401:
                    st.error("Session expired. Please sign in again.")
                else:
                    st.error(res.text)
