"""Configurazione centralizzata dell'applicazione.

Ogni parametro ha un valore predefinito e può essere sovrascritto tramite la variabile d'ambiente
``LAW_<NOME>`` oppure, per una singola installazione, con una riga ``LAW_<NOME>=valore`` nel file
``.env`` collocato nella radice del progetto. Le variabili già definite nel sistema hanno la precedenza.
"""
import os
from pathlib import Path


def _carica_env(percorso):
    """Carica nell'ambiente le coppie ``NOME=valore`` del file ``.env``, se presente.

    Righe vuote e commenti (``#``) vengono ignorati; le variabili già impostate nel sistema non vengono sovrascritte.
    """
    if not percorso.is_file():
        return
    for riga in percorso.read_text(encoding="utf-8-sig").splitlines():
        riga = riga.strip()
        if not riga or riga.startswith("#") or "=" not in riga:
            continue
        nome, valore = (parte.strip() for parte in riga.split("=", 1))
        os.environ.setdefault(nome, valore.strip("\"'"))


_carica_env(Path(__file__).resolve().parent.parent / ".env")


def _env(name, default, cast=str):
    """Restituisce il valore di ``LAW_<name>`` convertito con ``cast``, oppure ``default`` se la variabile non è definita."""
    value = os.environ.get(f"LAW_{name}")
    return cast(value) if value is not None else default


# --- Percorsi ---
ROOT = Path(__file__).resolve().parent.parent
FRONTEND_DIR = ROOT / "frontend"
DATA_DIR = Path(_env("DATA_DIR", str(ROOT / "data")))
FILES_DIR = DATA_DIR / "documenti"
DB_PATH = DATA_DIR / "law_prog.db"

# --- Modelli locali (Ollama) ---
OLLAMA_HOST = _env("OLLAMA_HOST", "http://localhost:11434")
CHAT_MODEL = _env("CHAT_MODEL", "qwen3.5:4b")
EMBED_MODEL = _env("EMBED_MODEL", "bge-m3")

# Finestra di contesto in token. Valori maggiori ammettono prompt più lunghi a fronte di un maggiore uso di RAM.
# Deve restare costante tra le richieste: ogni variazione forza Ollama a ricaricare il modello (circa 6 s).
NUM_CTX = _env("NUM_CTX", 16384, int)
# Generazione deterministica: in ambito legale si privilegia l'aderenza alle fonti rispetto alla varietà.
TEMPERATURE = _env("TEMPERATURE", 0.0, float)   # 0 = a parità di domanda, stessa risposta
# Permanenza in memoria dei modelli dopo l'ultima richiesta (il predefinito di Ollama è 5 minuti).
KEEP_ALIVE = _env("KEEP_ALIVE", "60m")
# Thread di inferenza del modello di testo. Misure su Snapdragon X Plus (8 core): 4 thread = 15 token/s in
# lettura, 6 = 21, 8 = saturazione del sistema e calo a 7. Come NUM_CTX, ogni variazione ricarica il modello.
NUM_THREAD = _env("NUM_THREAD", 6, int)

# Limite di token generati: risposte in chat (concise) e testi lunghi (riassunti, bozze, analisi).
MAX_ANSWER_TOKENS = _env("MAX_ANSWER_TOKENS", 700, int)
MAX_LONG_TOKENS = _env("MAX_LONG_TOKENS", 2500, int)

# --- Ricerca semantica (RAG) ---
# Su CPU il modello elabora circa 21 token/s: ogni brano nel prompt aggiunge secondi di latenza, per questo
# si usano brani brevi e in numero ridotto (3, oppure 6 nella ricerca approfondita).
CHUNK_CHARS = _env("CHUNK_CHARS", 800, int)
CHUNK_OVERLAP = _env("CHUNK_OVERLAP", 150, int)
TOP_K = _env("TOP_K", 3, int)
TOP_K_DEEP = _env("TOP_K_DEEP", 6, int)
# Margine di pertinenza: i brani con somiglianza inferiore a quella del migliore di oltre questo valore sono esclusi.
SCORE_MARGIN = _env("SCORE_MARGIN", 0.15, float)

# --- Elaborazione dei documenti lunghi ---
# Soglia oltre la quale un documento viene riassunto per sezioni (map-reduce).
SECTION_CHARS = _env("SECTION_CHARS", 20000, int)
# Sezioni più brevi per l'estrazione: se una domanda dell'utente la interrompe, si ripete solo la sezione corrente.
EXTRACT_SECTION_CHARS = _env("EXTRACT_SECTION_CHARS", 6000, int)
# Lunghezza massima (circa 10 pagine) per l'estrazione automatica; oltre, l'estrazione è avviata dall'utente.
EXTRACT_AUTO_CHARS = _env("EXTRACT_AUTO_CHARS", 25000, int)

# --- Server HTTP ---
API_HOST = _env("API_HOST", "127.0.0.1")
API_PORT = _env("API_PORT", 8765, int)
