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


CHAT_INPUT_KEY = "chat_input"
SUGGESTIONS = (
    (
        ":material/history:",
        "Review recent errors",
        "See which operations failed in the latest debug logs.",
        "Check the recent Salesforce error logs and summarize which operations failed.",
    ),
    (
        ":material/report:",
        "Case creation failed",
        "No Case ID yet? Trace the failure back from the logs.",
        "Case creation failed and I don't have a Case ID. Check recent logs for related errors.",
    ),
    (
        ":material/assignment:",
        "Look up a Case",
        "Check a Case's status, priority and routing.",
        "What is the current status and priority of Case 500000000000001AAA?",
    ),
)
HEADER = """
<div class="hero {size}">
  <div class="hero-mark">
    <span class="material-symbols-rounded">support_agent</span>
  </div>
  <div>
    <div class="hero-title">Salesforce Admin Assistant</div>
    <div class="hero-sub">Troubleshoot Salesforce Cases</div>
  </div>
</div>
"""
STYLE = """
<style>
[data-testid="stAppViewContainer"] {
    background:
        radial-gradient(1200px 500px at 50% -180px, #DCE7FB 0%, rgba(220,231,251,0) 70%),
        #F7F9FC;
}
[data-testid="stHeader"] {display: none;}
.block-container {max-width: 860px; padding-top: 2rem; padding-bottom: 7rem;}

/* Header */
.hero {display: flex; align-items: center; gap: 0.9rem;}
.hero.large {flex-direction: column; text-align: center; gap: 1rem; margin: 3.5rem 0 2.25rem;}
.hero.compact {
    padding: 0.4rem 0 1.1rem; margin-bottom: 0.75rem;
    border-bottom: 1px solid #E3E9F2;
}
.hero-mark {
    display: grid; place-items: center; flex-shrink: 0;
    width: 2.6rem; height: 2.6rem; border-radius: 0.8rem;
    background: linear-gradient(135deg, #2F6FE0 0%, #1B4BA6 100%);
    box-shadow: 0 6px 16px rgba(36, 89, 184, 0.28);
    color: #FFFFFF;
}
.hero.large .hero-mark {width: 3.75rem; height: 3.75rem; border-radius: 1.1rem;}
.material-symbols-rounded {font-family: 'Material Symbols Rounded'; font-weight: normal; line-height: 1;
    font-variation-settings: 'FILL' 1; -webkit-font-feature-settings: 'liga';}
.hero-mark .material-symbols-rounded {font-size: 1.5rem;}
.hero.large .hero-mark .material-symbols-rounded {font-size: 2.1rem;}
.hero-title {font-size: 1.15rem; font-weight: 650; color: #172840; letter-spacing: -0.01em;}
.hero.large .hero-title {font-size: 1.9rem; letter-spacing: -0.02em;}
.hero-sub {font-size: 0.9rem; color: #5B6B82; margin-top: 0.1rem;}
.hero.large .hero-sub {font-size: 1.05rem; margin-top: 0.35rem;}

/* Suggestion cards */
.st-key-suggestions [data-testid="stColumn"] > div,
.st-key-suggestions [data-testid="stElementContainer"],
.st-key-suggestions .stButton {height: 100%;}
.st-key-suggestions button {
    height: 100%; min-height: 9.5rem; padding: 1.1rem 1.1rem 1rem;
    align-items: flex-start; justify-content: flex-start;
    text-align: left; white-space: normal;
    background: #FFFFFF; border: 1px solid #E3E9F2; border-radius: 0.9rem;
    box-shadow: 0 1px 2px rgba(23, 40, 64, 0.04);
    transition: border-color 0.15s, box-shadow 0.15s, transform 0.15s;
}
.st-key-suggestions button:hover {
    border-color: #9CB8EA; color: inherit;
    box-shadow: 0 8px 22px rgba(36, 89, 184, 0.12); transform: translateY(-2px);
}
.st-key-suggestions button:active, .st-key-suggestions button:focus:not(:active) {
    background: #FFFFFF; color: inherit; border-color: #2459B8;
}
.st-key-suggestions button > div {width: 100%; justify-content: flex-start;}
.st-key-suggestions button > div > span {
    display: flex; flex-direction: column; align-items: flex-start; gap: 0.75rem; width: 100%;
}
.st-key-suggestions button [data-testid="stIconMaterial"] {
    font-size: 1.25rem; color: #2459B8; background: #EAF1FD;
    padding: 0.4rem; border-radius: 0.55rem;
}
.st-key-suggestions button [data-testid="stMarkdownContainer"],
.st-key-suggestions button p {white-space: normal; overflow: visible; text-overflow: clip;}
.st-key-suggestions button p {font-size: 0.85rem; line-height: 1.45; color: #5B6B82; margin: 0;}
.st-key-suggestions button p strong {
    display: block; font-size: 0.97rem; font-weight: 600; color: #172840; margin-bottom: 0.3rem;
}

/* Messages */
[data-testid="stChatMessage"] {
    background: #FFFFFF; border: 1px solid #E3E9F2; border-radius: 0.9rem;
    padding: 0.9rem 1.1rem; margin-bottom: 0.6rem;
    box-shadow: 0 1px 2px rgba(23, 40, 64, 0.04);
}
[data-testid="stChatMessage"]:has([data-testid="stChatMessageAvatarUser"]) {
    background: #EAF1FD; border-color: #D3E1F8;
}
[data-testid="stChatMessageAvatarUser"], [data-testid="stChatMessageAvatarAssistant"] {
    border-radius: 0.6rem;
}
[data-testid="stChatMessage"] :is(h1, h2, h3, h4) {
    font-size: 0.95rem !important; font-weight: 600; padding: 0.6rem 0 0.2rem; color: #172840;
}
[data-testid="stChatMessageAvatarUser"] {background: #FFFFFF; color: #2459B8;}
[data-testid="stChatMessageAvatarAssistant"] {background: #2459B8; color: #FFFFFF;}

/* Input */
[data-testid="stBottom"] > div {background: transparent;}
[data-testid="stChatInput"] {
    border-radius: 1rem; border: 1px solid #D5DEEA; background: #FFFFFF;
    box-shadow: 0 6px 24px rgba(23, 40, 64, 0.08);
}
[data-testid="stChatInput"] > div, [data-testid="stChatInputTextArea"] {background: #FFFFFF;}

/* New chat, pinned to the top right */
.st-key-new_chat {position: fixed; top: 1rem; right: 1.5rem; z-index: 1000; width: auto;}
.st-key-new_chat button {
    background: #FFFFFF; border: 1px solid #D5DEEA; border-radius: 0.7rem;
    padding: 0.35rem 0.9rem; color: #172840; font-weight: 500;
    box-shadow: 0 2px 8px rgba(23, 40, 64, 0.06);
}
.st-key-new_chat button:hover {border-color: #9CB8EA; color: #2459B8;}
.st-key-new_chat button [data-testid="stIconMaterial"] {color: #2459B8;}
</style>
"""


def reset_chat() -> None:
    st.session_state.messages = []
    st.session_state.session_id = None


def render_message(role: str, content: str) -> None:
    speaker = "assistant" if role == "error" else role
    with st.chat_message(speaker):
        if role == "error":
            st.error(content, icon=":material/error:")
        else:
            st.markdown(content)


def render_new_chat() -> None:
    with st.container(key="new_chat"):
        st.button("New chat", icon=":material/edit_square:", on_click=reset_chat)


def fill_input(prompt: str) -> None:
    """Put an example into the chat box without sending it."""
    st.session_state[CHAT_INPUT_KEY] = prompt


def render_suggestions() -> None:
    with st.container(key="suggestions"):
        for column, (icon, label, hint, prompt) in zip(st.columns(len(SUGGESTIONS), gap="small"), SUGGESTIONS):
            column.button(
                f"**{label}**\n\n{hint}", icon=icon, key=label, width="stretch",
                on_click=fill_input, args=(prompt,),
            )


def main() -> None:
    st.set_page_config(page_title="Salesforce Admin Assistant", page_icon=":material/support_agent:", layout="centered")
    st.html(STYLE)
    if "messages" not in st.session_state:
        reset_chat()

    render_new_chat()
    question = st.chat_input("Ask about a Case ID, an error message or a failure", key=CHAT_INPUT_KEY)
    empty = not st.session_state.messages and not question
    st.markdown(HEADER.format(size="large" if empty else "compact"), unsafe_allow_html=True)
    if empty:
        render_suggestions()

    for role, content in st.session_state.messages:
        render_message(role, content)

    question = (question or "").strip()
    if question:
        st.session_state.messages.append(("user", question))
        render_message("user", question)
        with st.spinner("Checking logs, records and docs…"):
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
