// Hilfsnummern für die Ansicht "Hilfe". Stehen hier und nicht im Programm, damit sie
// sich leicht prüfen und ändern lassen.
//
// Zuletzt abgeglichen am 31.12.2026 über Auszüge der offiziellen Seiten
// (telefonseelsorge.de, 116117.de, hilfetelefon.de). Bitte vor dem ersten echten
// Gespräch und danach regelmäßig an den Seiten selbst prüfen und das Datum anpassen.
// Der gesprochene Krisentext des Bots nennt dieselben Nummern (agent/src/leitfaden.py).
// Eine bundesweite Krisennummer 113 gibt es Ende 2026 nicht.
window.WB_HILFE = {
  geprueft: "2026-12-31",
  nummern: [
    { name: "Notruf", anzeige: "112", tel: "112", zeiten: "rund um die Uhr", hinweis: "bei akuter Gefahr für dich oder andere" },
    { name: "TelefonSeelsorge", anzeige: "0800 111 0 111", tel: "08001110111", zeiten: "rund um die Uhr, kostenlos", hinweis: "zum Reden, auch anonym" },
    { name: "TelefonSeelsorge, zweite Nummer", anzeige: "0800 111 0 222", tel: "08001110222", zeiten: "rund um die Uhr, kostenlos", hinweis: "" },
    { name: "Ärztlicher Bereitschaftsdienst", anzeige: "116 117", tel: "116117", zeiten: "rund um die Uhr", hinweis: "nicht bei Lebensgefahr, dann 112" },
    { name: "Hilfetelefon Gewalt gegen Frauen", anzeige: "116 016", tel: "116016", zeiten: "rund um die Uhr, kostenlos", hinweis: "" }
  ]
};
