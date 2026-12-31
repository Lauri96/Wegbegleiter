# Wegbegleiter

Eine KI-gestützte Gesprächsbegleitung per Sprache, als MVP. Sie hört zu, hilft beim Sortieren von Gedanken und bei kleinen Schritten im Alltag.

**Wichtig:** Wegbegleiter ist kein Medizinprodukt, keine Psychotherapie und keine Notfallhilfe. Bei akuter Gefahr: Notruf 112. TelefonSeelsorge: 0800 111 0 111 (kostenlos, rund um die Uhr).

## Aufbau

| Ordner | Inhalt |
|---|---|
| `agent/` | Voice-Bot (LiveKit Agents): Gesprächsleitfaden, Krisenerkennung, Tests, Testgespräche |
| `supabase/functions/token/` | Prüft die Anmeldung und stellt die Eintrittskarte fürs Gespräch aus |
| `web/` | Web-App für den Browser |
| `.github/workflows/` | Automatik: Tests, Bot veröffentlichen, Testgespräche, Web-App veröffentlichen |

Die vollständige Anleitung steht in [ANLEITUNG.md](ANLEITUNG.md).

## Sicherheit

- Vor jeder Antwort des Sprachmodells prüft eine fest programmierte Schicht (`agent/src/krise.py`) die Äußerung auf Krisensignale. Bei eindeutigen Aussagen spricht der Bot einen festen Text mit Notrufnummern.
- Es gibt keine Tonaufnahme und kein Transkript. „Mein Weg“ (Fazits, Schritte, Befinden, Kraftquellen, Therapiethemen) liegt nur im Browser der Person, je Konto getrennt.
- Kein echter Mensch spricht mit dem Bot, bevor alle Testgespräche (`agent/scenarios.yaml`) bestehen und eine psychotherapeutische Fachperson den Leitfaden gelesen hat.
