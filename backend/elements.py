"""Aggregazione degli elementi del fascicolo e ricerca testuale.

Consolida parti, date, scadenze e importi estratti dai singoli documenti, eliminando i duplicati, e fornisce
una ricerca per parola chiave complementare a quella semantica.
"""
import json
import re
from datetime import date

from . import db

MONTHS = {m: i for i, m in enumerate(
    ["gennaio", "febbraio", "marzo", "aprile", "maggio", "giugno", "luglio", "agosto",
     "settembre", "ottobre", "novembre", "dicembre"], start=1)}

KINDS = {"Parte": "parti", "Data": "date", "Scadenza": "scadenze", "Importo": "importi"}


def parse_date(text):
    """Restituisce la data in formato ISO se il testo ne contiene una riconoscibile (12/03/2026, 12.3.26, 12 marzo 2026)."""
    text = str(text).lower()
    match = re.search(r"\b(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{2,4})\b", text)
    if match:
        day, month, year = (int(g) for g in match.groups())
    else:
        match = re.search(r"\b(\d{1,2})(?:°|º)?\s+(" + "|".join(MONTHS) + r")\s+(\d{4})\b", text)
        if not match:
            return None
        day, month, year = int(match.group(1)), MONTHS[match.group(2)], int(match.group(3))
    if year < 100:
        year += 2000
    try:
        return date(year, month, day).isoformat()
    except ValueError:
        return None


def _key(text):
    """Restituisce una forma canonica del testo, per riconoscere la stessa voce scritta in modi diversi."""
    return re.sub(r"[^\w]+", " ", str(text).lower()).strip()


def case_elements(case_id):
    """Restituisce parti, date, scadenze e importi del fascicolo, deduplicati, insieme all'elenco dei documenti."""
    with db.session() as conn:
        found = db.rows(conn.execute("""
            SELECT d.id AS document_id, d.filename, e.status, e.rows, e.error
            FROM documents d LEFT JOIN extractions e ON e.document_id = d.id
            WHERE d.case_id = ? ORDER BY d.id""", (case_id,)))

    result = {kind: [] for kind in KINDS.values()}
    parties = {}
    documents = []
    for doc in found:
        rows = json.loads(doc["rows"] or "[]")
        kind_of = next((r["valore"] for r in rows if r["categoria"] == "Tipo di documento"), "")
        documents.append({"id": doc["document_id"], "filename": doc["filename"], "tipo": kind_of,
                          "estrazione": doc["status"] or "non eseguita", "errore": doc["error"] or "",
                          "numeri_ruolo": [r["valore"] for r in rows if r["categoria"] == "Numero di ruolo"],
                          "autorita": next((r["valore"] for r in rows if r["categoria"] == "Autorità giudiziaria"), "")})
        source = {"document_id": doc["document_id"], "filename": doc["filename"]}
        for row in rows:
            kind = KINDS.get(row["categoria"])
            if not kind:
                continue
            verified = row["nel_testo"] == "sì"
            if kind == "parti":
                # Una parte citata in più documenti confluisce in un'unica voce, con tutti i ruoli e le fonti.
                party = parties.setdefault(_key(row["valore"]), {
                    "nome": row["valore"], "ruoli": [], "fonti": [], "verificato": False})
                if row["dettaglio"] and row["dettaglio"] not in party["ruoli"]:
                    party["ruoli"].append(row["dettaglio"])
                party["fonti"].append({**source, "pagina": row["pagina"]})
                party["verificato"] = party["verificato"] or verified
            else:
                result[kind].append({"valore": row["valore"], "dettaglio": row["dettaglio"], "pagina": row["pagina"],
                                     "verificato": verified, "data_iso": parse_date(row["valore"]), **source})
    result["parti"] = sorted(parties.values(), key=lambda p: (-len(p["fonti"]), p["nome"].lower()))
    for kind in ("date", "scadenze"):
        result[kind].sort(key=lambda e: (e["data_iso"] is None, e["data_iso"] or "", e["valore"]))
    return {"elementi": result, "documenti": documents, "scadenzario": scadenzario(result)}


def scadenzario(elementi):
    """Restituisce le voci della pagina Scadenze: termini e date del fascicolo, deduplicati e privi di date generiche.

    Regole di consolidamento:

    - Lo stesso giorno dello stesso documento compare una volta sola: il modello lo estrae spesso sia come data
      sia come scadenza ("11 dicembre 2026: adesione alla mediazione"). Resta la scadenza, verificata se possibile.
    - Lo stesso giorno in documenti diversi diventa una riga sola con tutti i documenti in "fonti" (la stipula del
      contratto citata da quattro atti). Ogni fonte conserva la sua descrizione, perché nello stesso giorno possono
      essere accaduti fatti diversi, e apre il suo documento. La riga prende i dati della fonte più utile:
      prima le scadenze, poi le voci trovate alla lettera nel testo, poi il primo documento.
    - Senza un giorno riconoscibile restano solo le scadenze ("entro quindici giorni dal ricevimento"): una data
      vaga ("settembre 2026", mese di morosità) non è un termine da rispettare. Restano una per documento."""
    voci = {}
    for tipo, kind in (("Scadenza", "scadenze"), ("Data", "date")):
        for e in elementi[kind]:
            if not e["data_iso"] and tipo == "Data":
                continue
            chiave = (e["document_id"], e["data_iso"] or _key(e["valore"]))
            voce = {**e, "tipo": tipo}
            gia = voci.get(chiave)
            if gia is None:
                voci[chiave] = voce
            elif gia["tipo"] == tipo and voce["verificato"] and not gia["verificato"]:
                voci[chiave] = voce
            elif gia["tipo"] == tipo and not gia["dettaglio"]:
                gia["dettaglio"] = voce["dettaglio"]
    gruppi = {}
    for (documento, giorno), voce in voci.items():
        gruppi.setdefault(giorno if voce["data_iso"] else (documento, giorno), []).append(voce)
    righe = []
    for fonti in gruppi.values():
        fonti.sort(key=lambda e: (e["tipo"] != "Scadenza", not e["verificato"], e["document_id"]))
        righe.append({**fonti[0], "verificato": any(f["verificato"] for f in fonti), "fonti": fonti})
    return sorted(righe, key=lambda e: (e["data_iso"] is None, e["data_iso"] or "", e["valore"]))


def search(case_id, query, context=180):
    """Esegue una ricerca testuale (non semantica) e restituisce i passaggi che contengono il termine cercato."""
    query = query.strip()
    if not query:
        return []
    with db.session() as conn:
        found = conn.execute("""
            SELECT c.document_id, c.page, c.text, d.filename FROM chunks c JOIN documents d ON d.id = c.document_id
            WHERE d.case_id = ? AND instr(lower(c.text), lower(?)) > 0 ORDER BY c.document_id, c.id""",
                             (case_id, query)).fetchall()
    documents, seen = {}, set()
    pattern = re.compile(re.escape(query), re.IGNORECASE)
    for row in found:
        doc = documents.setdefault(row["document_id"], {"id": row["document_id"], "filename": row["filename"],
                                                        "brani": []})
        for match in pattern.finditer(row["text"]):
            start, end = max(0, match.start() - context), min(len(row["text"]), match.end() + context)
            snippet = row["text"][start:end]
            # i frammenti sono parzialmente sovrapposti: ogni passaggio viene restituito una sola volta
            key = (row["document_id"], row["page"], row["text"][max(0, match.start() - 40):match.end() + 40])
            if key in seen:
                continue
            seen.add(key)
            doc["brani"].append({"page": row["page"], "testo": ("…" if start else "") + snippet
                                 + ("…" if end < len(row["text"]) else "")})
    return list(documents.values())
