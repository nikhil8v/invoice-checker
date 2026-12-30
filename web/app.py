"""The web page for the shop. It only shows things and sends requests: the API makes every decision."""

import os
from datetime import datetime
from urllib.parse import quote
from zoneinfo import ZoneInfo

import httpx
import streamlit as st

API_URL = os.getenv("API_URL", "http://127.0.0.1:8000")

STATES = {
    "uploaded": "Waiting to be read",
    "reading": "Being read",
    "needs_review": "Needs review",
    "cleared": "Cleared (not paid)",
    "approved": "Approved",
    "rejected": "Rejected",
}
CHECKS = {
    "duplicate": "Received before",
    "order_found": "Order",
    "supplier": "Supplier",
    "item": "Items",
    "unit": "Units",
    "quantity": "Quantity",
    "price": "Price",
    "line_sum": "Line amounts",
    "tax": "Tax",
    "total": "Total",
    "required_fields": "Missing details",
}
HEADER = {
    "supplier_name": "Supplier",
    "supplier_gstin": "Supplier's GSTIN",
    "buyer_gstin": "Your GSTIN on the invoice",
    "invoice_number": "Invoice number",
    "invoice_date": "Invoice date (day/month/year)",
    "order_number": "Order number",
    "taxable_total": "Total before tax",
    "other_charges": "Freight or other charges",
    "other_charges_tax_rate": "Tax rate on those charges",
    "cgst_total": "CGST",
    "sgst_total": "SGST",
    "igst_total": "IGST",
    "round_off": "Round-off",
    "grand_total": "Total to pay",
}
LINE = {
    "item_code": "Code",
    "description": "Item",
    "hsn": "HSN",
    "quantity": "Quantity",
    "unit": "Unit",
    "unit_price": "Price",
    "discount": "Discount",
    "taxable_amount": "Amount before tax",
    "tax_rate": "Tax rate",
}


class Refused(Exception):
    """The API said no. Holds the messages to show."""


@st.cache_resource
def client() -> httpx.Client:
    return httpx.Client(base_url=API_URL, timeout=30)


def ask(method: str, path: str, **options) -> httpx.Response:
    """Send a request as the current reviewer. Raises Refused with messages to show."""
    headers = {"X-Reviewer": quote(st.session_state.get("name", ""))}
    try:
        response = client().request(method, path, headers=headers, **options)
    except httpx.HTTPError:
        raise Refused(["The app's service isn't answering. Wait a moment and try again."]) from None
    if response.is_error:
        try:
            detail = response.json()["detail"]
        except (ValueError, KeyError):
            detail = "Something went wrong. Nothing was saved."
        raise Refused([str(item) for item in detail] if isinstance(detail, list) else [str(detail)])
    return response


def rupees(amount: str | None) -> str:
    """Show an amount with Indian commas. The API sends exact text, so no floating point is used."""
    if not amount:
        return ""
    sign = "-" if amount.startswith("-") else ""
    whole, _, paise = amount.lstrip("-").partition(".")
    groups = [whole[-3:]]
    whole = whole[:-3]
    while whole:
        groups.insert(0, whole[-2:])
        whole = whole[:-2]
    return f"{sign}₹{','.join(groups)}.{(paise + '00')[:2]}"


def show_refusal(error: Refused) -> None:
    for message in error.args[0]:
        st.error(message, icon="⚠️")


def need_name() -> bool:
    """True if the person has typed their name. Otherwise ask for it."""
    if st.session_state.get("name", "").strip():
        return True
    st.info("Type your name in the box on the left first. It is recorded with everything you do.")
    return False


def open_invoice(invoice_id: int) -> None:
    st.session_state["invoice_id"] = invoice_id
    st.switch_page(REVIEW)


# Upload


def upload_page() -> None:
    st.title("Upload")
    st.warning(
        "**Practice invoices only.** Don't upload a real invoice. This app uses Google's free service, where people "
        "at Google may read what is sent and Google may use it to improve its products.",
        icon="⚠️",
    )
    if CONFIG["reader"] == "recorded":
        st.info(
            "**Demo:** the sample invoices use saved readings. If you upload another file, you can type its values in "
            "yourself. Reading new files automatically needs a free Gemini key."
        )
    if need_name():
        left, right = st.columns(2)
        with left, st.form("invoice", clear_on_submit=True):
            files = st.file_uploader(
                "Invoices (PDF, JPEG or PNG, up to 5 pages)", ["pdf", "jpg", "jpeg", "png"], accept_multiple_files=True
            )
            if st.form_submit_button("Upload invoices", type="primary") and files:
                for file in files:
                    try:
                        answer = ask("POST", "/invoices", files={"file": (file.name, file.getvalue())}).json()
                        if answer["new"]:
                            st.success(f"{file.name} was added as invoice #{answer['invoice_id']}.")
                        else:
                            st.info(f"{file.name} was uploaded before. It is invoice #{answer['invoice_id']}.")
                    except Refused as error:
                        st.write(f"**{file.name}** wasn't added:")
                        show_refusal(error)
        with right, st.form("orders", clear_on_submit=True):
            file = st.file_uploader("Orders (CSV)", ["csv"])
            if st.form_submit_button("Upload orders") and file:
                try:
                    counts = ask("POST", "/orders", files={"file": (file.name, file.getvalue())}).json()
                    st.success(
                        f"{counts['added']} orders added, {counts['updated']} updated, "
                        f"{counts['unchanged']} already here."
                    )
                except Refused as error:
                    st.write("**Nothing was saved from this file.** Fix these rows and upload it again:")
                    show_refusal(error)
    st.subheader("Latest invoices")
    latest_invoices()


@st.fragment(run_every=2)
def latest_invoices() -> None:
    """Refreshes by itself, so the person sees each invoice being read."""
    try:
        invoices = ask("GET", "/invoices").json()[:15]
    except Refused as error:
        show_refusal(error)
        return
    if not invoices:
        st.write("Nothing here yet.")
        return
    rows = []
    for invoice in invoices:
        status = STATES[invoice["state"]]
        if invoice["state"] == "reading" and invoice["job_status"] == "waiting":
            status = f"Will try again soon (try {invoice['attempts'] + 1} of 5)"
        rows.append({"Invoice": f"#{invoice['invoice_id']}", "File": invoice["file_name"], "Progress": status})
    st.dataframe(rows, hide_index=True, width="stretch")


# Review queue


def queue_page() -> None:
    st.title("Review queue")
    queue = ask("GET", "/queue").json()
    if not queue:
        st.success("Nothing is waiting for you.")
        return
    st.write(f"**{len(queue)}** to look at. The largest money difference is first.")
    for invoice in queue:
        with st.container(border=True):
            text, money, button = st.columns([6, 2, 1.3], vertical_alignment="center")
            text.markdown(f"**#{invoice['invoice_id']} · {escape(invoice['supplier_name'] or invoice['file_name'])}**")
            for reason in invoice["reasons"][:3]:
                text.markdown(f"- {escape(reason)}")
            if len(invoice["reasons"]) > 3:
                text.caption(f"and {len(invoice['reasons']) - 3} more")
            amount = invoice["amount_difference"]
            if amount.strip("-0."):
                money.metric("Money difference", rupees(amount))
            if button.button("Open", key=f"open{invoice['invoice_id']}", type="primary"):
                open_invoice(invoice["invoice_id"])


def escape(text: str) -> str:
    """Invoice text is data, so it must not turn into a link, picture or formula on the page."""
    for character in "\\`*_{}[]()#+-!|<>$~:":
        text = text.replace(character, "\\" + character)
    return text


# Review


def review_page() -> None:
    st.title("Review an invoice")
    chosen = st.session_state.get("invoice_id")
    if chosen is None:
        st.info("Open an invoice from the review queue or the history.")
        return
    data = ask("GET", f"/invoices/{chosen}").json()
    invoice = data["invoice"]
    st.subheader(f"#{invoice['invoice_id']} · {escape(invoice['supplier_name'] or invoice['file_name'])}")
    show_note()
    status = f"**{STATES[invoice['state']]}**"
    if data["reading"] and data["reading"]["recorded"] and not data["reading"]["error"]:
        status += " · values come from a **recorded** reading"
    st.markdown(status)
    can_edit = invoice["state"] == "needs_review"
    if can_edit:
        with st.container(border=True):
            st.markdown("**Why you are seeing this**")
            for reason in data["reasons"] or ["Every check passes now. Approve it if you agree."]:
                st.markdown(f"- {escape(reason)}")

    # The version is part of each key, so a saved change gives a fresh form.
    key = f"{invoice['invoice_id']}-{invoice['version']}"
    picture, form = st.columns([1.25, 1], gap="medium")
    with picture:
        for page in range(1, invoice["page_count"] + 1):
            st.image(ask("GET", f"/invoices/{chosen}/pages/{page}").content, caption=f"Page {page}", width="stretch")
    with form:
        values = edit_header(data, key, can_edit)
    values["lines"] = edit_lines(data, key, can_edit)
    if can_edit:
        show_items_to_confirm(data, key)
        show_decision(data, values, key)
    with st.expander("All checks"):
        show_checks(data)


def show_note() -> None:
    """Show the result of the last action once, after the page has reloaded."""
    note = st.session_state.pop("note", None)
    if note:
        st.success(note)
    problem = st.session_state.pop("problem", None)
    if problem:
        show_refusal(Refused(problem))


def problem_title(result: dict) -> str:
    """A few plain words for the items table."""
    if result["check_name"] == "price":
        lower = (result["amount_difference"] or "").startswith("-")
        return f"Price is {'lower' if lower else 'higher'} than the order"
    titles = {
        "item": "Not matched to the order",
        "unit": "Different unit from the order",
        "quantity": "More than you ordered",
        "line_sum": "Amount doesn't add up",
        "tax": "Different tax from the order",
        "required_fields": "Something is missing",
    }
    return titles.get(result["check_name"], CHECKS[result["check_name"]])


def problems_for(data: dict, field: str, line: int | None = None) -> list[str]:
    return [
        result["reason"]
        for result in data["results"]
        if not result["passed"] and result["field"] == field and result["line_number"] == line
    ]


def edit_header(data: dict, key: str, can_edit: bool) -> dict:
    values = {}
    left, right = st.columns(2)
    for position, (name, label) in enumerate(HEADER.items()):
        with left if position % 2 == 0 else right:
            problems = problems_for(data, name)
            saved = data["values"][name] or ""
            text = st.text_input(f"⚠️ {label}" if problems else label, saved, key=f"{key}-{name}", disabled=not can_edit)
            values[name] = text.strip() or None
            for problem in problems:
                st.markdown(f":red[**Problem:** {escape(problem)}]")
            if name == "supplier_gstin" and problems and data["order"]:
                st.caption(f"On the order: {data['order']['supplier_gstin']}")
    return values


def edit_lines(data: dict, key: str, can_edit: bool) -> list[dict]:
    st.markdown("**Items.** The two “Ordered” columns show what you ordered.")
    rows = []
    for number, line in enumerate(data["values"]["lines"], 1):
        ordered = data["items"][number - 1]["ordered"]
        wrong = [r for r in data["results"] if not r["passed"] and r["line_number"] == number]
        rows.append(
            {"Check": f"⚠️ {', '.join(dict.fromkeys(problem_title(r) for r in wrong))}" if wrong else "OK"}
            | {label: line[name] or "" for name, label in LINE.items()}
            | {
                "Ordered quantity": f"{ordered['quantity']} {ordered['unit']}" if ordered else "not matched",
                "Ordered price": ordered["unit_price"] if ordered else "",
            }
        )
    if not rows:
        rows = [{"Check": ""} | dict.fromkeys(LINE.values(), "") | {"Ordered quantity": "", "Ordered price": ""}]
    order = ["Check", "Item", "Quantity", "Ordered quantity", "Unit", "Price", "Ordered price", "Discount",
             "Amount before tax", "Tax rate", "Code", "HSN"]  # fmt: skip
    edited = st.data_editor(
        rows,
        key=f"{key}-lines",
        column_order=order,
        disabled=["Check", "Ordered quantity", "Ordered price"] if can_edit else True,
        num_rows="dynamic" if can_edit else "fixed",
        hide_index=True,
        width="stretch",
    )
    for result in data["results"]:
        if not result["passed"] and result["line_number"] and result["check_name"] != "item":
            name = data["values"]["lines"][result["line_number"] - 1]["description"] or f"Line {result['line_number']}"
            st.markdown(f":red[**{escape(name)}:** {escape(result['reason'])}]")
    lines = []
    for row in edited:
        line = {name: (str(row.get(label) or "")).strip() or None for name, label in LINE.items()}
        if any(line.values()):
            lines.append(line)
    return lines


def show_items_to_confirm(data: dict, key: str) -> None:
    """Let the person say which ordered item an unknown name means. The app remembers it."""
    if not data["order"]:
        return
    names = {line["item_code"]: line for line in data["order"]["lines"]}
    for item, line in zip(data["items"], data["values"]["lines"], strict=True):
        if item["ordered"]:
            continue
        number = item["line_number"]
        with st.container(border=True):
            st.markdown(f":red[**Which item is “{escape(line['description'] or line['item_code'] or '?')}”?**]")
            for problem in problems_for(data, "description", number):
                st.write(escape(problem))
            codes = item["suggestions"] + [code for code in names if code not in item["suggestions"]]
            code = st.selectbox(
                "Item on your order",
                codes,
                index=None,
                placeholder="Choose, or leave empty if you didn't order it",
                format_func=lambda code: (
                    f"{names[code]['description']} ({names[code]['quantity']} {names[code]['unit']} "
                    f"at {rupees(names[code]['unit_price'])})"
                ),
                key=f"{key}-item{number}",
            )
            if st.button("Yes, it's this item", key=f"{key}-confirm{number}", disabled=code is None) and need_name():
                body = {"version": data["invoice"]["version"], "line_number": number, "item_code": code}
                send(
                    "POST", f"/invoices/{data['invoice']['invoice_id']}/items", body, "Saved. I'll remember that name."
                )


def send(method: str, path: str, body: dict, success: str) -> None:
    """Send a change, then reload the page to show the result or the problem."""
    try:
        ask(method, path, json=body)
        st.session_state["note"] = success
    except Refused as error:
        st.session_state["problem"] = error.args[0]
    st.rerun()


def show_decision(data: dict, values: dict, key: str) -> None:
    invoice, path = data["invoice"], f"/invoices/{data['invoice']['invoice_id']}"
    changed = values != data["values"]
    if st.button("Save corrections and check again", disabled=not changed) and need_name():
        send("PUT", f"{path}/values", {"version": invoice["version"], "values": values}, "Saved and checked again.")
    if changed:
        st.info("You changed something. Save your corrections before you decide.")
    failing = any(not result["passed"] for result in data["results"])
    with st.container(border=True):
        st.markdown("**Your decision**")
        reason = st.text_input(
            "Reason (needed to approve, because a check shows a problem, and always needed to reject)"
            if failing
            else "Reason (only needed to reject)",
            key=f"{key}-reason",
        )
        approve, reject = st.columns(2)
        for column, label, decision, note in [
            (approve, "Approve", "approved", "Approved. This doesn't pay the bill."),
            (reject, "Reject", "rejected", "Rejected."),
        ]:
            if column.button(label, key=f"{key}-{decision}", disabled=changed, width="stretch") and need_name():
                body = {"version": invoice["version"], "decision": decision, "reason": reason}
                send("POST", f"{path}/decision", body, note)


def show_checks(data: dict) -> None:
    for result in data["results"]:
        mark = "✅ OK" if result["passed"] else "⚠️ Problem"
        line = f" (line {result['line_number']})" if result["line_number"] else ""
        st.markdown(f"{mark} · **{CHECKS[result['check_name']]}**{line}: {escape(result['reason'])}")
    for name in data["not_checked"]:
        st.markdown(f"➖ Not checked · **{CHECKS[name]}**: something it needs is missing, such as the order.")


# History


def history_page() -> None:
    st.title("History")
    left, right = st.columns([3, 1])
    search = left.text_input("Search by invoice number, supplier, order or file name")
    state = right.selectbox("Status", [None, *STATES], format_func=lambda s: STATES[s] if s else "All")
    query = {"search": search} | ({"state": state} if state else {})
    invoices = ask("GET", "/invoices", params=query).json()
    st.download_button(
        "Download approved and cleared invoices (CSV)", ask("GET", "/export.csv").content, "accepted-invoices.csv"
    )
    if not invoices:
        st.write("No invoices found.")
        return
    rows = [
        {
            "Invoice": f"#{invoice['invoice_id']}",
            "Supplier": invoice["supplier_name"] or "",
            "Number": invoice["invoice_number"] or "",
            "Date": invoice["invoice_date"] or "",
            "Total": rupees(invoice["grand_total"]),
            "Status": STATES[invoice["state"]],
        }
        for invoice in invoices
    ]
    st.dataframe(rows, hide_index=True, width="stretch")
    labels = {invoice["invoice_id"]: f"#{invoice['invoice_id']} · {invoice['file_name']}" for invoice in invoices}
    chosen = st.selectbox("Show everything that happened to", labels, format_func=labels.get)
    if st.button("Open this invoice"):
        open_invoice(chosen)
    for event in ask("GET", f"/invoices/{chosen}").json()["events"]:
        show_event(event)


def show_event(event: dict) -> None:
    at = datetime.fromisoformat(event["at"]).astimezone(ZoneInfo(CONFIG["timezone"]))
    action = STATES.get(event["action"], "") if event["action"] != "uploaded" else "Uploaded"
    action = action or event["action"].capitalize()
    st.markdown(f"**{at:%d %b %Y, %H:%M:%S}** · {escape(event['actor'])} · {action}")
    if event["reason"]:
        st.markdown(f"Reason: {escape(event['reason'])}")
    if event["action"] in ("corrected", "confirmed item"):
        with st.expander("What changed"):
            before, after = st.columns(2)
            before.write("Before")
            before.json(event["before"])
            after.write("After")
            after.json(event["after"])


st.set_page_config(page_title="Invoice checker", page_icon="🧾", layout="wide")
REVIEW = st.Page(review_page, title="Review", icon="🔍")
page = st.navigation(
    [
        st.Page(queue_page, title="Review queue", icon="📋", default=True),
        st.Page(upload_page, title="Upload", icon="📤"),
        REVIEW,
        st.Page(history_page, title="History", icon="🗂️"),
    ]
)
try:
    CONFIG = ask("GET", "/config").json()
    st.sidebar.text_input("Your name", key="name", help="Recorded with everything you do. It isn't a login.")
    st.sidebar.caption(CONFIG["shop"])
    if CONFIG["reader"] == "recorded":
        st.sidebar.warning("Demo: readings are recorded, not live.")
    page.run()
except Refused as refusal:
    show_refusal(refusal)
