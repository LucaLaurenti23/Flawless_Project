"""Suite di test automatici.

I test operano su un archivio temporaneo isolato: l'archivio reale in ``data/`` non viene mai modificato.
La cartella temporanea è configurata qui, prima che qualunque test importi ``backend.config``.
"""
import atexit
import os
import shutil
import tempfile

_CARTELLA = tempfile.mkdtemp(prefix="flawless_test_")
os.environ["LAW_DATA_DIR"] = _CARTELLA
atexit.register(shutil.rmtree, _CARTELLA, ignore_errors=True)
