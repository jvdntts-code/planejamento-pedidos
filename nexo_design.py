"""NEXO: identidade visual, menu e atalhos. Sem regras de negócio."""
import streamlit as st

CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&display=swap');
html, body, .stApp, .stApp button, .stApp input, .stApp textarea,
.stApp select, .stApp label {
    font-family: Inter, system-ui, -apple-system, sans-serif;
}
.block-container {max-width:1680px; padding:1.4rem 1.6rem 2rem;}
[data-testid="stHeader"] {background:transparent;}
[data-testid="stMainBlockContainer"] > [data-testid="stVerticalBlock"] {gap:.65rem;}
h1,h2,h3 {letter-spacing:-.035em; font-weight:700;}
h1 {font-size:clamp(1.45rem,2.3vw,1.85rem) !important; line-height:1.2; padding:.15rem 0 .3rem;}
h2 {font-size:1.22rem !important; padding:.2rem 0;}
h3 {font-size:1.02rem !important; padding:.2rem 0;}
[data-testid="stCaptionContainer"] {font-size:.79rem; line-height:1.45;}
[data-testid="stSidebar"] {border-right:1px solid rgba(148,163,184,.16);}
[data-testid="stSidebarContent"] {padding-top:0;}
[data-testid="stSidebarHeader"] {padding:.35rem .5rem .1rem;}
[data-testid="stSidebarUserContent"] {padding-top:.5rem !important; padding-bottom:1rem;}
[data-testid="stSidebar"] [data-testid="stVerticalBlock"] {gap:.2rem;}
.nexo-brand {display:flex;align-items:center;gap:.65rem;padding:.2rem .4rem .6rem;}
.nexo-mark {display:grid;place-items:center;width:33px;height:33px;flex-shrink:0;
    background:#2563eb;color:#fff;border-radius:8px;font-size:18px;font-weight:800;}
.nexo-title {font-size:1.5rem;font-weight:800;letter-spacing:-.065em;line-height:1.1;}
.nexo-by {font-size:.65rem;opacity:.65;font-weight:500;margin-left:.35rem;}
.nexo-nav-separator {border-top:1px solid rgba(148,163,184,.19);height:1px;margin:.35rem .4rem;}
/* Real buttons, not radio controls. Scope to navigation, not other widgets. */
[data-testid="stSidebar"] [class*="st-key-nexo_nav_"] button,
[data-testid="stSidebar"] [data-testid="stButton"] > button {
    display:flex !important; justify-content:flex-start !important; align-items:center !important;
    text-align:left !important; min-height:2rem !important; padding:.34rem .65rem !important;
    border-radius:6px; box-shadow:none;
}
[data-testid="stSidebar"] [data-testid="stButton"] button > div,
[data-testid="stSidebar"] [data-testid="stButton"] button [data-testid="stMarkdownContainer"] {
    text-align:left !important; justify-content:flex-start !important;
}
[data-testid="stSidebar"] [data-testid="stButton"] button p {
    margin:0 !important; font-size:.82rem; font-weight:500; text-align:left !important;
}
[data-testid="stSidebar"] [class*="st-key-nexo_nav_"] button[kind="secondary"],
[data-testid="stSidebar"] [class*="st-key-nexo_nav_"] button[data-testid="stBaseButton-secondary"] {
    border-color:transparent !important; background:transparent !important;
}
[data-testid="stSidebar"] [class*="st-key-nexo_nav_"] button[kind="secondary"]:hover,
[data-testid="stSidebar"] [class*="st-key-nexo_nav_"] button[data-testid="stBaseButton-secondary"]:hover {
    background:rgba(148,163,184,.12) !important;
}
[data-testid="stSidebar"] [class*="st-key-nexo_nav_"] button[kind="primary"],
[data-testid="stSidebar"] [class*="st-key-nexo_nav_"] button[data-testid="stBaseButton-primary"] {
    background:#2563eb !important; border-color:#2563eb !important; color:#fff !important;
}
.nexo-sidebar-spacer {height:1px;border-top:1px solid rgba(148,163,184,.2);margin:.6rem .4rem .3rem;}
.nexo-sidebar-account {font-size:.8rem;font-weight:600;}
/* Home: each module is a single accessible clickable card. */
.nexo-home-group {font-size:.78rem;font-weight:600;color:inherit;opacity:.7;margin:.65rem 0 .1rem;}
[class*="st-key-nexo_home_"] button {
    min-height:5rem !important; padding:.75rem .9rem !important;
    justify-content:flex-start !important; align-items:flex-start !important;
    text-align:left !important; border:1px solid rgba(148,163,184,.28);
    border-radius:8px !important; box-shadow:none;
}
[class*="st-key-nexo_home_"] button > div,
[class*="st-key-nexo_home_"] button [data-testid="stMarkdownContainer"] {
    text-align:left !important; justify-content:flex-start !important;
}
[class*="st-key-nexo_home_"] button p {
    white-space:pre-line; text-align:left !important; margin:0; font-size:.81rem; line-height:1.6;
}
[class*="st-key-nexo_home_"] button strong {font-size:.94rem; font-weight:650;}
[class*="st-key-nexo_home_"] button:hover {border-color:#2563eb;}
/* Shared internal pages: keep analysis above decoration. */
[data-testid="stMetric"] {border:1px solid rgba(148,163,184,.2);border-radius:7px;
    padding:8px 11px;background:transparent;}
[data-testid="stMetricLabel"] {font-size:.75rem;opacity:.8;}
[data-testid="stMetricValue"] {font-size:clamp(1.1rem,1.8vw,1.65rem) !important;font-weight:700;
    letter-spacing:-.04em;font-variant-numeric:tabular-nums;}
[data-testid="stMetricDelta"] {font-size:.76rem;}
.stButton > button,.stDownloadButton > button,[data-testid="stFormSubmitButton"] button {
    border-radius:7px;box-shadow:none;min-height:2.05rem;font-weight:600;font-size:.84rem;
}
[data-testid="stPopover"] button {min-height:2.05rem;border-radius:7px;}
[data-testid="stFileUploaderDropzone"] {padding:.35rem .5rem !important;min-height:0 !important;border-radius:7px;}
[data-testid="stFileUploaderDropzoneInstructions"] {font-size:.74rem;}
[data-testid="stFileUploader"] [data-testid="stWidgetLabel"] p {font-size:.8rem;}
[data-testid="stExpander"],[data-testid="stForm"],[data-testid="stVerticalBlockBorderWrapper"] {
    border-radius:7px;box-shadow:none;
}
[data-testid="stExpander"] summary {padding:.45rem .7rem;}
[data-testid="stDataFrame"],[data-testid="stTable"] {border-radius:6px;overflow:hidden;}
[data-testid="stTabs"] [role="tablist"] {gap:.2rem;}
[data-testid="stTabs"] button[role="tab"] {font-size:.82rem;font-weight:600;padding:.35rem .6rem;}
[data-testid="stAlert"] {border-radius:7px;padding:.5rem .7rem;}
hr {margin:.5rem 0;opacity:.45;}
@media (max-width:768px) {
    .block-container {padding:1rem .8rem 2rem;}
    [data-testid="stMetric"] {padding:8px 10px;}
}
</style>
"""

# IDs originais preservados; apenas rótulos, ícones e descrições visuais.
GROUPS = [
    ("", [
        ("Início", "Início", ":material/home:", ""),
    ]),
    ("Planejamento", [
        ("Planejamento de Pedido", "Planejar compras", ":material/shopping_cart:", "Reposição de estoque"),
        ("Análise de Linha", "Análise de linha", ":material/inventory_2:", "Giro e cobertura"),
        ("Análise de Sell-out", "Sell-out", ":material/monitoring:", "Desempenho comercial"),
    ]),
    ("Operações", [
        ("Gestão de Pedidos", "Gestão de pedidos", ":material/receipt_long:", "Acompanhamento"),
        ("Análise de Pendências", "Pendências", ":material/schedule:", "Saldos e atrasos"),
        ("Auditoria de Compras", "Auditoria", ":material/fact_check:", "Conferência de compras"),
    ]),
    ("Ferramentas", [
        ("Consolidação de Preços", "Consolidar preços", ":material/table_view:", "Tabelas comerciais"),
        ("Minhas Tarefas", "Minhas tarefas", ":material/checklist:", "Agenda de trabalho"),
    ]),
]

def apply_design():
    st.markdown(CSS, unsafe_allow_html=True)


def visible_groups(is_admin):
    return [(group, [item for item in items if is_admin or item[0] != "Minhas Tarefas"])
            for group, items in GROUPS]


def navigate(name):
    st.session_state["nexo_pagina"] = name


def render_navigation(is_admin):
    groups = visible_groups(is_admin)
    allowed = {item[0] for _, items in groups for item in items}
    page = st.session_state.get("nexo_pagina", "Início")
    if page not in allowed:
        page = "Início"
        st.session_state["nexo_pagina"] = page
    st.sidebar.markdown("""
    <div class="nexo-brand"><span class="nexo-mark">N</span>
    <span class="nexo-title">NEXO</span></div>
    """, unsafe_allow_html=True)
    for gi, (_, items) in enumerate(groups):
        if gi:
            st.sidebar.markdown('<div class="nexo-nav-separator"></div>', unsafe_allow_html=True)
        for ii, (name, label, icon, _) in enumerate(items):
            st.sidebar.button(label, icon=icon, key=f"nexo_nav_{gi}_{ii}",
                              type="primary" if page == name else "secondary",
                              use_container_width=True, on_click=navigate, args=(name,))
    return page


def render_home(is_admin):
    st.title("Visão geral")
    for gi, (group, items) in enumerate(visible_groups(is_admin)[1:], start=1):
        st.markdown(f'<div class="nexo-home-group">{group}</div>', unsafe_allow_html=True)
        # Three columns on desktop; no duplicate shortcuts, descriptions or inner buttons.
        cols = st.columns(3, gap="small")
        for ii, (col, item) in enumerate(zip(cols, items)):
            name, label, icon, description = item
            col.button(f"**{label}**\n\n{description}", icon=icon,
                       key=f"nexo_home_{gi}_{ii}", use_container_width=True,
                       on_click=navigate, args=(name,))
