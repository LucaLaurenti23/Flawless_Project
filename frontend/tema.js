// Gestione del tema chiaro (carta) / scuro (grigio scuro e bianco panna).
// Caricato in <head>, prima del rendering, per evitare il flash del tema errato. La preferenza è persistita in
// localStorage e condivisa da tutte le pagine della stessa origine (scheda, strumenti, scadenze).
(function () {
  const CHIAVE = 'law-tema';
  const radice = document.documentElement;
  const imposta = (tema) => { if (tema === 'scuro') radice.dataset.tema = 'scuro'; else delete radice.dataset.tema; };
  try {
    const salvato = localStorage.getItem(CHIAVE);
    if (salvato) imposta(salvato);
  } catch (e) { /* storage non disponibile: si applica il tema chiaro predefinito */ }

  document.addEventListener('DOMContentLoaded', () => {
    const pulsante = document.getElementById('tema');
    if (!pulsante) return;
    pulsante.addEventListener('click', () => {
      const nuovo = radice.dataset.tema === 'scuro' ? 'chiaro' : 'scuro';
      imposta(nuovo);
      try { localStorage.setItem(CHIAVE, nuovo); } catch (e) { /* storage non disponibile: preferenza limitata alla pagina corrente */ }
    });
  });
  // sincronizzazione con le modifiche al tema effettuate in altre schede
  window.addEventListener('storage', (e) => { if (e.key === CHIAVE) imposta(e.newValue); });
})();
