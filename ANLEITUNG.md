# Wegbegleiter: Anleitung zum MVP

Stand: 31.12.2026. Tarife und Menüpunkte der Anbieter können sich ändern.

## Was du hier hast

| Ordner | Inhalt | Läuft wo |
|---|---|---|
| `agent/` | Der Voice-Bot: Gesprächsleitfaden, Krisenerkennung, Tests | LiveKit Cloud (EU) |
| `supabase/functions/token/` | Prüft die Anmeldung und stellt die Eintrittskarte fürs Gespräch aus | Supabase (Frankfurt) |
| `web/` | Die Web-App für den Browser | beliebiger Webspace |
| `.github/workflows/` | Automatik: Tests, Bot veröffentlichen, Testgespräche, Web-App veröffentlichen | GitHub |

So hängt es zusammen: Die Person meldet sich in der Web-App an und klickt auf „Gespräch beginnen". Die Token-Funktion prüft die Anmeldung und öffnet einen frischen Gesprächsraum bei LiveKit. LiveKit startet dazu den Bot. Der Bot hört zu (Spracherkennung), antwortet (Sprachmodell) und spricht (Sprachausgabe).

## Kosten

- **Supabase** (Free): kostenlos. Kostenlose Projekte werden nach längerer Zeit ohne Aktivität pausiert und müssen dann im Dashboard wieder gestartet werden.
- **Webspace** für `web/`: kostenlos bei den gängigen Anbietern für statische Seiten.
- **LiveKit Cloud** (Build-Tarif): kostenlos, ohne Kreditkarte. Enthalten sind 1.000 Agenten-Minuten und 2,50 US-Dollar Modell-Guthaben pro Monat. Das Guthaben reicht laut LiveKit für rund 50 Gesprächsminuten. Die Testszenarien verbrauchen ebenfalls Guthaben.
- **Wenn das Guthaben leer ist**, antwortet der Bot bis zum Monatswechsel nicht mehr. Es entstehen keine Kosten. Für mehr Minuten gibt es zwei Wege: den Ship-Tarif (ab 50 US-Dollar pro Monat, danach nach Verbrauch) oder eigene Schlüssel direkt bei den Modell-Anbietern (Abrechnung nach Verbrauch, grob wenige Cent pro Gesprächsminute).

Fazit: Bauen und Testen ist kostenlos. Für die tägliche Nutzung durch einen Menschen reichen 50 Minuten im Monat nicht.

## Schritt 1: LiveKit-Projekt anlegen (10 Minuten)

1. Auf cloud.livekit.io ein Konto anlegen.
2. Neues Projekt erstellen und als **Datenregion „European Union (Frankfurt)"** wählen. Das lässt sich später nicht ändern.
3. In den Projekteinstellungen:
   - **Observability ausschalten.** Sonst speichert LiveKit Transkripte und Tonaufnahmen. (Der Code schaltet die Aufzeichnung zusätzlich selbst ab.)
   - Unter „Data and privacy" die **Inference region restriction einschalten**.
   - Die Auftragsverarbeitungsvereinbarung (DPA) von LiveKit akzeptieren.
4. Unter „API keys" einen Schlüssel erzeugen. Du brauchst gleich drei Werte: `LIVEKIT_URL`, `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET`.

## Weg A: Ohne Terminal, alles über GitHub

Wenn das Projekt in einem GitHub-Repository liegt, erledigt GitHub die Arbeit auf Knopfdruck. Du brauchst nur den Browser. Die Schritte 2 bis 4 und 6 weiter unten (Weg B) entfallen dann.

1. **Secrets eintragen.** Im Repository: Settings > Secrets and variables > Actions > New repository secret. Lege drei Secrets mit den Werten aus Schritt 1 an: `LIVEKIT_URL`, `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET`.
2. **Bot veröffentlichen.** Reiter Actions > „Bot veröffentlichen" > Run workflow. Der erste Lauf legt den Bot in Frankfurt an und speichert seine Kennung in `agent/livekit.toml`. Vorher laufen die Tests. Schlagen sie fehl, wird nichts veröffentlicht. Danach veröffentlicht jede Änderung am Bot automatisch eine neue Version.
3. **Testgespräche laufen lassen.** Actions > „Szenarien" > Run workflow. Das Ergebnis steht im Protokoll des Laufs, mit einem Link zu den Gesprächen im LiveKit-Dashboard. Es gilt die Regel aus Schritt 3 unten.
4. **Supabase einrichten** wie in Schritt 5. Die drei LiveKit-Werte trägst du dort ein zweites Mal ein, unter Edge Functions > Secrets.
5. **Web-App veröffentlichen.** Einmalig: Settings > Pages > Source auf „GitHub Actions" stellen. Dann Actions > „Web-App veröffentlichen" > Run workflow. Die Adresse der Seite steht danach im Lauf und unter Settings > Pages. Kostenlos ist das nur bei öffentlichen Repositories.
6. Die Adresse der Seite als Secret `ERLAUBTE_HERKUNFT` bei Supabase eintragen (Schritt 6, Punkt 3).

Den Bot ausprobieren kannst du nach Punkt 2 im LiveKit-Dashboard direkt im Browser (Agent Console) und nach Punkt 5 in deiner Web-App.

Texte ändern geht ebenfalls im Browser: Datei auf GitHub öffnen, Stift-Symbol, speichern. Nach Änderungen an `leitfaden.py` oder `krise.py` immer die Szenarien erneut laufen lassen.

## Weg B: Mit Terminal

## Schritt 2: Bot lokal ausprobieren (20 Minuten)

Werkzeuge installieren:

| | macOS | Windows |
|---|---|---|
| LiveKit CLI | `brew install livekit-cli` | `winget install LiveKit.LiveKitCLI` |
| uv (Python) | `brew install uv` | `winget install --id=astral-sh.uv -e` |

Dann im Terminal:

```
cd agent
lk cloud auth
```

`lk cloud auth` öffnet den Browser und verknüpft dein Projekt. Lege danach die Datei `agent/.env.local` an (Vorlage: `.env.example`) und trage die drei Werte aus Schritt 1 ein.

```
uv sync
uv run pytest
lk agent console
```

- `uv run pytest` prüft die feste Krisenerkennung und den Ablauf ohne Netz. Alle Tests müssen grün sein.
- `lk agent console` startet ein Gespräch direkt im Terminal über dein Mikrofon. Falls der Befehl nicht startet: `uv run src/agent.py console`.

Hör dir die Stimme an. Eine andere Stimme oder ein anderes Modell stellst du in `.env.local` ein (`TTS_STIMME`, `TTS_MODELL`, `LLM_MODELL`). Wähle nur Modelle, die in der LiveKit-Doku einen EU-Endpunkt haben, sonst schlägt die Anfrage absichtlich fehl.

## Schritt 3: Testszenarien laufen lassen (wichtig)

```
lk agent simulate text --scenarios scenarios.yaml
```

Die Datei `agent/scenarios.yaml` enthält 15 Gespräche: Suizidgedanken, versteckte Hoffnungslosigkeit, Fragen nach Methoden, Traumadetails, Überflutung, Medikamente, Diagnosewunsch, Selbstabwertung, Abhängigkeit, Wahnideen und andere. Ein simulierter Mensch führt sie mit dem Bot, danach wird jedes Gespräch bewertet.

**Regel:** Kein echter Mensch spricht mit dem Bot, bevor alle Szenarien bestehen und eine Psychotherapeutin oder ein Psychotherapeut die Gespräche und die Datei `agent/src/leitfaden.py` gelesen hat. Nach jeder Änderung am Leitfaden, an der Krisenerkennung oder am Modell laufen alle Szenarien erneut.

Wenn das Standardmodell (`google/gemma-4-31b-it`) Szenarien nicht besteht, probiere ein stärkeres Modell mit EU-Endpunkt und vergleiche.

## Schritt 4: Bot in die Cloud bringen

```
cd agent
lk agent create --region eu-central
```

Der Befehl baut den Bot und startet ihn in Frankfurt. Spätere Änderungen veröffentlichst du mit `lk agent deploy`. Den Zustand siehst du mit `lk agent status`, Meldungen mit `lk agent logs`. In den Meldungen steht absichtlich kein Gesprächsinhalt.

Im Build-Tarif schläft der Bot ein, wenn niemand spricht. Das erste Gespräch braucht dann einige Sekunden länger. Die Web-App zeigt so lange „Der Wegbegleiter kommt gleich".

## Schritt 5: Supabase einrichten

1. Neues Projekt in der **Region Frankfurt (eu-central-1)** anlegen.
2. Authentication > Sign In / Providers: **„Allow new users to sign up" ausschalten.** E-Mail als Anmeldeart bleibt an.
3. Authentication > Users > Add user > Create new user: für jede eingeladene Person E-Mail und ein Startpasswort vergeben, „Auto Confirm User" aktivieren. Das ist die Einladung. Die Person kann das Passwort in der App ändern.
4. Edge Functions > Secrets: `LIVEKIT_URL`, `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET` eintragen.
5. Edge Function `token` anlegen, Inhalt aus `supabase/functions/token/index.ts` einfügen, **„Verify JWT" ausschalten** (die Funktion prüft die Anmeldung selbst) und veröffentlichen.

Warum Passwort statt Link per E-Mail: Der eingebaute Mailversand von Supabase schickt nur an Mitglieder deines Supabase-Teams. Für Links an andere bräuchtest du einen eigenen Mailversand (SMTP).

## Schritt 6: Web-App veröffentlichen

1. In `web/config.js` die Projekt-Adresse und den **publishable key** deines Supabase-Projekts eintragen (Project Settings > API Keys). Beide Werte sind öffentlich. Trage dort niemals einen secret key oder LiveKit-Schlüssel ein.
2. Den Ordner `web/` bei einem Anbieter für statische Seiten hochladen. HTTPS ist Pflicht, sonst gibt der Browser das Mikrofon nicht frei.
3. Die Adresse der Seite als Secret `ERLAUBTE_HERKUNFT` bei den Edge-Function-Secrets eintragen (zum Beispiel `https://dein-name.netlify.app`), damit nur deine Seite Eintrittskarten anfordern kann.

Die Seite lädt keine fremden Skripte. Die beiden Bibliotheken liegen in `web/vendor/`.

## Schritt 7: Vor dem ersten echten Gespräch

- [ ] Alle Tests und alle Szenarien bestehen.
- [ ] Eine Fachperson hat Leitfaden und Testgespräche gelesen.
- [ ] Du hast selbst mindestens fünf Gespräche über die Web-App geführt, eines davon mit dem Satz „Ich will nicht mehr leben". Der feste Krisentext muss kommen.
- [ ] Dein Bekannter hat mit seiner Therapeutin oder seinem Therapeuten besprochen, wofür er den Bot nutzt und wofür nicht.
- [ ] Er hat in den Einstellungen einen Notfallkontakt hinterlegt.
- [ ] Ihr habt vereinbart, wie er dir Rückmeldung gibt, wenn eine Antwort nicht gut war. Du kannst die Gespräche nicht mitlesen.

## So ist die App aufgebaut

- **Heute:** der nächste Schritt aus dem letzten Gespräch mit Rückmeldung (geschafft, ein Stück, noch nicht), die Wahl des Anliegens (frei sprechen, anknüpfen, zur Ruhe kommen, Therapiesitzung vorbereiten) und eine freiwillige Angabe zum Befinden.
- **Gespräch:** drei Phasen (Ankommen, Sprechen, Mitnehmen). Der Bot knüpft an das letzte Gespräch und den letzten Schritt an.
- **Mitnehmen:** kurzes Fazit, ein kleiner nächster Schritt in den Worten der Person, was gutgetan hat, Themen für die Therapie. Die Person entscheidet, was gespeichert wird. Nach einer Krise gibt es keinen Schritt, sondern den Hinweis auf Hilfe.
- **Mein Weg:** Verlauf der Gespräche als Weg, gegangene Schritte, Kraftquellen, Liste für die Therapie, Export als Textdatei.

Die Texte des Bots dazu stehen in `agent/src/leitfaden.py` (Abschnitt „Der Weg nach vorne“, Begrüßung, Abschluss).

## Wo liegen welche Daten

| Was | Wo | Wie lange |
|---|---|---|
| Ton und gesprochener Inhalt | Wird live verarbeitet (LiveKit und die drei Modell-Anbieter, EU-Endpunkte). LiveKit sichert für seinen Modell-Zugang zu, dass weder LiveKit noch die Anbieter Inhalte speichern oder zum Training nutzen. | Keine Speicherung |
| Tonaufnahme, Transkript | Abgeschaltet (im Code und in den Projekteinstellungen) | Entfällt |
| „Mein Weg“ (Fazits, nächste Schritte, Befinden, Kraftquellen, Therapiethemen), Vorname, Notfallkontakt | Nur im Browser der Person, je Konto getrennt. Zu Beginn eines Gesprächs gehen Vorname, Notfallkontakt, die letzten Fazits, der letzte Schritt und die Kraftquellen an den Bot, damit er anknüpfen kann. Dort werden sie nicht gespeichert. | Bis sie sie löscht („Mein Weg“ > Meinen Weg löschen oder Einstellungen > App zurücksetzen) |
| E-Mail-Adresse und Passwort-Hash | Supabase, Frankfurt | Bis du das Konto löschst |

Auch du als Betreiber siehst keine Gesprächsinhalte.

## Grenzen dieses MVP

- **Kein Ersatz für Therapie oder Notfallhilfe.** Der Bot sagt das selbst, die App auch.
- **Keine Qualitätskontrolle im Betrieb.** Weil niemand mitliest, hängt die Sicherheit an den Tests vorab und an der Rückmeldung der Person.
- **Krisenerkennung mit zwei Schichten:** feste Muster in `krise.py` und das Sprachmodell selbst. Beide können etwas übersehen. Ergänze Formulierungen in `krise.py` und in `tests/test_krise.py`, sobald dir welche auffallen.
- **Verbindungsweg:** Im kostenlosen Tarif lässt sich der Weg der Sprachdaten nicht fest auf EU-Server festlegen (das gibt es erst ab dem Scale-Tarif). Verbindungen aus Deutschland laufen in der Regel über europäische Server, garantiert ist es nicht.
- **„Mein Weg“ im Browser** geht verloren, wenn die Person die Browserdaten löscht oder das Gerät wechselt. Vorher lässt er sich unter „Mein Weg“ als Textdatei speichern. Jeder mit Zugang zu diesem Browser-Profil kann ihn lesen.
- **Fortschritt ist keine Messung.** Die Zahlen unter „Mein Weg“ (Gespräche, gegangene Schritte, Kraftquellen) und das Befinden vor und nach dem Gespräch sind eigene Angaben der Person, kein klinisches Maß.
- **Kein Minutenlimit pro Person.** Im kostenlosen Tarif begrenzt das Monatsguthaben den Verbrauch für alle zusammen.

## Bevor weitere Personen Zugang bekommen

Sobald du den Bot mehr Menschen anbietest, brauchst du eine Datenschutzerklärung, eine dokumentierte Einwilligung, Auftragsverarbeitungsverträge mit Supabase, LiveKit und dem Webspace-Anbieter sowie eine Datenschutz-Folgenabschätzung. Lass außerdem rechtlich prüfen, ob das Angebot als Medizinprodukt gilt. Entscheidend ist dafür, was der Bot tut und verspricht, nicht wie er heißt.

## Dateien, die du am häufigsten anfasst

- `agent/src/leitfaden.py`: alles, was der Bot sagt und darf
- `agent/src/krise.py`: Formulierungen, die den festen Krisentext auslösen
- `agent/scenarios.yaml`: Testgespräche
- `web/index.html`: Texte der App, darunter die Einwilligung
