/* Wegbegleiter: Logik der Web-App.
 *
 * Was hier passiert:
 *  - Anmeldung über Supabase (nur von dir angelegte Konten).
 *  - "Gespräch beginnen": Eintrittskarte holen, mit LiveKit verbinden, Mikrofon an.
 *  - Vorname, Notfallkontakt und Notizen liegen NUR in diesem Browser (localStorage)
 *    und werden zu Beginn eines Gesprächs an den Wegbegleiter übergeben.
 *  - "Gespräch beenden": Der Wegbegleiter schreibt eine kurze Notiz, sie wird hier gespeichert.
 */
(function () {
  "use strict";

  var MAX_NOTIZEN = 20; // so viele hebt der Browser auf
  var NOTIZEN_FUER_BOT = 5; // so viele bekommt der Wegbegleiter zum Anknüpfen
  var WARTEN_AUF_BOT_MS = 45000;

  // ---------------------------------------------------------------- Helfer
  function $(id) { return document.getElementById(id); }

  function zeige(element, sichtbar) { element.hidden = !sichtbar; }

  var speicher = {
    lesen: function (schluessel, ersatz) {
      try {
        var roh = window.localStorage.getItem("wb." + schluessel);
        return roh === null ? ersatz : JSON.parse(roh);
      } catch (e) { return ersatz; }
    },
    schreiben: function (schluessel, wert) {
      try { window.localStorage.setItem("wb." + schluessel, JSON.stringify(wert)); return true; }
      catch (e) { return false; }
    },
    loeschen: function (schluessel) {
      try { window.localStorage.removeItem("wb." + schluessel); } catch (e) { /* egal */ }
    },
    allesLoeschen: function () {
      try {
        var weg = [];
        for (var i = 0; i < window.localStorage.length; i++) {
          var name = window.localStorage.key(i);
          if (name && name.indexOf("wb.") === 0) { weg.push(name); }
        }
        weg.forEach(function (name) { window.localStorage.removeItem(name); });
      } catch (e) { /* egal */ }
    }
  };

  var ANSICHTEN = ["laden", "einrichtung", "anmelden", "einwilligung", "start"];
  function ansicht(name) {
    ANSICHTEN.forEach(function (a) { zeige($("ansicht-" + a), a === name); });
    zeige($("kopf-aktionen"), name === "start" || name === "einwilligung");
    zeige($("knopf-einstellungen"), name === "start");
  }

  function meldung(element, text) {
    element.textContent = text || "";
    zeige(element, Boolean(text));
  }

  // ---------------------------------------------------------------- Einrichtung
  var config = window.WEGBEGLEITER || {};
  var eingerichtet = typeof config.supabaseUrl === "string" && typeof config.supabaseKey === "string" &&
    config.supabaseUrl.indexOf("DEIN-PROJEKT") === -1 && config.supabaseKey.indexOf("DEIN-") === -1;

  if (!eingerichtet || !window.supabase || !window.LivekitClient) {
    ansicht("einrichtung");
    return;
  }

  var sb = window.supabase.createClient(config.supabaseUrl, config.supabaseKey, {
    auth: { persistSession: true, autoRefreshToken: true, detectSessionInUrl: false }
  });
  var LK = window.LivekitClient;

  // ---------------------------------------------------------------- Anmeldung
  function nachAnmeldung() {
    if (speicher.lesen("einwilligung", null)) {
      ansicht("start");
      zeichneNotizen();
    } else {
      ansicht("einwilligung");
    }
  }

  $("formular-anmelden").addEventListener("submit", function (ereignis) {
    ereignis.preventDefault();
    var knopf = $("knopf-anmelden");
    meldung($("meldung-anmelden"), "");
    knopf.disabled = true;
    sb.auth.signInWithPassword({
      email: $("feld-email").value.trim(),
      password: $("feld-passwort").value
    }).then(function (ergebnis) {
      knopf.disabled = false;
      if (ergebnis.error) {
        meldung($("meldung-anmelden"), "Das hat nicht geklappt. Bitte prüfe E-Mail-Adresse und Passwort.");
        return;
      }
      $("feld-passwort").value = "";
      nachAnmeldung();
    }).catch(function () {
      knopf.disabled = false;
      meldung($("meldung-anmelden"), "Keine Verbindung. Bitte versuche es gleich noch einmal.");
    });
  });

  $("knopf-abmelden").addEventListener("click", function () {
    beendeVerbindung().then(function () { zeigeFazitNicht(); return sb.auth.signOut(); }).then(function () { ansicht("anmelden"); });
  });

  $("formular-einwilligung").addEventListener("submit", function (ereignis) {
    ereignis.preventDefault();
    speicher.schreiben("einwilligung", { am: new Date().toISOString(), version: 1 });
    ansicht("start");
    zeichneNotizen();
  });

  // ---------------------------------------------------------------- Einstellungen
  var dialog = $("dialog-einstellungen");

  $("knopf-einstellungen").addEventListener("click", function () {
    $("feld-vorname").value = speicher.lesen("vorname", "");
    $("feld-notfallkontakt").value = speicher.lesen("notfallkontakt", "");
    $("feld-merken").checked = speicher.lesen("merken", true);
    $("feld-neues-passwort").value = "";
    meldung($("meldung-passwort"), "");
    dialog.showModal();
  });

  $("formular-einstellungen").addEventListener("submit", function () {
    speicher.schreiben("vorname", $("feld-vorname").value.trim().slice(0, 40));
    speicher.schreiben("notfallkontakt", $("feld-notfallkontakt").value.trim().slice(0, 140));
    speicher.schreiben("merken", $("feld-merken").checked);
  });

  $("knopf-passwort").addEventListener("click", function () {
    var neu = $("feld-neues-passwort").value;
    var ziel = $("meldung-passwort");
    if (neu.length < 10) { meldung(ziel, "Bitte mindestens 10 Zeichen."); return; }
    sb.auth.updateUser({ password: neu }).then(function (ergebnis) {
      meldung(ziel, ergebnis.error ? "Das Passwort konnte nicht geändert werden." : "Passwort geändert.");
      if (!ergebnis.error) { $("feld-neues-passwort").value = ""; }
    });
  });

  $("knopf-zuruecksetzen").addEventListener("click", function () {
    if (!window.confirm("Wirklich Einwilligung, Notizen und Einstellungen in diesem Browser löschen und abmelden?")) { return; }
    dialog.close();
    beendeVerbindung().then(function () {
      speicher.allesLoeschen();
      zeigeFazitNicht();
      zeichneNotizen();
      return sb.auth.signOut();
    }).catch(function () { /* egal */ }).then(function () { ansicht("anmelden"); });
  });

  // ---------------------------------------------------------------- Notizen
  function ladeNotizen() {
    var liste = speicher.lesen("notizen", []);
    return Array.isArray(liste) ? liste.filter(function (n) { return n && typeof n.text === "string"; }) : [];
  }

  function datumText(iso) {
    try {
      return new Date(iso).toLocaleDateString("de-DE", { weekday: "short", day: "numeric", month: "long", year: "numeric" });
    } catch (e) { return ""; }
  }

  function zeichneNotizen() {
    var notizen = ladeNotizen();
    var liste = $("notiz-liste");
    liste.textContent = "";
    notizen.slice().reverse().forEach(function (notiz) {
      var zeile = document.createElement("li");
      var kopf = document.createElement("div");
      kopf.className = "notiz-kopf";
      var datum = document.createElement("span");
      datum.className = "notiz-datum";
      datum.textContent = datumText(notiz.am);
      var weg = document.createElement("button");
      weg.type = "button";
      weg.className = "knopf-text gefahr";
      weg.textContent = "Löschen";
      weg.addEventListener("click", function () {
        speicher.schreiben("notizen", ladeNotizen().filter(function (n) { return n.am !== notiz.am; }));
        zeichneNotizen();
      });
      kopf.appendChild(datum);
      kopf.appendChild(weg);
      var text = document.createElement("p");
      text.className = "notiz-text";
      text.textContent = notiz.text;
      zeile.appendChild(kopf);
      zeile.appendChild(text);
      liste.appendChild(zeile);
    });
    $("notizen-anzahl").textContent = notizen.length ? "(" + notizen.length + ")" : "";
    zeige($("notizen-leer"), notizen.length === 0);
    zeige($("knopf-exportieren"), notizen.length > 0);
    zeige($("knopf-alle-loeschen"), notizen.length > 0);
  }

  function speichereNotiz(text) {
    var notizen = ladeNotizen();
    notizen.push({ am: new Date().toISOString(), text: text });
    speicher.schreiben("notizen", notizen.slice(-MAX_NOTIZEN));
    zeichneNotizen();
  }

  $("knopf-alle-loeschen").addEventListener("click", function () {
    if (window.confirm("Wirklich alle Notizen auf diesem Gerät löschen?")) {
      speicher.loeschen("notizen");
      zeichneNotizen();
    }
  });

  $("knopf-exportieren").addEventListener("click", function () {
    var zeilen = ["Wegbegleiter: meine Notizen", ""];
    ladeNotizen().forEach(function (n) { zeilen.push(datumText(n.am), n.text, ""); });
    var datei = new Blob([zeilen.join("\r\n")], { type: "text/plain;charset=utf-8" });
    var link = document.createElement("a");
    link.href = URL.createObjectURL(datei);
    link.download = "wegbegleiter-notizen.txt";
    document.body.appendChild(link);
    link.click();
    link.remove();
    setTimeout(function () { URL.revokeObjectURL(link.href); }, 2000);
  });

  // ---------------------------------------------------------------- Gespräch
  var raum = null;
  var bot = null;
  var laeuft = false;
  var abgebrochen = false;
  var uhr = null;
  var startzeit = 0;

  var ZUSTAND_TEXT = {
    ruhe: "Bereit, wenn du es bist.",
    mikrofon: "Bitte erlaube den Zugriff auf dein Mikrofon.",
    verbinden: "Verbindung wird aufgebaut …",
    wecken: "Der Wegbegleiter kommt gleich. Das kann einen Moment dauern.",
    zuhoeren: "Ich höre dir zu.",
    nachdenken: "Einen Moment …",
    sprechen: "Der Wegbegleiter spricht.",
    notiz: "Das Gespräch wird beendet, dein Fazit wird geschrieben …"
  };
  var ZUSTAND_KREIS = { mikrofon: "verbinden", wecken: "verbinden", notiz: "nachdenken" };

  function zustand(name) {
    $("zustand").textContent = ZUSTAND_TEXT[name] || "";
    $("kreis").dataset.zustand = ZUSTAND_KREIS[name] || name;
  }

  function bedienung(imGespraech) {
    zeige($("knopf-abbrechen"), false);
    zeige($("knopf-beginnen"), !imGespraech);
    zeige($("knopf-beenden"), imGespraech);
    zeige($("knopf-stumm"), imGespraech);
    zeige($("dauer"), imGespraech);
    $("knopf-beginnen").disabled = false;
    $("knopf-beenden").disabled = false;
    $("knopf-stumm").setAttribute("aria-pressed", "false");
    $("knopf-stumm").textContent = "Mikrofon stumm";
  }

  function starteUhr() {
    startzeit = Date.now();
    $("dauer").textContent = "00:00";
    uhr = window.setInterval(function () {
      var sek = Math.floor((Date.now() - startzeit) / 1000);
      var m = String(Math.floor(sek / 60)).padStart(2, "0");
      var s = String(sek % 60).padStart(2, "0");
      $("dauer").textContent = m + ":" + s;
    }, 1000);
  }

  function stoppeUhr() {
    if (uhr) { window.clearInterval(uhr); uhr = null; }
  }

  function findeBot(r) {
    var gefunden = null;
    r.remoteParticipants.forEach(function (teilnehmer) {
      if (teilnehmer.isAgent) { gefunden = teilnehmer; }
    });
    return gefunden;
  }

  function warteAufBot(r) {
    return new Promise(function (erledigt) {
      var schon = findeBot(r);
      if (schon) { erledigt(schon); return; }
      var zeit = window.setTimeout(function () { r.off(LK.RoomEvent.ParticipantConnected, pruefe); erledigt(null); }, WARTEN_AUF_BOT_MS);
      function pruefe(teilnehmer) {
        if (teilnehmer.isAgent) {
          window.clearTimeout(zeit);
          r.off(LK.RoomEvent.ParticipantConnected, pruefe);
          erledigt(teilnehmer);
        }
      }
      r.on(LK.RoomEvent.ParticipantConnected, pruefe);
    });
  }

  // Übergibt Vorname, Notfallkontakt und die letzten Notizen. Ein paar Versuche,
  // falls der Wegbegleiter gerade erst den Raum betreten hat.
  function uebergibDaten(r, teilnehmer, versuch) {
    var daten = {
      vorname: speicher.lesen("vorname", ""),
      notfallkontakt: speicher.lesen("notfallkontakt", ""),
      notizen: speicher.lesen("merken", true)
        ? ladeNotizen().slice(-NOTIZEN_FUER_BOT).map(function (n) { return n.text; })
        : []
    };
    return r.localParticipant.performRpc({
      destinationIdentity: teilnehmer.identity,
      method: "sitzung_vorbereiten",
      payload: JSON.stringify(daten),
      responseTimeout: 8000
    }).catch(function () {
      if (versuch >= 4) { return null; }
      return new Promise(function (weiter) { window.setTimeout(weiter, 300); })
        .then(function () { return uebergibDaten(r, teilnehmer, versuch + 1); });
    });
  }

  function botZustand(wert) {
    if (!laeuft) { return; }
    if (wert === "speaking") { zustand("sprechen"); }
    else if (wert === "thinking") { zustand("nachdenken"); }
    else if (wert === "listening" || wert === "idle") { zustand("zuhoeren"); }
  }

  function beendeVerbindung() {
    var r = raum;
    raum = null; bot = null; laeuft = false;
    stoppeUhr();
    $("ton").textContent = "";
    bedienung(false);
    zustand("ruhe");
    return r ? r.disconnect().catch(function () { /* egal */ }) : Promise.resolve();
  }

  function fehler(text) {
    return beendeVerbindung().then(function () { meldung($("meldung-start"), text); });
  }

  // Zeigt nach dem Gespräch ein kurzes Fazit. Gespeichert wird es nur, wenn "Notizen merken" an ist.
  function zeigeFazit(notiz, gespeichert, krise, fehlgeschlagen) {
    var hinweis = "";
    if (notiz) {
      $("fazit-text").textContent = notiz;
      hinweis = gespeichert
        ? "Gespeichert unter „Meine Notizen“, nur in diesem Browser."
        : "Nicht gespeichert, weil „Notizen merken“ ausgeschaltet ist.";
    } else if (fehlgeschlagen) {
      $("fazit-text").textContent = "Das Fazit konnte gerade nicht erstellt werden.";
    } else {
      $("fazit-text").textContent = "Für ein Fazit war das Gespräch zu kurz.";
    }
    $("fazit-hinweis").textContent = hinweis;
    zeige($("fazit-hinweis"), Boolean(hinweis));
    zeige($("fazit-krise"), Boolean(krise));
    zeige($("bereich-fazit"), true);
  }

  function zeigeFazitNicht() {
    zeige($("bereich-fazit"), false);
    $("fazit-text").textContent = "";
  }

  $("knopf-fazit-schliessen").addEventListener("click", zeigeFazitNicht);

  function beginne() {
    zeigeFazitNicht();
    meldung($("meldung-start"), "");
    zeige($("knopf-beginnen"), false);
    zeige($("knopf-abbrechen"), true);
    abgebrochen = false;
    zustand("mikrofon");

    // 1) Mikrofon zuerst, damit keine Gesprächszeit beim Erlauben verstreicht.
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      fehler("Dieser Browser unterstützt kein Mikrofon. Bitte nimm einen aktuellen Browser.");
      return;
    }
    navigator.mediaDevices.getUserMedia({ audio: true }).then(function (strom) {
      strom.getTracks().forEach(function (spur) { spur.stop(); });
      if (abgebrochen) { return null; }
      zustand("verbinden");
      // 2) Eintrittskarte holen (prüft, ob du angemeldet bist).
      return sb.functions.invoke("token", { body: {} });
    }).then(function (ergebnis) {
      if (!ergebnis || abgebrochen) { return null; }
      if (ergebnis.error || !ergebnis.data || !ergebnis.data.participantToken) {
        throw new Error("token");
      }
      // 3) Verbinden.
      var r = new LK.Room({
        adaptiveStream: false,
        dynacast: false,
        audioCaptureDefaults: { echoCancellation: true, noiseSuppression: true, autoGainControl: true }
      });
      raum = r;

      r.on(LK.RoomEvent.TrackSubscribed, function (spur) {
        if (spur.kind === "audio") { $("ton").appendChild(spur.attach()); }
      });
      r.on(LK.RoomEvent.TrackUnsubscribed, function (spur) {
        spur.detach().forEach(function (element) { element.remove(); });
      });
      r.on(LK.RoomEvent.ParticipantAttributesChanged, function (geaendert, teilnehmer) {
        if (teilnehmer.isAgent && geaendert["lk.agent.state"]) { botZustand(geaendert["lk.agent.state"]); }
      });
      r.on(LK.RoomEvent.ParticipantDisconnected, function (teilnehmer) {
        if (laeuft && teilnehmer.isAgent) {
          fehler("Die Verbindung zum Wegbegleiter ist abgebrochen. Du kannst ein neues Gespräch beginnen.");
        }
      });
      r.on(LK.RoomEvent.Disconnected, function () {
        if (raum === r) { beendeVerbindung(); }
      });

      return r.connect(ergebnis.data.serverUrl, ergebnis.data.participantToken).then(function () {
        zustand("wecken");
        r.startAudio().catch(function () { /* wird beim nächsten Klick nachgeholt */ });
        return Promise.all([warteAufBot(r), r.localParticipant.setMicrophoneEnabled(true)]);
      }).then(function (teile) {
        if (raum !== r) { return null; }
        var teilnehmer = teile[0];
        if (!teilnehmer) { throw new Error("bot"); }
        bot = teilnehmer;
        return uebergibDaten(r, teilnehmer, 1);
      }).then(function () {
        if (raum !== r) { return; }
        laeuft = true;
        bedienung(true);
        starteUhr();
        botZustand((bot && bot.attributes && bot.attributes["lk.agent.state"]) || "listening");
      });
    }).catch(function (grund) {
      if (abgebrochen) { return; }
      var name = grund && (grund.name || grund.message);
      if (name === "NotAllowedError" || name === "SecurityError") {
        fehler("Ohne Mikrofon geht es nicht. Bitte erlaube den Zugriff in deinem Browser und versuche es noch einmal.");
      } else if (name === "NotFoundError") {
        fehler("Es wurde kein Mikrofon gefunden.");
      } else if (name === "token") {
        fehler("Du bist nicht mehr angemeldet oder der Dienst ist nicht erreichbar. Bitte melde dich neu an.");
      } else if (name === "bot") {
        fehler("Der Wegbegleiter ist gerade nicht erreichbar. Bitte versuche es in ein paar Minuten noch einmal.");
      } else {
        fehler("Die Verbindung hat nicht geklappt. Bitte versuche es noch einmal.");
      }
    });
  }

  function beende() {
    var r = raum;
    var teilnehmer = bot;
    if (!r) { return; }
    $("knopf-beenden").disabled = true;
    zeige($("knopf-stumm"), false);
    laeuft = false;
    zustand("notiz");
    r.localParticipant.setMicrophoneEnabled(false).catch(function () { /* egal */ });

    var merken = speicher.lesen("merken", true);
    var anfrage = teilnehmer
      ? r.localParticipant.performRpc({
          destinationIdentity: teilnehmer.identity,
          method: "gespraech_beenden",
          payload: JSON.stringify({ notiz_erstellen: true }),
          responseTimeout: 25000
        })
      : Promise.reject(new Error("kein Bot"));

    var fazit = { notiz: "", krise: false, fehlgeschlagen: false };
    anfrage.then(function (antwort) {
      try {
        var daten = JSON.parse(antwort);
        fazit.notiz = (daten.notiz || "").trim();
        fazit.krise = Boolean(daten.krise);
      } catch (e) { fazit.fehlgeschlagen = true; }
      if (fazit.notiz && merken) { speichereNotiz(fazit.notiz); }
    }).catch(function () {
      fazit.fehlgeschlagen = true; /* Ohne Fazit beenden ist in Ordnung. */
    }).then(function () {
      var ende = raum === r ? beendeVerbindung() : Promise.resolve();
      return ende.then(function () {
        zeigeFazit(fazit.notiz, Boolean(fazit.notiz && merken), fazit.krise, fazit.fehlgeschlagen);
      });
    });
  }

  $("knopf-beginnen").addEventListener("click", beginne);
  $("knopf-abbrechen").addEventListener("click", function () {
    abgebrochen = true;
    beendeVerbindung();
  });
  $("knopf-beenden").addEventListener("click", beende);

  $("knopf-stumm").addEventListener("click", function () {
    if (!raum) { return; }
    var stumm = this.getAttribute("aria-pressed") !== "true";
    this.setAttribute("aria-pressed", String(stumm));
    this.textContent = stumm ? "Mikrofon ist stumm" : "Mikrofon stumm";
    raum.localParticipant.setMicrophoneEnabled(!stumm).catch(function () { /* egal */ });
  });

  window.addEventListener("pagehide", function () {
    if (raum) { raum.disconnect(); }
  });

  // ---------------------------------------------------------------- Start
  sb.auth.getSession().then(function (ergebnis) {
    if (ergebnis.data && ergebnis.data.session) { nachAnmeldung(); } else { ansicht("anmelden"); }
  }).catch(function () { ansicht("anmelden"); });

  sb.auth.onAuthStateChange(function (ereignis) {
    if (ereignis === "SIGNED_OUT") { ansicht("anmelden"); }
  });
})();
