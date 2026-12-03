"""Controlli deterministici sul testo generato dal modello.

Le verifiche sono implementate in codice e non dipendono dal prompt: si applicano a ogni output,
indipendentemente da come il modello lo formula. Servono a individuare articoli, cifre e date che non
trovano riscontro nelle fonti fornite (possibili allucinazioni).
"""
import re

# Riferimento normativo ("art. 18", "artt. 2043", "articolo 2-bis"); il gruppo cattura il numero dell'articolo.
RE_ARTICOLO = re.compile(r"\bart(?:icol[oi]|t)?\.?\s*(\d+(?:-[a-z]+)?)", re.IGNORECASE)
# Valore numerico con eventuali separatori ("24.000", "3,5", "183/2010").
RE_NUMERO = re.compile(r"\d+(?:[.,/]\d+)*")
MESI = "gennaio febbraio marzo aprile maggio giugno luglio agosto settembre ottobre novembre dicembre".split()
# Destinatario di un atto: da "Diffida ad Alfa S.r.l. per..." si estrae "Alfa S.r.l." (iniziale maiuscola obbligatoria).
RE_DESTINATARIO = re.compile(
    r"\b(?i:diffid\w*|letter\w*|comunicazion\w*|sollecit\w*|messa in mora|destinatari\w*:?)\s+(?i:(?:ad?|al|alla|allo|nei confronti d\w+)\s+)?"
    r"((?:(?:Sig\.ra|Sig\.|Dott\.ssa|Dott\.|Avv\.|Spett\.le)\s+)?[A-Z][\w'&.-]*(?:\s+(?:[A-Z][\w'&.-]*))*)")


def _numeri(testo):
    """Restituisce l'insieme dei numeri presenti nel testo, normalizzati (senza separatore delle migliaia né ",00")."""
    return {re.sub(r"[.,]00$", "", n).replace(".", "") for n in RE_NUMERO.findall(testo)}


def non_nel_testo(uscita, fonte):
    """Elenca articoli, cifre e mesi presenti in ``uscita`` ma assenti dalla ``fonte``.

    I numeri di una sola cifra (commi, punti di elenco) sono esclusi per evitare falsi positivi.
    """
    articoli_fonte = {a.lower() for a in RE_ARTICOLO.findall(fonte)} | _numeri(fonte)
    articoli = [f"art. {a}" for a in dict.fromkeys(RE_ARTICOLO.findall(uscita)) if a.lower() not in articoli_fonte]
    senza_articoli = RE_ARTICOLO.sub(" ", uscita)
    numeri_fonte = _numeri(fonte)
    numeri = [n for n in dict.fromkeys(RE_NUMERO.findall(senza_articoli))
              if len(re.sub(r"\D", "", n)) >= 2 and re.sub(r"[.,]00$", "", n).replace(".", "") not in numeri_fonte]
    mesi = [m for m in MESI if re.search(rf"\b{m}\b", uscita, re.IGNORECASE) and not re.search(rf"\b{m}\b", fonte, re.IGNORECASE)]
    return articoli + numeri + mesi


def destinatario(istruzioni):
    """Restituisce il destinatario indicato nelle istruzioni ("Diffida ad Alfa S.r.l. per..."), o una stringa vuota."""
    m = RE_DESTINATARIO.search(istruzioni)
    return m.group(1).strip() if m else ""


def valore_supportato(valore, fonte, solo_cifre=False):
    """Indica se un valore compilato dal modello è supportato dalla fonte.

    Il valore è accettato solo se cifre, mesi e (salvo ``solo_cifre``) nomi propri compaiono nei dati forniti.
    """
    if not valore.strip():
        return True
    minuscola = fonte.lower()
    if any(n not in _numeri(fonte) for n in _numeri(valore)):
        return False
    if any(m in valore.lower() and m not in minuscola for m in MESI):
        return False
    if solo_cifre:
        return True
    nomi = re.findall(r"\b[A-ZÀ-Ý][\wà-ÿ']{2,}", valore)
    return all(n.lower() in minuscola for n in nomi)
