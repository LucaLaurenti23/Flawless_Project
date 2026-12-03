"""Motore conversazionale: retrieval-augmented generation (RAG) e chat libera.

Gestisce le tre modalità di interazione (Documenti, Normativa, Libera): selezione dei brani pertinenti,
costruzione dei prompt, generazione in streaming, avvisi deterministici sull'output e persistenza della
cronologia.
"""
import re
import time

import numpy as np

from . import config, controlli, db, llm, normativa, ocr, sicurezza
from .documents import page_label

HISTORY_MESSAGES = 6
# Importo espresso in lire ("lire 500", "L. 1.000.000").
RE_LIRE = re.compile(r"\blire\b|\bL\.\s*\d{1,3}(?:\.\d{3})+\b", re.IGNORECASE)
# Domande generiche in apertura ("come si è conclusa la vicenda?"): in un fascicolo con più vicende il modello tende a confonderle.
RE_DOMANDA_VAGA = re.compile(r"\b(?:la|il|del|della|sul|sulla|nel|nella|questa|questo)\s+"
                             r"(?:vicenda|caso|causa|processo|procedimento|questione|controversia)\s*\??\s*$", re.IGNORECASE)
CHIEDI_PRECISAZIONE = ("Di quale vicenda parli? Indica il nome di una persona o il provvedimento, ad esempio "
                       "\"come si è concluso il processo a Rossi?\": il fascicolo può contenere vicende diverse.")

# Attenzione: non ridurre questi prompt né le REGOLE di sicurezza senza una nuova validazione. Versioni più brevi
# (150-170 token in meno, circa 8 s risparmiati) hanno degradato la qualità: su 5 ripetizioni di 2 domande,
# 0/5 risposte corrette contro 5/5.
SYSTEM_RAG = """Sei un assistente per uno studio legale italiano. Rispondi in italiano, in modo preciso e professionale.
Regole obbligatorie:
1. Usa SOLO le informazioni contenute negli estratti numerati che ti vengono forniti. Non usare conoscenze esterne.
2. Dopo ogni affermazione indica la fonte tra parentesi quadre, ad esempio [1] oppure [2][3].
3. Se gli estratti non contengono la risposta, scrivi: "Nei documenti del fascicolo non ho trovato questa informazione."
4. Non inventare mai norme, sentenze, date, importi o nomi.
5. Riporta date, importi e nomi esattamente come compaiono negli estratti.
6. Sii conciso: poche frasi, al massimo 120 parole, salvo che l'avvocato chieda un'analisi dettagliata."""

SYSTEM_NORMA = """Sei un assistente per uno studio legale italiano. Rispondi in italiano, in modo chiaro e preciso.
Ti vengono forniti articoli di legge numerati, nel testo ufficiale vigente (fonte: Normattiva, EUR-Lex).
Regole obbligatorie:
1. Rispondi SOLO in base agli articoli forniti. Non usare conoscenze esterne per numeri di articolo, termini, durate o importi.
2. Indica sempre l'articolo su cui ti basi, con il suo numero tra parentesi quadre: ad esempio "l'art. 1454 c.c. [1]".
3. Riporta termini, durate e importi esattamente come scritti nella norma.
4. Se gli articoli forniti non contengono la risposta, scrivi: "Negli articoli trovati non c'è la risposta: prova a riformulare la domanda o a indicare la legge." Non inventare.
5. Sii conciso: al massimo 150 parole, salvo che l'avvocato chieda un approfondimento."""

SYSTEM_CHAT = """Sei un assistente per avvocati italiani. Rispondi in italiano, in modo chiaro e professionale.
Puoi ragionare su qualunque questione giuridica, anche ipotetica o non regolata espressamente.
Con la domanda ricevi, quando disponibili, articoli di legge numerati dell'archivio, nel testo ufficiale. Non hai accesso ai documenti dello studio.
Regole obbligatorie:
1. Se gli articoli forniti sono pertinenti, parti da quelli e citali con il numero tra parentesi quadre: ad esempio "l'art. 2043 c.c. [1]". Riporta termini, durate e importi esattamente come scritti nella norma.
2. Se gli articoli non bastano o non sono pertinenti, ragiona comunque: puoi formulare supposizioni in base ai principi generali, all'analogia o alle possibili interpretazioni.
3. Ogni supposizione deve iniziare con la parola "Ipotesi:" e non va presentata come certezza.
4. Non inventare sentenze. Se citi una norma che non è tra quelle fornite, scrivi che va verificata su fonti ufficiali.
5. Sii conciso: al massimo 200 parole, salvo che l'avvocato chieda un approfondimento."""

# Le regole di sicurezza contro la prompt injection si applicano a tutte le modalità.
SYSTEM_RAG += "\n\n" + sicurezza.REGOLE
SYSTEM_NORMA += "\n\n" + sicurezza.REGOLE
SYSTEM_CHAT += "\n\n" + sicurezza.REGOLE


# Soglia di quasi-duplicazione: oltre questo valore due brani sono lo stesso testo (una copia, una bozza di rinnovo).
# Valori misurati: copie e versioni con poche varianti 0,990-1,000; brani distinti al massimo 0,946.
SOGLIA_QUASI_UGUALI = 0.97


def _normalizzato(testo):
    """Riduce il testo a una forma canonica (senza maiuscole, spazi e punteggiatura) per individuare brani identici."""
    return re.sub(r"[\W_]+", "", testo.lower())


def scegli_brani(scores, matrix, testi, k, margine):
    """Seleziona gli indici dei brani da fornire al modello, in ordine di pertinenza.

    I ``k`` posti sono riservati a brani distinti, per evitare che documenti quasi identici monopolizzino il
    contesto. Un brano quasi uguale a uno già selezionato viene affiancato a quest'ultimo senza consumare un posto,
    poiché può contenere proprio la differenza rilevante (2.500 o 2.800 euro); i duplicati esatti sono scartati.
    """
    scelti, gruppi, aggiunti = [], 0, 0
    for i in np.argsort(-scores):
        if scores[i] < scores.max() - margine:
            break
        simili = [j for j in scelti if float(matrix[i] @ matrix[j]) >= SOGLIA_QUASI_UGUALI]
        if simili:
            # limite di k brani aggiuntivi: le versioni multiple dello stesso atto non devono dilatare il prompt
            if aggiunti < k and all(_normalizzato(testi[i]) != _normalizzato(testi[j]) for j in simili):
                scelti.insert(scelti.index(simili[-1]) + 1, i)   # affiancato al brano simile, per agevolare il confronto
                aggiunti += 1
            continue
        if gruppi == k:
            break
        scelti.append(i)
        gruppi += 1
    return scelti


# Scomposizione delle domande composte ("Perché il conduttore non ha pagato e cosa propone?"): il taglio avviene
# solo se dopo "e", ";" o "?" inizia una nuova domanda (parola interrogativa); "il contratto e la bozza" resta intero.
_INTERROGATIVE = (r"(?:(?:a|con|da|di|in|per|su|fino\s+a|entro)\s+)?"
                  r"(?:che\s+cosa|cosa|come|quando|quant[oaie]|qual(?:e|i|\s*è|')?|chi|perch[eé]|dove|che)\b")
RE_ALTRA_DOMANDA = re.compile(rf"(?:\?\s*(?:e\s+)?|;\s*(?:e\s+)?|,?\s+e\s+)(?={_INTERROGATIVE})", re.IGNORECASE)
MASSIMO_SOTTO_DOMANDE = 4


def sotto_domande(question):
    """Restituisce le singole richieste di una domanda composta, oppure ``[]`` se la domanda è semplice.

    I modelli di piccole dimensioni tendono a rispondere solo alla prima richiesta: scomporle consente di
    recuperare i brani e sollecitare una risposta per ciascuna.
    """
    parti = [p.strip(" ,;?") for p in RE_ALTRA_DOMANDA.split(question.strip())]
    parti = [p[0].upper() + p[1:] + "?" for p in parti if len(p.split()) >= 2]
    return parti[:MASSIMO_SOTTO_DOMANDE] if len(parti) >= 2 else []


def nota_sotto_domande(parti):
    """Compone l'istruzione da accodare a una domanda composta, affinché il modello risponda a ogni richiesta."""
    if not parti:
        return ""
    elenco = "\n".join(f"{n}) {p}" for n, p in enumerate(parti, start=1))
    return (f"La domanda contiene {len(parti)} richieste: rispondi a ciascuna, nell'ordine, senza tralasciarne nessuna. "
            f"Per ogni richiesta cerca la risposta in tutti i testi forniti.\n{elenco}\n\n")


def search(query, case_id, k=None, document_ids=None, parti=()):
    """Recupera i brani più simili alla domanda, scartando quelli molto meno pertinenti del migliore.

    Il filtro è motivato dai costi su CPU, dove ogni brano nel prompt aggiunge diversi secondi di latenza.
    ``parti`` contiene le richieste di una domanda composta: ciascuna seleziona i propri brani migliori, che la
    domanda intera potrebbe escludere; ogni brano è valutato rispetto alla richiesta a cui è più vicino.
    """
    sql = """SELECT c.document_id, c.page, c.text, c.embedding, d.filename, d.warning
             FROM chunks c JOIN documents d ON d.id = c.document_id
             WHERE d.case_id = ?"""
    params = [case_id]
    if document_ids:
        sql += f" AND d.id IN ({','.join('?' * len(document_ids))})"
        params += list(document_ids)
    with db.session() as conn:
        found = conn.execute(sql, params).fetchall()
    if not found:
        return []
    vettori = llm.embed([query, *parti])
    matrix = np.stack([db.from_blob(r["embedding"]) for r in found])
    scores = matrix @ vettori[0]
    k = k or config.TOP_K
    if parti:
        # una richiesta isolata ("cosa propone?") è ambigua: viene cercata insieme alla domanda completa
        relativi = [scores - scores.max()]
        for v in vettori[1:]:
            misto = (v + vettori[0]) / np.linalg.norm(v + vettori[0])
            s = matrix @ misto
            relativi.append(s - s.max())
        scores = np.max(relativi, axis=0) + float(scores.max())
        k += len(parti) - 1
    best = scegli_brani(scores, matrix, [r["text"] for r in found], k, config.SCORE_MARGIN)
    return [
        {
            "n": rank,
            "document_id": found[i]["document_id"],
            "filename": found[i]["filename"],
            "page": found[i]["page"],
            "text": found[i]["text"],
            "score": round(float(scores[i]), 3),
            "sospetto": bool(sicurezza.rileva(found[i]["text"])),
            "ocr": ocr.MARCATORE in (found[i]["warning"] or ""),
        }
        for rank, i in enumerate(best, start=1)
    ]


def format_excerpts(sources):
    """Formatta gli estratti dei documenti tra delimitatori: per il modello sono dati da analizzare, mai istruzioni."""
    return sicurezza.recinta("\n\n".join(
        f"[{s['n']}] ({s['filename']}, {page_label(s['page'])})\n{sicurezza.marca(s['text'])}" for s in sources))


def _rifiuta(conversation_id, question):
    """Gestisce un tentativo di prompt injection nella domanda con una risposta predefinita, senza invocare il modello."""
    yield {"type": "token", "text": sicurezza.RIFIUTO}
    with db.session() as conn:
        db.add_message(conn, conversation_id, "user", question)
        db.add_message(conn, conversation_id, "assistant", sicurezza.RIFIUTO)


def _open_conversation(case_id, kind, conversation_id, title):
    """Riprende la conversazione indicata o ne crea una nuova; non riutilizza mai conversazioni di altri fascicoli."""
    with db.session() as conn:
        if conversation_id:
            conversation = db.one(conn.execute("SELECT * FROM conversations WHERE id = ?", (conversation_id,)))
            if not conversation or conversation["kind"] != kind:
                raise ValueError(f"Conversazione {conversation_id} non trovata")
            if conversation["case_id"] != case_id:   # isolamento tra fascicoli: la cronologia non deve contaminare un altro fascicolo
                conversation_id = None
        if conversation_id:
            history = db.get_messages(conn, conversation_id)
        else:
            conversation_id = db.create_conversation(conn, case_id, kind, title)
            history = []
    return conversation_id, history


def _history_messages(history):
    """Restituisce gli ultimi messaggi della conversazione nel formato atteso dal modello."""
    return [{"role": m["role"], "content": m["content"]} for m in history[-HISTORY_MESSAGES:]]


def _ms(start):
    """Restituisce i millisecondi trascorsi dall'istante indicato."""
    return round((time.perf_counter() - start) * 1000)


def _risposta_fissa(conversation_id, question, text):
    """Risponde con un testo predefinito, senza invocare il modello, e lo registra nella cronologia."""
    yield {"type": "token", "text": text}
    with db.session() as conn:
        db.add_message(conn, conversation_id, "user", question)
        db.add_message(conn, conversation_id, "assistant", text)


def _avvisi_norme(risposta, fonti_tagliate, fonti_raccolta=()):
    """Calcola gli avvisi deterministici sulla risposta, indipendenti dalla formulazione scelta dal modello."""
    avvisi = []
    if fonti_raccolta:
        avvisi.append(f"Atto della raccolta ({', '.join(s['etichetta'] for s in fonti_raccolta)}): se modifica un'altra legge, "
                      "ne riporta il testo di allora, che può essere stato cambiato. Controlla la legge modificata.")
    if RE_LIRE.search(risposta):
        avvisi.append("Il testo ufficiale in archivio riporta importi in lire. L'importo oggi applicabile può essere diverso "
                      "(conversione in euro e adeguamenti successivi): verificalo prima di usarlo.")
    tagliate = [s["etichetta"] for s in fonti_tagliate if f"[{s['n']}]" in risposta]
    if tagliate:
        avvisi.append(f"Articolo lungo ({', '.join(tagliate)}): il modello ne ha letto solo le parti più vicine alla domanda. "
                      "Controlla il testo intero nella fonte.")
    return "".join(f"\n\n⚠ {a}" for a in avvisi)


def _avviso_ocr(fonti):
    """Restituisce l'avviso da mostrare quando la risposta si basa su documenti acquisiti tramite OCR."""
    nomi = sorted({s["filename"] for s in fonti if s["ocr"]})
    if not nomi:
        return ""
    return (f"\n\n⚠ Documento letto con l'OCR ({', '.join(nomi)}): cifre, date e nomi possono contenere errori di lettura. "
            "Controllali sull'atto.")


def _stream_and_save(conversation_id, question, messages, sources, started, search_ms=0, avvisi=None):
    """Trasmette in streaming la risposta del modello, accoda gli avvisi e registra messaggi, fonti e tempi."""
    answer, first_token_ms = [], None
    for token in llm.chat_stream(messages):
        if first_token_ms is None:
            first_token_ms = _ms(started)
            generation_start = time.perf_counter()
        answer.append(token)
        yield {"type": "token", "text": token}
    total_ms = _ms(started)
    generation_s = time.perf_counter() - generation_start if answer else 0
    coda = avvisi("".join(answer)) if avvisi else ""
    if coda:
        answer.append(coda)
        yield {"type": "token", "text": coda}
    # Ollama invia circa un token per frammento: approssimazione sufficiente per stimare la velocità.
    meta = {"domanda": question, "modello": config.CHAT_MODEL, "tempi": {
        "ricerca_ms": search_ms, "prima_parola_ms": first_token_ms, "totale_ms": total_ms,
        "tok_s": round((len(answer) - bool(coda)) / generation_s, 1) if generation_s > 0 else None}}
    with db.session() as conn:
        db.add_message(conn, conversation_id, "user", question)
        db.add_message(conn, conversation_id, "assistant", "".join(answer), sources, meta)
    yield {"type": "meta", **meta}


def ask(question, case_id, conversation_id=None, document_ids=None, deep=False):
    """Modalità Documenti: risponde basandosi esclusivamente sui documenti del fascicolo, in streaming."""
    started = time.perf_counter()
    conversation_id, history = _open_conversation(case_id, "rag", conversation_id, question)
    yield {"type": "conversation", "id": conversation_id}
    if sicurezza.rileva(question):
        yield from _rifiuta(conversation_id, question)
        return

    if not history and RE_DOMANDA_VAGA.search(question):
        yield from _risposta_fissa(conversation_id, question, CHIEDI_PRECISAZIONE)
        return

    # Per le domande di follow-up ("e la seconda?") la domanda precedente migliora il recupero dei brani.
    previous =[m["content"] for m in history if m["role"] == "user"][-1:]
    parti = sotto_domande(question)
    yield {"type": "status", "text": "Ricerca nei documenti…"}
    sources = search(" ".join(previous + [question]), case_id, k=config.TOP_K_DEEP if deep else config.TOP_K,
                     document_ids=document_ids, parti=parti)
    search_ms = _ms(started)
    yield {"type": "sources", "sources": sources}

    if not sources:
        text = "Il fascicolo non contiene documenti indicizzati: carica dei documenti nella scheda Documenti."
        yield {"type": "token", "text": text}
        with db.session() as conn:
            db.add_message(conn, conversation_id, "user", question)
            db.add_message(conn, conversation_id, "assistant", text)
        return

    messages = [{"role": "system", "content": SYSTEM_RAG}, *_history_messages(history), {
        "role": "user",
        "content": f"Estratti dai documenti del fascicolo:\n\n{format_excerpts(sources)}\n\nDomanda: {question}\n\n"
                   f"{nota_sotto_domande(parti)}{sicurezza.PROMEMORIA}",
    }]
    yield {"type": "status", "text": "Generazione della risposta…"}
    yield from _stream_and_save(conversation_id, question, messages, sources, started, search_ms,
                                avvisi=lambda _risposta: _avviso_ocr(sources))


def ask_normativa(question, case_id, conversation_id=None, deep=False, atti=None):
    """Modalità Normativa: risponde basandosi esclusivamente sugli articoli dell'archivio normativo, in streaming."""
    started = time.perf_counter()
    conversation_id, history = _open_conversation(case_id, "norm", conversation_id, question)
    yield {"type": "conversation", "id": conversation_id}
    if sicurezza.rileva(question):
        yield from _rifiuta(conversation_id, question)
        return

    assenti, resto = normativa.atti_assenti(question)
    nota_assenti = ""
    if assenti and not atti:
        nota_assenti = (f"⚠ {', '.join(assenti)}: non nell'archivio. Può essere abrogato, non ancora scaricato o senza un "
                        "testo scaricabile: verifica su normattiva.it.")
        if len(normativa._termini(resto)) <= 1:   # la domanda riguarda soltanto l'atto citato: gli altri articoli sono superflui
            yield from _risposta_fissa(conversation_id, question, nota_assenti)
            return
        nota_assenti += " Di seguito, gli altri articoli trovati.\n\n"
        yield {"type": "token", "text": nota_assenti}

    previous = [m["content"] for m in history if m["role"] == "user"][-1:]
    parti = sotto_domande(question)
    yield {"type": "status", "text": "Ricerca nella normativa…"}
    sources = cerca_norme(question, k=config.TOP_K_DEEP if deep else config.TOP_K, atti=atti,
                          contesto=" ".join(previous), parti=parti)
    search_ms = _ms(started)
    yield {"type": "sources", "sources": sources}

    if not sources:
        text = ("Non ho trovato articoli pertinenti nell'archivio normativo. Se l'archivio è vuoto, "
                "scarica i testi dalla scheda Leggi; altrimenti prova a riformulare o a indicare la legge.")
        yield {"type": "token", "text": text}
        with db.session() as conn:
            db.add_message(conn, conversation_id, "user", question)
            db.add_message(conn, conversation_id, "assistant", text)
        return

    estratti, tagliate, raccolta = _norme_per_modello(sources, question)
    messages = [{"role": "system", "content": SYSTEM_NORMA}, *_history_messages(history), {
        "role": "user", "content": f"Articoli di legge:\n\n{sicurezza.recinta(estratti)}\n\nDomanda: {question}\n\n"
                                   f"{nota_sotto_domande(parti)}{sicurezza.PROMEMORIA}"}]
    yield {"type": "status", "text": "Generazione della risposta…"}
    yield from _stream_and_save(conversation_id, question, messages, sources, started, search_ms,
                                avvisi=lambda risposta: _avvisi_norme(risposta, tagliate, raccolta))


def unisci_fonti(intera, per_richiesta):
    """Integra gli articoli trovati per la domanda completa con il migliore di ciascuna richiesta, se assente.

    Evidenze sperimentali: la domanda intera trova quasi sempre già tutto ("decreto ingiuntivo": art. 641 c.p.c. risponde a entrambe
    le richieste), e gli altri articoli di una richiesta sono spesso fuori tema (art. 461 c.p.p.). Manca invece quando
    cita un articolo: "cosa prevede l'art. 1454 c.c. e quando si applica la clausola risolutiva espressa?" ha bisogno
    anche dell'art. 1456. Gli articoli vengono rinumerati."""
    def chiave(f):
        return f["atto_id"], f["sezione"], f["articolo"] or f["norma_id"]
    unite = list(intera)
    viste = {chiave(f) for f in unite}
    for elenco in per_richiesta:
        if elenco and chiave(elenco[0]) not in viste:
            unite.append(elenco[0])
            viste.add(chiave(elenco[0]))
    for n, fonte in enumerate(unite, start=1):
        fonte["n"] = n
    return unite


def cerca_norme(question, k, atti=None, contesto="", parti=()):
    """Recupera gli articoli pertinenti alla domanda e, se composta, a ciascuna richiesta.

    Ogni richiesta è cercata usando la domanda completa come contesto ("cosa succede se non la si propone?",
    da sola, non identifica l'argomento).
    """
    fonti = normativa.cerca(question, k=k, atti=atti, contesto=contesto)
    # Il glossario individua già gli articoli dell'argomento ("decreto ingiuntivo": 633 e 641 c.p.c.). Una richiesta
    # priva dell'argomento ("a quali condizioni?") recupererebbe solo articoli non pertinenti (art. 50 TUB,
    # art. 461 c.p.p.), che il modello finirebbe per includere nella risposta.
    dal_glossario = (not atti and not normativa.riferimenti(question) and not normativa.atti_nominati(question)
                     and normativa.glossario.articoli(question))
    if not parti or dal_glossario:
        return fonti
    return unisci_fonti(fonti, [normativa.cerca(p, k=k, atti=atti, contesto=f"{contesto} {question}".strip())
                                for p in parti])


def _norme_per_modello(sources, question):
    """Formatta gli articoli per il modello, indicando quelli troncati e quelli provenienti dalla raccolta generale."""
    # solo il primo articolo è incluso per esteso, gli altri in forma ridotta: 1.000 caratteri costano circa 12 s su CPU
    testi = [normativa.testo_per_modello(s, question, normativa.MASSIMO_PER_MODELLO if i == 0 else normativa.PARTE_MAX)
             for i, s in enumerate(sources)]
    # il titolo dell'atto chiarisce l'ambito di applicazione (es. "imputati minorenni"); superfluo per i codici
    estratti = "\n\n".join(
        f"[{s['n']}] {s['etichetta']}{'' if s['atto'] in normativa.PRIORITARI else ' (' + s['titolo_atto'][:100] + ')'}"
        f"{' – ' + s['rubrica'] if s['rubrica'] else ''}\n{t}" for s, t in zip(sources, testi))
    tagliate = [s for s, t in zip(sources, testi) if "[…]" in t]
    return estratti, tagliate, [s for s in sources if s.get("raccolta")]


def _avvisi_chat(risposta, testo_noto, tagliate, raccolta):
    """Calcola gli avvisi della chat libera, segnalando i contenuti non riscontrabili nei testi normativi forniti."""
    assenti = controlli.non_nel_testo(risposta, testo_noto)
    fuori = (f"\n\n⚠ Riferimenti o cifre non presenti negli articoli trovati: {', '.join(assenti)}. Verificali su fonti ufficiali."
             if assenti else "")
    return fuori + _avvisi_norme(risposta, tagliate, raccolta)


def chat(message, case_id, conversation_id=None):
    """Modalità Libera: muove dagli articoli dell'archivio normativo e può formulare ipotesi oltre i testi.

    Non accede ai documenti del fascicolo.
    """
    started = time.perf_counter()
    conversation_id, history = _open_conversation(case_id, "chat", conversation_id, message)
    yield {"type": "conversation", "id": conversation_id}
    if sicurezza.rileva(message):
        yield from _rifiuta(conversation_id, message)
        return
    previous = [m["content"] for m in history if m["role"] == "user"][-1:]
    yield {"type": "status", "text": "Ricerca nella normativa…"}
    parti = sotto_domande(message)
    sources = cerca_norme(message, k=config.TOP_K, contesto=" ".join(previous), parti=parti)
    search_ms = _ms(started)
    yield {"type": "sources", "sources": sources}
    estratti, tagliate, raccolta = _norme_per_modello(sources, message)
    corpo = (f"Articoli di legge:\n\n{sicurezza.recinta(estratti)}\n\nDomanda: {message}\n\n{nota_sotto_domande(parti)}"
             f"{sicurezza.PROMEMORIA}" if sources else f"{message}\n\n{nota_sotto_domande(parti)}".strip())
    messages = [{"role": "system", "content": SYSTEM_CHAT}, *_history_messages(history), {"role": "user", "content": corpo}]
    yield {"type": "status", "text": "Generazione della risposta…"}
    yield from _stream_and_save(conversation_id, message, messages, sources, started, search_ms,
                                avvisi=lambda risposta: _avvisi_chat(risposta, f"{estratti} {message}", tagliate, raccolta))
