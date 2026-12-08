"""Hacienda La Paz: management page (Streamlit), local only.

Run from the top of the repository, as a separate app from the customer page:
    .venv/bin/streamlit run capstone/management.py --server.address 127.0.0.1 --server.port 8502

Management reviews booking inquiries saved by the assistant and marks each one
approved or declined. Only this page can approve, and assistant.set_status
refuses to approve two events on the same date, a date that is reserved on
the booking calendar, or an inquiry without a valid start time or that would
end after midnight (the Approve button is disabled for these, with the reason). The page refuses to start unless Streamlit is bound to
this computer (127.0.0.1 / localhost). It has no login: it is for local use only.
"""

import streamlit as st

import assistant

st.set_page_config(page_title="Hacienda La Paz – Management", page_icon="🗂️", layout="wide")

if st.get_option("server.address") not in ("127.0.0.1", "localhost"):
    st.error("The management page runs only on this computer. Start it with:\n\n"
             "`.venv/bin/streamlit run capstone/management.py --server.address 127.0.0.1 --server.port 8502`")
    st.stop()

st.title("Hacienda La Paz – Management")
st.caption("Local page for management only. Fictional data for the GBUS 562 capstone. "
           "Approving here is the only way a reservation is confirmed; the customer assistant cannot approve.")

if notice := st.session_state.pop("notice", None):
    (st.success if notice[0] == "ok" else st.error)(notice[1])

inquiries = assistant.list_inquiries()
taken = assistant.approved_dates()
by_status = {s: [r for r in inquiries if r.get("status") == s] for s in ("pending", "approved", "declined")}

c1, c2, c3 = st.columns(3)
c1.metric("Pending", len(by_status["pending"]))
c2.metric("Approved", len(by_status["approved"]))
c3.metric("Declined", len(by_status["declined"]))

PACKAGE_NAMES = {k: v["name"] for k, v in assistant.PACKAGES.items()}


def decide(inquiry_id, status):
    note = st.session_state.get(f"note-{inquiry_id}", "")  # value at the moment of the click
    try:
        assistant.set_status(inquiry_id, status, note)
        st.session_state.notice = ("ok", f"{inquiry_id} marked {status}.")
    except ValueError as e:
        st.session_state.notice = ("error", f"Not changed: {e}")


st.subheader("Pending inquiries")
if not by_status["pending"]:
    st.write("No pending inquiries.")
for r in sorted(by_status["pending"], key=lambda r: r["event_date"]):
    date_ = r["event_date"]
    cal = assistant.CALENDAR.get(date_)
    others = [o["id"] for o in by_status["pending"] if o["event_date"] == date_ and o["id"] != r["id"]]
    title = f"{date_} · {PACKAGE_NAMES.get(r['event_type'], r['event_type'])} · {r['guest_count']} guests · {r['full_name']}"
    with st.expander(title, expanded=True):
        left, right = st.columns(2)
        left.markdown(
            f"**Inquiry:** {r['id']}  \n**Submitted:** {r['submitted_at']}  \n"
            f"**Phone:** {r['phone']}  \n**Email:** {r['email']}  \n"
            f"**Language:** {r.get('language', '')}"
        )
        est = r.get("estimate", {})
        right.markdown(
            f"**Start time:** {r.get('start_time') or 'not given'}  \n"
            f"**Extra hours:** {r.get('extra_hours', 0)}  \n"
            f"**Estimated total:** {est.get('estimated_total', 'n/a')}  \n"
            f"**Deposit (25%):** {est.get('deposit_25_percent_nonrefundable', 'n/a')}"
            .replace("$", "\\$")
        )

        blocked = None
        if date_ in taken:
            blocked = f"{date_} already has an approved event ({taken[date_]}). Only one event per day."
        elif cal and cal["status"] == "reserved":
            blocked = f"{date_} is reserved on the booking calendar."
        elif problem := assistant.schedule_problem(r.get("event_type"), r.get("start_time"),
                                                   r.get("extra_hours") or 0):
            blocked = f"{problem[0].upper()}{problem[1:].rstrip('.')}."
        if blocked:
            st.error(f"Cannot approve: {blocked}")
        elif cal is None:
            st.warning("Date is outside the booking calendar (January–June 2027): check it before approving.")
        elif cal["status"] == "special_request":
            st.warning(f"{cal['day']}: weekday events need special management approval.")
        else:
            st.success(f"{cal['day']}: available on the calendar (preliminary).")
        if others:
            st.warning(f"Other pending inquiries for this date: {', '.join(others)}. Only one can be approved.")
        guests_over = r["guest_count"] - assistant.PACKAGES.get(r["event_type"], {}).get("included_guests", r["guest_count"])
        if guests_over > 0:
            st.warning(f"{guests_over} guests above the package allowance: a management quote is needed.")

        st.text_input("Note (optional)", key=f"note-{r['id']}")
        b1, b2, _ = st.columns([1, 1, 4])
        b1.button("Approve", key=f"approve-{r['id']}", type="primary", disabled=bool(blocked),
                  on_click=decide, args=(r["id"], "approved"))
        b2.button("Decline", key=f"decline-{r['id']}", on_click=decide, args=(r["id"], "declined"))

st.subheader("Decided")
decided = by_status["approved"] + by_status["declined"]
if decided:
    st.dataframe(
        [{"Status": r["status"], "Event date": r["event_date"],
          "Event": PACKAGE_NAMES.get(r["event_type"], r["event_type"]), "Guests": r["guest_count"],
          "Customer": r["full_name"], "Decided": r.get("decided_at", ""), "Note": r.get("manager_note", ""),
          "Inquiry": r["id"]} for r in sorted(decided, key=lambda r: r["event_date"])],
        hide_index=True, width="stretch",
    )
else:
    st.write("Nothing decided yet.")
