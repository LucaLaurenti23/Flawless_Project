"""Punto di ingresso dell'applicazione.

Avvia il server locale e, appena risponde, apre l'interfaccia nel browser. Il server resta attivo finché la
finestra del terminale è aperta (Ctrl+C per arrestarlo). L'interfaccia viene aperta a schermo intero in una
finestra di Chrome o Edge (F11 per uscire); impostando ``VERITAS_SCHERMO_INTERO=0`` si apre invece in una
normale scheda del browser.
"""
import os
import shutil
import subprocess
import threading
import time
import webbrowser
from pathlib import Path

import httpx
import uvicorn

from backend import config

URL = f"http://{config.API_HOST}:{config.API_PORT}"
# Profilo dedicato: garantisce un nuovo processo del browser, così la modalità a schermo intero è rispettata
# anche in presenza di altre finestre già aperte.
PROFILO_BROWSER = config.DATA_DIR / "profilo_browser"


def trova_browser():
    """Restituisce il percorso dell'eseguibile di Chrome o Edge, oppure ``None`` se nessuno dei due è installato."""
    candidati = []
    for base in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)"), os.environ.get("LOCALAPPDATA")):
        if base:
            candidati += [Path(base) / "Google/Chrome/Application/chrome.exe",
                          Path(base) / "Microsoft/Edge/Application/msedge.exe"]
    for percorso in candidati:
        if percorso.is_file():
            return str(percorso)
    for nome in ("chrome", "msedge", "google-chrome", "chromium"):
        trovato = shutil.which(nome)
        if trovato:
            return trovato
    return None


def apri_interfaccia():
    """Apre l'interfaccia a schermo intero; in assenza di Chrome o Edge ricorre al browser predefinito."""
    browser = trova_browser()
    if browser and os.environ.get("VERITAS_SCHERMO_INTERO", "1") != "0":
        try:
            subprocess.Popen([browser, f"--app={URL}", "--start-fullscreen", f"--user-data-dir={PROFILO_BROWSER}",
                              "--no-first-run", "--no-default-browser-check"])
            print("Interfaccia aperta a schermo intero: premi F11 per uscire dallo schermo intero.")
            return
        except OSError:
            pass
    webbrowser.open(URL)


def server_attivo():
    """Verifica se il server è già in ascolto e risponde correttamente."""
    try:
        return httpx.get(f"{URL}/api/status", timeout=10).is_success   # timeout generoso: la prima risposta può superare i 2 s
    except httpx.HTTPError:
        return False


def apri_quando_pronto():
    """Attende fino a un minuto che il server sia operativo, quindi apre il browser."""
    for _ in range(120):
        if server_attivo():
            apri_interfaccia()
            return
        time.sleep(0.5)


def main():
    """Avvia il server e apre il browser; se un'istanza è già attiva, si limita ad aprire l'interfaccia."""
    if server_attivo():
        print(f"Veritas AI è già in esecuzione: apro {URL}")
        apri_interfaccia()
        return
    print(f"Veritas AI · assistente legale locale\nInterfaccia: {URL}\nChiudi questa finestra (o Ctrl+C) per fermarlo.\n")
    threading.Thread(target=apri_quando_pronto, daemon=True).start()
    uvicorn.run("backend.main:app", host=config.API_HOST, port=config.API_PORT, log_level="warning")


if __name__ == "__main__":
    main()
