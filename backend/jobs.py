"""Coda di elaborazione in background.

Un unico worker esegue un compito alla volta, con priorità inferiore rispetto alle richieste interattive dell'utente:

1. estrazione dei dati chiave: automatica per i documenti brevi, su richiesta per quelli lunghi (priorità alta);
2. indicizzazione semantica della normativa, a lotti di articoli, finché restano articoli da elaborare.
"""
import logging
import queue
import threading
import time

from . import config, db, features, llm, normativa

log = logging.getLogger("law_prog")
_queue = queue.Queue()
SVEGLIA = object()   # sentinella che riattiva il worker (ad es. dopo un aggiornamento della normativa)


def _status(document_id, status, error=""):
    """Aggiorna lo stato dell'estrazione, solo se il documento esiste ancora (potrebbe essere stato eliminato)."""
    with db.session() as conn:
        if conn.execute("SELECT 1 FROM documents WHERE id = ?", (document_id,)).fetchone():
            db.save_extraction(conn, document_id, status, error=error)


def enqueue(document_id):
    """Accoda un documento per l'estrazione dei dati chiave."""
    _status(document_id, "in attesa")
    _queue.put(document_id)


def _breve(conn, document_id):
    """Indica se il documento rientra nella soglia ``EXTRACT_AUTO_CHARS`` per l'estrazione automatica."""
    trovato = conn.execute("SELECT chars FROM documents WHERE id = ?", (document_id,)).fetchone()
    return bool(trovato) and (trovato[0] or 0) <= config.EXTRACT_AUTO_CHARS


def automatica(document_id):
    """Avvia l'estrazione automatica dopo il caricamento, se il documento è breve.

    Restituisce ``True`` se il documento è stato accodato.
    """
    with db.session() as conn:
        breve = _breve(conn, document_id)
    if breve:
        enqueue(document_id)
    return breve


def sveglia():
    """Riattiva il worker, che altrimenti resterebbe bloccato in attesa di un documento."""
    _queue.put(SVEGLIA)


def _estrai(document_id):
    """Esegue l'estrazione di un documento; un eventuale errore viene registrato senza interrompere il worker."""
    try:
        _status(document_id, "in corso")
        with llm.background():   # priorità bassa: le richieste interattive hanno la precedenza
            for _ in features.extract(document_id):
                pass
    except Exception as exc:
        log.exception("Estrazione del documento %s non riuscita", document_id)
        try:
            _status(document_id, "errore", str(exc))
        except Exception:
            pass


def _indicizza_normativa():
    """Calcola gli embedding di un lotto di articoli; in caso di errore attende 60 secondi prima del nuovo tentativo."""
    try:
        with llm.background():
            normativa.indicizza_lotto()
    except Exception:
        log.exception("Indicizzazione della normativa non riuscita: riprovo tra un minuto")
        time.sleep(60)


def _worker():
    """Ciclo principale del worker: elabora i documenti in coda e, quando la coda è vuota, indicizza la normativa."""
    while True:
        # Se restano articoli da indicizzare, la lettura dalla coda non è bloccante.
        attesa = 0 if normativa.da_indicizzare() else None
        try:
            compito = _queue.get(timeout=attesa) if attesa is not None else _queue.get()
        except queue.Empty:
            _indicizza_normativa()
            continue
        if compito is not SVEGLIA:
            _estrai(compito)


def start():
    """Avvia il worker in un thread dedicato, dopo aver caricato i modelli in memoria.

    Le estrazioni interrotte dei documenti brevi vengono riaccodate; quelle dei documenti lunghi tornano allo
    stato "non eseguita", così che sia l'utente a decidere se ripeterle.
    """
    with db.session() as conn:
        rimaste = [r[0] for r in conn.execute(
            "SELECT document_id FROM extractions WHERE status IN ('in attesa', 'in corso') ORDER BY document_id")]
        pending = [d for d in rimaste if _breve(conn, d)]
        for document_id in rimaste:
            if document_id not in pending:
                db.save_extraction(conn, document_id, "non eseguita")

    def avvio():
        llm.warm_up()
        _worker()
    threading.Thread(target=avvio, daemon=True, name="background").start()
    for document_id in pending:
        enqueue(document_id)


def pending():
    """Restituisce il numero di documenti in attesa di estrazione (escluse le sentinelle)."""
    return sum(1 for x in list(_queue.queue) if x is not SVEGLIA)
