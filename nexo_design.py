"""Identidade visual compartilhada do NEXO; sem regras de negócio."""
import streamlit as st

CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&display=swap');
html, body, .stApp, .stApp button, .stApp input, .stApp textarea,
.stApp select, .stApp label, [data-testid="stSidebar"] {
    font-family: Inter, system-ui, -apple-system, sans-serif;
}
.block-container {
    max-width: 1680px; padding: 1.15rem 1.6rem 2rem;
}
[data-testid="stHeader"] {background: transparent;}
[data-testid="stMainBlockContainer"] > [data-testid="stVerticalBlock"] {gap: .7rem;}
h1,h2,h3 {letter-spacing:-.035em; font-weight:700;}
h1 {font-size:clamp(1.45rem,2.3vw,1.85rem) !important; line-height:1.2; padding:.15rem 0 .3rem;}
h2 {font-size:1.22rem !important; padding:.2rem 0;}
h3 {font-size:1.02rem !important; padding:.2rem 0;}
[data-testid="stMarkdownContainer"] p {line-height:1.48;}
[data-testid="stCaptionContainer"] {font-size:.79rem; line-height:1.45;}
[data-testid="stSidebar"] {border-right:1px solid rgba(148,163,184,.18);}
[data-testid="stSidebarContent"] {padding-top:0;}
[data-testid="stSidebarHeader"] {padding-top:.35rem; padding-bottom:.2rem;}
[data-testid="stSidebarUserContent"] {padding-top:.45rem !important; padding-bottom:1rem;}
[data-testid="stSidebar"] [data-testid="stVerticalBlock"] {gap:.22rem;}
[data-testid="stSidebar"] [data-testid="stMarkdownContainer"] p {margin:0;}
.nexo-brand {padding:.3rem .35rem .8rem; border-bottom:1px solid rgba(148,163,184,.24); margin:0 0 .45rem;}
.nexo-brand-line {display:flex; align-items:center; gap:.65rem;}
.nexo-mark {display:grid; place-items:center; flex-shrink:0; width:36px; height:36px; background:#2563eb;
    color:#fff; border-radius:9px; font-size:19px; font-weight:800; letter-spacing:-.07em;}
.nexo-title {font-size:1.45rem; font-weight:800; letter-spacing:-.065em; line-height:1.1;}
.nexo-by {font-size:.65rem; opacity:.65; font-weight:500; margin-left:.35rem;}
.nexo-subtitle {font-size:.7rem; letter-spacing:.01em; opacity:.76; margin-top:.28rem;}
.nexo-nav-group {display:block; font-size:.65rem; letter-spacing:.075em; font-weight:700;
    line-height:1.4; opacity:.73; padding:.65rem .55rem .22rem; margin:0; text-transform:uppercase;}
/* Preserve the native button interactions; align both the button and its inner label. */
[data-testid="stSidebar"] [data-testid="stButton"] button {
    justify-content:flex-start !important; text-align:left !important;
    min-height:2.1rem; padding:.35rem .65rem; border-radius:6px;
}
[data-testid="stSidebar"] [data-testid="stButton"] button [data-testid="stMarkdownContainer"] {
    text-align:left !important; width:100%;
}
[data-testid="stSidebar"] [data-testid="stButton"] button p {
    text-align:left !important; font-size:.82rem; font-weight:550; margin:0;
}
[data-testid="stSidebar"] [class*="st-key-nexo_nav_"] button[kind="secondary"] {
    border-color:transparent; background:transparent;
}
[data-testid="stSidebar"] [class*="st-key-nexo_nav_"] button[kind="secondary"]:hover {
    background:rgba(148,163,184,.15); border-color:transparent;
}
[data-testid="stSidebar"] [class*="st-key-nexo_nav_"] button[kind="primary"] {
    background:#2563eb; border-color:#2563eb; color:#fff;
}
.nexo-sidebar-spacer {height:0; border-top:1px solid rgba(148,163,184,.22); margin:.8rem 0 .25rem;}
.nexo-sidebar-account {font-size:.78rem; font-weight:650; opacity:.88;}
[data-testid="stMetric"] {border:1px solid rgba(148,163,184,.24);
    border-radius:8px; padding:9px 11px; background:rgba(148,163,184,.035);}
[data-testid="stMetricLabel"] {font-size:.75rem; opacity:.8;}
[data-testid="stMetricValue"] {font-size:clamp(1.1rem,1.8vw,1.65rem) !important; font-weight:700;
    letter-spacing:-.04em; font-variant-numeric:tabular-nums;}
[data-testid="stMetricDelta"] {font-size:.76rem;}
.stButton > button, .stDownloadButton > button, [data-testid="stFormSubmitButton"] button {
    border-radius:7px; box-shadow:none; min-height:2.15rem; font-weight:600; font-size:.84rem;
}
[data-testid="stFileUploaderDropzone"] {padding:.65rem .8rem; border-radius:7px;}
[data-testid="stFileUploaderDropzone"] button {font-size:.79rem;}
[data-testid="stExpander"], [data-testid="stForm"],
[data-testid="stVerticalBlockBorderWrapper"] {border-radius:8px; box-shadow:none;}
[data-testid="stExpander"] summary {padding:.45rem .7rem;}
[data-testid="stDataFrame"], [data-testid="stTable"] {border-radius:7px; overflow:hidden;}
[data-testid="stTabs"] [role="tablist"] {gap:.2rem;}
[data-testid="stTabs"] button[role="tab"] {font-size:.82rem; font-weight:600; padding:.35rem .6rem;}
[data-testid="stAlert"] {border-radius:7px; padding:.5rem .7rem;}
[data-testid="stProgress"] {margin:.05rem 0;}
hr {margin:.65rem 0; opacity:.45;}
.nexo-hero {padding:.5rem 0 1rem; margin-bottom:.25rem; border-bottom:1px solid rgba(148,163,184,.24);}
.nexo-hero h1 {margin:.2rem 0; font-size:2rem;}
.nexo-hero p {margin:.3rem 0 0; font-size:.87rem; opacity:.74;}
.nexo-eyebrow {font-size:.67rem; font-weight:700; letter-spacing:.11em; color:#64748b;}
.nexo-home-title {font-size:.93rem; font-weight:700; margin:0;}
.nexo-home-description {font-size:.78rem; opacity:.73; line-height:1.45; margin:.25rem 0 .15rem;}
.nexo-home-import {font-size:.68rem; opacity:.65; margin-top:.2rem;}
.nexo-module-caption {font-size:.7rem; color:#64748b; font-weight:550; letter-spacing:.02em;}
/* Native navigation rows: predictable spacing and left alignment. */
[data-testid="stSidebar"] [data-testid="stRadio"] [role="radiogroup"] {
    display:flex; flex-direction:column; gap:2px !important; align-items:stretch;
}
[data-testid="stSidebar"] [class*="st-key-nexo_group_choice_"] label {
    display:flex !important; align-items:center; justify-content:flex-start !important;
    width:100%; box-sizing:border-box; margin:0 !important;
    padding:5px 9px !important; min-height:30px; border-radius:6px;
}
[data-testid="stSidebar"] [class*="st-key-nexo_group_choice_"] label:has(input:checked) {
    background:#2563eb; color:#fff;
}
[data-testid="stSidebar"] [class*="st-key-nexo_group_choice_"] label:has(input:checked) p {color:#fff;}
[data-testid="stSidebar"] [class*="st-key-nexo_group_choice_"] label:hover {background-color:rgba(148,163,184,.17);}
[data-testid="stSidebar"] [class*="st-key-nexo_group_choice_"] label:has(input:checked):hover {background:#2563eb;}
[data-testid="stSidebar"] [class*="st-key-nexo_group_choice_"] label p {
    font-size:.82rem; text-align:left; margin:0; line-height:1.3;
}
[data-testid="stSidebar"] [class*="st-key-nexo_group_choice_"] [data-testid="stWidgetLabel"] {display:none;}
[data-testid="stSidebar"] [data-testid="stSidebarUserContent"] {padding-top:.25rem !important;}
.nexo-nav-group {padding:.4rem .55rem .05rem;}
/* Keep drag/drop, upload buttons and file removal accessible. */
[data-testid="stFileUploaderDropzone"] {padding:.35rem .5rem !important; min-height:0 !important;}
[data-testid="stFileUploaderDropzone"] [data-testid="stFileUploaderDropzoneInstructions"] {
    font-size:.74rem;
}
[data-testid="stFileUploader"] [data-testid="stWidgetLabel"] p {font-size:.8rem;}
[data-testid="stPopover"] button {min-height:2.1rem; border-radius:7px;}

@media (max-width: 768px) {
    .block-container {padding:1rem .8rem 2rem;}
    .nexo-hero h1 {font-size:1.65rem;}
    [data-testid="stMetric"] {padding:8px 10px;}
}
</style>
"""

# Cada entrada mantém o identificador de navegação original do app.
GROUPS = [
    ("Workspace", [
        ("Início", "Visão geral", "◈", "", ""),
    ]),
    ("Planejamento", [
        ("Planejamento de Pedido", "Planejar compras", "▤", "Análise parcial do pedido", "Reposição por filial e quantidade sugerida."),
        ("Análise de Linha", "Análise de linha", "▦", "Produtos por marca + vendas", "Cobertura, curva ABC e rupturas."),
        ("Análise de Sell-out", "Sell-out", "↗", "Relatórios mensais de vendas", "Evolução de vendas por loja e marca."),
    ]),
    ("Operações", [
        ("Gestão de Pedidos", "Gestão de pedidos", "▣", "Pedidos em PDF", "Pedidos, fornecedores e histórico."),
        ("Análise de Pendências", "Pendências", "◷", "Relação geral de pendências", "Atrasos e prioridades de acompanhamento."),
        ("Auditoria de Compras", "Auditoria de compras", "✓", "Pedido + NF; cotação opcional", "Atendimento e divergências de faturamento."),
    ]),
    ("Ferramentas", [
        ("Consolidação de Preços", "Consolidar preços", "≡", "Listas ZM em Excel ou ZIP", "Base para PROCV e condições comerciais."),
        ("Minhas Tarefas", "Minhas tarefas", "☷", "Agenda pessoal", "Acompanhe prazos e atividades."),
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
    <div class="nexo-brand">
        <div class="nexo-brand-line"><div class="nexo-mark">N</div>
        <div><div class="nexo-title">NEXO<span class="nexo-by">by JVN</span></div>
        <div class="nexo-subtitle">Inteligência em compras</div></div></div>
    </div>
    """, unsafe_allow_html=True)
    # Native radios keep left alignment and keyboard navigation independently of
    # button DOM changes across Streamlit releases. One active group at a time.
    for gi,(group,items) in enumerate(groups):
        names=[item[0] for item in items]
        labels={item[0]:f"{item[2]}  {item[1]}" for item in items}
        key=f"nexo_group_choice_{gi}"
        current=page if page in names else None
        if st.session_state.get(key)!=current:
            st.session_state[key]=current
        if gi:
            st.sidebar.markdown(f'<div class="nexo-nav-group">{group}</div>',unsafe_allow_html=True)
        def select_group(widget_key=key):
            selected=st.session_state.get(widget_key)
            if selected:
                navigate(selected)
        st.sidebar.radio(group, names, index=None, format_func=lambda name, labels=labels:labels[name],
                         label_visibility="collapsed", key=key, on_change=select_group)
    st.sidebar.caption("Interface 2.2")
    return page

def render_home(is_admin):
    st.markdown("""
    <div class="nexo-hero">
        <div class="nexo-eyebrow">WORKSPACE / VISÃO GERAL</div>
        <h1>Central de compras</h1>
        <p>Planeje, acompanhe e audite suas compras em um único lugar.</p>
    </div>
    """,unsafe_allow_html=True)
    st.markdown("### Acesso rápido")
    for col,(name,label) in zip(st.columns(4),[
        ("Planejamento de Pedido","Nova compra"),
        ("Auditoria de Compras","Nova auditoria"),
        ("Consolidação de Preços","Consolidar preços"),
        ("Análise de Linha","Analisar estoque")]):
        col.button(label,key=f"nexo_quick_{name}",type="primary" if name=="Auditoria de Compras" else "secondary",
                   use_container_width=True,on_click=navigate,args=(name,))
    st.markdown("### Módulos")
    for group,items in visible_groups(is_admin)[1:]:
        st.markdown(f'<div class="nexo-nav-group">{group}</div>',unsafe_allow_html=True)
        for start in range(0,len(items),3):
            for col,item in zip(st.columns(3),items[start:start+3]):
                name,label,icon,source,description=item
                with col:
                    with st.container(border=True):
                        st.markdown(f'<div class="nexo-home-title">{icon} &nbsp;{label}</div>'
                                    f'<div class="nexo-home-description">{description}</div>'
                                    f'<div class="nexo-home-import">{source}</div>',unsafe_allow_html=True)
                        st.button("Abrir módulo",key=f"nexo_home_{name}",use_container_width=True,
                                  on_click=navigate,args=(name,))
    st.caption("Os indicadores operacionais são exibidos no respectivo módulo após a leitura dos dados.")
