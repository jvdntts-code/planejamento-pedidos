"""Auditoria de compras: pedido ERP, cotação Excel e NF-e PDF/XML."""
import io
import re
import math
import unicodedata
import xml.etree.ElementTree as ET
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

import pandas as pd
import streamlit as st
from pypdf import PdfReader
from openpyxl import Workbook

NUM = r"[\d.]+(?:,\d+)?"
ORDER = re.compile(
    rf"^(?P<unit>[A-Z]{{1,4}})(?P<qty>{NUM})\s+(?P<ipi>\d+,\d{{2}})"
    rf"(?P<ref>\S+?)(?P<item>\d{{3}})\s+(?P<price>{NUM})\s+"
    rf"(?P<discount>{NUM})\s+(?P<desc>.+?)(?P<code>\d{{6}})$", re.I)
NF = re.compile(
    rf"^(?P<code>\S+)\s+(?P<desc>.+?)\s+(?P<ncm>\d{{8}})\s+"
    rf"(?P<cst>\d{{2,3}})\s+(?P<cfop>\d{{4}})\s+(?P<unit>\S+)\s+"
    rf"(?P<qty>{NUM})\s+(?P<price>{NUM})\s+(?P<total>{NUM})\s+"
    rf"(?P<bc>{NUM})\s+(?P<icms_value>{NUM})\s+(?P<ipi_value>{NUM})\s+"
    rf"(?P<icms>{NUM})\s+(?P<ipi>{NUM})$")
COLUMNS = ["code", "ref", "desc", "unit", "qty", "price", "discount", "ipi", "ncm",
           "cst", "cfop", "icms", "bc", "icms_value", "ipi_value", "total", "discount_value"]
NUMERIC = {"qty", "price", "discount", "ipi", "icms", "bc", "icms_value",
           "ipi_value", "total", "discount_value"}


def norm(v):
    return re.sub(r"[^A-Z0-9]", "", unicodedata.normalize("NFKD", str(v)).encode("ascii", "ignore").decode().upper())


def number(v, xml=False):
    if v is None or pd.isna(v) or str(v).strip() == "":
        return None
    if isinstance(v, str):
        v = v.strip()
        if not xml and "," in v:
            v = v.replace(".", "").replace(",", ".")
    d = Decimal(str(v))
    if not d.is_finite():
        raise ValueError("Valor numérico inválido.")
    return float(d)


def rounded(v):
    return float(Decimal(str(v)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def text_value(v):
    if v is None or pd.isna(v):
        return ""
    if isinstance(v, (int, float)) and float(v).is_integer():
        return str(int(v))
    return str(v).strip()


def code_key(v):
    k = norm(text_value(v))
    return k.lstrip("0") or "0" if k.isdigit() else k


def frame(rows):
    if not rows:
        raise ValueError("Nenhum item reconhecido. Confira o formato do documento.")
    return pd.DataFrame(rows, columns=COLUMNS, dtype=object)


def pdf_text(upload):
    reader = PdfReader(io.BytesIO(upload.getvalue()))
    if len(reader.pages) > 200:
        raise ValueError("PDF acima do limite de 200 páginas.")
    text = "\n".join(page.extract_text() or "" for page in reader.pages)
    if not text.strip():
        raise ValueError("PDF sem texto selecionável. Use XML ou PDF original; não há OCR.")
    return text


def parse_order(upload):
    text = pdf_text(upload)
    rows, items, notes = [], [], []
    for line in text.splitlines():
        m = ORDER.fullmatch(line.strip())
        if not m:
            if re.match(r"^[A-Z]{1,4}\d+\s+\d+,\d{2}", line.strip()):
                notes.append("Linha do pedido não reconhecida: " + line[:160])
            continue
        d = m.groupdict()
        items.append(int(d.pop("item")))
        for k in NUMERIC & d.keys():
            d[k] = number(d[k])
        d["total"] = rounded(d["qty"] * d["price"] * (1 - d["discount"]/100))
        rows.append(d)
    if items != list(range(1, len(items)+1)):
        notes.append("Numeração do pedido incompleta ou repetida. Confira todas as linhas.")
    match = re.search(r"S/PEDIDO\.*:\s*(\d+)", text, re.I)
    # O ERP imprime o valor em posições diferentes na extração de texto.
    total = re.search(r"VALOR PEDIDO\.*:\s*(?:% DESC\s*)?([\d.]+,\d{2})", text, re.I)
    cnpjs = re.findall(r"\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2}", text)
    df = frame(rows)
    expected = number(total.group(1)) if total else None
    if expected is None:
        notes.append("Total declarado do pedido não localizado; confira manualmente.")
    elif abs(sum(df["total"]) + sum(rounded(r["total"]*r["ipi"]/100) for r in rows) - expected) > .05:
        notes.append("Soma dos itens e IPI difere do total declarado do pedido.")
    return df, {"Número": match.group(1) if match else "", "Total declarado": expected,
                "CNPJs": cnpjs, "Frete": (re.search(r"FRETE\.*:\s*([A-Z ]+)", text) or [None, ""])[1].strip()}, notes


def parse_quote(upload, allow_unlabeled=False):
    # Não presume preço de coluna sem cabeçalho sem confirmação explícita.
    raw = pd.read_excel(io.BytesIO(upload.getvalue()), header=None, dtype=object,
                        engine="xlrd" if upload.name.lower().endswith(".xls") else "openpyxl")
    aliases = {
        "code": {"CODIGO", "CODIGOINTERNO", "CODINTERNO", "COD"},
        "ref": {"NRFABRICANTE", "REFERENCIA", "REFFABRICANTE", "REFERENCIAFABRICANTE", "CODIGOFABRICANTE"},
        "desc": {"DESCRICAO", "DESCRICAOPRODUTO", "PRODUTO"},
        "qty": {"QTDPEDIDA", "QUANTIDADE", "QTD", "QTDE"},
        "price": {"VLUNITARIO", "VALORUNITARIO", "PRECOUNITARIO", "PRECO", "VLUNIT", "VALORUNIT"},
        "unit": {"DU", "UNID", "UNIDADE"},
        "ipi": {"IPI", "PERCENTUALIPI"},
        "icms": {"ICMS", "PERCENTUALICMS"},
        "ncm": {"NCM", "NCMSH"},
        "discount": {"DESC", "DESCONTO", "PERCENTUALDESCONTO"},
    }
    notes = []
    for i in range(min(100, len(raw))):
        headers = [norm(v) for v in raw.iloc[i]]
        mapping = {k: next((j for j, h in enumerate(headers) if h in names), None)
                   for k, names in aliases.items()}
        if mapping["qty"] is not None and (mapping["code"] is not None or mapping["ref"] is not None):
            break
    else:
        raise ValueError("Cabeçalho da cotação não reconhecido.")
    if mapping["price"] is None:
        # Modelo recebido: J sem título, imediatamente após D/U.
        if mapping["unit"] == 8 and raw.shape[1] > 9 and allow_unlabeled:
            mapping["price"] = 9
            notes.append("Cotação: coluna J sem título usada como preço unitário por confirmação do usuário.")
        else:
            notes.append("Cotação sem cabeçalho de preço reconhecido; preços não comparados.")
    rows = []
    for _, line in raw.iloc[i+1:].iterrows():
        d = {k: line.iloc[j] for k, j in mapping.items() if j is not None}
        if not text_value(d.get("code")) and not text_value(d.get("ref")):
            continue
        try:
            if number(d.get("qty")) is None:
                raise ValueError()
            for k in NUMERIC & d.keys():
                d[k] = number(d[k])
        except (ValueError, InvalidOperation, TypeError):
            notes.append("Linha da cotação com quantidade ou valor inválido; confira: " + str(d)[:160])
            continue
        for k in ("code", "ref", "desc", "unit", "ncm"):
            d[k] = text_value(d.get(k))
        rows.append(d)
    return frame(rows), notes


def parse_invoice(upload):
    if upload.name.lower().endswith(".xml"):
        root = ET.fromstring(upload.getvalue())
        for e in root.iter():
            e.tag = e.tag.rsplit("}", 1)[-1]
        nfe = root if root.tag == "infNFe" else root.find(".//infNFe")
        if nfe is None:
            raise ValueError("XML sem infNFe.")
        rows = []
        for det in nfe.findall("det"):
            p = det.find("prod")
            if p is None:
                raise ValueError("Item XML sem prod.")
            ic = det.find("./imposto/ICMS")
            ip = det.find("./imposto/IPI")
            ic = next(iter(ic), None) if ic is not None else None
            d = {"code": p.findtext("cProd"), "desc": p.findtext("xProd"),
                 "ncm": p.findtext("NCM"), "cfop": p.findtext("CFOP"),
                 "unit": p.findtext("uCom")}
            for k, tag in {"qty":"qCom", "price":"vUnCom", "total":"vProd", "discount_value":"vDesc"}.items():
                d[k] = number(p.findtext(tag), xml=True)
            if ic is not None:
                d["cst"] = (ic.findtext("orig") or "") + (ic.findtext("CST") or ic.findtext("CSOSN") or "")
                for k, tag in {"icms":"pICMS","bc":"vBC","icms_value":"vICMS"}.items():
                    d[k] = number(ic.findtext(tag), xml=True)
            if ip is not None:
                d["ipi"] = number(ip.findtext(".//pIPI"), xml=True)
                d["ipi_value"] = number(ip.findtext(".//vIPI"), xml=True)
            rows.append(d)
        df = frame(rows)
        meta = {"Número": nfe.findtext("./ide/nNF"), "Total declarado": number(nfe.findtext("./total/ICMSTot/vNF"), xml=True),
                "Total produtos": number(nfe.findtext("./total/ICMSTot/vProd"), xml=True),
                "CNPJs": [nfe.findtext("./emit/CNPJ"), nfe.findtext("./dest/CNPJ")],
                "Frete": {"0":"EMITENTE","1":"DESTINATÁRIO","2":"TERCEIROS","3":"PRÓPRIO EMITENTE","4":"PRÓPRIO DESTINATÁRIO","9":"SEM FRETE"}.get(nfe.findtext("./transp/modFrete"), "")}
        notes = []
    else:
        text = pdf_text(upload)
        rows, notes = [], []
        for line in text.splitlines():
            m = NF.fullmatch(line.strip())
            if not m:
                if re.search(r"\s\d{8}\s+\d{2,3}\s+\d{4}\s+", line):
                    notes.append("Possível item do DANFE não reconhecido: " + line[:160])
                continue
            d = m.groupdict()
            for k in NUMERIC & d.keys():
                d[k] = number(d[k])
            rows.append(d)
        df = frame(rows)
        match = re.search(r"NO VALOR DE\s*R\$\s*([\d.]+,\d{2})", text, re.I)
        key = re.search(r"\b(?:\d{4}\s+){10}\d{4}\b", text)
        key_digits = re.sub(r"\D", "", key.group()) if key else ""
        meta = {"Número": key_digits[25:34].lstrip("0") if key_digits else "",
                "Total declarado": number(match.group(1)) if match else None,
                "Total produtos": None,
                "CNPJs": re.findall(r"\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2}", text),
                "Frete": "DESTINATÁRIO" if re.search(r"1\s*-\s*Destinatário", text, re.I) else "EMITENTE" if re.search(r"0\s*-\s*Emitente", text, re.I) else ""}
        notes.append("DANFE: desconto por item, CEST, ST e demais campos não presentes no layout não são presumidos. Prefira XML.")
    gross = sum(v for v in df["total"] if v is not None)
    if meta["Total produtos"] is not None and abs(gross-meta["Total produtos"]) > .05:
        notes.append("Total dos produtos extraídos diverge do total declarado na NF.")
    elif meta["Total declarado"] is not None and abs(gross + sum(v or 0 for v in df["ipi_value"] if v is not None) - meta["Total declarado"]) > .05:
        notes.append("Soma de produtos + IPI não fecha com a NF; pode haver frete, desconto, ST ou itens não extraídos. Confira.")
    elif meta["Total declarado"] is None:
        notes.append("Total declarado da NF não localizado. Confira manualmente.")
    return df, meta, notes


def invoice_candidates(order, invoice):
    ref = norm(order["ref"])
    exact, probable = [], []
    root = re.match(r"^\d+", ref)
    for j, row in invoice.iterrows():
        tokens = [norm(t) for t in re.findall(r"[A-Za-z0-9]+(?:[/.-][A-Za-z0-9]+)*", text_value(row["desc"]))]
        if ref and (ref == norm(row["code"]) or ref in tokens):
            exact.append(j)
        elif root and any(re.match(r"^\d+", t) and re.match(r"^\d+", t).group() == root.group() for t in tokens):
            probable.append(j)
    return exact, probable


def quote_match(order, quote):
    matches = quote.index[quote["code"].map(code_key).eq(code_key(order["code"]))].tolist() if code_key(order["code"]) else []
    if len(matches) == 1:
        return matches[0], "Código interno"
    if len(matches) > 1:
        return None, "Código interno duplicado na cotação"
    ref = norm(order["ref"])
    matches = quote.index[quote["ref"].map(norm).eq(ref)].tolist() if ref else []
    return (matches[0], "Referência exata") if len(matches) == 1 else (None, "Cotação sem vínculo único")


def valid(v):
    return v is not None and not pd.isna(v)


def audit(order, quote, invoice, mapping, tolerance=.01, quote_qty=False):
    rows = []
    used_nf, used_q = set(), set()
    for i, p in order.iterrows():
        qi, qmatch = quote_match(p, quote)
        ni = mapping.get(i)
        q = quote.loc[qi] if qi is not None else {}
        n = invoice.loc[ni] if ni is not None else {}
        if qi is not None: used_q.add(qi)
        if ni is not None: used_nf.add(ni)
        flags = []
        if qi is None: flags.append(qmatch)
        elif norm(q.get("ref")) and norm(q["ref"]) != norm(p["ref"]):
            flags.append("Referência da cotação diferente")
        if ni is None: flags.append("Sem vínculo NF / não faturado a confirmar")
        pprice = p["price"]*(1-p["discount"]/100)
        qprice, nprice = q.get("price"), n.get("price")
        # Preço NF líquido somente quando desconto por item está disponível.
        if valid(nprice) and valid(n.get("discount_value")) and n.get("qty",0)>0:
            nprice = nprice-n["discount_value"]/n["qty"]
        qdelta = rounded(qprice-pprice) if valid(qprice) else None
        ndelta = rounded(nprice-pprice) if valid(nprice) else None
        nqdelta = rounded(nprice-qprice) if valid(nprice) and valid(qprice) else None
        if valid(qdelta) and abs(qprice-pprice)>tolerance+1e-9: flags.append("Preço cotação x pedido")
        if valid(ndelta) and abs(nprice-pprice)>tolerance+1e-9: flags.append("Preço NF x pedido")
        if valid(nqdelta) and abs(nprice-qprice)>tolerance+1e-9: flags.append("Preço NF x cotação")
        qtydiff = n["qty"]-p["qty"] if valid(n.get("qty")) else None
        if valid(qtydiff) and qtydiff < 0: flags.append("Faturamento parcial")
        if valid(qtydiff) and qtydiff > 0: flags.append("Excesso faturado")
        if quote_qty and valid(q.get("qty")) and q["qty"]!=p["qty"]: flags.append("Quantidade cotação x pedido")
        if valid(n.get("ipi")) and valid(p["ipi"]) and abs(n["ipi"]-p["ipi"])>.001: flags.append("IPI NF x pedido")
        for key, label in (("ipi","IPI"),("icms","ICMS")):
            if valid(q.get(key)) and valid(n.get(key)) and abs(q[key]-n[key])>.001: flags.append(label+" NF x cotação")
        if text_value(q.get("ncm")) and text_value(n.get("ncm")) and text_value(q["ncm"])!=text_value(n["ncm"]): flags.append("NCM NF x cotação")
        if valid(n.get("qty")) and norm(n.get("unit")) not in {norm(p["unit"]), "P" if norm(p["unit"])=="PC" else norm(p["unit"])}:
            flags.append("Unidade diferente: conferir conversão")
        rows.append({"Código ERP":p["code"],"Referência":p["ref"],"Descrição pedido":p["desc"],
            "Referência cotação":q.get("ref"),"Código NF":n.get("code"),"Descrição NF":n.get("desc"),
            "Qtd pedido":p["qty"],"Qtd cotação":q.get("qty"),"Qtd NF":n.get("qty"),"Dif. qtd NF":qtydiff,
            "Unitário pedido bruto":p["price"],"Desc. pedido (%)":p["discount"],"Unitário pedido líquido":rounded(pprice),
            "Unitário cotação":qprice,"Unitário NF":n.get("price"),"Unitário NF comparado":nprice,
            "Dif. cotação x pedido":qdelta,"Dif. NF x pedido":ndelta,"Dif. NF x cotação":nqdelta,
            "Impacto preço NF x pedido":rounded((nprice-pprice)*n["qty"]) if valid(nprice) and valid(n.get("qty")) else None,
            "IPI pedido (%)":p["ipi"],"IPI cotação (%)":q.get("ipi"),"IPI NF (%)":n.get("ipi"),
            "ICMS cotação (%)":q.get("icms"),"ICMS NF (%)":n.get("icms"),"NCM cotação":q.get("ncm"),"NCM NF":n.get("ncm"),
            "CST NF":n.get("cst"),"CFOP NF":n.get("cfop"),"BC ICMS NF":n.get("bc"),"Valor ICMS NF":n.get("icms_value"),"Valor IPI NF":n.get("ipi_value"),"Total produto NF":n.get("total"),
            "Vínculo cotação":qmatch,"Situação":"; ".join(flags) if flags else "Sem divergências nos campos comparáveis"})
    for j,n in invoice.iterrows():
        if j not in used_nf:
            rows.append({"Código NF":n["code"],"Descrição NF":n["desc"],"Qtd NF":n["qty"],"Unitário NF":n["price"],"Total produto NF":n["total"],"IPI NF (%)":n["ipi"],"Valor IPI NF":n["ipi_value"],"NCM NF":n["ncm"],"Situação":"NF sem vínculo com pedido; conferir possível item não solicitado"})
    return pd.DataFrame(rows), quote.loc[~quote.index.isin(used_q)].copy()


def export_xlsx(tables):
    wb = Workbook(write_only=True)
    from openpyxl.cell import WriteOnlyCell
    for name, df in tables.items():
        ws = wb.create_sheet(name[:31])
        ws.freeze_panes = "A2"
        ws.append(list(df.columns))
        for row in df.itertuples(index=False, name=None):
            cells = []
            for value in row:
                if not valid(value):
                    cells.append(None)
                elif isinstance(value, str):
                    cell = WriteOnlyCell(ws, value=value)
                    cell.data_type = "s"
                    cells.append(cell)
                else:
                    cells.append(value)
            ws.append(cells)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def render_auditoria_compras():
    st.title("Auditoria de Compras")
    st.caption("Pedido × Cotação × Nota Fiscal • conferência de preços, quantidades e impostos")
    a,b,c = st.columns(3)
    p = a.file_uploader("Pedido ERP (PDF)", type=["pdf"], key="aud_p")
    q = b.file_uploader("Cotação (Excel)", type=["xls","xlsx"], key="aud_q")
    n = c.file_uploader("NF-e (XML ou DANFE PDF)", type=["xml","pdf"], key="aud_n")
    unlabeled = st.checkbox("Na cotação sem título de preço, confirmar que a coluna J é o preço unitário", value=False, key="aud_col_j")
    quote_qty = st.checkbox("Comparar quantidade da cotação com pedido (mesma versão comercial)", value=False, key="aud_quote_qty")
    tolerance = st.number_input("Tolerância de preço unitário (R$)", min_value=0.0, max_value=10.0, value=.01, step=.01, format="%.4f", key="aud_tol")
    if not all((p,q,n)):
        return
    signature = (p.file_id,q.file_id,n.file_id,unlabeled)
    if st.button("Ler e conferir documentos", type="primary", key="aud_read"):
        st.session_state.pop("aud_result",None)
        try:
            order, pm, pn = parse_order(p)
            quote, qn = parse_quote(q, unlabeled)
            invoice, nm, nn = parse_invoice(n)
            st.session_state["aud_result"] = (signature,order,quote,invoice,pm,nm,pn+qn+nn)
        except Exception as exc:
            st.error(f"Não foi possível ler todos os documentos: {exc}")
    result = st.session_state.get("aud_result")
    if not result or result[0]!=signature:
        return
    _,order,quote,invoice,pm,nm,notes = result
    x,y,z = st.columns(3)
    x.metric(f"Pedido {pm['Número']}",len(order))
    y.metric("Cotação",len(quote))
    z.metric(f"NF {nm['Número'] or 'sem número extraído'}",len(invoice))
    st.caption(f"Unidades: pedido {sum(order['qty']):g} · cotação {sum(quote['qty']):g} · NF {sum(invoice['qty']):g}.")
    if pm["Frete"] and nm["Frete"] and norm(pm["Frete"])!=norm(nm["Frete"]):
        st.warning(f"Frete divergente: pedido {pm['Frete']} × NF {nm['Frete']}.")
    pc = {norm(x) for x in pm["CNPJs"] if x}
    nc = {norm(x) for x in nm["CNPJs"] if x}
    if pc and nc and len(pc & nc)<2:
        st.warning("Não foi possível confirmar os dois CNPJs em comum entre pedido e NF.")
    if notes:
        with st.expander("Avisos da leitura", expanded=True):
            for note in notes: st.write(note)
    st.subheader("Vínculo dos produtos da NF")
    st.caption("Referência exata: preenchida automaticamente se única. Sugestões por prefixo numérico devem ser revisadas; não se usa o preço ou a quantidade para adivinhar a identidade.")
    mapping = {}
    ambiguous = False
    for i, row in order.iterrows():
        exact, probable = invoice_candidates(row,invoice)
        suggested = exact[0] if len(exact)==1 else probable[0] if not exact and len(probable)==1 else None
        if len(exact)!=1: ambiguous=True
        options = [None]+invoice.index.tolist()
        mapping[i] = st.selectbox(f"{row['code']} · {row['ref']} · {row['desc']}",
            options,index=options.index(suggested),format_func=lambda j: "Sem vínculo confirmado" if j is None else f"{invoice.loc[j,'code']} · {invoice.loc[j,'desc']}",
            key=f"aud_map_{signature}_{i}",help="Correspondência exata sugerida." if len(exact)==1 else "Conferir referência: sugestão não é equivalência comprovada.")
    assigned = [j for j in mapping.values() if j is not None]
    if len(assigned)!=len(set(assigned)):
        st.error("A mesma linha da NF foi vinculada mais de uma vez. Corrija antes de auditar.")
        return
    confirmed = st.checkbox("Conferi os vínculos, unidades de medida e a base dos preços; os documentos são da mesma negociação ou estão sendo comparados para revisão.", key=f"aud_confirm_{signature}")
    if not confirmed:
        st.info("Confirme os vínculos para visualizar a auditoria. Itens sem vínculo permanecem sinalizados.")
        return
    report, qextra = audit(order,quote,invoice,mapping,tolerance,quote_qty)
    matched = report["Código ERP"].notna() & report["Código NF"].notna()
    divergences = report["Situação"].ne("Sem divergências nos campos comparáveis")
    a,b,c,d = st.columns(4)
    a.metric("Vínculos pedido × NF",int(matched.sum()))
    b.metric("Linhas com apontamentos",int(divergences.sum()))
    c.metric("Impacto preço (líquido)",f"R$ {report.loc[matched,'Impacto preço NF x pedido'].sum():,.2f}")
    d.metric("Cotação sem vínculo",len(qextra))
    st.caption("Impacto preço considera somente linhas vinculadas e quantidade faturada; não soma IPI, frete ou diferenças de quantidade. Sem vínculo não equivale a erro confirmado.")
    only = st.checkbox("Mostrar somente apontamentos", value=True, key="aud_only")
    st.dataframe(report.loc[divergences] if only else report,hide_index=True,use_container_width=True)
    with st.expander("Itens da cotação sem vínculo com pedido"):
        st.dataframe(qextra,hide_index=True,use_container_width=True)
    with st.expander("Dados originais extraídos"):
        st.write("Pedido");st.dataframe(order,hide_index=True)
        st.write("Cotação");st.dataframe(quote,hide_index=True)
        st.write("NF");st.dataframe(invoice,hide_index=True)
    summary = pd.DataFrame([{"Documento":"Pedido",**{k:v for k,v in pm.items() if k!="CNPJs"}},{"Documento":"NF",**{k:v for k,v in nm.items() if k!="CNPJs"}}])
    output = export_xlsx({"Auditoria":report,"Cotacao sem vinculo":qextra,"Pedido":order,"Cotacao":quote,"NF":invoice,"Resumo":summary,"Avisos":pd.DataFrame({"Aviso":notes})})
    st.download_button("Baixar relatório Excel",output,file_name="Auditoria_compras.xlsx",mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",type="primary")
    st.caption("Leitura inicial compatível com o pedido ERP demonstrado, cotação Excel e DANFE de layout equivalente ao exemplo Fortluz; XML recomendado. Não valida juridicamente a tributação nem atesta recebimento físico. Os documentos não são enviados ao GitHub.")
