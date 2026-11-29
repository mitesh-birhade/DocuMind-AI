import io
import os
from pathlib import Path
import uuid

import requests
import streamlit as st
from dotenv import load_dotenv


load_dotenv(Path(__file__).with_name(".env"))
API_URL = os.getenv("DOCUMIND_API_URL", "http://localhost:8000").rstrip("/")
st.set_page_config(
    page_title="DocuMind AI",
    page_icon="📚",
    layout="wide",
    initial_sidebar_state="expanded",
)

st.markdown(
    """
    <style>
    html, body, [class*="css"] { font-family: "Segoe UI", Arial, sans-serif; }
    .stApp { background: #f5f7fb; }
    [data-testid="stSidebar"] { background: #101827; }
    [data-testid="stSidebar"] * { color: #e8edf5; }
    .brand { font-family: "Segoe UI", Arial, sans-serif; font-size: 1.55rem; font-weight: 800; color: #fff; }
    .brand span { color: #77a7ff; }
    .hero { padding: 1.5rem 0 1rem; }
    .hero h1 { font-family: "Segoe UI", Arial, sans-serif; letter-spacing: -0.04em; color: #14213b; }
    .hero p { color: #68758a; font-size: 1.05rem; }
    div[data-testid="stMetric"] { background: white; border: 1px solid #e8edf5; padding: 1rem; border-radius: 14px; }
    .stButton > button { border-radius: 10px; font-weight: 600; }
    div[data-testid="stChatMessage"] { border-radius: 14px; }
    .caption-muted { color: #738098; font-size: .9rem; }
    @media (max-width: 700px) { .hero { padding-top: .5rem; } }
    </style>
    """,
    unsafe_allow_html=True,
)


def api_request(method, path, *, token=None, **kwargs):
    headers = kwargs.pop("headers", {})
    if token:
        headers["Authorization"] = f"Bearer {token}"
    try:
        response = requests.request(
            method, f"{API_URL}{path}", headers=headers, timeout=190, **kwargs
        )
    except requests.RequestException as error:
        st.error(f"Cannot connect to the DocuMind API at {API_URL}. Start the backend first. ({error})")
        return None
    if response.status_code >= 400:
        try:
            detail = response.json().get("detail", response.text)
        except ValueError:
            detail = response.text
        st.error(str(detail))
        return None
    if response.status_code == 204:
        return {}
    return response.json()


def download_buttons(text, filename, label="Download as TXT"):
    st.download_button(label, text, file_name=filename, mime="text/plain")
    try:
        from reportlab.lib.pagesizes import letter
        from reportlab.lib.styles import getSampleStyleSheet
        from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer
        from xml.sax.saxutils import escape

        buffer = io.BytesIO()
        document = SimpleDocTemplate(buffer, pagesize=letter)
        styles = getSampleStyleSheet()
        story = []
        for paragraph in text.splitlines():
            if paragraph.strip():
                story.append(Paragraph(escape(paragraph), styles["BodyText"]))
                story.append(Spacer(1, 8))
        document.build(story)
        st.download_button(
            "Download as PDF",
            buffer.getvalue(),
            file_name=f"{Path(filename).stem}.pdf",
            mime="application/pdf",
        )
    except ImportError:
        st.caption("PDF downloads need the reportlab package.")


def sign_in_panel():
    st.markdown('<div class="brand">DocuMind<span> AI</span></div>', unsafe_allow_html=True)
    st.caption("Your private workspace for understanding documents.")
    mode = st.radio("Account", ["Sign in", "Create account"], horizontal=True)
    with st.form("auth_form"):
        email = st.text_input("Email", placeholder="you@example.com")
        password = st.text_input("Password", type="password", placeholder="At least 8 characters")
        submitted = st.form_submit_button(mode, use_container_width=True, type="primary")
    if submitted:
        if mode == "Create account":
            result = api_request("POST", "/auth/register", json={"email": email, "password": password})
            if result is not None:
                st.success("Account created. Sign in to continue.")
        else:
            result = api_request("POST", "/auth/login", json={"email": email, "password": password})
            if result is not None:
                st.session_state.token = result["access_token"]
                st.session_state.user = result["user"]
                st.session_state.conversation_id = None
                st.session_state.quiz = None
                st.session_state.quiz_answers = {}
                st.session_state.quiz_run_id = None
                st.session_state.quiz_document_id = None
                st.session_state.summary_result = None
                st.session_state.comparison_result = None
                st.rerun()


def document_library(token, documents):
    st.subheader("Your documents")
    query = st.text_input(
        "Search inside your documents",
        placeholder="Try a topic or question...",
    )
    if query:
        results = api_request("GET", "/search", token=token, params={"q": query})
        if results is not None:
            if results:
                st.markdown("#### Matching passages")
                for result in results:
                    st.markdown(
                        f"**{result['document_name']} · page {result['page']}**  \n"
                        f"{result['excerpt']}"
                    )
            else:
                st.info("No sufficiently relevant passages found.")
    uploads = st.file_uploader(
        "Add PDF, DOCX or TXT files (up to 25 MB each)",
        type=["pdf", "docx", "txt"],
        accept_multiple_files=True,
    )
    if uploads:
        if st.button("Upload selected files", type="primary"):
            for uploaded in uploads:
                result = api_request(
                    "POST",
                    "/documents",
                    token=token,
                    files={"file": (uploaded.name, uploaded.getvalue(), uploaded.type)},
                )
                if result:
                    st.success(f"Added {result['name']}")
            st.rerun()
    if not documents:
        st.info("Your library is empty. Upload a document to get started.")
        return documents
    for document in documents:
        columns = st.columns([5, 1])
        columns[0].markdown(
            f"**{document['name']}**  \n"
            f"<span class='caption-muted'>{document['file_type'].upper()} · "
            f"{document['page_count']} page(s)</span>",
            unsafe_allow_html=True,
        )
        if columns[1].button("Delete", key=f"delete_{document['id']}"):
            if api_request("DELETE", f"/documents/{document['id']}", token=token) is not None:
                st.rerun()
    return documents



def show_library_prompt(message):
    st.info(message)
    if st.button("Open Library to upload documents", key=f"open_library_{st.session_state.get('workspace_page', 'page')}"):
        st.session_state.workspace_page = "Library"
        st.rerun()

def chat_page(token, documents):
    st.markdown(
        '<div class="hero"><h1>Ask your documents</h1>'
        '<p>Get grounded answers with page-level citations from your library.</p></div>',
        unsafe_allow_html=True,
    )
    conversations = api_request("GET", "/chat", token=token) or []
    if "conversation_id" not in st.session_state:
        st.session_state.conversation_id = None
    with st.sidebar:
        st.markdown("### Recent conversations")
        if st.button("＋ New conversation", use_container_width=True):
            st.session_state.conversation_id = None
            st.rerun()
        for conversation in conversations[:8]:
            history_col, delete_col = st.columns([5, 1])
            if history_col.button(
                conversation["title"][:32],
                key=f"conversation_{conversation['conversation_id']}",
                use_container_width=True,
            ):
                st.session_state.conversation_id = conversation["conversation_id"]
                st.rerun()
            if delete_col.button(
                "×",
                key=f"delete_conversation_{conversation['conversation_id']}",
            ):
                api_request(
                    "DELETE",
                    f"/chat/{conversation['conversation_id']}",
                    token=token,
                )
                if st.session_state.conversation_id == conversation["conversation_id"]:
                    st.session_state.conversation_id = None
                st.rerun()

    if st.session_state.conversation_id:
        history = api_request(
            "GET", f"/chat/{st.session_state.conversation_id}", token=token
        ) or []
        for message in history:
            with st.chat_message(message["role"]):
                st.markdown(message["content"])
                if message["role"] == "assistant":
                    for source in message.get("sources", []):
                        st.caption(f"📄 {source['document_name']} · page {source['page']}")

    if not documents:
        show_library_prompt("Your library is empty. Add at least one document to start chatting.")
        return
    question = st.chat_input("Ask a question about your documents...")
    if question:
        with st.chat_message("user"):
            st.markdown(question)
        with st.chat_message("assistant"):
            with st.spinner("Searching your documents..."):
                result = api_request(
                    "POST",
                    "/chat",
                    token=token,
                    json={
                        "question": question,
                        "conversation_id": st.session_state.conversation_id,
                    },
                )
            if result:
                st.session_state.conversation_id = result["conversation_id"]
                st.markdown(result["answer"])
                for source in result["sources"]:
                    st.caption(f"📄 {source['document_name']} · page {source['page']}")
                st.rerun()


def summarize_page(token, documents):
    st.markdown('<div class="hero"><h1>Document summaries</h1><p>Turn lengthy files into useful takeaways.</p></div>', unsafe_allow_html=True)
    if not documents:
        show_library_prompt("Your library is empty. Add a document to generate a summary.")
        return
    selected = st.selectbox("Choose a document", documents, format_func=lambda item: item["name"])
    style = st.radio("Summary style", ["short", "detailed"], horizontal=True, format_func=lambda value: value.title())
    if st.button("Generate summary", type="primary"):
        with st.spinner("Reading and summarizing..."):
            result = api_request("POST", "/summarize", token=token, json={"document_id": selected["id"], "style": style})
        if result:
            st.session_state.summary_result = {
                "document_id": selected["id"],
                "style": style,
                "text": result["summary"],
            }
    summary = st.session_state.get("summary_result")
    if summary and summary["document_id"] == selected["id"] and summary["style"] == style:
        st.markdown(summary["text"])
        download_buttons(summary["text"], f"{Path(selected['name']).stem}-summary.txt")


def compare_page(token, documents):
    st.markdown('<div class="hero"><h1>Compare documents</h1><p>See what two documents share—and where they differ.</p></div>', unsafe_allow_html=True)
    if len(documents) < 2:
        show_library_prompt("Add at least two documents to compare them.")
        return
    left, right = st.columns(2)
    first = left.selectbox("First document", documents, format_func=lambda item: item["name"], key="compare_first")
    second = right.selectbox("Second document", documents, index=1, format_func=lambda item: item["name"], key="compare_second")
    if st.button("Compare documents", type="primary"):
        with st.spinner("Analyzing both documents..."):
            result = api_request("POST", "/compare", token=token, json={"first_document_id": first["id"], "second_document_id": second["id"]})
        if result:
            st.session_state.comparison_result = {
                "first_document_id": first["id"],
                "second_document_id": second["id"],
                "text": result["report"],
            }
    comparison = st.session_state.get("comparison_result")
    if (
        comparison
        and comparison["first_document_id"] == first["id"]
        and comparison["second_document_id"] == second["id"]
    ):
        st.markdown(comparison["text"])
        download_buttons(comparison["text"], "document-comparison.txt")


def quiz_page(token, documents):
    st.markdown('<div class="hero"><h1>Knowledge check</h1><p>Create a multiple-choice quiz from any document.</p></div>', unsafe_allow_html=True)
    if not documents:
        show_library_prompt("Your library is empty. Add a document to create a quiz.")
        return
    selected = st.selectbox("Quiz source", documents, format_func=lambda item: item["name"])
    count = st.slider("Number of questions", min_value=3, max_value=10, value=5)
    if st.button("Create quiz", type="primary"):
        with st.spinner("Creating your quiz..."):
            result = api_request("POST", "/quiz", token=token, json={"document_id": selected["id"], "question_count": count})
        if result:
            st.session_state.quiz = result
            st.session_state.quiz_document_id = selected["id"]
            st.session_state.quiz_answers = {}
            st.session_state.quiz_run_id = uuid.uuid4().hex
    quiz = st.session_state.get("quiz")
    if quiz and st.session_state.get("quiz_document_id") == selected["id"]:
        with st.form("quiz_form"):
            for index, question in enumerate(quiz["questions"]):
                st.markdown(f"**{index + 1}. {question['question']}**")
                answer = st.radio(
                    "Select an answer",
                    ["A", "B", "C", "D"],
                    format_func=lambda key, options=question["options"]: f"{key}. {options[key]}",
                    key=f"quiz_{st.session_state.quiz_run_id}_{index}",
                    label_visibility="collapsed",
                )
                st.session_state.quiz_answers[index] = answer
            submitted = st.form_submit_button("Check answers", type="primary")
        if submitted:
            score = sum(
                st.session_state.quiz_answers.get(index) == question["answer"]
                for index, question in enumerate(quiz["questions"])
            )
            st.success(f"You scored {score} out of {len(quiz['questions'])}.")
            for index, question in enumerate(quiz["questions"]):
                correct = st.session_state.quiz_answers.get(index) == question["answer"]
                st.markdown(
                    f"{'✅' if correct else '❌'} **Question {index + 1}:** "
                    f"{question['answer']}. {question['options'][question['answer']]}"
                )
                st.caption(question["explanation"])


def main():
    if "token" not in st.session_state:
        st.session_state.token = None
    if not st.session_state.token:
        _, center, _ = st.columns([1, 1.2, 1])
        with center:
            st.markdown('<div class="hero"><h1>Understand every document.</h1><p>Ask questions, uncover insights, and learn faster—with answers grounded in your own files.</p></div>', unsafe_allow_html=True)
            sign_in_panel()
        return

    with st.sidebar:
        st.markdown('<div class="brand">DocuMind<span> AI</span></div>', unsafe_allow_html=True)
        st.caption(f"Signed in as {st.session_state.user['email']}")
        if st.button("Sign out", use_container_width=True):
            st.session_state.token = None
            st.session_state.user = None
            st.session_state.conversation_id = None
            st.session_state.quiz = None
            st.session_state.quiz_answers = {}
            st.session_state.quiz_run_id = None
            st.session_state.quiz_document_id = None
            st.session_state.summary_result = None
            st.session_state.comparison_result = None
            st.rerun()
        st.divider()
        page = st.radio(
            "Workspace",
            ["Chat", "Library", "Summarize", "Compare", "Quiz"],
            label_visibility="collapsed",
            key="workspace_page",
        )
    documents = api_request("GET", "/documents", token=st.session_state.token)
    if documents is None:
        if st.button("Sign out"):
            st.session_state.token = None
            st.session_state.user = None
            st.session_state.conversation_id = None
            st.session_state.quiz = None
            st.session_state.quiz_answers = {}
            st.session_state.quiz_run_id = None
            st.session_state.quiz_document_id = None
            st.session_state.summary_result = None
            st.session_state.comparison_result = None
            st.rerun()
        return
    if page == "Chat":
        chat_page(st.session_state.token, documents)
    elif page == "Library":
        st.markdown('<div class="hero"><h1>Your library</h1><p>Upload and organize documents in your private workspace.</p></div>', unsafe_allow_html=True)
        document_library(st.session_state.token, documents)
    elif page == "Summarize":
        summarize_page(st.session_state.token, documents)
    elif page == "Compare":
        compare_page(st.session_state.token, documents)
    elif page == "Quiz":
        quiz_page(st.session_state.token, documents)


main()

