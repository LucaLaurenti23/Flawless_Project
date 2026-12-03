"""Test della normalizzazione dei numeri di articolo, nei file ufficiali e nelle citazioni delle domande.

I casi di prova sono tratti da testi reali di Normattiva.
"""
import unittest

from backend import normativa as N


class NumeroArticolo(unittest.TestCase):
    def verifica(self, casi):
        for testo, atteso in casi:
            with self.subTest(testo=testo):
                self.assertEqual(N.numero_articolo(testo), atteso)

    def test_semplici_e_suffissi_comuni(self):
        self.verifica([("Art. 1.", "1"), ("1385", "1385"), ("Art. 2-bis.", "2-bis"), ("270 bis", "270-bis"),
                       ("2409 septiesdecies", "2409-septiesdecies"), ("Articolo 4", "4")])

    def test_sotto_numeri(self):
        # Articoli distinti inseriti dalle riforme: non devono confondersi con l'articolo principale.
        self.verifica([("416 bis.1", "416-bis.1"), ("473 bis.12", "473-bis.12"), ("2506.1", "2506.1"),
                       ("25-octies.1", "25-octies.1"), ("1-bis.1", "1-bis.1"), ("35.2", "35.2"), ("314/2", "314/2"),
                       ("Art. 416 bis.1.", "416-bis.1")])

    def test_suffissi_oltre_il_diciottesimo(self):
        self.verifica([("2409 noviesdecies", "2409-noviesdecies"), ("2545 quindecies", "2545-quindecies"),
                       ("2545 sexdecies", "2545-sexdecies"), ("2-sex-decies", "2-sexdecies"),
                       ("237-duodevicies", "237-duodevicies"), ("237-undevicies", "237-undevicies"),
                       ("70-unvicies", "70-unvicies"), ("70-duovicies", "70-duovicies"), ("237-vicies", "237-vicies"),
                       ("69-vicies-semel", "69-viciessemel"), ("237-viciessemel", "237-viciessemel"),
                       ("67-viciesbis", "67-viciesbis"), ("79-noviesdecies.1", "79-noviesdecies.1"),
                       ("Art. 135-septies-decies.", "135-septiesdecies"), ("Art. 135-vicies-quater.", "135-viciesquater"),
                       ("Art. 79-bis-decies.", "79-bisdecies")])

    def test_suffisso_dopo_il_sotto_numero(self):
        self.verifica([("Art. 60-bis.4-bis.", "60-bis.4-bis"), ("Art. 190.1-bis.", "190.1-bis"), ("Art. 60-bis.4.", "60-bis.4")])

    def test_numeri_che_non_sono_sotto_numeri(self):
        # Un anno o un comma dopo il numero non fanno parte dell'articolo.
        self.verifica([("81/2008", "81"), ("Art. 18. 2", "18"), ("2043.", "2043")])

    def test_numeri_tutti_diversi_nello_stesso_codice(self):
        numeri = [N.numero_articolo(x) for x in ("416 bis", "416 bis.1", "473 bis", "473 bis.1", "473 bis.12", "2409",
                                                 "2409 noviesdecies", "2506", "2506.1", "314", "314/2")]
        self.assertEqual(len(numeri), len(set(numeri)))


class CitazioniNelleDomande(unittest.TestCase):
    def citato(self, domanda):
        m = N.RE_ARTICOLO.search(domanda)
        return N.numero_articolo(m.group(1)) if m else None

    def test_citazioni(self):
        for domanda, atteso in [("Cosa dice l'art. 416-bis.1 c.p.?", "416-bis.1"),
                                ("art. 473-bis.12 c.p.c.", "473-bis.12"),
                                ("articolo 2409-noviesdecies c.c.", "2409-noviesdecies"),
                                ("art. 25-octies.1 D.Lgs. 231/2001", "25-octies.1"),
                                ("art. 2506.1 c.c.", "2506.1"),
                                ("art. 69-vicies semel TUB", "69-viciessemel"),
                                ("art. 18 L. 300/1970", "18"), ("art. 2043.", "2043"), ("art. 2-bis", "2-bis")]:
            with self.subTest(domanda=domanda):
                self.assertEqual(self.citato(domanda), atteso)


class LetturaAkomaNtoso(unittest.TestCase):
    def test_articoli_in_allegato_con_sotto_numero(self):
        akn = """<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0"><act><body>
            <article><num>Art. 1.</num><content><p>Approvazione.</p></content></article></body>
            <attachments>
              <attachment><doc name="CODICE PENALE-art. 416 bis"><mainBody><p> Art. 416 bis. (Associazioni di tipo mafioso). Chiunque fa parte...</p></mainBody></doc></attachment>
              <attachment><doc name="CODICE PENALE-art. 416 bis.1"><mainBody><p> Art. 416 bis.1. (Circostanze aggravanti e attenuanti). Per i delitti...</p></mainBody></doc></attachment>
            </attachments></act></akomaNtoso>"""
        unita = {u[1]: u for u in N.leggi_akn(akn.encode()) if u[0] == ""}
        self.assertEqual(set(unita), {"416-bis", "416-bis.1"})
        self.assertEqual(unita["416-bis.1"][2], "Circostanze aggravanti e attenuanti")
        self.assertTrue(unita["416-bis.1"][3].startswith("Per i delitti"))

    def leggi(self, allegati, articoli='<article><num>Art. 1.</num><content><p>Approvazione.</p></content></article>'):
        akn = (f'<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0"><act><body>{articoli}</body>'
               f'<attachments>{"".join(f"<attachment>{a}</attachment>" for a in allegati)}</attachments></act></akomaNtoso>')
        return {u[1]: u for u in N.leggi_akn(akn.encode()) if u[1]}

    def doc(self, numero, corpo):
        return f'<doc name="CODICE PENALE-art. {numero}"><mainBody><p>{corpo}</p></mainBody></doc>'

    def test_rubrica_senza_parentesi_su_una_riga(self):
        corpo = (" Art. 416-bis. \n \n Associazioni di tipo mafioso anche straniere \n \n "
                 "Chiunque fa parte di un'associazione di tipo mafioso e' punito con la reclusione. ")
        unita = self.leggi([self.doc("416 bis", corpo)] + [self.doc(n, f" Art. {n}. \n \n Rubrica {n} \n \n Testo.")
                                                            for n in range(2, 6)])
        self.assertEqual(unita["416-bis"][2], "Associazioni di tipo mafioso anche straniere")
        self.assertTrue(unita["416-bis"][3].startswith("Chiunque fa parte"))

    def test_rubrica_tra_doppie_parentesi(self):
        corpo = " Art. 2409-decies. \n \n (( (Azione sociale di responsabilita'). )). \n \n ((L'azione sociale puo' essere proposta.)) "
        self.assertEqual(self.leggi([self.doc("2409 decies", corpo)])["2409-decies"][2], "Azione sociale di responsabilita'")

    def test_frase_breve_non_e_una_rubrica(self):
        # Atto senza rubriche (come le disp. att. c.c.): la prima frase resta nel testo.
        unita = self.leggi([self.doc(n, f" Art. {n}. \n \n Presso la cancelleria e' tenuto il registro {n}. \n \n Altro comma.")
                            for n in range(1, 6)])
        self.assertEqual(unita["3"][2], "")
        self.assertTrue(unita["3"][3].startswith("Presso la cancelleria"))

    def test_rubrica_nel_primo_paragrafo_e_articolo_vuoto(self):
        articoli = ('<article><num>Art. 25-octies.1.</num><heading/><paragraph><content><p>(Delitti in materia di '
                    'strumenti di pagamento).</p></content></paragraph><paragraph><num>1.</num>\n<content><p>In relazione '
                    'ai delitti si applica la sanzione.</p></content></paragraph></article>'
                    '<article><num>Art. 11.</num><heading> null</heading></article>')
        akn = (f'<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0"><act><body>{articoli}</body>'
               f'</act></akomaNtoso>')
        unita = {u[1]: u for u in N.leggi_akn(akn.encode())}
        self.assertEqual(unita["25-octies.1"][2], "Delitti in materia di strumenti di pagamento")
        self.assertTrue(unita["25-octies.1"][3].startswith("1. In relazione"))
        self.assertEqual(unita["11"][2], "")
        self.assertEqual(unita["11"][3], N.TESTO_MANCANTE)

    def test_collegamento_a_normattiva(self):
        self.assertTrue(N.url_atto("urn:nir:stato:regio.decreto:1930-10-19;1398", "416-bis.1").endswith("~art416bis1"))


class Divisione(unittest.TestCase):
    def test_non_spezza_dopo_le_abbreviazioni(self):
        riga = ("Il D.L. 12 giugno 2026, n. 100, ha disposto (con l'art. 32, comma 3) la proroga. " * 30).strip()
        for parte in N.dividi(riga):
            for frase in parte.split("\n"):
                self.assertTrue(frase.endswith("la proroga."), frase[-40:])

    def test_le_parti_restano_sotto_il_massimo(self):
        # Un comma lunghissimo fatto di frasi normali va diviso in frasi: nessuna parte oltre il massimo.
        riga = " ".join(["Il giudice ordina la reintegrazione del lavoratore nel posto di lavoro."] * 120)
        parti = N.dividi(riga)
        self.assertGreater(len(parti), 1)
        self.assertTrue(all(len(p) <= N.PARTE_MAX for p in parti), [len(p) for p in parti])

    def test_tabella_di_soli_rinvii(self):
        # Tabella di corrispondenza: ogni punto è quello di "n.", ma le parti devono restare sotto il massimo.
        riga = " ".join(["Articolo 15 bis, comma 1, della legge n. 217/1990, come modificata dalla legge n. 134/2001"] * 200)
        self.assertTrue(all(len(p) <= N.PARTE_MAX for p in N.dividi(riga)))

    def test_nessun_frammento_finale(self):
        testo = "\n".join(["Comma lungo " + "parola " * 200 + "."] * 2 + ["Negli altri casi si procede d'ufficio."])
        parti = N.dividi(testo)
        self.assertGreater(len(parti), 1)
        self.assertTrue(all(len(p) >= N.PARTE_MIN for p in parti))
        self.assertTrue(parti[-1].endswith("si procede d'ufficio."))


if __name__ == "__main__":
    unittest.main()
