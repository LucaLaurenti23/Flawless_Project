"""Riconoscimento del testo (OCR) nelle pagine scansionate dei PDF.

Il file originale non viene mai modificato: il testo riconosciuto è salvato in un file adiacente
(``<file>.ocr.json``), così l'OCR viene eseguito una sola volta e il risultato è riutilizzato nelle letture
successive. I PDF che contengono già un livello di testo non vengono elaborati.
"""
import json
import logging
from pathlib import Path

import pymupdf

from . import config

log = logging.getLogger("law_prog")

CARTELLA_LINGUE = config.ROOT / "tessdata"
LINGUA = "ita"
MIN_CARATTERI = 50   # pagina con immagine e meno caratteri di questa soglia: trattata come scansione
RESA_DPI = 300       # risoluzione raccomandata per Tesseract; le scansioni a bassa risoluzione vengono ricampionate
MARCATORE = "riconosciuto con OCR"   # inserito nell'avviso del documento, consente di identificarlo in seguito


def disponibile():
    """Verifica la presenza del modello linguistico italiano di Tesseract."""
    return (CARTELLA_LINGUE / f"{LINGUA}.traineddata").exists()


def _file_testi(path):
    """Restituisce il percorso del file che contiene il testo riconosciuto di un documento."""
    return Path(f"{path}.ocr.json")


def _da_riconoscere(pdf):
    """Restituisce gli indici delle pagine che contengono immagini ma un testo inferiore a ``MIN_CARATTERI``."""
    return [i for i, pagina in enumerate(pdf) if len(pagina.get_text().strip()) < MIN_CARATTERI and pagina.get_images()]


def _riconosci_pagina(pagina):
    """Esegue l'OCR su una pagina e ne restituisce i blocchi di testo, in ordine di lettura."""
    # Rendering obbligatoriamente in RGB: in scala di grigi la libreria restituisce una pagina vuota senza segnalare errori.
    immagine = pagina.get_pixmap(dpi=RESA_DPI, colorspace=pymupdf.csRGB, alpha=False)
    with pymupdf.open("pdf", immagine.pdfocr_tobytes(language=LINGUA, tessdata=str(CARTELLA_LINGUE))) as risultato:
        return [b[4] for b in risultato[0].get_text("blocks", sort=True) if b[6] == 0 and b[4].strip()]


def riconosci(path):
    """Esegue l'OCR sulle pagine scansionate, emettendo eventi di avanzamento.

    Generatore: il valore di ritorno è il numero di pagine riconosciute. Un errore su una singola pagina non
    interrompe il caricamento; la pagina resta semplicemente priva di testo.
    """
    if not disponibile():
        log.warning("OCR non disponibile: manca %s.traineddata in %s", LINGUA, CARTELLA_LINGUE)
        return 0
    testi = {}
    with pymupdf.open(path) as pdf:
        indici = _da_riconoscere(pdf)
        for fatte, indice in enumerate(indici, start=1):
            yield {"type": "status", "text": f"Riconoscimento del testo (OCR): pagina {fatte} di {len(indici)}…"}
            try:
                blocchi = _riconosci_pagina(pdf[indice])
            except Exception:
                log.exception("OCR non riuscito a pagina %s di %s", indice + 1, path)
                continue
            if blocchi:
                testi[indice + 1] = blocchi
    if testi:
        _file_testi(path).write_text(json.dumps(testi, ensure_ascii=False), encoding="utf-8")
    return len(testi)


def testi(path):
    """Restituisce il testo riconosciuto come ``{numero di pagina: [blocchi]}``; dizionario vuoto se l'OCR non è stato eseguito."""
    file = _file_testi(path)
    if not file.exists():
        return {}
    return {int(pagina): blocchi for pagina, blocchi in json.loads(file.read_text(encoding="utf-8")).items()}


def elimina(path):
    """Elimina il file con il testo riconosciuto, se presente."""
    _file_testi(path).unlink(missing_ok=True)


def avviso(pagine):
    """Compone l'avviso da mostrare per un documento il cui testo è stato ottenuto, in parte, tramite OCR."""
    return (f"Testo {MARCATORE} ({pagine} pagine scansionate): cifre, date e nomi possono contenere errori di lettura. "
            "Controllali sull'atto.")
