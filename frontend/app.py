"""Streamlit chat client for the Salesforce troubleshooting API."""

import os

import requests
import streamlit as st


API_URL = os.getenv("CHAT_API_URL", "http://127.0.0.1:8000").rstrip("/") + "/chat"
ERROR_MESSAGES = {
    404: "This conversation could not be found. Select New chat to start again.",
    409: "Another question is being processed in this chat. Try again in a moment.",
    422: "Check your question and try again.",
    429: "OpenAI's request limit was reached. Try again shortly, or check your API usage quota if it keeps happening.",
    502: "The assistant could not generate a response. Try again in a moment.",
    503: "The conversation store is unavailable. Try again in a moment.",
    504: "The request timed out. Send your question again.",
}


def ask_api(question: str, session_id: str | None) -> tuple[str, str]:
    payload = {"question": question}
    if session_id is not None:
        payload["session_id"] = session_id

    try:
        with requests.post(API_URL, json=payload, timeout=(3, 135)) as response:
            response.raise_for_status()
            result = response.json()
    except requests.Timeout as exc:
        raise ValueError(ERROR_MESSAGES[504]) from exc
    except requests.ConnectionError as exc:
        raise ValueError("Cannot connect to the chat API. Check that the FastAPI server is running.") from exc
    except requests.HTTPError as exc:
        message = ERROR_MESSAGES.get(exc.response.status_code, "Could not process your question. Try again.")
        raise ValueError(message) from exc
    except (requests.RequestException, ValueError) as exc:
        raise ValueError("Could not read the chat API response. Try again.") from exc

    if isinstance(result, dict):
        answer = result.get("answer")
        returned_id = result.get("session_id")
        if isinstance(answer, str) and answer.strip() and isinstance(returned_id, str) and returned_id:
            return answer, returned_id
    raise ValueError("The chat API returned an unexpected response.")


def reset_chat() -> None:
    st.session_state.messages = []
    st.session_state.session_id = None


def render_message(role: str, content: str) -> None:
    with st.chat_message(role if role != "error" else "assistant"):
        if role == "error":
            st.error(content)
        else:
            st.markdown(content)


def main() -> None:
    st.set_page_config(page_title="Salesforce Admin Assistant", page_icon=":material/support_agent:", layout="centered")
    if "messages" not in st.session_state:
        reset_chat()

    title, actions = st.columns([4, 1], vertical_alignment="center")
    with title:
        st.title("Salesforce Admin Assistant", anchor=False)
    with actions:
        st.button("New chat", icon=":material/add:", on_click=reset_chat, width="stretch")
    st.caption("Troubleshoot Salesforce Cases using error logs and official documentation.")
    st.divider()

    question = st.chat_input("Enter a Case ID, error message, or question")
    if not st.session_state.messages and not question:
        st.markdown("**What are you troubleshooting?**")
        if st.button("Review recent Salesforce errors", icon=":material/history:"):
            question = "Check the recent Salesforce error logs and summarize which operations failed."
        if st.button("Troubleshoot a Case creation failure", icon=":material/search:"):
            question = "Case creation failed and I don't have a Case ID. Check recent logs for related errors."

    for role, content in st.session_state.messages:
        render_message(role, content)

    question = (question or "").strip()
    if question:
        st.session_state.messages.append(("user", question))
        render_message("user", question)
        with st.spinner("Looking into your question…"):
            try:
                answer, session_id = ask_api(question, st.session_state.session_id)
            except ValueError as exc:
                st.session_state.messages.append(("error", str(exc)))
            else:
                st.session_state.session_id = session_id
                st.session_state.messages.append(("assistant", answer))
        st.rerun()


if __name__ == "__main__":
    main()
