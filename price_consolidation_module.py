"""Consolidação de listas ZM para consultas exatas no Excel."""
import io
import base64
import json
import urllib.request
import urllib.error
import urllib.parse
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import re
import unicodedata
import zipfile
import xml.etree.ElementTree as ET
from pathlib import PurePosixPath

import pandas as pd
import streamlit as st
from auth_module import current_username, user_storage_prefix, _data_settings, _github_headers
from openpyxl import Workbook, load_workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.styles import Font
from openpyxl.writer.excel import ExcelWriter
from openpyxl.utils import get_column_letter

HEADERS = "Código EDI|Cód. NFE|Preço unitário (R$)|IPI (%)|ICMS (%)|NCM|CEST|Múltiplo|Descrição do produto|Preço líquido (R$)|Curva ABC|GTIN|CST (original)|Origem|PIS (%)|COFINS (%)|Descrição da linha|Cód. tabela|Grupo|Segmento|Cód. linha|Sub linha|Linha engenharia|Promoção|Tensão|Peso (g)|Dimensões da embalagem|Código equivalente|Número original|Aplicações|Referência Zen|Referência BZM|Tabela / versão|Linha de origem|Arquivo de origem".split("|")

def norm(value):
    return re.sub(r"[^a-z0-9]", "", unicodedata.normalize("NFKD", str(value)).encode("ascii", "ignore").decode().lower())

ALIASES = {norm(h): h for h in HEADERS}
for i, names in {
    0: "Produto|Produto Codigo EDI|Codigo Resumido Para EDI|Codigo Resumido EDI|Cod. Produto EDI|Cod EDI",
    1: "Codigo NFE|NFE",
    2: "Preço Unitário",
    3: "IPI",
    4: "ICMS",
    5: "NCM SH",
    7: "Multiplo de compra",
    8: "Descrição Produto",
    9: "Preço líquido",
    10: "Curva|Curva A B C",
    11: "Código de Barras (GTIN)|EAN",
    12: "CST",
    14: "PIS",
    15: "COFINS",
    16: "Desc. Linha",
    19: "Segmentação do produto",
    22: "Linha Eng",
    25: "Peso (Gramas)",
    27: "Numero Equivalente",
    32: "Tabela",
}.items():
    for name in names.split("|"):
        ALIASES[norm(name)] = HEADERS[i]

def field(value):
    key = norm(value)
    if key.startswith("embalagemindividual"):
        return HEADERS[26]
    return ALIASES.get(key)

def present(v):
    return v is not None and (not isinstance(v, str) or bool(v.strip()))

def code_value(v, fmt="General", cest=False):
    if not present(v):
        return None
    if isinstance(v, (int, float)) and not isinstance(v, bool) and int(v) == v:
        s = str(int(v))
        if re.fullmatch(r"0+", fmt):
            s = s.zfill(len(fmt))
    else:
        s = str(v)
    return s.zfill(7) if cest and s.isascii() and s.isdigit() else s

def last_data_row(sheet, archive):
    # Algumas listas têm formatação até a linha 1.048.576.
    # Verifica toda a extensão XML, sem truncar por intervalos vazios.
    if sheet.max_row is not None and sheet.max_row <= 50000:
        return sheet.max_row
    ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    last = 0
    parent = None
    with archive.open(sheet._worksheet_path.lstrip("/")) as source:
        for event, elem in ET.iterparse(source, events=("start", "end")):
            if event == "start" and elem.tag == ns + "sheetData":
                parent = elem
            elif event == "end" and elem.tag == ns + "row":
                if any(c.find(ns+"v") is not None or c.find(ns+"is") is not None or c.find(ns+"f") is not None for c in elem):
                    last = int(elem.get("r", last + 1))
                if parent is not None:
                    parent.clear()
    return last

def expand_uploads(uploads):
    files = []
    notes = []
    total = 0
    seen = set()
    for name, data in uploads:
        if name.lower().endswith(".zip"):
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                for member in z.infolist():
                    base = PurePosixPath(member.filename).name
                    if member.is_dir() or base.startswith(("~$", "._")) or "__MACOSX/" in member.filename:
                        continue
                    if not base.lower().endswith((".xlsx", ".xlsm")):
                        notes.append(f"Ignorado: {name} / {member.filename} (não é XLSX/XLSM)")
                        continue
                    total += member.file_size
                    if total > 200 * 1024**2 or len(files) >= 100:
                        raise ValueError("Limite: 100 planilhas e 200 MB descompactados por operação.")
                    label = f"{name} / {member.filename}"
                    if label in seen:
                        raise ValueError(f"Arquivo repetido: {label}")
                    seen.add(label)
                    files.append((label, z.read(member)))
        elif name.lower().endswith((".xlsx", ".xlsm")):
            total += len(data)
            if total > 200 * 1024**2 or len(files) >= 100:
                raise ValueError("Limite: 100 planilhas e 200 MB por operação.")
            if name in seen:
                raise ValueError(f"Arquivo repetido: {name}")
            seen.add(name)
            files.append((name, data))
        else:
            raise ValueError(f"Formato não suportado: {name}")
    if not files:
        raise ValueError("Nenhuma planilha XLSX/XLSM encontrada.")
    return files, notes

def consolidate(uploads):
    files, notes = expand_uploads(uploads)
    records, report, extras, issues = [], [], {}, []
    for name, data in files:
        count = 0
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            if sum(x.file_size for x in archive.infolist()) > 250 * 1024**2:
                raise ValueError(f"Planilha excede limite interno de 250 MB: {name}")
            book = load_workbook(io.BytesIO(data), read_only=True, data_only=True, keep_links=False)
            try:
                for sheet in book.worksheets:
                    end = last_data_row(sheet, archive)
                    if not end:
                        notes.append(f"{name} / {sheet.title}: aba vazia.")
                        continue
                    header = None
                    for row_no, cells in enumerate(sheet.iter_rows(max_row=min(end, 100), max_col=min(sheet.max_column or 512, 512)), 1):
                        fields = [field(c.value) if present(c.value) else None for c in cells]
                        if set(HEADERS[:3]).issubset(fields):
                            header = row_no
                            break
                    if header is None:
                        # Abas auxiliares ocultas (ex.: controle de redução de preço
                        # da tabela 693) não são listas de preços. Não ignoramos
                        # abas ocultas que possuam um cabeçalho válido.
                        if sheet.sheet_state in ("hidden", "veryHidden"):
                            report.append({"Arquivo": name, "Aba": sheet.title, "Produtos": 0,
                                           "Situação": "Aba auxiliar oculta sem cabeçalho de preços (não consolidada)"})
                        else:
                            notes.append(f"{name} / {sheet.title}: sem cabeçalho EDI + NFE + preço unitário; não importada.")
                        continue
                    mapping = {}
                    used = set()
                    for j, c in enumerate(cells):
                        if not present(c.value):
                            continue
                        original = str(c.value).strip()
                        target = fields[j]
                        if target is None or target in used or target in HEADERS[33:]:
                            base = original if target is None else f"{original} (coluna adicional)"
                            key = norm(base)
                            target = extras.setdefault(key, base)
                            suffix = 2
                            while target in used or target in HEADERS:
                                candidate = f"{base} [{suffix}]"
                                target = extras.setdefault(norm(candidate), candidate)
                                suffix += 1
                        mapping[j] = target
                        used.add(target)
                    start_count = len(records)
                    for row_no, row in enumerate(sheet.iter_rows(min_row=header+1, max_row=end, max_col=max(mapping)+1), header+1):
                        record = {}
                        for j, target in mapping.items():
                            cell = row[j]
                            value = cell.value
                            if target in (HEADERS[0], HEADERS[1], HEADERS[5], HEADERS[6], HEADERS[11]):
                                value = code_value(value, cell.number_format or "General", target == HEADERS[6])
                            elif target in (HEADERS[3], HEADERS[4], HEADERS[14], HEADERS[15]) and isinstance(value, (int, float)) and "%" in (cell.number_format or ""):
                                value = value * 100
                            record[target] = value
                        edi, nfe = record.get(HEADERS[0]), record.get(HEADERS[1])
                        if not present(edi) and not present(nfe):
                            if any(present(v) for v in record.values()):
                                issues.append(f"{name} / {sheet.title} / linha {row_no}: sem EDI e NFE; linha não importada.")
                            continue
                        if field(edi) == HEADERS[0] and field(nfe) == HEADERS[1]:
                            continue
                        if not present(edi) or not present(nfe) or not present(record.get(HEADERS[2])):
                            issues.append(f"{name} / {sheet.title} / linha {row_no}: código ou preço ausente; registro mantido.")
                        record[HEADERS[33]] = row_no
                        record[HEADERS[34]] = name
                        record["Aba de origem"] = sheet.title
                        records.append(record)
                    added = len(records) - start_count
                    count += added
                    report.append({"Arquivo": name, "Aba": sheet.title, "Produtos": added, "Situação": "Importada"})
            finally:
                book.close()
        if count == 0:
            raise ValueError(f"Nenhum produto reconhecido em {name}. Confira o formato da tabela.")
    columns = HEADERS + list(dict.fromkeys(extras.values())) + ["Aba de origem"]
    columns = list(dict.fromkeys(columns))
    # dtype object evita transformar inteiros com lacunas em números decimais.
    df = pd.DataFrame(records, columns=columns, dtype=object)
    return df, pd.DataFrame(report), notes + issues

def duplicate_mask(df, column):
    return df[column].map(present) & df[column].duplicated(keep=False)

def excel_bytes(df):
    """XLSX compacto, sem alterar valores nem índices das colunas."""
    wb = Workbook(write_only=True)
    ws = wb.create_sheet("BASE")
    ws.freeze_panes = "C2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(df.columns))}{len(df)+1}"
    for j in range(1, len(df.columns)+1):
        ws.column_dimensions[get_column_letter(j)].width = 38 if j == 9 else 18
    header = []
    bold = Font(bold=True)
    for name in df.columns:
        cell = WriteOnlyCell(ws, value=str(name))
        cell.data_type = "s"
        cell.font = bold
        header.append(cell)
    ws.append(header)
    for row in df.itertuples(index=False, name=None):
        cells = []
        for j, value in enumerate(row, 1):
            if value is None or pd.isna(value):
                cells.append(None)
                continue
            if isinstance(value, str):
                cell = WriteOnlyCell(ws, value=value)
                cell.data_type = "s"
                cells.append(cell)
            elif j in (3, 10) or df.columns[j-1] == "Preço líquido Diamante (R$)":
                cell = WriteOnlyCell(ws, value=value)
                cell.number_format = "#,##0.00######"
                cells.append(cell)
            else:
                cells.append(value)
        ws.append(cells)
    out = io.BytesIO()
    archive = zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9, allowZip64=True)
    try:
        ExcelWriter(wb, archive).save()
    finally:
        archive.close()
    return out.getvalue()


# Política Comercial ZM — Cliente Diamante (percentuais informados pelo usuário).
DIAMANTE_PADRAO = {
    "eletrico_nacional": "10 + 4 + 10 + 5 + 5 + 6 + 11,83",
    "eletrico_importado": "10 + 4 + 10 + 5 + 5 + 6 + 14,58",
    "mecanico_nacional": "10 + 4 + 10 + 5 + 11,83",
    "mecanico_importado": "10 + 4 + 10 + 5 + 14,58",
}
DIAMANTE_LABELS = {
    "eletrico_nacional": "Elétrico nacional",
    "eletrico_importado": "Elétrico importado",
    "mecanico_nacional": "Mecânico nacional",
    "mecanico_importado": "Mecânico importado",
}


def parse_politica(politica):
    factors = {}
    for key, label in DIAMANTE_LABELS.items():
        raw = str(politica[key]).strip()
        parts = raw.split("+")
        if not raw or len(parts) > 30:
            raise ValueError(f"{label}: informe de 1 a 30 descontos; use 0 se não houver desconto.")
        factor = Decimal(1)
        for part in parts:
            part = part.strip().replace(",", ".")
            if not re.fullmatch(r"[0-9]+(?:\.[0-9]{1,8})?", part):
                raise ValueError(f"{label}: use percentuais separados por +, por exemplo 10 + 4 + 11,83.")
            value = Decimal(part)
            if not Decimal(0) <= value <= Decimal(100):
                raise ValueError(f"{label}: cada desconto deve estar entre 0 e 100%.")
            factor *= Decimal(1) - value / Decimal(100)
        factors[key] = factor
    return factors


def _politica_endpoint():
    # Não publicar condições comerciais em repositório público.
    repo, branch, token = _data_settings()
    if not token:
        raise ValueError("GITHUB_TOKEN não configurado.")
    if not current_username():
        raise ValueError("Usuário não autenticado.")
    headers = _github_headers(token)
    base = f"https://api.github.com/repos/{repo}"
    with urllib.request.urlopen(urllib.request.Request(base, headers=headers), timeout=10) as response:
        metadata = json.load(response)
    if not metadata.get("private"):
        raise ValueError("O repositório de dados precisa ser privado para salvar a política comercial.")
    path = urllib.parse.quote(f"{user_storage_prefix()}/compras/zm_diamante.json", safe="/")
    return f"{base}/contents/{path}", branch, headers


def _ler_politica(url, branch, headers):
    request = urllib.request.Request(f"{url}?ref={urllib.parse.quote(branch, safe='')}", headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            payload = json.load(response)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return DIAMANTE_PADRAO.copy(), None
        raise
    data = json.loads(base64.b64decode(payload["content"]).decode("utf-8"))
    policy = {key: str(data[key]) for key in DIAMANTE_PADRAO}
    parse_politica(policy)
    return policy, payload["sha"]


def _salvar_politica(policy):
    parse_politica(policy)
    url, branch, headers = _politica_endpoint()
    _, sha = _ler_politica(url, branch, headers)
    payload = {
        "message": "Atualiza política comercial do usuário",
        "branch": branch,
        "content": base64.b64encode(json.dumps(policy, ensure_ascii=False).encode("utf-8")).decode("ascii"),
    }
    if sha:
        payload["sha"] = sha
    request = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"),
                                     headers={**headers, "Content-Type": "application/json"}, method="PUT")
    with urllib.request.urlopen(request, timeout=15) as response:
        response.read()


def render_politica_editavel():
    prefix = "zm_policy_" + user_storage_prefix() + "_"
    state_key = prefix + "active"
    if state_key not in st.session_state:
        try:
            policy, _ = _ler_politica(*_politica_endpoint())
        except Exception as exc:
            policy = DIAMANTE_PADRAO.copy()
            st.session_state[prefix + "load_warning"] = f"Não foi possível recuperar a política salva: {exc}. Confira os valores antes de exportar."
        st.session_state[state_key] = policy
    with st.popover("Editar política comercial Diamante"):
        warning = st.session_state.get(prefix + "load_warning")
        if warning:
            st.warning(warning)
        st.caption("Informe os descontos sucessivos separados por +. Inclua a DIF. ICMS no percentual desejado. Use 0 para desativar um desconto ou remova a parcela.")
        if st.button("Restaurar percentuais originais", key=prefix+"reset"):
            st.session_state[state_key] = DIAMANTE_PADRAO.copy()
            for key, value in DIAMANTE_PADRAO.items():
                st.session_state[prefix+key] = value
        policy = {}
        for key, label in DIAMANTE_LABELS.items():
            policy[key] = st.text_input(label, value=st.session_state[state_key][key], key=prefix+key)
        try:
            factors = parse_politica(policy)
        except (ValueError, InvalidOperation) as exc:
            st.error(str(exc))
            st.info("Corrija os percentuais para liberar a exportação com descontos.")
            return None
        st.session_state[state_key] = policy.copy()
        st.dataframe(pd.DataFrame([
            {"Regra": DIAMANTE_LABELS[key], "Desconto efetivo (%)": float((1-factor)*100),
             "Multiplicador": float(factor)}
            for key, factor in factors.items()
        ]), hide_index=True, use_container_width=True)
        if st.button("Salvar política para próximas importações", key=prefix+"save"):
            try:
                _salvar_politica(policy)
                st.session_state.pop(prefix+"load_warning", None)
                st.success("Política comercial salva para seu usuário.")
            except Exception as exc:
                st.warning(f"Não foi possível salvar permanentemente: {exc}. Os valores atuais continuam válidos nesta sessão.")
    return factors


DIAMANTE_FIELDS = ["Preço líquido Diamante (R$)", "Desconto efetivo Diamante (%)",
                   "Multiplicador Diamante", "Segmento Diamante", "Situação Diamante"]


def calcular_diamante(df, factors):
    """Aplica a política sucessiva sobre C, nunca sobre o líquido original J."""
    rows = []
    for segment, origin, price in df[[HEADERS[19], HEADERS[13], HEADERS[2]]].itertuples(index=False, name=None):
        seg = norm(segment)
        ori = {"nac": "nacional", "nacional": "nacional",
               "imp": "importado", "importado": "importado"}.get(norm(origin))
        segment_label = {"eletrico": "Elétrico", "mecanico": "Mecânico"}.get(seg)
        result = [None, None, None, segment_label, None]
        if ori is None or f"{seg}_{ori}" not in factors:
            result[4] = "Conferir segmento/origem"
        else:
            try:
                # Os preços da consolidação são números; aceita também texto
                # decimal inequívoco, sem interpretar separadores de milhar.
                p = Decimal(str(price).strip().replace(",", "."))
                if not p.is_finite() or p <= 0:
                    raise InvalidOperation
            except (InvalidOperation, ValueError, TypeError):
                result[4] = "Conferir preço unitário"
            else:
                factor = factors[f"{seg}_{ori}"]
                liquid = (p * factor).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                result = [float(liquid), float((1-factor)*100), float(factor),
                          segment_label, "Calculado"]
        rows.append(result)
    return pd.DataFrame(rows, columns=DIAMANTE_FIELDS, index=df.index, dtype=object)


def render_consolidacao_precos():
    st.title("Consolidação de Preços")
    st.caption("ZM • Base única para PROCV por EDI ou NFE")
    import_col, action_col, status_col = st.columns([1.5,1.5,3])
    with import_col:
        with st.popover("Importar listas ZM", use_container_width=True):
            uploads = st.file_uploader("Excel ou ZIP", type=["xlsx", "xlsm", "zip"], accept_multiple_files=True, key="zm_consolidacao_upload")
            st.caption("Todos os códigos são mantidos, inclusive repetidos.")
    with action_col:
        execute = st.button("Consolidar tabelas", type="primary", key="zm_consolidacao_run", use_container_width=True, disabled=not uploads)
    with status_col:
        st.caption(f"{len(uploads)} arquivo(s) selecionado(s)" if uploads else "Selecione as listas vigentes ou o ZIP.")
    if not uploads:
        return
    if execute:
        st.session_state.pop("zm_consolidacao_result", None)
        st.session_state.pop("zm_export_light", None)
        st.session_state.pop("zm_export_variant", None)
        try:
            with st.spinner("Consolidando e conferindo as tabelas..."):
                data = [(f.name, f.getvalue()) for f in uploads]
                df, report, notes = consolidate(data)
                st.session_state["zm_consolidacao_result"] = (df, report, notes, excel_bytes(df), [(f.name, f.file_id) for f in uploads])
        except Exception as exc:
            st.error(f"Não foi possível consolidar: {exc}")
    result = st.session_state.get("zm_consolidacao_result")
    if not result or result[4] != [(f.name, f.file_id) for f in uploads]:
        return
    df, report, notes, output, _ = result
    edi = duplicate_mask(df, HEADERS[0])
    nfe = duplicate_mask(df, HEADERS[1])
    a, b, c, d = st.columns(4)
    a.metric("Arquivos", report["Arquivo"].nunique())
    b.metric("Produtos", len(df))
    c.metric("EDI repetidos (códigos)", df.loc[edi, HEADERS[0]].nunique())
    d.metric("NFE repetidos (códigos)", df.loc[nfe, HEADERS[1]].nunique())
    aplicar = st.checkbox("Aplicar Política Comercial ZM — Cliente Diamante", key="zm_diamante_ativo", value=False,
                         help="Aplica todos os percentuais informados, inclusive DIF. ICMS, como descontos sucessivos sobre o preço unitário original.")
    calculado = None
    if aplicar:
        factors = render_politica_editavel()
        if factors is None:
            st.warning("Corrija os percentuais em Editar política comercial Diamante para liberar a exportação.")
            return
        st.caption("Os percentuais configurados são aplicados como descontos sucessivos sobre o preço unitário original, sem acréscimo de IPI. Arredondamento apenas no preço final.")
        calculado = calcular_diamante(df, factors)
        ok = calculado[DIAMANTE_FIELDS[-1]].eq("Calculado")
        st.success(f"{int(ok.sum())} produtos com preço Diamante calculado.")
        if not ok.all():
            st.warning(f"{int((~ok).sum())} produtos sem cálculo: confira os dados de origem. O valor calculado permanece em branco.")
            with st.expander("Conferir produtos sem cálculo"):
                st.dataframe(pd.concat([df.loc[~ok, [HEADERS[0], HEADERS[1], HEADERS[2], HEADERS[13], HEADERS[19]]], calculado.loc[~ok]], axis=1), hide_index=True, use_container_width=True)
    modo = st.radio("Formato de exportação", ["Completo (todos os dados)", "Leve (16 colunas para PROCV)"], horizontal=True, key="zm_export_format")
    leve = modo.startswith("Leve")
    base_export = df.loc[:, HEADERS[:16]] if leve else df
    if aplicar:
        base_export = pd.concat([base_export, calculado], axis=1)
        st.caption("Preço líquido Diamante: coluna Q (índice PROCV 17 por EDI) na exportação leve; na completa, os campos calculados são acrescentados ao final.")
    if leve or aplicar:
        cache_key = (result[4], leve, aplicar, tuple(factors.items()) if aplicar else ())
        cache = st.session_state.get("zm_export_variant")
        if cache is None or cache[0] != cache_key:
            cache = (cache_key, excel_bytes(base_export))
            st.session_state["zm_export_variant"] = cache
        export_data = cache[1]
    else:
        export_data = output
    if leve:
        st.caption("Todos os produtos; A:P preservadas. Com Diamante ativo, os cinco campos calculados são acrescentados a partir de Q.")
    export_name = "ZM_Base_PROCV" + ("_Leve" if leve else "") + ("_Diamante" if aplicar else "") + ".xlsx"
    st.download_button(f"Baixar Excel consolidado ({len(export_data)/1024:,.0f} KB)", export_data, file_name=export_name, mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", type="primary", key="zm_consolidacao_download")
    st.caption("A = EDI · B = NFE · C = preço unitário · D = IPI · E = ICMS. Alíquotas em pontos percentuais (17 = 17%). Preço líquido somente quando informado no arquivo.")
    if edi.any() or nfe.any():
        st.warning("Há códigos repetidos. O PROCV retorna a primeira ocorrência; confira a duplicidade antes de atualizar o ERP.")
        with st.expander("Conferir registros com códigos repetidos"):
            st.dataframe(df.loc[edi | nfe, HEADERS[:9]+[HEADERS[34]]], hide_index=True, use_container_width=True)
    if notes:
        with st.expander(f"Avisos de importação ({len(notes)})", expanded=False):
            for note in notes:
                st.write(note)
    with st.expander("Conferência por arquivo"):
        st.dataframe(report, hide_index=True, use_container_width=True)
    query = st.text_input("Buscar EDI, NFE ou descrição", key="zm_consolidacao_search")
    preview = pd.concat([df, calculado], axis=1) if aplicar else df
    if query.strip():
        mask = pd.Series(False, index=df.index)
        for col in (HEADERS[0], HEADERS[1], HEADERS[8]):
            mask |= df[col].astype(str).str.contains(query.strip(), case=False, regex=False, na=False)
        preview = preview[mask]
    st.dataframe(preview, hide_index=True, use_container_width=True)
    st.caption("Os arquivos originais não são modificados. A consolidação usa os valores salvos nas células, não recalcula fórmulas, e não importa imagens ou formatação original.")
