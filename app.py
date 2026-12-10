"""ReliefLink - Streamlit interface.

Start it with:

    streamlit run app.py

Layout
    top      title banner and four headline cards (requests, waiting, allocated, reserved)
    sidebar  menu of pages, then session buttons (new chat, reset data, transcript)
    pages    Assistant: the conversation, quick replies for a waiting decision, examples
             Stock, Requests, Demand vs stock, Audit log: live database views,
             re-read every few seconds

This file only draws the page. Understanding, dialogue management, allocation
rules and reply wording live in ``src/`` and are covered by the tests; the
small formatting helpers used here are in ``src/ui_helpers.py``.

Streamlit reruns this whole script on every interaction, so anything that
must survive a rerun is kept in ``st.session_state`` (the conversation and
the dialogue state) or in SQLite (stock, requests, allocations, audit log).
"""
from __future__ import annotations

import html

import altair as alt
import pandas as pd
import streamlit as st

from src import ui_helpers as ui
from src.config import load_settings
from src.db import repository as repo
from src.db.seed import reset_database
from src.orchestrator import Orchestrator

st.set_page_config(page_title="ReliefLink", page_icon=":material/inventory_2:", layout="wide",
                   initial_sidebar_state="expanded")

WELCOME = (
    "Hello! I help coordinate relief supplies: checking stock, recording deliveries, "
    "raising requests and allocating stock by location priority.\n\n"
    "Type a message below, pick an example, or say **help**."
)

AVATARS = {"user": ":material/person:", "assistant": ":material/support_agent:"}

# Inline SVG line icons for the page header and headline cards (static markup, no user text).
_SVG = ('<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-width="2" stroke-linecap="round" stroke-linejoin="round">{}</svg>')

# Page heading and one-line purpose, keyed by the page title in PAGES.
PAGE_INFO = {
    "Assistant": "Check stock, record deliveries, raise requests and allocate supplies in plain language.",
    "Stock": "Current inventory per item: on hand, reserved and available.",
    "Requests": "Active supply requests in allocation order.",
    "Demand vs stock": "Unserved demand compared with available stock, per item.",
    "Audit log": "Every backend action and its real outcome, newest first.",
}

LOGO = (
    '<svg width="34" height="34" viewBox="0 0 32 32" aria-hidden="true">'
    '<defs><linearGradient id="rlg" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#3b82f6"/>'
    '<stop offset="1" stop-color="#06b6d4"/></linearGradient></defs>'
    '<rect width="32" height="32" rx="9" fill="url(#rlg)"/>'
    '<path d="M9 12.5 16 9l7 3.5v7L16 23l-7-3.5z" fill="none" stroke="#fff" stroke-width="1.8" '
    'stroke-linejoin="round"/><path d="M9 12.5 16 16l7-3.5M16 16v7" fill="none" stroke="#fff" '
    'stroke-width="1.8" stroke-linejoin="round"/></svg>'
)

# Our own class names, plus a few Streamlit test ids (data-testid) for the sidebar, chat bubbles and
# buttons. A Streamlit upgrade that renames a test id can at worst bring back the default look.
STYLE = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&display=swap');

/* ---------- base ---------- */
.stApp, .stApp p, .stApp li, .stApp label, .stApp input, .stApp textarea, .stApp button,
.stApp [data-testid="stMarkdownContainer"], .stApp [data-testid="stCaptionContainer"] {
    font-family: 'Inter', 'Segoe UI', system-ui, -apple-system, sans-serif;}
.stApp {background: #f3f5fa;}
header[data-testid="stHeader"] {background: transparent;}
.block-container {padding-top: 4.2rem; padding-bottom: 1rem; max-width: 1400px;}

/* ---------- sidebar: dark navy panel ---------- */
section[data-testid="stSidebar"] {background: linear-gradient(180deg, #0b1630 0%, #13254a 100%);}
section[data-testid="stSidebar"][aria-expanded="true"] {width: 250px !important; min-width: 250px !important;}
[data-testid="stSidebarHeader"] {height: 2.4rem; padding-top: 0.5rem; padding-bottom: 0;}
[data-testid="stSidebarHeader"] button, [data-testid="stSidebarCollapseButton"] button {color: #9fb0d0;}
[data-testid="stSidebarUserContent"] {padding-top: 0;}
section[data-testid="stSidebar"] p, section[data-testid="stSidebar"] span:not(.rl-badge) {color: #c7d2e6;}
section[data-testid="stSidebar"] .rl-section {font-size: 0.68rem; font-weight: 700; letter-spacing: 0.12em;
    text-transform: uppercase; color: #6f84ad !important; margin: 1.1rem 0 0.45rem 0.2rem;}
section[data-testid="stSidebar"] .rl-section.rl-first {margin-top: 0;}
/* menu links */
section[data-testid="stSidebar"] [data-testid="stElementContainer"]:has([data-testid="stPageLink"]) {
    margin-bottom: -0.8rem;}
section[data-testid="stSidebar"] [data-testid="stPageLink"] a {padding: 0.45rem 0.7rem; border-radius: 10px;
    border-left: 3px solid transparent; transition: background 0.15s ease;}
section[data-testid="stSidebar"] [data-testid="stPageLink"] a:hover {background: rgba(255,255,255,0.07);}
section[data-testid="stSidebar"] [data-testid="stPageLink"] a p,
section[data-testid="stSidebar"] [data-testid="stPageLink"] a span {color: #c7d2e6 !important;}
section[data-testid="stSidebar"] .st-key-rl-nav-on [data-testid="stPageLink"] a {
    background: rgba(96,165,250,0.16); border-left-color: #60a5fa;}
section[data-testid="stSidebar"] .st-key-rl-nav-on [data-testid="stPageLink"] a p,
section[data-testid="stSidebar"] .st-key-rl-nav-on [data-testid="stPageLink"] a span {
    color: #ffffff !important; font-weight: 600;}
/* session buttons */
section[data-testid="stSidebar"] button[kind="secondary"], section[data-testid="stSidebar"] [data-testid="stBaseButton-secondary"] {
    background: rgba(255,255,255,0.05); border: 1px solid rgba(255,255,255,0.12); border-radius: 10px;}
section[data-testid="stSidebar"] [data-testid="stBaseButton-secondary"]:hover {
    background: rgba(255,255,255,0.11); border-color: rgba(96,165,250,0.6);}
section[data-testid="stSidebar"] [data-testid="stBaseButton-secondary"] p,
section[data-testid="stSidebar"] [data-testid="stBaseButton-secondary"] span {color: #e2e8f5 !important;}
.rl-note-s {font-size: 0.7rem; color: #7d90b6 !important; margin: 0.2rem 0;}
section[data-testid="stSidebar"] code {background: rgba(255,255,255,0.08); color: #93c5fd;}

/* ---------- app bar: full-width white bar fixed across the top ---------- */
[data-testid="stDecoration"] {display: none;}
.rl-appbar {position: fixed; top: 0; right: 0; left: 250px; height: 64px; z-index: 999;
            display: flex; align-items: center; justify-content: space-between; gap: 1rem;
            padding: 0 4.25rem 0 1.75rem; background: #ffffff; border-bottom: 1px solid #e5e7eb;
            box-shadow: 0 1px 3px rgba(15,23,42,0.05);}
.stApp:has(section[data-testid="stSidebar"][aria-expanded="false"]) .rl-appbar {left: 0; padding-left: 4rem;}
.rl-appbar-l {display: flex; align-items: center; gap: 1rem; min-width: 0;}
.rl-brand {display: flex; align-items: center; gap: 0.6rem; font-size: 1.35rem; font-weight: 800;
           letter-spacing: -0.03em; color: #0f172a; white-space: nowrap;}
.rl-brand em {font-style: normal; background: linear-gradient(90deg, #2563eb, #0891b2);
              -webkit-background-clip: text; background-clip: text; color: transparent;}
.rl-sep {width: 1px; height: 30px; background: #d6dbe5;}
.rl-crumb {display: flex; flex-direction: column; min-width: 0;}
.rl-crumb b {font-size: 1.02rem; font-weight: 600; color: #1e293b; white-space: nowrap;}
.rl-crumb span {font-size: 0.78rem; color: #64748b; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;}
.rl-chip {display: inline-flex; align-items: center; gap: 0.5rem; font-size: 0.74rem; font-weight: 600;
          color: #166534; background: #f0fdf4; border: 1px solid #bbf7d0; border-radius: 999px;
          padding: 0.35rem 0.85rem; white-space: nowrap;}
.rl-dot {width: 7px; height: 7px; border-radius: 50%; background: #22c55e; display: inline-block;
         box-shadow: 0 0 0 3px rgba(34,197,94,0.2);}
@media (max-width: 1000px) {.rl-crumb span {display: none;}}
@media (max-width: 760px) {.rl-appbar {left: 0; padding-left: 4rem;} .rl-chip, .rl-sep, .rl-crumb {display: none;}}

/* ---------- KPI cards ---------- */
.rl-cards {display: grid; grid-template-columns: repeat(4, 1fr); gap: 0.9rem; margin-bottom: 1rem;}
.rl-card {background: #ffffff; border-radius: 16px; padding: 0.85rem 1rem; display: flex; gap: 0.85rem;
          align-items: center; border: 1px solid #e6eaf3;
          box-shadow: 0 1px 2px rgba(15,23,42,0.04), 0 6px 20px -8px rgba(15,23,42,0.08);
          transition: transform 0.15s ease, box-shadow 0.15s ease;}
.rl-card:hover {transform: translateY(-2px); box-shadow: 0 12px 28px -10px rgba(15,23,42,0.18);}
.rl-ico {flex: 0 0 44px; height: 44px; border-radius: 12px; display: flex; align-items: center;
         justify-content: center; background: var(--tint); color: var(--accent);}
.rl-card .k {font-size: 0.74rem; font-weight: 600; color: #64748b;}
.rl-card .v {font-size: 1.55rem; font-weight: 800; color: #0f172a; line-height: 1.15; letter-spacing: -0.02em;
             font-variant-numeric: tabular-nums;}
.rl-card .h {font-size: 0.7rem; color: #94a3b8;}

/* ---------- chat ---------- */
[data-testid="stLayoutWrapper"]:has(> .st-key-rl-chat) {
    height: max(240px, calc(100vh - 345px)) !important;
    flex: 0 0 max(240px, calc(100vh - 345px)) !important;}
/* slim stats strip above the chat */
.rl-strip {display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 0.6rem; margin-bottom: 0.7rem;}
.rl-stat {display: flex; align-items: center; gap: 0.55rem; min-width: 0; background: #ffffff;
          border: 1px solid #e6eaf3; border-radius: 12px; padding: 0.4rem 0.7rem;
          box-shadow: 0 1px 2px rgba(15,23,42,0.04);}
.rl-stat .rl-ico {flex: 0 0 28px; height: 28px; border-radius: 8px;}
.rl-stat .rl-ico svg {width: 16px; height: 16px;}
.rl-stat b {font-size: 1.05rem; font-weight: 800; color: #0f172a; font-variant-numeric: tabular-nums;}
.rl-stat .lbl {font-size: 0.76rem; color: #64748b; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;}
@media (max-width: 760px) {.rl-strip {grid-template-columns: repeat(2, minmax(0, 1fr));}}
.st-key-rl-chat {height: 100% !important; background: #ffffff; border-radius: 18px !important;
                 border: 1px solid #e6eaf3 !important; box-shadow: 0 6px 20px -10px rgba(15,23,42,0.12);}
.st-key-rl-chat [data-testid="stChatMessage"] {background: transparent; padding: 0.25rem 0.2rem; gap: 0.6rem;}
.st-key-rl-chat [data-testid="stChatMessageAvatarCustom"] {border-radius: 50%; width: 2.1rem; height: 2.1rem;
    background: linear-gradient(135deg, #1e3a8a, #2563eb); color: #fff; border: none;}
.st-key-rl-chat [data-testid="stChatMessageContent"] {background: #f6f8fc; border: 1px solid #e8edf6;
    border-radius: 4px 16px 16px 16px; padding: 0.6rem 0.95rem; max-width: 82%; flex: 0 1 auto;
    margin: 0 !important;
    border-left: 3px solid #cbd5e1;}
.st-key-rl-chat [data-testid="stChatMessageContent"]:has(.rl-success)   {border-left-color: #16a34a;}
.st-key-rl-chat [data-testid="stChatMessageContent"]:has(.rl-simulated) {border-left-color: #2563eb;}
.st-key-rl-chat [data-testid="stChatMessageContent"]:has(.rl-failed)    {border-left-color: #dc2626;}
.st-key-rl-chat [data-testid="stChatMessageContent"]:has(.rl-pending)   {border-left-color: #d97706;}
/* user turns: right-aligned blue bubble */
.st-key-rl-chat [data-testid="stChatMessage"]:has(.rl-u) {flex-direction: row-reverse; justify-content: flex-start;}
.st-key-rl-chat [data-testid="stChatMessage"]:has(.rl-u) [data-testid="stChatMessageAvatarCustom"] {
    background: #e2e8f0; color: #334155;}
.st-key-rl-chat [data-testid="stChatMessage"]:has(.rl-u) [data-testid="stChatMessageContent"] {
    background: linear-gradient(135deg, #2563eb, #1d4ed8); border: none; color: #fff;
    border-radius: 16px 4px 16px 16px;}
.st-key-rl-chat [data-testid="stChatMessage"]:has(.rl-u) [data-testid="stChatMessageContent"] p {color: #fff;}
.st-key-rl-chat [data-testid="stChatMessageContent"] [data-testid="stElementContainer"]:has(.rl-u) {display: none;}
/* chat input */
[data-testid="stChatInput"] {border-radius: 14px !important; box-shadow: 0 8px 24px -12px rgba(37,99,235,0.35);}
/* quick-reply and example buttons */
.stApp .block-container [data-testid="stBaseButton-secondary"] {border-radius: 10px; border-color: #dbe3f0;
    background: #ffffff;}
.stApp .block-container [data-testid="stBaseButton-secondary"]:hover {border-color: #2563eb; color: #2563eb;}
.stApp .block-container [data-testid="stBaseButton-primary"] {border-radius: 10px;
    background: linear-gradient(135deg, #2563eb, #1d4ed8); border: none;
    box-shadow: 0 6px 16px -6px rgba(37,99,235,0.6);}
[data-testid="stExpander"] details {border-radius: 12px; background: #ffffff; border-color: #e6eaf3;}

/* ---------- badges ---------- */
.rl-badge {display: inline-block; font-size: 0.66rem; font-weight: 700; letter-spacing: 0.06em;
           border-radius: 999px; padding: 0.16rem 0.6rem; margin-bottom: 0.3rem;}
.rl-success   {background: #dcfce7; color: #166534;}
.rl-simulated {background: #dbeafe; color: #1e40af;}
.rl-failed    {background: #fee2e2; color: #991b1b;}
.rl-pending   {background: #fef3c7; color: #92400e;}
.rl-key {display: flex; flex-direction: column; gap: 0.45rem; font-size: 0.72rem; margin-bottom: 1rem;}
.rl-key-row {display: flex; align-items: center; gap: 0.5rem; white-space: nowrap;}
.rl-key-row span:not(.rl-badge) {color: #a9b8d6 !important;}
.rl-key .rl-badge {margin: 0; font-size: 0.56rem; padding: 0.14rem 0.5rem; justify-self: start;}
.rl-key-row span:not(.rl-badge) {line-height: 1.25;}

/* ---------- data pages ---------- */
.rl-section {font-size: 0.72rem; font-weight: 700; letter-spacing: 0.1em; color: #64748b;
             text-transform: uppercase; margin: 0 0 0.4rem 0;}
[data-testid="stDataFrame"], [data-testid="stVegaLiteChart"] {background: #ffffff; border-radius: 14px;
    border: 1px solid #e6eaf3; overflow: hidden; box-shadow: 0 6px 20px -12px rgba(15,23,42,0.12);}
.rl-live {display: flex; align-items: center; gap: 0.5rem; font-size: 0.76rem; color: #64748b; margin-top: 0.4rem;}
.rl-loc {font-size: 0.82rem; color: #1e293b; margin-bottom: 0.3rem;}
.rl-loc .p {display: inline-block; font-size: 0.66rem; font-weight: 700; border-radius: 999px;
            padding: 0.08rem 0.5rem; margin-right: 0.45rem; background: #e2e8f0; color: #475569;}
.rl-loc .p1 {background: #fee2e2; color: #991b1b;}
.rl-loc .p2 {background: #fef3c7; color: #92400e;}
.rl-legend-row {display: flex; flex-wrap: wrap; gap: 0.5rem 1.3rem; font-size: 0.82rem;
                color: #64748b; margin-top: 0.6rem; align-items: center;}
.rl-legend-row .rl-loc {margin: 0;}
.block-container .rl-note-s {color: #94a3b8 !important;}

@media (max-width: 900px) {.rl-cards {grid-template-columns: repeat(2, 1fr);}
}
</style>
"""


@st.cache_resource
def get_orchestrator() -> Orchestrator:
    """One orchestrator for the whole app. It holds no open database
    connection, so sharing it between reruns and sessions is safe."""
    return Orchestrator(load_settings())


def start_session() -> None:
    st.session_state.dialogue_state = Orchestrator.new_state()
    st.session_state.messages = [{"role": "assistant", "text": WELCOME}]


def submit(orchestrator: Orchestrator, text: str) -> None:
    """Send one message through the pipeline, store the replies, redraw."""
    st.session_state.messages.append({"role": "user", "text": text})
    for reply in orchestrator.handle_message(text, st.session_state.dialogue_state):
        st.session_state.messages.append({"role": "assistant", "text": reply.text})
    st.rerun()  # redraw so the numbers and tables show the new database state


def load_data(db_path: str):
    """Read what the dashboard shows. Returns None if the database is unreachable."""
    try:
        conn = repo.connect(db_path)
        try:
            return repo.list_stock(conn), repo.list_requests(conn), repo.list_audit(conn, 25)
        finally:
            conn.close()
    except Exception as exc:  # the chat must still work if the panels cannot load
        st.error("Could not read the database: {}".format(exc))
        return None


# ------------------------------------------------------------------ parts --
def draw_header(title: str) -> None:
    """Full-width bar across the top: brand, current page, data-status chip."""
    st.markdown(STYLE, unsafe_allow_html=True)
    st.markdown(
        '<div class="rl-appbar"><div class="rl-appbar-l">'
        '<div class="rl-brand">{}<span>Relief<em>Link</em></span></div><div class="rl-sep"></div>'
        '<div class="rl-crumb"><b>{}</b><span>{}</span></div></div>'
        '<span class="rl-chip" title="All data is synthetic; stock is reserved in the database, '
        'nothing is dispatched"><span class="rl-dot"></span>Synthetic data · simulated dispatch</span>'
        '</div>'.format(LOGO, html.escape(title), html.escape(PAGE_INFO.get(title, ""))),
        unsafe_allow_html=True,
    )


CARD_ICONS = {
    "requests": _SVG.format('<rect x="5" y="3" width="14" height="18" rx="2"/><path d="M9 7h6M9 11h6M9 15h4"/>'),
    "waiting": _SVG.format('<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>'),
    "allocated": _SVG.format('<circle cx="12" cy="12" r="9"/><path d="m8 12 3 3 5-6"/>'),
    "reserved": _SVG.format('<path d="M21 8 12 3 3 8v8l9 5 9-5z"/><path d="m3 8 9 5 9-5M12 13v8"/>'),
}


def draw_cards(metrics, compact: bool = False) -> None:
    """Four headline numbers. compact=True draws a slim one-line strip (Assistant page),
    so the conversation keeps most of the screen."""
    # (title, value, hint, icon, accent, tint); every value is an integer from the database
    cards = [
        ("Active requests", metrics["active_requests"], "open, partial or allocated", "requests",
         "#2563eb", "#dbeafe"),
        ("Awaiting allocation", metrics["awaiting_allocation"], "need stock reserved", "waiting",
         "#d97706", "#fef3c7"),
        ("Allocated (simulated)", metrics["allocated"], "fully reserved", "allocated", "#16a34a", "#dcfce7"),
        ("Units reserved", metrics["units_reserved"], "held in the warehouse", "reserved",
         "#7c3aed", "#ede9fe"),
    ]
    if compact:
        short = {"Allocated (simulated)": "Allocated", "Awaiting allocation": "Awaiting"}
        short_cards = [(short.get(c[0], c[0]),) + c[1:] for c in cards]
        chips = "".join(
            '<div class="rl-stat" style="--accent:{};--tint:{}" title="{}: {}"><span class="rl-ico">{}</span>'
            '<b>{:,}</b><span class="lbl">{}</span></div>'.format(
                accent, tint, title, hint, CARD_ICONS[icon], int(value), title)
            for title, value, hint, icon, accent, tint in short_cards)
        st.markdown('<div class="rl-strip">{}</div>'.format(chips), unsafe_allow_html=True)
        return
    tiles = "".join(
        '<div class="rl-card" style="--accent:{};--tint:{}"><div class="rl-ico">{}</div><div>'
        '<div class="k">{}</div><div class="v">{:,}</div><div class="h">{}</div></div></div>'.format(
            accent, tint, CARD_ICONS[icon], title, int(value), hint)
        for title, value, hint, icon, accent, tint in cards)
    st.markdown('<div class="rl-cards">{}</div>'.format(tiles), unsafe_allow_html=True)


def draw_message(message: dict) -> None:
    with st.chat_message(message["role"], avatar=AVATARS[message["role"]]):
        if message["role"] == "user":
            # An empty, static marker lets the CSS draw user turns as right-aligned bubbles.
            st.markdown('<span class="rl-u"></span>', unsafe_allow_html=True)
            st.markdown(message["text"])  # plain Markdown: any HTML typed by the user is escaped
            return
        label, body = ui.split_label(message["text"])
        if label is not None:
            st.markdown(ui.badge_html(label), unsafe_allow_html=True)
        st.markdown(body)


def draw_conversation(orchestrator: Orchestrator) -> None:
    # Fixed height is the fallback; the CSS rule on .st-key-rl-chat fits it to the window.
    with st.container(height=360, border=True, key="rl-chat"):
        for message in st.session_state.messages:
            draw_message(message)

    # A decision is waiting: offer the valid answers as buttons.
    replies = ui.quick_replies(st.session_state.dialogue_state.pending)
    if replies:
        st.caption(":material/pending_actions: A decision is waiting. Choose an option or type your answer.")
        columns = st.columns(len(replies))
        for index, (column, (caption, answer)) in enumerate(zip(columns, replies, strict=True)):
            if column.button(caption, key="reply_" + answer, width="stretch",
                             type="primary" if index == 0 else "secondary"):
                submit(orchestrator, answer)

    text = st.chat_input("Ask about stock, raise a request, or allocate supplies")
    if text is not None:
        submit(orchestrator, text)

    with st.expander("Try an example", icon=":material/lightbulb:"):
        columns = st.columns(2)
        for index, example in enumerate(ui.EXAMPLES):
            if columns[index % 2].button(example, key="example_{}".format(index), width="stretch"):
                submit(orchestrator, example)


DEMAND_COLOURS = {"Open demand": "#f47230", "Available stock": "#257de0"}  # validated pair


def demand_chart(rows):
    """Grouped bars per item: unserved demand next to available stock."""
    long = pd.DataFrame(
        [{"Item": r["item"], "Measure": measure, "Units": r[key], "Unit": r["unit"]}
         for r in rows for measure, key in (("Open demand", "demand"), ("Available stock", "available"))])
    order = list(DEMAND_COLOURS)
    base = alt.Chart(long).encode(
        y=alt.Y("Item:N", sort=[r["item"] for r in rows], title=None,
                axis=alt.Axis(labelFontSize=13, labelColor="#1c2430", ticks=False, domain=False)),
        yOffset=alt.YOffset("Measure:N", sort=order, scale=alt.Scale(paddingInner=0.15)),
    )
    bars = base.mark_bar(cornerRadiusEnd=4).encode(
        x=alt.X("Units:Q", title="Units",
                axis=alt.Axis(grid=True, gridColor="#eef1f5", domain=False, tickCount=5)),
        color=alt.Color("Measure:N", sort=order,
                        scale=alt.Scale(domain=order, range=[DEMAND_COLOURS[m] for m in order]),
                        legend=alt.Legend(orient="top", title=None, labelFontSize=13, symbolType="square")),
        tooltip=[alt.Tooltip("Item:N"), alt.Tooltip("Measure:N"), alt.Tooltip("Units:Q", format=","),
                 alt.Tooltip("Unit:N")],
    )
    labels = base.mark_text(align="left", dx=4, fontSize=11, color="#5b6472").encode(
        x="Units:Q", text=alt.Text("Units:Q", format=","))
    return (bars + labels).properties(height=alt.Step(15)).configure_view(stroke=None)


REFRESH_SECONDS = 3

# Short meanings for the label key under the chat; the full ones show as the badge tooltip.
SHORT_MEANING = {
    "SUCCESS": "Saved",
    "SIMULATED": "Reserved only",
    "FAILED": "No change",
    "PENDING APPROVAL": "Needs decision",
}


@st.fragment(run_every=REFRESH_SECONDS)
def live_cards(db_path: str, compact: bool = False) -> None:
    """The headline numbers, re-read on the same cycle as the tables so the two never disagree."""
    data = load_data(db_path)
    if data is not None:
        draw_cards(ui.dashboard_metrics(data[0], data[1]), compact=compact)


def refresh_note() -> None:
    st.markdown('<div class="rl-live"><span class="rl-dot"></span>Live · refreshed from the database '
                'every {} seconds</div>'.format(REFRESH_SECONDS), unsafe_allow_html=True)


# ------------------------------------------------------------------ pages --
# The database pages re-read SQLite every few seconds (st.fragment), so changes made
# in another browser tab or from the terminal show up without a click.
def assistant_page() -> None:
    draw_conversation(get_orchestrator())


def status_key_html() -> str:
    """The four status labels and what each means, for the sidebar."""
    return '<div class="rl-key">' + "".join(
        '<div class="rl-key-row">{}<span>{}</span></div>'.format(ui.badge_html(label), SHORT_MEANING[label])
        for label in ui.STATUS_BADGES) + "</div>"


@st.fragment(run_every=REFRESH_SECONDS)
def live_stock(db_path: str) -> None:
    data = load_data(db_path)
    if data is None:
        return
    st.dataframe(
        ui.stock_rows(data[0]),
        hide_index=True,
        width="stretch",
        column_config={
            "Committed": st.column_config.ProgressColumn(
                "Committed", help="Share of stock on hand that is reserved",
                min_value=0, max_value=100, format="%d%%"),
        },
    )
    st.caption("Available = on hand minus reserved. Reserved stock has not left the warehouse.")


def stock_page() -> None:
    live_stock(get_orchestrator().settings.db_path)
    refresh_note()


@st.fragment(run_every=REFRESH_SECONDS)
def live_requests(db_path: str) -> None:
    data = load_data(db_path)
    if data is None:
        return
    if data[1]:
        st.dataframe(ui.request_rows(data[1]), hide_index=True, width="stretch")
        st.caption("Sorted in allocation order: most urgent location first, then oldest.")
    else:
        st.info("There are no active requests.")


def requests_page() -> None:
    orchestrator = get_orchestrator()
    live_requests(orchestrator.settings.db_path)
    locations = sorted(orchestrator.catalog.locations, key=lambda loc: (loc.priority, loc.name))
    st.markdown(
        '<p class="rl-section" style="margin-top:0.8rem">Location priority</p>'
        '<div class="rl-legend-row">' + "".join(
            '<span class="rl-loc"><span class="p p{0}">P{0}</span>{1}</span>'.format(
                loc.priority, html.escape(loc.name)) for loc in locations)
        + '</div><div class="rl-note-s">P1 is served first when stock is allocated.</div>',
        unsafe_allow_html=True)
    refresh_note()


@st.fragment(run_every=REFRESH_SECONDS)
def live_demand(db_path: str) -> None:
    data = load_data(db_path)
    if data is None:
        return
    rows = ui.demand_vs_supply(data[0], data[1])
    st.altair_chart(demand_chart(rows), width="stretch")
    st.dataframe(
        [{"Item": r["item"], "Open demand": r["demand"], "Available stock": r["available"],
          "Status": "Short by {:,} {}".format(r["gap"], r["unit"]) if r["gap"] else "Sufficient"}
         for r in rows],
        hide_index=True, width="stretch")
    st.caption("Open demand = what open, partly allocated and wait-listed requests still need. "
               "A shortage means allocation will stop at the available stock and ask you to decide.")


def demand_page() -> None:
    live_demand(get_orchestrator().settings.db_path)
    refresh_note()


@st.fragment(run_every=REFRESH_SECONDS)
def live_audit(db_path: str) -> None:
    data = load_data(db_path)
    if data is None:
        return
    st.dataframe(ui.audit_rows(data[2]), hide_index=True, width="stretch")


def audit_page() -> None:
    live_audit(get_orchestrator().settings.db_path)
    refresh_note()


PAGES = [
    st.Page(assistant_page, title="Assistant", icon=":material/forum:", url_path="assistant", default=True),
    st.Page(stock_page, title="Stock", icon=":material/inventory_2:", url_path="stock"),
    st.Page(requests_page, title="Requests", icon=":material/assignment:", url_path="requests"),
    st.Page(demand_page, title="Demand vs stock", icon=":material/bar_chart:", url_path="demand"),
    st.Page(audit_page, title="Audit log", icon=":material/receipt_long:", url_path="audit"),
]


def draw_sidebar(orchestrator: Orchestrator, current_title: str) -> None:
    with st.sidebar:
        st.markdown('<p class="rl-section rl-first">Menu</p>', unsafe_allow_html=True)
        for page in PAGES:
            if page.title == current_title:
                with st.container(key="rl-nav-on"):  # CSS highlights the current page
                    st.page_link(page, width="stretch")
            else:
                st.page_link(page, width="stretch")

        st.markdown('<p class="rl-section">Session</p>', unsafe_allow_html=True)
        if st.button("New chat", icon=":material/add_comment:", width="stretch",
                     help="Clear the conversation; the database is kept"):
            start_session()
            st.rerun()
        if st.button("Reset data", icon=":material/restart_alt:", width="stretch",
                     help="Restore the seeded stock and the six starting requests"):
            reset_database(orchestrator.settings.db_path)
            start_session()
            st.rerun()
        st.download_button(
            "Transcript", ui.transcript_markdown(st.session_state.messages), icon=":material/download:",
            file_name="relieflink_transcript.md", mime="text/markdown", width="stretch",
            help="Download this conversation as Markdown")
        st.markdown('<p class="rl-section">Status labels</p>' + status_key_html(), unsafe_allow_html=True)
        st.markdown(
            '<div class="rl-note-s">Understanding engine: <code>{}</code><br>Synthetic data</div>'.format(
                html.escape(orchestrator.parser.backend)),
            unsafe_allow_html=True)


def main() -> None:
    orchestrator = get_orchestrator()
    if "messages" not in st.session_state:
        start_session()

    page = st.navigation(PAGES, position="hidden")  # the menu itself is drawn in draw_sidebar
    draw_header(page.title)
    live_cards(orchestrator.settings.db_path, compact=page.title == "Assistant")
    draw_sidebar(orchestrator, page.title)
    page.run()


main()
