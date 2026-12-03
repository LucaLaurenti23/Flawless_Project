"""Test delle domande composte: ogni richiesta deve essere riconosciuta, recuperata e sottoposta al modello."""
import unittest

from backend import rag


class SottoDomande(unittest.TestCase):
    def test_domande_composte(self):
        for domanda, attese in [
            ("Perché il conduttore non ha pagato e cosa propone?", ["Perché il conduttore non ha pagato?", "Cosa propone?"]),
            ("Entro quanti giorni si può fare opposizione a un decreto ingiuntivo e cosa succede se non la si propone?",
             ["Entro quanti giorni si può fare opposizione a un decreto ingiuntivo?", "Cosa succede se non la si propone?"]),
            ("Qual è il canone mensile e entro che giorno va pagato?", ["Qual è il canone mensile?", "Entro che giorno va pagato?"]),
            ("Quanto è disposto a pagare subito il conduttore e a quale condizione?",
             ["Quanto è disposto a pagare subito il conduttore?", "A quale condizione?"]),
            ("Cosa dice l'art. 2043 c.c.? E quali sono i presupposti?", ["Cosa dice l'art. 2043 c.c.?", "Quali sono i presupposti?"]),
            ("Chi è il locatore; quando scade il contratto?", ["Chi è il locatore?", "Quando scade il contratto?"]),
        ]:
            with self.subTest(domanda=domanda):
                self.assertEqual(rag.sotto_domande(domanda), attese)

    def test_domande_semplici_restano_intere(self):
        for domanda in ["Quando scade il contratto di locazione?", "Qual è la differenza tra il contratto e la bozza?",
                        "Chi deve pagare le riparazioni per le infiltrazioni dalla copertura condominiale?",
                        "Il locatore e il conduttore chi sono?", "Cosa succede se il conduttore non paga e il locatore non ripara?",
                        "Cosa prevede l'art. 1454 c.c.?", "Rossi e Bianchi"]:
            with self.subTest(domanda=domanda):
                self.assertEqual(rag.sotto_domande(domanda), [])

    def test_nota_per_il_modello(self):
        self.assertEqual(rag.nota_sotto_domande([]), "")
        nota = rag.nota_sotto_domande(["Perché il conduttore non ha pagato?", "Cosa propone?"])
        self.assertIn("2 richieste", nota)
        self.assertIn("1) Perché il conduttore non ha pagato?\n2) Cosa propone?", nota)


def fonte(atto, articolo):
    return {"atto_id": atto, "sezione": "", "articolo": articolo, "norma_id": hash((atto, articolo)), "n": 0}


class UnisciFonti(unittest.TestCase):
    def test_aggiunge_il_migliore_della_richiesta_se_manca(self):
        unite = rag.unisci_fonti([fonte(1, "1454")], [[fonte(1, "1454")], [fonte(1, "1456"), fonte(1, "973")]])
        self.assertEqual([f["articolo"] for f in unite], ["1454", "1456"])
        self.assertEqual([f["n"] for f in unite], [1, 2])

    def test_nessuna_aggiunta_se_la_domanda_intera_lo_ha_gia(self):
        intera = [fonte(2, "641"), fonte(2, "645"), fonte(3, "461")]
        unite = rag.unisci_fonti(intera, [[fonte(2, "641"), fonte(2, "645")], [fonte(3, "461"), fonte(2, "668")]])
        self.assertEqual([f["articolo"] for f in unite], ["641", "645", "461"])

    def test_stesso_numero_in_atti_diversi_non_e_un_doppione(self):
        unite = rag.unisci_fonti([fonte(1, "18")], [[fonte(2, "18")]])
        self.assertEqual(len(unite), 2)


class CercaNorme(unittest.TestCase):
    def cerca(self, domanda, k=None, atti=None, contesto=""):
        self.chiamate.append(domanda)
        return [fonte(9, "50")] if domanda == "A quali condizioni?" else [fonte(2, "633"), fonte(2, "641")]

    def setUp(self):
        from unittest import mock
        self.chiamate = []
        patch = mock.patch.object(rag.normativa, "cerca", side_effect=self.cerca)
        patch.start()
        self.addCleanup(patch.stop)

    def test_con_il_glossario_le_richieste_non_aggiungono_articoli(self):
        # "a quali condizioni?" da sola porterebbe l'art. 50 TUB, fuori tema
        domanda = "Chi può chiedere un decreto ingiuntivo e a quali condizioni?"
        fonti = rag.cerca_norme(domanda, 3, parti=rag.sotto_domande(domanda))
        self.assertEqual([f["articolo"] for f in fonti], ["633", "641"])
        self.assertEqual(self.chiamate, [domanda])

    def test_senza_glossario_le_richieste_si_cercano(self):
        domanda = "Qual è il compenso e a quali condizioni?"
        rag.cerca_norme(domanda, 3, parti=rag.sotto_domande(domanda))
        self.assertEqual(len(self.chiamate), 3)


if __name__ == "__main__":
    unittest.main()
