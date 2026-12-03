"""Test della selezione dei brani: i documenti quasi identici non devono monopolizzare il contesto."""
import unittest

import numpy as np

from backend import rag


def vettore(*valori):
    v = np.array(valori, dtype=np.float32)
    return v / np.linalg.norm(v)


class SceltaBrani(unittest.TestCase):
    def setUp(self):
        # 0 e 1: la stessa clausola nel contratto e nella bozza, con un importo diverso. 2: copia identica di 0.
        # 3 e 4: brani di altri documenti, meno simili alla domanda.
        self.matrix = np.stack([vettore(1, 0, 0), vettore(1, 0.05, 0), vettore(1, 0, 0.001),
                                vettore(0.8, 0.6, 0), vettore(0.7, 0, 0.7)])
        self.testi = ["Il canone è di euro 2.500 al mese.", "Il canone è di euro 2.800 al mese.",
                      "Il canone è di euro 2.500 al mese.", "Il conduttore offre 2.500 euro subito.",
                      "Il foro competente è Milano."]
        self.scores = self.matrix @ vettore(1, 0.02, 0)

    def test_i_doppioni_non_tolgono_posto_agli_altri_documenti(self):
        scelti = rag.scegli_brani(self.scores, self.matrix, self.testi, k=3, margine=1.0)
        self.assertIn(3, scelti)
        self.assertIn(4, scelti)

    def test_la_versione_diversa_resta_accanto_e_la_copia_identica_si_scarta(self):
        scelti = rag.scegli_brani(self.scores, self.matrix, self.testi, k=3, margine=1.0)
        self.assertIn(0, scelti)
        self.assertIn(1, scelti)
        self.assertNotIn(2, scelti)
        self.assertEqual(abs(scelti.index(0) - scelti.index(1)), 1)

    def test_senza_doppioni_resta_come_prima(self):
        matrix = np.stack([vettore(1, 0, 0), vettore(0.8, 0.6, 0), vettore(0.7, 0, 0.7), vettore(0, 1, 0)])
        scores = matrix @ vettore(1, 0, 0)
        attesi = [int(i) for i in np.argsort(-scores)[:3]]
        self.assertEqual([int(i) for i in rag.scegli_brani(scores, matrix, ["a", "b", "c", "d"], k=3, margine=1.0)], attesi)

    def test_il_margine_esclude_i_brani_poco_pertinenti(self):
        scelti = rag.scegli_brani(self.scores, self.matrix, self.testi, k=3, margine=0.2)
        self.assertNotIn(4, scelti)


if __name__ == "__main__":
    unittest.main()
