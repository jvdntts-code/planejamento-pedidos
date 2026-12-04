"""Auditoria de compras: pedido ERP, cotação Excel e NF-e PDF/XML."""
import io
import base64
import json
import urllib.request
import urllib.parse
import urllib.error
from difflib import SequenceMatcher
import re
import math
import unicodedata
import xml.etree.ElementTree as ET
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

import pandas as pd
import streamlit as st
from pypdf import PdfReader
from openpyxl import Workbook
from auth_module import current_username, user_storage_prefix
from orders_module import _data_settings, _data_repo_status, _github_read_bytes, _github_headers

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
           "cst", "cfop", "icms", "bc", "icms_value", "ipi_value", "total", "discount_value", "gtin", "gtin_trib"]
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


def clean_supplier_name(value):
    value = re.sub(r"\s+", " ", str(value or "")).strip(" ,;:-")
    value = re.split(r"\s+(?:C\.?N\.?P\.?J\.?|CPF|FONE|FAX|ENDEREÇO|DATA ENTREGA|DATA PEDIDO)\s*[:.]|\s+\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2}", value, maxsplit=1, flags=re.I)[0].strip(" ,;:-")
    if len(value) < 2 or not any(c.isalpha() for c in value):
        return ""
    if re.match(r"^(?:DATA|CNPJ|CPF|FONE|FAX|ENDERE[CÇ]O|INSCRI[CÇ][AÃ]O|PEDIDO|IDENTIFICA[CÇ][AÃ]O|RAZ[AÃ]O SOCIAL|NOME\s*/|DANFE|CEP|CHAVE DE ACESSO|FORNECEDOR|PROTOCOLO)\b", value, re.I):
        return ""
    return value if len(value) <= 160 else ""


def supplier_from_order(text):
    """Nome no cadastro ERP, no campo fornecedor ou na assinatura do fornecedor."""
    header = text[:5000]
    for match in re.finditer(r"(?i)\b(F\d{4,10})[ \t]*(?:[-:][ \t]*)?([^\r\n]*)", header):
        code = match.group(1).upper()
        name = clean_supplier_name(match.group(2))
        if not name:
            following = header[match.end():].splitlines()
            name = clean_supplier_name(next((v for v in following if v.strip()), ""))
        if name:
            return code, name
    match = re.search(r"(?im)^\s*(?:NOME DO FORNECEDOR|FORNECEDOR(?:\s*/\s*RAZ[AÃ]O SOCIAL)?)\s*:\s*([^\r\n]+)", header)
    if match:
        name = clean_supplier_name(match.group(1))
        if name:
            return "", name
    match = re.search(r"(?im)^\s*([^\r\n]+)\r?\n[ \t]*FORNECEDOR[ \t]*$", text)
    if match:
        name = clean_supplier_name(match.group(1))
        if name:
            return "", name
    return "", ""


def supplier_from_danfe(text, key_digits):
    """Prioriza recibo e identificação explícita do emitente; nunca o destinatário."""
    header = re.split(r"DESTINAT[ÁA]RIO\s*/\s*REMETENTE|DADOS DO DESTINAT[ÁA]RIO", text, maxsplit=1, flags=re.I)[0][:6000]
    cnpj = key_digits[6:20] if len(key_digits) == 44 else ""
    receipt = re.search(r"\bRECEBEMOS\s+DE\s*:?\s*(.+?)(?:,?\s+OS\s+(?:PRODUTOS|SERVI[ÇC]OS|VOLUMES)|,?\s+AS\s+MERCADORIAS)", header, re.I | re.S)
    if receipt:
        name = clean_supplier_name(receipt.group(1))
        if name:
            return name, cnpj
    for match in re.finditer(r"(?im)^[ \t]*(?:IDENTIFICA[CÇ][AÃ]O DO EMITENTE|RAZ[AÃ]O SOCIAL DO EMITENTE|EMITENTE)\s*:?[ \t]*([^\r\n]*)", header):
        name = clean_supplier_name(match.group(1))
        if name:
            return name, cnpj
        following = header[match.end():].splitlines()
        name = clean_supplier_name(next((v for v in following if v.strip()), ""))
        if name:
            return name, cnpj
    # Alguns DANFEs imprimem a razão social em linha isolada antes do endereço.
    legal = []
    for line in header.splitlines():
        if re.search(r"(?:\bLTDA\.?|\bS\s*\.?\s*A\.?|\bEIRELI|\bME|\bEPP)\s*$", line, re.I):
            name = clean_supplier_name(line)
            if name and not re.search(r"\b(?:DESTINAD[OA]S|RECEBEMOS|TRANSPORTADOR|REMETENTE)\b", name, re.I):
                legal.append(name)
    unique = list(dict.fromkeys(legal))
    return (unique[0] if len(unique) == 1 else ""), cnpj


def format_cnpj(value):
    digits = re.sub(r"\D", "", str(value or ""))
    if len(digits) != 14:
        return ""
    return f"{digits[:2]}.{digits[2:5]}.{digits[5:8]}/{digits[8:12]}-{digits[12:]}"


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
    supplier_code, supplier_name = supplier_from_order(text)
    return df, {"Número": match.group(1) if match else "", "Total declarado": expected,
                "Fornecedor": supplier_name, "Código fornecedor": supplier_code,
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
        "gtin": {"EAN", "GTIN", "CEAN", "CODIGOBARRAS", "CODIGODEBARRAS"},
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
        for k in ("code", "ref", "desc", "unit", "ncm", "gtin"):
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
                 "unit": p.findtext("uCom"), "gtin": p.findtext("cEAN"),
                 "gtin_trib": p.findtext("cEANTrib")}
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
        meta = {"Fornecedor": nfe.findtext("./emit/xNome") or nfe.findtext("./emit/xFant") or "",
                "Nome fantasia": nfe.findtext("./emit/xFant") or "",
                "CNPJ emitente": nfe.findtext("./emit/CNPJ") or "",
                "Número": nfe.findtext("./ide/nNF"), "Total declarado": number(nfe.findtext("./total/ICMSTot/vNF"), xml=True),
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
        issuer_name, issuer_cnpj = supplier_from_danfe(text, key_digits)
        meta = {"Fornecedor": issuer_name, "CNPJ emitente": issuer_cnpj,
                "Número": key_digits[25:34].lstrip("0") if key_digits else "",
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
    ref = norm(text_value(order["ref"]))
    exact, probable = [], []
    root = re.match(r"^\d+", ref)
    for j, row in invoice.iterrows():
        tokens = [norm(t) for t in re.findall(r"[A-Za-z0-9]+(?:[/.-][A-Za-z0-9]+)*", text_value(row["desc"]))]
        if ref and (ref == norm(row["code"]) or ref in tokens):
            exact.append(j)
        elif root and any(re.match(r"^\d+", t) and re.match(r"^\d+", t).group() == root.group() for t in tokens):
            probable.append(j)
        else:
            a, b = norm(text_value(order["desc"])), norm(text_value(row["desc"]))
            if min(len(a), len(b)) >= 12:
                similarity = SequenceMatcher(None, a, b)
                if similarity.quick_ratio() >= .85 and similarity.ratio() >= .85:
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


def price_change_pct(new_price, base_price):
    """Variação percentual em pontos percentuais: 10 significa 10%."""
    if not valid(new_price) or not valid(base_price) or base_price <= 0:
        return None
    new = Decimal(str(new_price))
    base = Decimal(str(base_price))
    return float(((new - base) / base * Decimal(100)).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP))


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
        if qi is None and not quote.empty: flags.append(qmatch)
        elif text_value(q.get("ref")) and norm(q["ref"]) != norm(p["ref"]):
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
            "Dif. cotação x pedido (%)":price_change_pct(qprice,pprice),
            "Dif. NF x pedido (%)":price_change_pct(nprice,pprice),
            "Dif. NF x cotação (%)":price_change_pct(nprice,qprice),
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


def br_money(v):
    if not valid(v):
        return "—"
    return "R$ " + f"{v:,.2f}".replace(",", "_").replace(".", ",").replace("_", ".")


def br_qty(v):
    return f"{v:,.2f}".replace(",", "_").replace(".", ",").replace("_", ".").rstrip("0").rstrip(",")


def same_unit(p, n):
    units = {"P":"PC", "PC":"PC", "PÇ":"PC", "PECAS":"PC", "PECA":"PC", "UN":"PC", "UND":"PC"}
    a,b = norm(text_value(p)),norm(text_value(n))
    return bool(a and b and units.get(a,a)==units.get(b,b))


def _side(ref, desc, fortluz=False):
    ref=norm(text_value(ref))
    words=norm(text_value(desc))
    # Referências comerciais LD/LE e abreviações específicas da Fortluz.
    right=ref.endswith("LD") or "LADODIR" in words
    left=ref.endswith("LE") or "LADOESQ" in words
    if fortluz:
        right=right or ref.endswith("DSL")
        left=left or ref.endswith("ESL")
    return "D" if right and not left else "E" if left and not right else ""


def gtin_key(value):
    value = text_value(value)
    if not re.fullmatch(r"\d{8}|\d{12}|\d{13}|\d{14}", value) or not int(value):
        return ""
    total = sum(int(d) * (3 if i % 2 == 0 else 1) for i, d in enumerate(reversed(value[:-1])))
    return value.zfill(14) if (10 - total % 10) % 10 == int(value[-1]) else ""


def equivalence_path(cnpj):
    if not current_username() or not re.fullmatch(r"\d{14}", cnpj):
        raise ValueError("Usuário ou CNPJ do emitente não identificado.")
    return f"{user_storage_prefix()}/audit/equivalences/{cnpj}.json"


def read_equivalences(cnpj):
    try:
        raw, sha, error = _github_read_bytes(equivalence_path(cnpj))
        if error:
            return {}, None, error
        if raw is None:
            return {}, None, None
        data = json.loads(raw.decode("utf-8"))
        if data.get("cnpj") != cnpj or not isinstance(data.get("links"), dict):
            raise ValueError("Formato da base de equivalências inválido.")
        for code, entry in data["links"].items():
            if not code or not isinstance(entry, dict) or not code_key(entry.get("erp")):
                raise ValueError("Registro de equivalência inválido.")
        return data["links"], sha, None
    except Exception as exc:
        return {}, None, str(exc)


def save_equivalences(cnpj, changes, replace_existing=False, remove=()):
    try:
        ready, message = _data_repo_status()
        if not ready:
            return False, message
        links, sha, error = read_equivalences(cnpj)
        if error:
            return False, error
        for fiscal, entry in changes.items():
            old = links.get(fiscal)
            if old and not replace_existing and (code_key(old.get("erp")) != code_key(entry["erp"]) or (old.get("gtin") and entry.get("gtin") and old["gtin"] != entry["gtin"])):
                return False, f"Código fiscal {fiscal} possui equivalência ou GTIN divergente. Autorize a substituição ou corrija o cadastro."
            if old and code_key(old.get("erp")) == code_key(entry["erp"]):
                changes[fiscal] = {**old, **{k:v for k,v in entry.items() if v}}
        for fiscal in remove:
            links.pop(fiscal, None)
        links.update(changes)
        repo, branch, token = _data_settings()
        path = urllib.parse.quote(equivalence_path(cnpj), safe="/")
        payload = {"message": "Atualiza equivalências da auditoria", "branch": branch,
                   "content": base64.b64encode(json.dumps({"cnpj": cnpj, "links": links},
                       ensure_ascii=False, sort_keys=True).encode("utf-8")).decode("ascii")}
        if sha:
            payload["sha"] = sha
        request = urllib.request.Request(f"https://api.github.com/repos/{repo}/contents/{path}",
            data=json.dumps(payload).encode("utf-8"), headers={**_github_headers(token),
            "Content-Type": "application/json"}, method="PUT")
        with urllib.request.urlopen(request, timeout=20) as response:
            response.read()
        return True, None
    except urllib.error.HTTPError as exc:
        return False, f"Não foi possível salvar equivalências (HTTP {exc.code}). Recarregue e tente novamente."
    except Exception as exc:
        return False, f"Não foi possível salvar equivalências: {exc}"


def suggested_links(order, invoice, fortluz=False, quote=None, links=None):
    """Equivalência, GTIN ou referência literal única e compatível são automáticos."""
    links = links or {}
    trusted, candidates, methods = {}, {}, {}
    order_codes = order["code"].map(code_key)
    invoice_codes = invoice["code"].map(text_value)
    literal_codes = invoice_codes.str.upper()
    literal_refs = order["ref"].map(text_value).str.upper()
    invoice_gtins = invoice["gtin"].map(gtin_key)
    order_gtins = {}
    if quote is not None and not quote.empty:
        for i, row in order.iterrows():
            qi, _ = quote_match(row, quote)
            if qi is not None and text_value(row["ref"]) and norm(text_value(row["ref"])) == norm(text_value(quote.loc[qi].get("ref"))):
                order_gtins[i] = gtin_key(quote.loc[qi].get("gtin"))
    for i, row in order.iterrows():
        erp = code_key(row["code"])
        known = [j for j, fiscal in invoice_codes.items()
                 if fiscal in links and code_key(links[fiscal].get("erp")) == erp]
        available = {j for j, fiscal in invoice_codes.items() if fiscal not in links}
        side = _side(row["ref"], row["desc"], fortluz)
        def compatible(j):
            n = invoice.loc[j]
            tokens = re.findall(r"[A-Za-z0-9]+(?:[/.-][A-Za-z0-9]+)*", text_value(n["desc"]))
            sides = {_side(t, n["desc"], fortluz) for t in tokens} - {""}
            return not side or not sides or sides == {side}
        def unit_ok(j):
            return same_unit(row["unit"], invoice.loc[j, "unit"])
        gtin = order_gtins.get(i, "")
        by_gtin = [j for j, value in invoice_gtins.items() if gtin and value == gtin and j in available]
        if len(known) == 1 and erp and (order_codes == erp).sum() == 1:
            j = known[0]
            fiscal = invoice_codes.loc[j]
            saved_gtin = gtin_key(links[fiscal].get("gtin"))
            if ((invoice_codes == fiscal).sum() == 1 and compatible(j) and unit_ok(j)
                    and not (gtin and invoice_gtins.loc[j] and gtin != invoice_gtins.loc[j])
                    and not (saved_gtin and invoice_gtins.loc[j] and saved_gtin != invoice_gtins.loc[j])):
                trusted[i], methods[i] = j, "Equivalência cadastrada"
                continue
        if known:
            candidates[i] = known
            continue
        if (len(by_gtin) == 1 and (invoice_gtins == gtin).sum() == 1
                and list(order_gtins.values()).count(gtin) == 1
                and compatible(by_gtin[0]) and unit_ok(by_gtin[0])):
            trusted[i], methods[i] = by_gtin[0], "GTIN confirmado"
            continue
        # Referência comercial pode ser o próprio cProd, como MQ0185.
        literal = literal_refs.loc[i]
        literal_matches = [j for j in available if literal and literal_codes.loc[j] == literal]
        if (len(literal_matches) == 1 and (literal_refs == literal).sum() == 1
                and (literal_codes == literal).sum() == 1):
            j = literal_matches[0]
            # Unidade e quantidade são verificadas depois, na auditoria de atendimento.
            # Uma divergência de unidade não torna desconhecida a identidade do produto.
            if (compatible(j) and not by_gtin
                    and not (gtin and invoice_gtins.loc[j] and gtin != invoice_gtins.loc[j])):
                trusted[i], methods[i] = j, "Referência exata na NF"
                continue
        exact, probable = invoice_candidates(row, invoice)
        ex = [j for j in exact if j in available and compatible(j)]
        pr = [j for j in probable if j in available and compatible(j)]
        candidates[i] = by_gtin or ex or pr
    counts = {}
    for j in trusted.values():
        counts[j] = counts.get(j, 0) + 1
    auto = {i:j for i,j in trusted.items() if counts[j] == 1}
    used = set(auto.values())
    suggestions = {}
    for i, options in candidates.items():
        remaining = [j for j in options if j not in used]
        if len(remaining) == 1:
            suggestions[i] = remaining[0]
    counts = {}
    for j in suggestions.values():
        counts[j] = counts.get(j, 0) + 1
    return auto, {i:j for i,j in suggestions.items() if counts[j] == 1}, {i:methods[i] for i in auto}


def attendance(order, invoice, mapping, absent, pending):
    rows=[]
    for i,p in order.iterrows():
        requested = p["qty"]
        ni=mapping.get(i)
        n=invoice.loc[ni] if ni is not None else {}
        qty=n.get("qty")
        missing=extra=covered=None
        if i in absent:
            status="Não faturado"
            qty=0
            missing=requested
            extra=covered=0
        elif ni is None or i in pending:
            status="Vínculo a revisar"
        elif not valid(qty) or not valid(requested) or requested<=0 or qty<0 or not same_unit(p["unit"],n.get("unit")):
            status="Quantidade/unidade a revisar"
        else:
            missing=max(requested-qty,0)
            extra=max(qty-requested,0)
            covered=min(requested,qty)
            status="Não faturado" if qty==0 else "Parcial" if missing>0 else "Excesso" if extra>0 else "Integral"
        rows.append({"Código ERP":p["code"],"Referência":p["ref"],"Descrição":p["desc"],
                     "Código NF":n.get("code"),"Solicitado":requested,"Faturado":qty,
                     "Saldo não atendido":missing,"Excesso":extra,"Qtd atendida":covered,
                     "Atendimento (%)":100*covered/requested if covered is not None and valid(requested) and requested>0 else None,
                     "Status":status})
    return pd.DataFrame(rows)


def render_auditoria_compras():
    st.title("Auditoria de Compras")
    # A barra de ações fica na página; os campos grandes de upload ficam no popover.
    imports,settings,action,space=st.columns([1.45,1.15,1.45,2])
    with imports:
        with st.popover("Importar documentos",use_container_width=True):
            p=st.file_uploader("Meu pedido (PDF)",type=["pdf"],key="aud_p")
            n=st.file_uploader("Nota fiscal (XML/PDF)",type=["xml","pdf"],key="aud_n")
            q=st.file_uploader("Cotação (opcional)",type=["xls","xlsx"],key="aud_q")
    with settings:
        with st.popover("Configurações",use_container_width=True):
            unlabeled=st.checkbox("Cotação sem cabeçalho: coluna J é o preço unitário",value=False,key="aud_col_j")
            quote_qty=st.checkbox("Comparar quantidades da cotação com o pedido",value=False,key="aud_quote_qty")
            tolerance=st.number_input("Tolerância de preço unitário (R$)",min_value=0.0,max_value=10.0,value=.01,step=.01,format="%.4f",key="aud_tol")
    ready=p is not None and n is not None
    with action:
        execute=st.button("Auditar",type="primary",use_container_width=True,key="aud_read",disabled=not ready)
    with space:
        st.caption(f"{sum(x is not None for x in (p,n,q))}/3 documentos · cotação opcional")
    if not ready:
        st.caption("Selecione o pedido e a nota fiscal em Importar documentos.")
        return
    signature=(p.file_id,q.file_id if q else None,n.file_id,unlabeled,"equivalencias-v3")
    previous=st.session_state.get("aud_result")
    refresh_metadata=bool(previous and previous[0]!=signature and tuple(previous[0][:4])==signature[:4])
    if execute or refresh_metadata:
        st.session_state.pop("aud_result",None)
        st.session_state.pop("aud_confirmed_links",None)
        st.session_state.pop("aud_equivalence_cache",None)
        st.session_state["aud_run_id"]=st.session_state.get("aud_run_id",0)+1
        try:
            with st.spinner("Lendo e cruzando os documentos..."):
                order,pm,pn=parse_order(p)
                quote,qn=parse_quote(q,unlabeled) if q else (pd.DataFrame(columns=COLUMNS),[])
                invoice,nm,nn=parse_invoice(n)
                st.session_state["aud_result"]=(signature,order,quote,invoice,pm,nm,pn+qn+nn)
        except Exception as exc:
            st.error(f"Não foi possível ler os documentos: {exc}")
    result=st.session_state.get("aud_result")
    if not result or result[0]!=signature:
        return
    _,order,quote,invoice,pm,nm,notes=result
    run=st.session_state.get("aud_run_id",0)
    pc={norm(x) for x in pm["CNPJs"] if x}
    nc={norm(x) for x in nm["CNPJs"] if x}
    issuer_cnpj = re.sub(r"\D", "", str(nm.get("CNPJ emitente") or ""))
    issuer_in_order = bool(issuer_cnpj and issuer_cnpj in pc)
    document_warning = not issuer_in_order or not pc or not nc or len(pc & nc) < 2
    identity_ok = not document_warning
    if document_warning and len(issuer_cnpj) == 14:
        identity_ok = st.checkbox("Confirmo que o emitente e o destinatário desta NF correspondem ao pedido",
                                  key=f"aud_identity_{run}", value=False)
    cache = st.session_state.get("aud_equivalence_cache")
    if len(issuer_cnpj) == 14:
        if not cache or cache[0] != (run, issuer_cnpj, current_username()):
            stored, _, storage_error = read_equivalences(issuer_cnpj)
            cache = ((run, issuer_cnpj, current_username()), stored, storage_error)
            st.session_state["aud_equivalence_cache"] = cache
        _, stored, storage_error = cache
    else:
        stored, storage_error = {}, "CNPJ do emitente não identificado; equivalências não serão salvas."
    fortluz = issuer_cnpj == "25661463000125"
    auto, suggestions, methods = suggested_links(order, invoice, quote=quote,
        links=stored if identity_ok else {}, fortluz=fortluz)
    # CNPJ não conciliado é um alerta documental, não uma divergência de produto.
    # Equivalências persistentes continuam bloqueadas até confirmar a identidade.
    # Referência literal e GTIN únicos continuam vinculados nesta auditoria.
    confirmed = st.session_state.get("aud_confirmed_links")
    if not confirmed or confirmed[0]!=signature or confirmed[1]!=run or len(confirmed)<6 or confirmed[5]!=identity_ok:
        confirmed = (signature, run, auto.copy(), set(), set(), identity_ok)
    mapping = confirmed[2].copy()
    absent = set(confirmed[3])
    pending = set(order.index) - set(mapping) - absent
    rejected = set(confirmed[4])
    provisional = {i:j for i,j in suggestions.items() if i in pending and i not in rejected and j not in mapping.values()}
    preview_mapping, preview_pending, preview_absent = mapping, pending, absent
    inferred_absent = set()
    # O fornecedor do ERP só complementa a NF se o CNPJ do emitente estiver no pedido.
    order_supplier = pm.get("Fornecedor") or ""
    issuer_supplier = nm.get("Fornecedor") or ""
    issuer_cnpj = re.sub(r"\D", "", str(nm.get("CNPJ emitente") or ""))
    issuer_in_order = bool(issuer_cnpj and issuer_cnpj in pc)
    supplier = (order_supplier if issuer_in_order and order_supplier else
                issuer_supplier or order_supplier or "Fornecedor não identificado")
    supplier_source = ("Pedido ERP (CNPJ do emitente localizado no pedido)" if issuer_in_order and order_supplier else
                       "Emitente da NF" if issuer_supplier else
                       "Pedido ERP (emitente não identificado)" if order_supplier else "Não identificado")
    # Exceção operacional: nome manual somente quando ambos os documentos falham.
    if not order_supplier and not issuer_supplier:
        with st.popover("Identificar fornecedor"):
            manual_supplier = st.text_input("Nome do fornecedor", key=f"aud_supplier_manual_{signature}",
                                            help="Preencha apenas se o nome não foi extraído do pedido nem da NF.")
        if manual_supplier.strip():
            supplier = manual_supplier.strip()
            supplier_source = "Informado manualmente (não verificado nos documentos)"
    st.divider()
    st.subheader(supplier)
    if supplier_source.startswith("Informado manualmente"):
        st.caption("Nome informado manualmente.")
    identity = f"Pedido {pm['Número'] or '—'}  ·  NF-e {nm['Número'] or '—'}"
    if issuer_cnpj:
        identity += f"  ·  CNPJ {format_cnpj(issuer_cnpj)}"
    st.caption(identity)
    if order_supplier and issuer_supplier and not issuer_in_order:
        st.caption(f"Fornecedor do pedido: {order_supplier} · Emitente da NF: {issuer_supplier}")
    if supplier == "Fornecedor não identificado":
        st.caption("Use Identificar fornecedor se o layout não permitir a extração automática.")
    a,b,c=st.columns(3)
    a.metric("Valor do pedido",br_money(pm["Total declarado"]))
    b.metric("Valor da NF",br_money(nm["Total declarado"]))
    delta=nm["Total declarado"]-pm["Total declarado"] if valid(nm["Total declarado"]) and valid(pm["Total declarado"]) else None
    c.metric("Diferença total",br_money(delta))
    if document_warning or not issuer_in_order:
        st.warning("CNPJ não conciliado integralmente. Os produtos com correspondência segura são vinculados nesta auditoria, mas confirme fornecedor e destinatário antes de considerar o resultado definitivo ou memorizar equivalências.")
    st.subheader("Atendimento do pedido")
    att=attendance(order,invoice,preview_mapping,preview_absent,preview_pending)
    att["Vínculo NF"]=["A revisar" if i in pending else "Confirmado" if i in absent or mapping.get(i)!=auto.get(i) else methods.get(i,"Confirmado") for i in order.index]
    estimated=bool(pending) or bool(att["Status"].str.contains("revisar").any()) or not identity_ok
    if pending:
        st.caption(f"{len(pending)} produtos aguardam revisão, incluindo {len(provisional)} sugestões. Os percentuais mostram apenas o atendimento já confirmado.")
    review=att["Status"].str.contains("revisar")
    full=att["Status"].isin(["Integral","Excesso"])
    partial=att["Status"].eq("Parcial")
    missing=att["Status"].eq("Não faturado")
    over=att["Status"].eq("Excesso")
    requested=sum(v for v in att["Solicitado"] if valid(v))
    covered=att["Qtd atendida"].sum()
    pct_items=100*full.sum()/len(att)
    pct_units=100*covered/requested if requested>0 else 0
    a,b=st.columns(2)
    with a:
        st.metric("Itens integralmente atendidos"+(" (provisório)" if estimated else ""),f"{pct_items:.2f}%",help="Linhas do pedido com quantidade faturada igual ou superior à solicitada. Excesso não compensa outras faltas.")
        st.progress(min(1.0,max(0.0,pct_items/100)))
        st.caption(f"{int(full.sum())} de {len(att)} itens")
    with b:
        st.metric("Quantidade atendida"+(" (provisório)" if estimated else ""),f"{pct_units:.2f}%",help="Soma do menor valor entre quantidade solicitada e faturada por item, dividida pela quantidade solicitada.")
        st.progress(min(1.0,max(0.0,pct_units/100)))
        st.caption(f"{br_qty(covered)} de {br_qty(requested)} unidades solicitadas")
    a,b,c,d=st.columns(4)
    a.metric("Parcialmente atendidos",int(partial.sum()))
    b.metric("Não faturados",int(missing.sum()))
    c.metric("Com excesso",int(over.sum()))
    d.metric("Vínculos a confirmar",len(pending))
    if review.any():
        st.info("Itens sem correspondência ou unidade comparável permanecem fora da quantidade atendida; o percentual ainda não é definitivo.")
    st.caption(f"Saldo não atendido já identificado: {br_qty(att['Saldo não atendido'].sum())} un. · Excesso identificado: {br_qty(att['Excesso'].sum())} un. · Não representa conferência física.")
    # Revisão em lote; correspondências exatas não exigem confirmação individual.
    labels={j:f"{j+1} · {text_value(row['code'])} | {text_value(row['desc'])} | {br_qty(row['qty'])} {text_value(row['unit'])}" for j,row in invoice.iterrows()}
    none_label="A revisar"
    absent_label="Não faturado"
    options=[none_label,absent_label]+list(labels.values())
    reverse={v:k for k,v in labels.items()}
    if storage_error:
        st.caption("Memória de equivalências indisponível: " + storage_error)
    else:
        st.caption(f"{len(stored)} equivalências cadastradas para este emitente.")
    if st.session_state.get("aud_saved_notice"):
        st.success(st.session_state.pop("aud_saved_notice"))
    with st.expander(f"Revisar vínculos de produtos ({len(pending)} pendentes)",expanded=bool(pending)):
        show_all=st.checkbox("Mostrar também os vínculos já confirmados",value=False,key=f"aud_all_{run}")
        indices=list(order.index) if show_all else sorted(pending)
        if not indices:
            st.success("Nenhuma referência pendente de confirmação.")
        else:
            initial=[]
            for i in indices:
                row=order.loc[i]
                chosen=absent_label if i in absent else labels.get(mapping.get(i),none_label)
                initial.append({"Linha":i,"Código ERP":row["code"],"Referência":row["ref"],"Descrição":row["desc"],
                                "Qtd pedido":row["qty"],"Sugestão":labels.get(provisional.get(i),""),"Produto da NF":chosen})
            editor=st.data_editor(pd.DataFrame(initial),hide_index=True,use_container_width=True,
                disabled=["Linha","Código ERP","Referência","Descrição","Qtd pedido","Sugestão"],
                column_config={"Linha":None,"Produto da NF":st.column_config.SelectboxColumn("Produto da NF",options=options,required=True,width="large")},
                key=f"aud_editor_{run}_{show_all}_{tuple(indices)}")
            st.caption("Vincule apenas os produtos que constam na NF. As sugestões não são selecionadas automaticamente.")
            remember = st.checkbox("Memorizar vínculos confirmados para as próximas compras", value=True, disabled=not identity_ok or bool(storage_error), key=f"aud_remember_{run}")
            overwrite = st.checkbox("Autorizar substituição de equivalência já cadastrada", value=False, disabled=not remember, key=f"aud_overwrite_{run}")
            # Concluir em lote também aplica as escolhas atuais do editor.
            draft_mapping = mapping.copy()
            for row in editor.to_dict("records"):
                draft_mapping.pop(row["Linha"], None)
                if row["Produto da NF"] in reverse:
                    draft_mapping[row["Linha"]] = reverse[row["Produto da NF"]]
            unlinked_nf = len(set(invoice.index) - set(draft_mapping.values()))
            remaining = sum(row["Produto da NF"] == none_label for row in editor.to_dict("records"))
            allow_close = True
            if remaining and unlinked_nf:
                allow_close = st.checkbox(
                    f"Conferi as {unlinked_nf} linhas da NF ainda sem vínculo: nenhuma corresponde aos itens restantes do pedido.",
                    key=f"aud_close_checked_{run}_{show_all}_{tuple(sorted(draft_mapping.items()))}")
            left, right = st.columns(2)
            apply = left.button("Confirmar vínculos revisados",key=f"aud_apply_{run}_{show_all}",use_container_width=True)
            close = right.button(f"Concluir: {remaining} restantes não faturados", key=f"aud_close_{run}_{show_all}",
                                 type="primary", disabled=not remaining or not allow_close, use_container_width=True)
            if apply or close:
                newmap=mapping.copy()
                newabsent=absent.copy()
                newrejected=rejected.copy()
                for row in editor.to_dict("records"):
                    i=row["Linha"]
                    choice=row["Produto da NF"]
                    newmap.pop(i,None)
                    newabsent.discard(i)
                    newrejected.discard(i)
                    if choice==absent_label or (close and choice==none_label): newabsent.add(i)
                    elif choice in reverse: newmap[i]=reverse[choice]
                    else: newrejected.add(i)
                if len(set(newmap.values()))!=len(newmap):
                    st.error("Uma linha da NF foi atribuída a mais de um produto. Corrija os vínculos.")
                else:
                    changes = {}
                    conflict = False
                    if remember and identity_ok and not storage_error:
                        all_codes = {}
                        for i,j in newmap.items():
                            fiscal = text_value(invoice.loc[j,"code"])
                            erp = code_key(order.loc[i,"code"])
                            if fiscal and fiscal in all_codes and all_codes[fiscal] != erp:
                                conflict = True
                            all_codes[fiscal] = erp
                        for row in editor.to_dict("records"):
                            i = row["Linha"]
                            if i not in newmap:
                                continue
                            j = newmap[i]
                            p_row, n_row = order.loc[i], invoice.loc[j]
                            fiscal, erp = text_value(n_row["code"]), text_value(p_row["code"])
                            if not fiscal or not erp or not same_unit(p_row["unit"], n_row["unit"]):
                                continue
                            entry = {"erp": erp, "ref": text_value(p_row["ref"]), "gtin": gtin_key(n_row.get("gtin"))}
                            if fiscal in changes and code_key(changes[fiscal]["erp"]) != code_key(erp):
                                conflict = True
                                break
                            old = stored.get(fiscal, {})
                            if (not old or code_key(old.get("erp")) != code_key(erp)
                                    or (entry["gtin"] and entry["gtin"] != old.get("gtin"))):
                                changes[fiscal] = entry
                        if conflict:
                            st.error("O mesmo código fiscal foi associado a produtos ERP diferentes. Corrija antes de memorizar.")
                        elif changes:
                            ok, error = save_equivalences(issuer_cnpj, changes, replace_existing=overwrite)
                            if not ok:
                                st.error(error)
                                conflict = True
                            else:
                                st.session_state.pop("aud_equivalence_cache", None)
                                st.session_state["aud_saved_notice"] = f"{len(changes)} equivalência(s) salva(s)."
                    if not conflict:
                        st.session_state["aud_confirmed_links"]=(signature,run,newmap,newabsent,newrejected,identity_ok)
                        st.rerun()
    with st.expander("Gerenciar equivalências do fornecedor", expanded=False):
        if not identity_ok or storage_error:
            st.caption("Confirme o emitente e verifique o armazenamento privado para gerenciar o cadastro.")
        else:
            records = [{"Código NF": code, "Código ERP": entry["erp"],
                        "Referência": entry.get("ref", ""), "GTIN": entry.get("gtin", "")}
                       for code, entry in sorted(stored.items())]
            base = pd.DataFrame(records, columns=["Código NF","Código ERP","Referência","GTIN"])
            st.caption("Cadastro do CNPJ " + format_cnpj(issuer_cnpj) + " · códigos preservados como texto.")
            if not base.empty:
                st.dataframe(base, hide_index=True, use_container_width=True)
            st.download_button("Baixar cadastro / modelo Excel", export_xlsx({"Equivalências":base}),
                file_name=f"equivalencias_{issuer_cnpj}.xlsx", key=f"aud_eq_export_{run}")
            upload = st.file_uploader("Importar DE/PARA (Excel)", type=["xlsx"], key=f"aud_eq_upload_{run}")
            if upload is not None:
                st.caption("Use o modelo do CNPJ exibido. Os códigos devem estar como texto no Excel, inclusive zeros iniciais.")
                check = st.checkbox("Conferi que todos os códigos pertencem a este fornecedor", key=f"aud_eq_check_{run}")
                if st.button("Importar equivalências", disabled=not check, key=f"aud_eq_import_{run}"):
                    try:
                        table = pd.read_excel(io.BytesIO(upload.getvalue()), dtype=str, keep_default_na=False)
                        if not {"Código NF","Código ERP"}.issubset(table.columns):
                            raise ValueError("Colunas obrigatórias: Código NF e Código ERP.")
                        changes = {}
                        for row in table.to_dict("records"):
                            fiscal, erp = text_value(row["Código NF"]), text_value(row["Código ERP"])
                            if not fiscal or not erp:
                                raise ValueError("Há código NF ou ERP em branco.")
                            entry = {"erp":erp,"ref":text_value(row.get("Referência")),"gtin":gtin_key(row.get("GTIN"))}
                            if fiscal in changes and code_key(changes[fiscal]["erp"]) != code_key(erp):
                                raise ValueError(f"Código NF {fiscal} repetido com ERP divergente.")
                            changes[fiscal] = entry
                        if not changes:
                            raise ValueError("Planilha sem equivalências.")
                        ok, error = save_equivalences(issuer_cnpj, changes)
                        if not ok:
                            raise ValueError(error)
                        st.session_state.pop("aud_equivalence_cache",None)
                        st.session_state.pop("aud_confirmed_links",None)
                        st.session_state["aud_saved_notice"] = f"{len(changes)} equivalência(s) importada(s)."
                        st.rerun()
                    except Exception as exc:
                        st.error(str(exc))
            remove = st.multiselect("Excluir códigos fiscais cadastrados", options=list(sorted(stored)), key=f"aud_eq_remove_{run}")
            if st.button("Excluir selecionados", disabled=not remove, key=f"aud_eq_delete_{run}"):
                ok, error = save_equivalences(issuer_cnpj, {}, remove=remove)
                if ok:
                    st.session_state.pop("aud_equivalence_cache",None)
                    st.session_state.pop("aud_confirmed_links",None)
                    st.session_state["aud_saved_notice"] = "Equivalências removidas."
                    st.rerun()
                else:
                    st.error(error)
    # Apenas vínculos confirmados entram nos cálculos.
    safe_mapping={i:j for i,j in preview_mapping.items() if not review.loc[i]}
    report,qextra=audit(order,quote,invoice,safe_mapping,tolerance,quote_qty)
    report.loc[:len(att)-1,"Atendimento"]=att["Status"].values
    report.loc[:len(att)-1,"Saldo não atendido"]=att["Saldo não atendido"].values
    report.loc[:len(att)-1,"Excesso"]=att["Excesso"].values
    report.loc[:len(att)-1,"Atendimento (%)"]=att["Atendimento (%)"].values
    report.loc[:len(att)-1,"Vínculo NF"]=att["Vínculo NF"].values
    for i in preview_absent:
        report.loc[i,"Qtd NF"]=0
        report.loc[i,"Dif. qtd NF"]=-order.loc[i,"qty"]
        report.loc[i,"Situação"]=str(report.loc[i,"Situação"]).replace("Sem vínculo NF / não faturado a confirmar","Não faturado (estimado)" if i in inferred_absent else "Não faturado (confirmado)")
    # Para itens vinculados mas com unidade incompatível, não apresente o cálculo como verificado.
    for i in set(preview_mapping)-set(safe_mapping):
        report.loc[i,"Situação"]="Unidade/quantidade a revisar; impacto não calculado"
    st.divider()
    st.subheader("Central de divergências")
    price_cols=["Código ERP","Referência","Dif. NF x pedido (%)","Dif. NF x cotação (%)",
                "Unitário pedido líquido","Unitário cotação","Unitário NF comparado",
                "Dif. NF x pedido","Dif. NF x cotação","Impacto preço NF x pedido","Vínculo NF"]
    price_flags=report["Situação"].str.contains("Preço ",regex=False,na=False)
    fiscal_flags=report["Situação"].str.contains(r"IPI |ICMS |NCM ",regex=True,na=False)
    tabs=st.tabs([f"Não atendidos ({int((partial|missing).sum())})",f"Excessos ({int(over.sum())})",f"Preços ({int(price_flags.sum())})",f"Fiscal ({int(fiscal_flags.sum())})","Outros","Todos os itens"])
    cols=["Código ERP","Referência","Descrição","Solicitado","Faturado","Saldo não atendido","Excesso","Atendimento (%)","Status","Vínculo NF"]
    def display(df,empty):
        if df.empty: st.caption(empty)
        else: st.dataframe(df,hide_index=True,use_container_width=True)
    with tabs[0]:
        display(att.loc[partial|missing,cols],"Nenhum item não atendido identificado nos vínculos confirmados.")
    with tabs[1]:
        display(att.loc[over,cols],"Nenhum excesso identificado nos vínculos confirmados.")
        extra_nf=invoice.loc[~invoice.index.isin(preview_mapping.values())]
        if not extra_nf.empty:
            with st.expander("Itens da NF sem vínculo (possíveis extras)"):
                st.dataframe(extra_nf[["code","desc","qty","price"]],hide_index=True,use_container_width=True)
    with tabs[2]:
        st.metric("Impacto líquido das diferenças de preço"+(" (provisório)" if estimated else ""),br_money(report.loc[price_flags,"Impacto preço NF x pedido"].sum()))
        price_view=report.loc[price_flags,price_cols].copy()
        if price_view.empty:
            st.caption("Nenhuma diferença de preço identificada nos campos comparáveis.")
        else:
            # Percentuais explícitos e nas primeiras colunas; a exportação
            # conserva os valores numéricos originais para filtros e cálculos.
            pct_columns={"Dif. NF x pedido (%)":"NF / Pedido (%)",
                         "Dif. NF x cotação (%)":"NF / Cotação (%)"}
            for col in pct_columns:
                price_view[col]=price_view[col].map(
                    lambda v: f"{v:+.2f}%".replace(".",",") if valid(v) else "—")
            configs={
                "Código ERP":st.column_config.TextColumn("Código",width="small"),
                "Referência":st.column_config.TextColumn("Referência",width="small"),
                **{col:st.column_config.TextColumn(label,width="small") for col,label in pct_columns.items()},
            }
            for col,label in {
                "Unitário pedido líquido":"Pedido (R$)",
                "Unitário cotação":"Cotação (R$)",
                "Unitário NF comparado":"NF (R$)",
                "Dif. NF x pedido":"Dif. pedido (R$)",
                "Dif. NF x cotação":"Dif. cotação (R$)",
                "Impacto preço NF x pedido":"Impacto (R$)",
            }.items():
                configs[col]=st.column_config.NumberColumn(label,format="%.2f",width="small")
            st.dataframe(price_view,hide_index=True,use_container_width=True,column_config=configs,column_order=price_cols)
        with st.expander("Critério da variação de preço", expanded=False):
            st.caption("Variação (%) = (preço da NF ÷ preço de referência − 1) × 100. Positivo: aumento; negativo: redução. Base ausente ou zero: campo em branco.")
        if q is None: st.caption("Cotação não informada.")
        elif quote["price"].isna().all(): st.caption("Preço da cotação não reconhecido. Confira as configurações de leitura.")
    with tabs[3]:
        st.metric("IPI faturado nos itens extraídos",br_money(invoice["ipi_value"].sum()))
        display(report.loc[fiscal_flags,["Código ERP","Referência","IPI pedido (%)","IPI cotação (%)","IPI NF (%)","Valor IPI NF","ICMS cotação (%)","ICMS NF (%)","NCM cotação","NCM NF","Situação"]],"Nenhuma diferença fiscal identificada nos campos comparáveis.")
        st.caption("A ausência de divergência não comprova a correção legal da tributação.")
    with tabs[4]:
        if pm["Frete"] and nm["Frete"] and norm(pm["Frete"])!=norm(nm["Frete"]):
            st.warning(f"Frete divergente: pedido {pm['Frete']} × NF {nm['Frete']}.")
        else: st.caption("Frete: "+str(pm["Frete"] or "não extraído")+" × "+str(nm["Frete"] or "não extraído"))
        display(att.loc[review,cols],"Nenhum atendimento pendente de revisão.")
        if not qextra.empty:
            with st.expander(f"Cotação sem vínculo com pedido ({len(qextra)})"):
                st.dataframe(qextra,hide_index=True,use_container_width=True)
    with tabs[5]:
        display(att[cols],"Sem dados.")
    if notes:
        with st.expander(f"Avisos de leitura ({len(notes)})"):
            for note in notes: st.write(note)
        st.caption("Confira avisos de extração antes de usar a auditoria como definitiva.")
    with st.expander("Documentos extraídos"):
        st.write("Pedido");st.dataframe(order,hide_index=True)
        st.write("Cotação");st.dataframe(quote,hide_index=True)
        st.write("NF");st.dataframe(invoice,hide_index=True)
    summary=pd.DataFrame([{"Indicador":"Fornecedor","Valor":supplier},
        {"Indicador":"Fornecedor do pedido","Valor":order_supplier},
        {"Indicador":"Emitente NF","Valor":issuer_supplier},
        {"Indicador":"CNPJ emitente","Valor":format_cnpj(issuer_cnpj)},
        {"Indicador":"Código fornecedor ERP","Valor":pm.get("Código fornecedor","")},
        {"Indicador":"Origem do nome exibido","Valor":supplier_source},
        {"Indicador":"CNPJ emitente localizado no pedido","Valor":"Sim" if issuer_in_order else "Não"},
        {"Indicador":"Pedido","Valor":pm.get("Número","")},
        {"Indicador":"NF-e","Valor":nm.get("Número","")},
        {"Indicador":"Itens solicitados","Valor":len(att)},
        {"Indicador":"Itens integralmente atendidos (%)","Valor":pct_items},
        {"Indicador":"Quantidade atendida (%)","Valor":pct_units},
        {"Indicador":"Itens parcialmente atendidos","Valor":int(partial.sum())},
        {"Indicador":"Itens não faturados","Valor":int(missing.sum())},
        {"Indicador":"Itens com excesso","Valor":int(over.sum())},
        {"Indicador":"Itens a revisar","Valor":int(review.sum())},
        {"Indicador":"Sugestões ainda não confirmadas","Valor":len(provisional)},
        {"Indicador":"Auditoria pendente de confirmação","Valor":"Sim" if estimated else "Não"},
        {"Indicador":"Valor pedido","Valor":pm["Total declarado"]},
        {"Indicador":"Valor NF","Valor":nm["Total declarado"]}])
    output=export_xlsx({"Resumo":summary,"Atendimento":att,"Nao atendidos":att.loc[partial|missing],"Excessos":att.loc[over],"A revisar":att.loc[review|att["Vínculo NF"].isin(["Provável","Ausência estimada"])],"Auditoria":report,"Cotacao sem vinculo":qextra,"Pedido":order,"Cotacao":quote,"NF":invoice,"Avisos":pd.DataFrame({"Aviso":notes})})
    st.download_button("Exportar auditoria em Excel",output,file_name="Auditoria_compras.xlsx",mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",type="primary",use_container_width=True)
    st.caption("Auditoria documental de uma NF por vez. Linhas repetidas e unidades incompatíveis exigem revisão. Somente equivalências confirmadas são salvas no repositório privado de dados; os documentos não são enviados. Prefira XML.")
