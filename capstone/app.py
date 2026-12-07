"""Hacienda La Paz: customer chat page (Streamlit).

Run from the top of the repository (local only):
    .venv/bin/streamlit run capstone/app.py --server.address 127.0.0.1 --server.port 8501

Customers ask about packages, prices, dates, rules and payments, in English or
Spanish, and can leave a booking inquiry. The page has no management controls:
approving or declining inquiries happens only on the separate management page.
"""

import streamlit as st

import assistant

st.set_page_config(page_title="Hacienda La Paz – Event Assistant", page_icon="🌵")


def show(text):
    """Escape $ so prices like $4,500 are not read as math formulas by Markdown."""
    st.markdown(text.replace("$", "\\$"))


@st.cache_resource(show_spinner="Loading the venue documents…")
def load():
    return assistant.make_client(), assistant.open_collection()


st.title("Hacienda La Paz")
st.caption("Event assistant · Asistente de eventos")
st.info(
    "Hacienda La Paz is a fictional venue for a class project (GBUS 562). Please use only "
    "made-up names and contact details.\n\n"
    "Hacienda La Paz es un lugar ficticio para un proyecto de clase. Use solo nombres y datos de "
    "contacto inventados.",
    icon="ℹ️",
)

try:
    client, collection = load()
except RuntimeError as e:
    st.error(str(e))
    st.stop()

if "api_messages" not in st.session_state:
    st.session_state.api_messages = []   # full conversation sent to Claude
    st.session_state.chat = [{           # what the customer sees
        "role": "assistant",
        "text": ("Hello! I can help with event packages, prices, available dates, venue rules, and "
                 "booking requests. How can I help?\n\n"
                 "¡Hola! Puedo ayudarle con paquetes, precios, fechas disponibles, reglas del lugar y "
                 "solicitudes de reserva. ¿En qué le puedo ayudar?"),
    }]

with st.sidebar:
    st.subheader("Good to know · Bueno saber")
    st.markdown(
        "- Up to **150 guests** · Hasta **150 invitados**\n"
        "- Events end by **midnight** · Los eventos terminan a **medianoche**\n"
        "- Calendar: **Jan–Jun 2027** · Calendario: **ene–jun 2027**\n"
        "- Only management can confirm a reservation · Solo la gerencia puede confirmar una reserva"
    )
    if st.button("Start a new conversation · Nueva conversación"):
        for key in ("api_messages", "chat"):
            st.session_state.pop(key, None)
        st.rerun()

for msg in st.session_state.chat:
    with st.chat_message(msg["role"]):
        show(msg["text"])
        if msg.get("sources"):
            st.caption("Sources · Fuentes: " + ", ".join(msg["sources"]))

if text := st.chat_input("Type your question · Escriba su pregunta"):
    st.session_state.chat.append({"role": "user", "text": text})
    with st.chat_message("user"):
        show(text)
    with st.chat_message("assistant"):
        with st.spinner("…"):
            result = assistant.handle_request(client, collection, st.session_state.api_messages, text)
        show(result["reply"])
        if result["sources"]:
            st.caption("Sources · Fuentes: " + ", ".join(result["sources"]))
    st.session_state.chat.append({"role": "assistant", "text": result["reply"], "sources": result["sources"]})
