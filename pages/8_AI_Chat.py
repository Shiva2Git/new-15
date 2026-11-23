import streamlit as st

from reversal_ai import chat_with_selected_model, get_active_reversal_provider, resolve_provider_model

st.set_page_config(page_title="AI Chat", page_icon="💬", layout="wide")
st.title("💬 AI Chat")
st.caption("Chat with the model selected by the global provider setting. This conversation is separate from trading signals and strategy engines.")

provider = get_active_reversal_provider()
left, right = st.columns([2, 1])
with left:
    st.markdown(f"**Active provider:** {provider}")
with right:
    if st.button("Check model connection", use_container_width=True):
        try:
            st.success(f"Connected · {resolve_provider_model(provider)}")
        except Exception as exc:
            st.error(str(exc))

if "standalone_ai_chat_messages" not in st.session_state:
    st.session_state["standalone_ai_chat_messages"] = []

for message in st.session_state["standalone_ai_chat_messages"]:
    with st.chat_message(message["role"]):
        st.markdown(message["content"])

prompt = st.chat_input("Message your AI model...")
if prompt:
    history = st.session_state["standalone_ai_chat_messages"]
    history.append({"role": "user", "content": prompt})
    with st.chat_message("user"):
        st.markdown(prompt)
    with st.chat_message("assistant"):
        response_area = st.empty()
        try:
            messages = [
                {
                    "role": "system",
                    "content": (
                        "You are a helpful general-purpose assistant inside the user's NSE research dashboard. "
                        "Answer clearly and honestly. Do not claim to have live market data unless it is supplied. "
                        "This chat is independent from all four trading strategies and must not modify signals, "
                        "alerts, backtests, settings, or execute trades. For trading questions, explain uncertainty "
                        "and distinguish educational analysis from actionable signals."
                    ),
                },
                *history[-20:],
            ]
            result = chat_with_selected_model(messages)
            answer = result["answer"]
            response_area.markdown(answer)
            st.caption(f'{result["provider"]} · {result["model"]}')
            history.append({"role": "assistant", "content": answer})
        except Exception as exc:
            error = f"Chat request failed: {exc}"
            response_area.error(error)
            history.append({"role": "assistant", "content": error})

if st.button("Clear chat history"):
    st.session_state["standalone_ai_chat_messages"] = []
    st.rerun()
