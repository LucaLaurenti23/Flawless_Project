"""Test dello scadenzario: deduplicazione delle date nello stesso documento ed esclusione delle date generiche."""
import unittest

from backend import elements


def voce(valore, dettaglio, documento, verificato=True):
    return {"valore": valore, "dettaglio": dettaglio, "pagina": "", "verificato": verificato,
            "data_iso": elements.parse_date(valore), "document_id": documento, "filename": f"doc{documento}"}


class Scadenzario(unittest.TestCase):
    def test_stesso_giorno_nello_stesso_documento_una_volta_sola(self):
        voci = elements.scadenzario({
            "scadenze": [voce("11 dicembre 2026", "comunicazione adesione", 7)],
            "date": [voce("11 dicembre 2026", "scadenza per l'adesione", 7), voce("18 dicembre 2026", "primo incontro", 7)]})
        self.assertEqual([(v["data_iso"], v["tipo"]) for v in voci], [("2026-12-11", "Scadenza"), ("2026-12-18", "Data")])

    def test_stesso_giorno_in_documenti_diversi_una_riga_con_tutte_le_fonti(self):
        voci = elements.scadenzario({"scadenze": [], "date": [voce("24 novembre 2026", "redazione dell'atto", 5),
                                                              voce("24 novembre 2026", "deposito istanza", 7)]})
        self.assertEqual(len(voci), 1)
        self.assertEqual([(f["document_id"], f["dettaglio"]) for f in voci[0]["fonti"]],
                         [(5, "redazione dell'atto"), (7, "deposito istanza")])

    def test_la_riga_prende_la_scadenza_e_la_voce_verificata(self):
        voci = elements.scadenzario({
            "scadenze": [voce("14/01/2027", "udienza di convalida", 9, verificato=False)],
            "date": [voce("14 gennaio 2027", "udienza", 3), voce("14 gennaio 2027", "rinvio", 1, verificato=False)]})
        self.assertEqual(len(voci), 1)
        self.assertEqual((voci[0]["tipo"], voci[0]["document_id"]), ("Scadenza", 9))
        self.assertTrue(voci[0]["verificato"])   # almeno un documento riporta la data alla lettera
        self.assertEqual([f["document_id"] for f in voci[0]["fonti"]], [9, 3, 1])

    def test_termini_senza_data_restano_uno_per_documento(self):
        voci = elements.scadenzario({"scadenze": [voce("entro il giorno 5 di ogni mese", "canone", 1),
                                                  voce("entro il giorno 5 di ogni mese", "canone", 4)], "date": []})
        self.assertEqual(len(voci), 2)

    def test_preferisce_la_voce_verificata(self):
        voci = elements.scadenzario({"scadenze": [voce("15/12/2026", "notifica", 6, verificato=False),
                                                  voce("15 dicembre 2026", "notifica del ricorso", 6)], "date": []})
        self.assertEqual(len(voci), 1)
        self.assertTrue(voci[0]["verificato"])

    def test_senza_giorno_restano_solo_i_termini(self):
        voci = elements.scadenzario({
            "scadenze": [voce("entro e non oltre quindici giorni dal ricevimento", "pagamento", 2)],
            "date": [voce("settembre 2026", "mese di morosità", 5)]})
        self.assertEqual([v["valore"] for v in voci], ["entro e non oltre quindici giorni dal ricevimento"])

    def test_ordine_per_data_e_termini_senza_data_in_fondo(self):
        voci = elements.scadenzario({
            "scadenze": [voce("entro il giorno 5 di ogni mese", "canone", 1), voce("14 gennaio 2027", "udienza", 5)],
            "date": [voce("18 dicembre 2026", "mediazione", 7)]})
        self.assertEqual([v["data_iso"] for v in voci], ["2026-12-18", "2027-01-14", None])


if __name__ == "__main__":
    unittest.main()
