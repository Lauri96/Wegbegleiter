/* Wegbegleiter: Logik der Web-App.
 *
 * Aufbau
 *  - Heute:      Rückblick auf den letzten Schritt, Anliegen wählen, Gespräch beginnen.
 *  - Gespräch:   Verbindung zum Wegbegleiter (LiveKit), Mikrofon, Zustand.
 *  - Mitnehmen:  Fazit, nächster kleiner Schritt, Kraftquellen, Themen für die Therapie.
 *  - Mein Weg:   alle Gespräche als Pfad, Kennzahlen, Kraftquellen, Therapiethemen.
 *
 * Daten
 *  - Alles Persönliche liegt NUR in diesem Browser (localStorage), getrennt je Konto.
 *  - Zu Beginn eines Gesprächs wird der Stand an den Wegbegleiter übergeben, dort aber nicht gespeichert.
 */
(function () {
  "use strict";

  var FAZITS_FUER_BOT = 5;
  var KRAFTQUELLEN_FUER_BOT = 8;
  var MAX_EINTRAEGE = 200;
  var WARTEN_AUF_BOT_MS = 45000;

  var ANLIEGEN = {
    frei: "Frei gesprochen",
    anknuepfen: "Angeknüpft",
    ruhe: "Zur Ruhe gekommen",
    therapie: "Therapie vorbereitet"
  };
  var ANLIEGEN_HEUTE = {
    frei: "Heute: was dich gerade beschäftigt",
    anknuepfen: "Heute: da weitermachen, wo du zuletzt warst",
    ruhe: "Heute: erst einmal zur Ruhe kommen",
    therapie: "Heute: deine Therapiesitzung vorbereiten"
  };
  var STATUS = {
    offen: "offen",
    erledigt: "geschafft",
    teilweise: "ein Stück geschafft",
    nicht: "noch nicht geschafft",
    losgelassen: "losgelassen"
  };
  var BEFINDEN = { 1: "sehr schlecht", 2: "schlecht", 3: "geht so", 4: "gut", 5: "sehr gut" };

  // ---------------------------------------------------------------- Helfer
  function $(id) { return document.getElementById(id); }
  function zeige(element, sichtbar) { element.hidden = !sichtbar; }
  function meldung(element, text) { element.textContent = text || ""; zeige(element, Boolean(text)); }

  function el(tag, klasse, text) {
    var e = document.createElement(tag);
    if (klasse) { e.className = klasse; }
    if (text !== undefined && text !== null) { e.textContent = text; }
    return e;
  }

  function kurz(text, max) {
    return typeof text === "string" ? text.replace(/\s+/g, " ").trim().slice(0, max) : "";
  }

  function datum(iso, mitJahr) {
    try {
      var optionen = { day: "numeric", month: "long" };
      if (mitJahr) { optionen.year = "numeric"; }
      return new Date(iso).toLocaleDateString("de-DE", optionen);
    } catch (e) { return ""; }
  }

  function neueId() {
    return Date.now().toString(36) + Math.random().toString(36).slice(2, 8);
  }

  var toastZeit = null;
  function toast(text) {
    var t = $("toast");
    t.textContent = text;
    zeige(t, true);
    window.clearTimeout(toastZeit);
    toastZeit = window.setTimeout(function () { zeige(t, false); }, 3500);
  }

  // ---------------------------------------------------------------- Speicher (je Konto getrennt)
  var praefix = "wb.";
  var speicher = {
    fuerNutzer: function (uid) { praefix = "wb." + (uid || "lokal") + "."; },
    lesen: function (schluessel, ersatz) {
      try {
        var roh = window.localStorage.getItem(praefix + schluessel);
        return roh === null ? ersatz : JSON.parse(roh);
      } catch (e) { return ersatz; }
    },
    schreiben: function (schluessel, wert) {
      try { window.localStorage.setItem(praefix + schluessel, JSON.stringify(wert)); return true; }
      catch (e) { return false; }
    },
    loeschen: function (schluessel) {
      try { window.localStorage.removeItem(praefix + schluessel); } catch (e) { /* egal */ }
    },
    allesLoeschen: function () {
      try {
        var weg = [];
        for (var i = 0; i < window.localStorage.length; i++) {
          var name = window.localStorage.key(i);
          if (name && name.indexOf(praefix) === 0) { weg.push(name); }
        }
        weg.forEach(function (name) { window.localStorage.removeItem(name); });
      } catch (e) { /* egal */ }
    },
    // Frühere Version: Daten lagen ohne Kontotrennung unter "wb.<name>". Einmalig übernehmen.
    uebernehmeAlt: function () {
      try {
        var ls = window.localStorage;
        if (ls.getItem(praefix + "einwilligung") !== null || ls.getItem("wb.einwilligung") === null) { return; }
        var lies = function (name, ersatz) {
          try { var r = ls.getItem("wb." + name); return r === null ? ersatz : JSON.parse(r); } catch (e) { return ersatz; }
        };
        speicher.schreiben("einwilligung", lies("einwilligung", null));
        speicher.schreiben("profil", {
          vorname: lies("vorname", ""),
          notfallkontakt: lies("notfallkontakt", ""),
          merken: lies("merken", true),
          befinden: true
        });
        var alt = lies("notizen", []);
        if (Array.isArray(alt)) {
          speicher.schreiben("weg", alt.filter(function (n) { return n && typeof n.text === "string"; }).map(function (n) {
            return { id: neueId(), am: n.am, anliegen: "frei", dauer: null, fazit: n.text, schritt: null, vorher: null, nachher: null, krise: false };
          }));
        }
        ["einwilligung", "vorname", "notfallkontakt", "merken", "notizen"].forEach(function (name) { ls.removeItem("wb." + name); });
      } catch (e) { /* egal */ }
    }
  };

  function profil() {
    var p = speicher.lesen("profil", {}) || {};
    return {
      vorname: kurz(p.vorname, 40),
      notfallkontakt: kurz(p.notfallkontakt, 140),
      merken: p.merken !== false,
      befinden: p.befinden !== false,
      // bis zu drei eigene Sätze für die Hilfe-Ansicht
      strategien: (Array.isArray(p.strategien) ? p.strategien : []).map(function (t) { return kurz(t, 80); }).filter(Boolean).slice(0, 3)
    };
  }

  function weg() {
    var liste = speicher.lesen("weg", []);
    return Array.isArray(liste) ? liste.filter(function (e) { return e && typeof e.am === "string"; }) : [];
  }
  function speichereWeg(liste) { speicher.schreiben("weg", liste.slice(-MAX_EINTRAEGE)); }

  function liste(schluessel) {
    var l = speicher.lesen(schluessel, []);
    return Array.isArray(l) ? l.filter(function (e) { return e && typeof e.text === "string"; }) : [];
  }

  function ergaenze(schluessel, texte) {
    var l = liste(schluessel);
    texte.forEach(function (text) {
      var sauber = kurz(text, 80);
      if (!sauber) { return; }
      var gibtEs = l.some(function (e) { return e.text.toLowerCase() === sauber.toLowerCase(); });
      if (!gibtEs) { l.push({ id: neueId(), text: sauber, am: new Date().toISOString(), besprochen: false }); }
    });
    speicher.schreiben(schluessel, l.slice(-100));
  }

  // Der jüngste Schritt, den sich die Person vorgenommen hat (oder null).
  function aktuellerSchritt() {
    var w = weg();
    for (var i = w.length - 1; i >= 0; i--) {
      var s = w[i].schritt;
      if (s && typeof s.text === "string" && s.text) {
        return s.status === "losgelassen" ? null : { eintrag: w[i], schritt: s };
      }
    }
    return null;
  }

  function setzeSchrittStatus(eintragId, status) {
    var w = weg();
    w.forEach(function (e) {
      if (e.id === eintragId && e.schritt) { e.schritt.status = status; e.schritt.rueckmeldungAm = new Date().toISOString(); }
    });
    speichereWeg(w);
  }

  function schritteGegangen(w) {
    return w.filter(function (e) { return e.schritt && (e.schritt.status === "erledigt" || e.schritt.status === "teilweise"); }).length;
  }

  // ---------------------------------------------------------------- Ansichten
  var ANSICHTEN = ["laden", "einrichtung", "anmelden", "einwilligung", "heute", "gespraech", "mitnehmen", "weg"];
  var aktuelleAnsicht = "laden";

  function ansicht(name) {
    aktuelleAnsicht = name;
    ANSICHTEN.forEach(function (a) { zeige($("ansicht-" + a), a === name); });
    var mitNavigation = name === "heute" || name === "weg";
    zeige($("tabs"), mitNavigation);
    Array.prototype.forEach.call(document.querySelectorAll(".tab[data-ziel]"), function (tab) {
      if (tab.dataset.ziel === name) { tab.setAttribute("aria-current", "page"); } else { tab.removeAttribute("aria-current"); }
    });
    if (name === "heute") { zeichneHeute(); }
    if (name === "weg") { zeichneWeg(); }
    window.scrollTo(0, 0);
    var kopfzeile = $("ansicht-" + name).querySelector("h1");
    if (kopfzeile && name !== "anmelden") {
      kopfzeile.setAttribute("tabindex", "-1");
      kopfzeile.focus({ preventScroll: true });
    }
  }

  // ---------------------------------------------------------------- Hilfe
  // In jeder Ansicht erreichbar, auch während eines Gesprächs und ohne Anmeldung.
  // Die Nummern stehen in hilfe.js. Die App selbst kann niemanden anrufen.
  var HILFE = window.WB_HILFE || { geprueft: "", nummern: [] };
  var dialogHilfe = $("dialog-hilfe");
  var angemeldet = false; // erst dann gibt es ein Profil mit Notfallkontakt und eigenen Sätzen

  function telefonnummer(text) {
    var treffer = (text || "").match(/\+?\d[\d\s\/().-]{4,}\d/);
    return treffer ? treffer[0].replace(/[^\d+]/g, "") : "";
  }

  function zeichneHilfe() {
    var nummern = $("hilfe-nummern");
    nummern.textContent = "";
    HILFE.nummern.forEach(function (eintrag) {
      var zeile = el("li");
      var text = el("div", "hilfe-text");
      text.appendChild(el("strong", null, eintrag.name));
      var zusatz = [eintrag.zeiten, eintrag.hinweis].filter(Boolean).join(" · ");
      if (zusatz) { text.appendChild(el("span", "leise klein", zusatz)); }
      var link = el("a", "knopf zweitrangig", eintrag.anzeige);
      link.href = "tel:" + eintrag.tel;
      link.setAttribute("aria-label", eintrag.name + " anrufen, " + eintrag.anzeige);
      zeile.appendChild(text);
      zeile.appendChild(link);
      nummern.appendChild(zeile);
    });

    var p = angemeldet ? profil() : null;
    var kontakt = $("hilfe-kontakt");
    kontakt.textContent = "";
    zeige($("hilfe-kontakt-block"), Boolean(p && p.notfallkontakt));
    if (p && p.notfallkontakt) {
      kontakt.appendChild(document.createTextNode(p.notfallkontakt + " "));
      var nummer = telefonnummer(p.notfallkontakt);
      if (nummer) {
        var anruf = el("a", null, "Anrufen");
        anruf.href = "tel:" + nummer;
        kontakt.appendChild(anruf);
      }
    }

    zeige($("formular-strategien"), Boolean(p));
    meldung($("meldung-strategien"), "");
    [1, 2, 3].forEach(function (nr) {
      $("feld-strategie-" + nr).value = p && p.strategien[nr - 1] ? p.strategien[nr - 1] : "";
    });

    $("hilfe-stand").textContent = HILFE.geprueft ? "Nummern zuletzt geprüft am " + datum(HILFE.geprueft, true) + "." : "";
  }

  $("knopf-hilfe").addEventListener("click", function () {
    zeichneHilfe();
    if (!dialogHilfe.open) { dialogHilfe.showModal(); }
  });

  $("formular-strategien").addEventListener("submit", function (ereignis) {
    ereignis.preventDefault();
    if (!angemeldet) { return; }
    var alt = speicher.lesen("profil", {}) || {};
    alt.strategien = [1, 2, 3].map(function (nr) { return kurz($("feld-strategie-" + nr).value, 80); }).filter(Boolean);
    speicher.schreiben("profil", alt);
    meldung($("meldung-strategien"), "Gemerkt. Nur in diesem Browser.");
  });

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
  function nachAnmeldung(nutzer) {
    angemeldet = true;
    speicher.fuerNutzer(nutzer && nutzer.id);
    speicher.uebernehmeAlt();
    $("formular-einwilligung").reset(); // jedes Konto willigt selbst ein
    ansicht(speicher.lesen("einwilligung", null) ? "heute" : "einwilligung");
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
      nachAnmeldung(ergebnis.data && (ergebnis.data.user || (ergebnis.data.session && ergebnis.data.session.user)));
    }).catch(function () {
      knopf.disabled = false;
      meldung($("meldung-anmelden"), "Keine Verbindung. Bitte versuche es gleich noch einmal.");
    });
  });

  $("formular-einwilligung").addEventListener("submit", function (ereignis) {
    ereignis.preventDefault();
    speicher.schreiben("einwilligung", { am: new Date().toISOString(), version: 2 });
    ansicht("heute");
  });

  // ---------------------------------------------------------------- Navigation
  document.addEventListener("click", function (ereignis) {
    var ziel = ereignis.target.closest ? ereignis.target.closest("[data-ziel]") : null;
    if (ziel && (aktuelleAnsicht === "heute" || aktuelleAnsicht === "weg")) { ansicht(ziel.dataset.ziel); }
  });

  // ---------------------------------------------------------------- Einstellungen
  var dialog = $("dialog-einstellungen");

  $("knopf-einstellungen").addEventListener("click", function () {
    var p = profil();
    $("feld-vorname").value = p.vorname;
    $("feld-notfallkontakt").value = p.notfallkontakt;
    $("feld-merken").checked = p.merken;
    $("feld-befinden").checked = p.befinden;
    $("feld-neues-passwort").value = "";
    meldung($("meldung-passwort"), "");
    dialog.showModal();
  });

  $("formular-einstellungen").addEventListener("submit", function () {
    var gespeichert = speicher.lesen("profil", {}) || {};
    gespeichert.vorname = kurz($("feld-vorname").value, 40);
    gespeichert.notfallkontakt = kurz($("feld-notfallkontakt").value, 140);
    gespeichert.merken = $("feld-merken").checked;
    gespeichert.befinden = $("feld-befinden").checked;
    speicher.schreiben("profil", gespeichert);
    if (aktuelleAnsicht === "heute") { zeichneHeute(); }
    toast("Einstellungen gespeichert.");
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

  function abmelden() {
    dialog.close();
    return beendeVerbindung().then(function () { return sb.auth.signOut(); })
      .catch(function () { /* egal */ })
      .then(function () {
        angemeldet = false;
        abschluss = null;
        vorher = null;
        anliegenGewaehlt = false;
        kontingent.rest = null;
        if (dialogHilfe.open) { dialogHilfe.close(); }
        $("feld-email").value = ""; // auf geteilten Geräten keine Adresse stehen lassen
        ansicht("anmelden");
      });
  }

  $("knopf-abmelden").addEventListener("click", abmelden);

  $("knopf-zuruecksetzen").addEventListener("click", function () {
    if (!window.confirm("Wirklich Einwilligung, deinen Weg und die Einstellungen in diesem Browser löschen und abmelden?")) { return; }
    speicher.allesLoeschen();
    abmelden();
  });

  // ---------------------------------------------------------------- Heute
  var vorher = null; // Befinden vor dem Gespräch (1 bis 5) oder null
  var anliegenGewaehlt = false; // hat die Person das Anliegen selbst ausgewählt?

  $("auswahl-anliegen").addEventListener("change", function () { anliegenGewaehlt = true; });

  // Gesprächszeit der App in diesem Monat (für alle zusammen). null: unbekannt oder ohne Grenze.
  var kontingent = { rest: null, sitzung: null };
  var MINDEST_REST = 3;
  var KONTINGENT_LEER = "Die Gesprächszeit dieser App ist für diesen Monat aufgebraucht. Ab dem Ersten ist sie wieder da. " +
    "Wenn es dir gerade schlecht geht: Unter „Hilfe“ findest du Menschen, die jetzt erreichbar sind.";

  function zeichneKontingent() {
    var rest = kontingent.rest;
    var leer = rest !== null && rest < MINDEST_REST;
    $("knopf-beginnen").disabled = leer;
    if (leer) {
      meldung($("hinweis-kontingent"), KONTINGENT_LEER);
    } else if (rest !== null && rest < 15) {
      meldung($("hinweis-kontingent"), "Die Gesprächszeit dieser App ist für diesen Monat fast aufgebraucht: noch etwa " + rest +
        " Minuten. Der Wegbegleiter kommt deshalb früher zum Abschluss.");
    } else {
      meldung($("hinweis-kontingent"), "");
    }
  }

  function holeKontingent() {
    sb.functions.invoke("token", { body: { aktion: "stand" } }).then(function (ergebnis) {
      var k = ergebnis && ergebnis.data && ergebnis.data.kontingent;
      kontingent.rest = k && typeof k.rest_minuten === "number" ? k.rest_minuten : null;
      if (aktuelleAnsicht === "heute") { zeichneKontingent(); }
    }).catch(function () { /* ohne Angabe geht es auch */ });
  }

  // Meldet die Dauer eines beendeten Gesprächs, damit die Gesprächszeit stimmt. Ohne Inhalt.
  function meldeDauer() {
    var kennung = kontingent.sitzung;
    if (!kennung) { return; }
    kontingent.sitzung = null;
    var minuten = startzeit ? Math.max(1, Math.ceil((Date.now() - startzeit) / 60000)) : 1;
    sb.functions.invoke("token", { body: { aktion: "ende", sitzung: kennung, minuten: minuten } })
      .catch(function () { /* dann bleibt die vorgemerkte Zeit stehen */ });
  }

  function gruss() {
    var stunde = new Date().getHours();
    var text = stunde < 11 ? "Guten Morgen" : (stunde < 18 ? "Guten Tag" : "Guten Abend");
    var name = profil().vorname;
    return name ? text + ", " + name : text;
  }

  function setzeSkala(behaelter, wert) {
    Array.prototype.forEach.call(behaelter.querySelectorAll(".stufe"), function (knopf) {
      knopf.setAttribute("aria-pressed", String(Number(knopf.dataset.wert) === wert));
    });
  }

  function zeichneSchritt() {
    var aktuell = aktuellerSchritt();
    zeige($("block-schritt"), Boolean(aktuell));
    if (!aktuell) { return; }
    var status = aktuell.schritt.status || "offen";
    var gegangen = status === "erledigt" || status === "teilweise";
    $("schritt-titel").textContent = gegangen ? "Dein letzter Schritt" : "Dein nächster Schritt";
    $("schritt-text").textContent = "„" + aktuell.schritt.text + "“";
    $("schritt-meta").textContent = "Vorgenommen am " + datum(aktuell.eintrag.am) + ". Wie ist es damit gegangen?";
    Array.prototype.forEach.call($("schritt-knoepfe").querySelectorAll("[data-status]"), function (knopf) {
      if (knopf.classList.contains("knopf")) { knopf.setAttribute("aria-pressed", String(knopf.dataset.status === status)); }
    });
    var texte = {
      erledigt: "Geschafft. Das ist ein Schritt auf deinem Weg.",
      teilweise: "Ein Stück geschafft. Auch das ist ein Schritt.",
      nicht: "Noch nicht. Im nächsten Gespräch könnt ihr schauen, was es leichter macht."
    };
    meldung($("schritt-rueckmeldung"), texte[status] || "");
  }

  function zeichneHeute() {
    var w = weg();
    var p = profil();
    var hatWeg = w.length > 0;
    $("gruss").textContent = gruss();
    $("gruss-zeile").textContent = hatWeg ? "Wo möchtest du heute weitergehen?" : "Schön, dass du da bist. Hier beginnt dein Weg.";
    zeige($("block-ablauf"), !hatWeg);
    zeichneSchritt();

    zeige($("option-anknuepfen"), hatWeg);
    var gewaehlt = document.querySelector('input[name="anliegen"]:checked');
    if (!anliegenGewaehlt || !gewaehlt || (gewaehlt.value === "anknuepfen" && !hatWeg)) {
      // Wer schon unterwegs ist, knüpft an, solange nichts anderes gewählt wurde.
      document.querySelector('input[name="anliegen"][value="' + (hatWeg ? "anknuepfen" : "frei") + '"]').checked = true;
    }

    zeige($("skala-vorher"), p.befinden);
    if (!p.befinden) { vorher = null; }
    setzeSkala($("skala-vorher"), vorher);
    zeige($("hinweis-sehr-schlecht"), vorher === 1);

    zeichneKontingent();
    holeKontingent();

    zeige($("block-letztes"), hatWeg);
    if (hatWeg) {
      var letzter = w[w.length - 1];
      $("letztes-datum").textContent = datum(letzter.am, true) + " · " + (ANLIEGEN[letzter.anliegen] || ANLIEGEN.frei);
      $("letztes-fazit").textContent = letzter.fazit || "Zu diesem Gespräch gibt es kein Fazit.";
    }
  }

  $("schritt-knoepfe").addEventListener("click", function (ereignis) {
    var knopf = ereignis.target.closest("[data-status]");
    var aktuell = aktuellerSchritt();
    if (!knopf || !aktuell) { return; }
    setzeSchrittStatus(aktuell.eintrag.id, knopf.dataset.status);
    if (knopf.dataset.status === "losgelassen") { toast("Der Schritt ist von deinem Weg genommen."); }
    zeichneSchritt();
  });

  $("skala-vorher").addEventListener("click", function (ereignis) {
    var knopf = ereignis.target.closest(".stufe");
    if (!knopf) { return; }
    var wert = Number(knopf.dataset.wert);
    vorher = vorher === wert ? null : wert; // erneutes Antippen nimmt die Auswahl zurück
    setzeSkala($("skala-vorher"), vorher);
    zeige($("hinweis-sehr-schlecht"), vorher === 1);
  });

  // ---------------------------------------------------------------- Mein Weg
  function zeichnePfad(w) {
    var pfad = $("pfad");
    pfad.textContent = "";

    // Oben: was als Nächstes kommt
    var vorn = el("li", "naechstes");
    vorn.appendChild(el("h3", null, "Als Nächstes"));
    var aktuell = aktuellerSchritt();
    if (aktuell && (aktuell.schritt.status === "offen" || aktuell.schritt.status === "nicht" || !aktuell.schritt.status)) {
      vorn.appendChild(el("p", "zitat", "„" + aktuell.schritt.text + "“"));
      vorn.appendChild(el("p", "leise klein", "Vorgenommen am " + datum(aktuell.eintrag.am) + "."));
    } else {
      vorn.appendChild(el("p", null, w.length ? "Dein nächster Schritt entsteht im nächsten Gespräch." : "Dein Weg beginnt mit dem ersten Gespräch."));
    }
    var los = el("button", "knopf-text link", "Zum Gespräch");
    los.type = "button";
    los.dataset.ziel = "heute";
    vorn.appendChild(los);
    pfad.appendChild(vorn);

    w.slice().reverse().forEach(function (eintrag) {
      var s = eintrag.schritt;
      var gegangen = s && (s.status === "erledigt" || s.status === "teilweise");
      var li = el("li", gegangen ? "gegangen" : null);
      li.appendChild(el("h3", null, datum(eintrag.am, true) + " · " + (ANLIEGEN[eintrag.anliegen] || ANLIEGEN.frei)));
      li.appendChild(el("p", null, eintrag.fazit || "Zu diesem Gespräch gibt es kein Fazit."));
      if (s && s.text) {
        var zeile = el("p");
        zeile.appendChild(document.createTextNode("Schritt: „" + s.text + "“, "));
        zeile.appendChild(el("span", "marke-status", STATUS[s.status] || STATUS.offen));
        li.appendChild(zeile);
      }
      if (eintrag.vorher || eintrag.nachher) {
        var teile = [];
        if (eintrag.vorher) { teile.push("vorher " + BEFINDEN[eintrag.vorher]); }
        if (eintrag.nachher) { teile.push("danach " + BEFINDEN[eintrag.nachher]); }
        li.appendChild(el("p", "leise klein", "Befinden: " + teile.join(", ")));
      }
      var weg1 = el("button", "knopf-text klein", "Eintrag löschen");
      weg1.type = "button";
      weg1.addEventListener("click", function () {
        if (!window.confirm("Diesen Eintrag von deinem Weg löschen?")) { return; }
        speichereWeg(weg().filter(function (e) { return e.id !== eintrag.id; }));
        zeichneWeg();
      });
      li.appendChild(weg1);
      pfad.appendChild(li);
    });
  }

  function zeichneKraftquellen() {
    var quellen = liste("kraftquellen");
    var ziel = $("liste-kraftquellen");
    ziel.textContent = "";
    quellen.forEach(function (quelle) {
      var li = el("li", "chip");
      li.appendChild(el("span", null, quelle.text));
      var weg1 = el("button", "chip-weg", "×");
      weg1.type = "button";
      weg1.setAttribute("aria-label", quelle.text + " entfernen");
      weg1.addEventListener("click", function () {
        speicher.schreiben("kraftquellen", liste("kraftquellen").filter(function (q) { return q.id !== quelle.id; }));
        zeichneWeg();
      });
      li.appendChild(weg1);
      ziel.appendChild(li);
    });
    zeige($("kraftquellen-leer"), quellen.length === 0);
    return quellen.length;
  }

  function zeichneThemen() {
    var themen = liste("themen");
    var ziel = $("liste-themen");
    ziel.textContent = "";
    themen.forEach(function (thema) {
      var li = el("li", thema.besprochen ? "besprochen" : null);
      var haken = el("input");
      haken.type = "checkbox";
      haken.id = "thema-" + thema.id;
      haken.checked = Boolean(thema.besprochen);
      haken.addEventListener("change", function () {
        speicher.schreiben("themen", liste("themen").map(function (t) {
          if (t.id === thema.id) { t.besprochen = haken.checked; }
          return t;
        }));
        zeichneThemen();
      });
      var text = el("label", null, thema.text);
      text.htmlFor = haken.id;
      var weg1 = el("button", "chip-weg", "×");
      weg1.type = "button";
      weg1.setAttribute("aria-label", thema.text + " entfernen");
      weg1.addEventListener("click", function () {
        speicher.schreiben("themen", liste("themen").filter(function (t) { return t.id !== thema.id; }));
        zeichneThemen();
      });
      li.appendChild(haken);
      li.appendChild(text);
      li.appendChild(weg1);
      ziel.appendChild(li);
    });
    zeige($("themen-leer"), themen.length === 0);
  }

  function zeichneWeg() {
    var w = weg();
    $("weg-zeile").textContent = w.length
      ? "Seit dem " + datum(w[0].am, true) + " unterwegs."
      : "Dein Weg beginnt mit dem ersten Gespräch.";
    $("zahl-gespraeche").textContent = String(w.length);
    $("zahl-schritte").textContent = String(schritteGegangen(w));
    zeichnePfad(w);
    $("zahl-kraftquellen").textContent = String(zeichneKraftquellen());
    zeichneThemen();
    var hatDaten = w.length > 0 || liste("kraftquellen").length > 0 || liste("themen").length > 0;
    zeige($("knopf-exportieren"), hatDaten);
    zeige($("knopf-alle-loeschen"), hatDaten);
  }

  $("formular-kraftquelle").addEventListener("submit", function (ereignis) {
    ereignis.preventDefault();
    ergaenze("kraftquellen", [$("feld-kraftquelle").value]);
    $("feld-kraftquelle").value = "";
    zeichneWeg();
  });

  $("formular-thema").addEventListener("submit", function (ereignis) {
    ereignis.preventDefault();
    ergaenze("themen", [$("feld-thema").value]);
    $("feld-thema").value = "";
    zeichneThemen();
    zeichneWeg();
  });

  $("knopf-alle-loeschen").addEventListener("click", function () {
    if (!window.confirm("Wirklich deinen ganzen Weg auf diesem Gerät löschen? Gespräche, Schritte, Kraftquellen und Themen sind dann weg.")) { return; }
    ["weg", "kraftquellen", "themen"].forEach(speicher.loeschen);
    zeichneWeg();
    toast("Dein Weg wurde gelöscht.");
  });

  $("knopf-exportieren").addEventListener("click", function () {
    var w = weg();
    var zeilen = ["Wegbegleiter: mein Weg", "Stand: " + datum(new Date().toISOString(), true), ""];
    zeilen.push(w.length + " Gespräche, " + schritteGegangen(w) + " Schritte gegangen", "");
    var themen = liste("themen").filter(function (t) { return !t.besprochen; });
    if (themen.length) {
      zeilen.push("FÜR MEINE THERAPIE");
      themen.forEach(function (t) { zeilen.push("- " + t.text); });
      zeilen.push("");
    }
    var quellen = liste("kraftquellen");
    if (quellen.length) {
      zeilen.push("WAS MIR GUTTUT");
      quellen.forEach(function (q) { zeilen.push("- " + q.text); });
      zeilen.push("");
    }
    zeilen.push("GESPRÄCHE");
    w.forEach(function (e) {
      zeilen.push(datum(e.am, true) + " (" + (ANLIEGEN[e.anliegen] || ANLIEGEN.frei) + ")");
      if (e.fazit) { zeilen.push(e.fazit); }
      if (e.schritt && e.schritt.text) { zeilen.push("Schritt: " + e.schritt.text + " (" + (STATUS[e.schritt.status] || STATUS.offen) + ")"); }
      if (e.vorher || e.nachher) {
        zeilen.push("Befinden: " + [e.vorher ? "vorher " + BEFINDEN[e.vorher] : "", e.nachher ? "danach " + BEFINDEN[e.nachher] : ""].filter(Boolean).join(", "));
      }
      zeilen.push("");
    });
    var datei = new Blob([zeilen.join("\r\n")], { type: "text/plain;charset=utf-8" });
    var link = document.createElement("a");
    link.href = URL.createObjectURL(datei);
    link.download = "mein-weg.txt";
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
  var anliegen = "frei";

  var ZUSTAND_TEXT = {
    mikrofon: "Bitte erlaube den Zugriff auf dein Mikrofon.",
    verbinden: "Verbindung wird aufgebaut …",
    wecken: "Der Wegbegleiter kommt gleich. Das kann einen Moment dauern.",
    zuhoeren: "Ich höre dir zu.",
    nachdenken: "Einen Moment …",
    sprechen: "Der Wegbegleiter spricht.",
    abschluss: "Das Gespräch wird beendet. Der Wegbegleiter verabschiedet sich und fasst zusammen, was du mitnimmst …"
  };
  var HILFE_HINWEIS = " Wenn es dir gerade schlecht geht: Unter „Hilfe“ findest du Menschen, die jetzt erreichbar sind.";
  var ZUSTAND_KREIS = { mikrofon: "verbinden", wecken: "verbinden", abschluss: "nachdenken" };

  function zustand(name) {
    $("zustand").textContent = ZUSTAND_TEXT[name] || "";
    $("kreis").dataset.zustand = ZUSTAND_KREIS[name] || name;
  }

  function bedienung(phase) { // "verbinden" | "gespraech" | "aus"
    zeige($("knopf-abbrechen"), phase === "verbinden");
    zeige($("knopf-beenden"), phase === "gespraech");
    zeige($("knopf-stumm"), phase === "gespraech");
    zeige($("dauer"), phase === "gespraech");
    $("knopf-beenden").disabled = false;
    $("knopf-stumm").setAttribute("aria-pressed", "false");
    $("knopf-stumm").textContent = "Mikrofon stumm";
  }

  function starteUhr() {
    startzeit = Date.now();
    $("dauer").textContent = "00:00";
    uhr = window.setInterval(function () {
      var sek = Math.floor((Date.now() - startzeit) / 1000);
      $("dauer").textContent = String(Math.floor(sek / 60)).padStart(2, "0") + ":" + String(sek % 60).padStart(2, "0");
    }, 1000);
  }
  function stoppeUhr() { if (uhr) { window.clearInterval(uhr); uhr = null; } }

  function findeBot(r) {
    var gefunden = null;
    r.remoteParticipants.forEach(function (teilnehmer) { if (teilnehmer.isAgent) { gefunden = teilnehmer; } });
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

  // Der Stand, an den der Wegbegleiter anknüpft. Wird nur für dieses Gespräch übergeben.
  function standFuerBot() {
    var p = profil();
    var w = weg();
    var aktuell = aktuellerSchritt();
    return {
      vorname: p.vorname,
      notfallkontakt: p.notfallkontakt,
      anliegen: anliegen,
      befinden: vorher,
      rest_minuten: kontingent.rest,
      gespraeche: w.length,
      notizen: p.merken ? w.filter(function (e) { return e.fazit; }).slice(-FAZITS_FUER_BOT).map(function (e) { return e.fazit; }) : [],
      schritt: p.merken && aktuell ? aktuell.schritt.text : "",
      schritt_status: p.merken && aktuell ? (aktuell.schritt.status || "offen") : "offen",
      kraftquellen: p.merken ? liste("kraftquellen").slice(-KRAFTQUELLEN_FUER_BOT).map(function (q) { return q.text; }) : []
    };
  }

  // Ein paar Versuche, falls der Wegbegleiter gerade erst den Raum betreten hat.
  function uebergibStand(r, teilnehmer, versuch) {
    return r.localParticipant.performRpc({
      destinationIdentity: teilnehmer.identity,
      method: "sitzung_vorbereiten",
      payload: JSON.stringify(standFuerBot()),
      responseTimeout: 8000
    }).catch(function () {
      if (versuch >= 4) { return null; }
      return new Promise(function (weiter) { window.setTimeout(weiter, 300); })
        .then(function () { return uebergibStand(r, teilnehmer, versuch + 1); });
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
    meldeDauer();
    startzeit = 0;
    stoppeUhr();
    $("ton").textContent = "";
    bedienung("aus");
    return r ? r.disconnect().catch(function () { /* egal */ }) : Promise.resolve();
  }

  function fehler(text) {
    return beendeVerbindung().then(function () {
      ansicht("heute");
      meldung($("meldung-start"), text);
    });
  }

  function beginne() {
    var wahl = document.querySelector('input[name="anliegen"]:checked');
    anliegen = wahl ? wahl.value : "frei";
    meldung($("meldung-start"), "");
    abgebrochen = false;
    startzeit = 0;
    $("gespraech-anliegen").textContent = ANLIEGEN_HEUTE[anliegen] || "";
    ansicht("gespraech");
    bedienung("verbinden");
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
      if (!ergebnis) { return null; }
      if (ergebnis.error && ergebnis.error.context && ergebnis.error.context.status === 429) { throw new Error("kontingent"); }
      if (ergebnis.error || !ergebnis.data || !ergebnis.data.participantToken) { throw new Error("token"); }
      var k = ergebnis.data.kontingent || {};
      kontingent.sitzung = typeof k.sitzung === "string" ? k.sitzung : null;
      kontingent.rest = typeof k.rest_minuten === "number" ? k.rest_minuten : null;
      if (abgebrochen) { meldeDauer(); return null; }

      // 3) Verbinden.
      var r = new LK.Room({
        adaptiveStream: false,
        dynacast: false,
        audioCaptureDefaults: { echoCancellation: true, noiseSuppression: true, autoGainControl: true }
      });
      raum = r;

      // Der Wegbegleiter beendet das Gespräch von sich aus nur nach langer Stille.
      // Dann läuft hier derselbe Abschluss wie beim Tippen auf "Gespräch beenden".
      var registriere = r.registerRpcMethod ? r.registerRpcMethod.bind(r)
        : (r.localParticipant.registerRpcMethod ? r.localParticipant.registerRpcMethod.bind(r.localParticipant) : null);
      if (registriere) {
        registriere("sitzung_endet", function () {
          window.setTimeout(function () { if (raum === r && laeuft) { beende(true); } }, 0);
          return Promise.resolve("ok");
        });
      }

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
          fehler("Die Verbindung zum Wegbegleiter ist abgebrochen. Du kannst ein neues Gespräch beginnen." + HILFE_HINWEIS);
        }
      });
      r.on(LK.RoomEvent.Disconnected, function () {
        if (raum === r && aktuelleAnsicht === "gespraech") { fehler("Die Verbindung wurde getrennt. Du kannst ein neues Gespräch beginnen." + HILFE_HINWEIS); }
      });

      return r.connect(ergebnis.data.serverUrl, ergebnis.data.participantToken).then(function () {
        zustand("wecken");
        r.startAudio().catch(function () { /* wird beim nächsten Klick nachgeholt */ });
        return Promise.all([warteAufBot(r), r.localParticipant.setMicrophoneEnabled(true)]);
      }).then(function (teile) {
        if (raum !== r) { return null; }
        if (!teile[0]) { throw new Error("bot"); }
        bot = teile[0];
        return uebergibStand(r, bot, 1);
      }).then(function () {
        if (raum !== r) { return; }
        laeuft = true;
        bedienung("gespraech");
        starteUhr();
        botZustand((bot && bot.attributes && bot.attributes["lk.agent.state"]) || "listening");
      });
    }).catch(function (grund) {
      if (abgebrochen) { return; }
      // Browserfehler tragen einen sprechenden Namen (NotAllowedError), eigene eine Kurzmeldung.
      var name = grund ? (grund.name && grund.name !== "Error" ? grund.name : grund.message) : "";
      if (name === "NotAllowedError" || name === "SecurityError") {
        fehler("Ohne Mikrofon geht es nicht. Bitte erlaube den Zugriff in deinem Browser und versuche es noch einmal.");
      } else if (name === "NotFoundError") {
        fehler("Es wurde kein Mikrofon gefunden.");
      } else if (name === "kontingent") {
        kontingent.rest = 0;
        fehler(KONTINGENT_LEER);
      } else if (name === "token") {
        fehler("Du bist nicht mehr angemeldet oder der Dienst ist nicht erreichbar. Bitte melde dich neu an.");
      } else if (name === "bot") {
        fehler("Der Wegbegleiter ist gerade nicht erreichbar. Bitte versuche es in ein paar Minuten noch einmal.");
      } else {
        fehler("Die Verbindung hat nicht geklappt. Bitte versuche es noch einmal.");
      }
    });
  }

  function beende(vomBot) {
    var r = raum;
    var teilnehmer = bot;
    if (!r) { return; }
    $("knopf-beenden").disabled = true;
    zeige($("knopf-stumm"), false);
    laeuft = false;
    var minuten = Math.max(1, Math.round((Date.now() - startzeit) / 60000));
    zustand("abschluss");
    r.localParticipant.setMicrophoneEnabled(false).catch(function () { /* egal */ });

    var anfrage = teilnehmer
      ? r.localParticipant.performRpc({
          destinationIdentity: teilnehmer.identity,
          method: "gespraech_beenden",
          payload: JSON.stringify({ notiz_erstellen: true }),
          responseTimeout: 40000 // der Wegbegleiter spricht noch einen kurzen Abschied
        })
      : Promise.reject(new Error("kein Bot"));

    var ergebnis = { fazit: "", schritt: "", gutgetan: [], therapie: [], krise: false, fehlgeschlagen: false, dauer: minuten };
    anfrage.then(function (antwort) {
      try {
        var daten = JSON.parse(antwort);
        ergebnis.fazit = kurz(daten.fazit || daten.notiz, 900); // "notiz": ältere Version des Bots
        ergebnis.schritt = kurz(daten.schritt, 160);
        ergebnis.gutgetan = Array.isArray(daten.gutgetan) ? daten.gutgetan.map(function (t) { return kurz(t, 80); }).filter(Boolean).slice(0, 2) : [];
        ergebnis.therapie = Array.isArray(daten.therapie) ? daten.therapie.map(function (t) { return kurz(t, 80); }).filter(Boolean).slice(0, 2) : [];
        ergebnis.krise = Boolean(daten.krise);
      } catch (e) { ergebnis.fehlgeschlagen = true; }
    }).catch(function () {
      ergebnis.fehlgeschlagen = true;
    }).then(function () {
      var ende = raum === r ? beendeVerbindung() : Promise.resolve();
      return ende.then(function () {
        zeigeMitnehmen(ergebnis);
        if (vomBot === true) { toast("Das Gespräch wurde nach längerer Stille beendet."); }
      });
    });
  }

  $("knopf-beginnen").addEventListener("click", beginne);
  $("knopf-beenden").addEventListener("click", function () { beende(false); });
  $("knopf-abbrechen").addEventListener("click", function () {
    abgebrochen = true;
    beendeVerbindung().then(function () { ansicht("heute"); });
  });

  $("knopf-stumm").addEventListener("click", function () {
    if (!raum) { return; }
    var stumm = this.getAttribute("aria-pressed") !== "true";
    this.setAttribute("aria-pressed", String(stumm));
    this.textContent = stumm ? "Mikrofon ist stumm" : "Mikrofon stumm";
    raum.localParticipant.setMicrophoneEnabled(!stumm).catch(function () { /* egal */ });
  });

  window.addEventListener("pagehide", function () { if (raum) { raum.disconnect(); } });

  // ---------------------------------------------------------------- Mitnehmen
  var abschluss = null;
  var nachher = null;

  function zeichneChips(zielId, blockId, texte) {
    var ziel = $(zielId);
    ziel.textContent = "";
    texte.forEach(function (text) {
      var chip = el("button", "chip", text);
      chip.type = "button";
      chip.setAttribute("aria-pressed", "true");
      chip.addEventListener("click", function () {
        chip.setAttribute("aria-pressed", String(chip.getAttribute("aria-pressed") !== "true"));
      });
      ziel.appendChild(chip);
    });
    zeige($(blockId), texte.length > 0);
  }

  function gewaehlteChips(zielId) {
    return Array.prototype.filter.call($(zielId).querySelectorAll(".chip"), function (chip) {
      return chip.getAttribute("aria-pressed") === "true";
    }).map(function (chip) { return chip.textContent; });
  }

  function zeigeMitnehmen(ergebnis) {
    abschluss = ergebnis;
    nachher = null;
    var p = profil();
    var hatFazit = Boolean(ergebnis.fazit);
    $("mitnehmen-fazit").textContent = hatFazit
      ? ergebnis.fazit
      : (ergebnis.fehlgeschlagen ? "Das Fazit konnte gerade nicht erstellt werden." : "Für ein Fazit war das Gespräch zu kurz.");
    zeige($("mitnehmen-krise"), ergebnis.krise);

    var speicherbar = p.merken && hatFazit;
    // Nach einer Krise geht es nicht um Schritte.
    zeige($("mitnehmen-schritt-block"), speicherbar && !ergebnis.krise);
    $("feld-schritt").value = ergebnis.krise ? "" : ergebnis.schritt;
    zeichneChips("mitnehmen-gutgetan", "mitnehmen-gutgetan-block", speicherbar ? ergebnis.gutgetan : []);
    zeichneChips("mitnehmen-therapie", "mitnehmen-therapie-block", speicherbar ? ergebnis.therapie : []);
    zeige($("skala-nachher"), speicherbar && p.befinden);
    setzeSkala($("skala-nachher"), null);

    zeige($("knopf-mitnehmen-speichern"), speicherbar);
    $("knopf-mitnehmen-verwerfen").textContent = speicherbar ? "Nicht speichern" : "Zurück zu Heute";
    var hinweis = "";
    if (!p.merken) { hinweis = "Nichts davon wird gespeichert, weil „Meinen Weg merken“ ausgeschaltet ist."; }
    else if (speicherbar) { hinweis = "Gespeichert wird nur in diesem Browser. Du entscheidest, was auf deinen Weg kommt."; }
    $("mitnehmen-hinweis").textContent = hinweis;
    ansicht("mitnehmen");
  }

  $("skala-nachher").addEventListener("click", function (ereignis) {
    var knopf = ereignis.target.closest(".stufe");
    if (!knopf) { return; }
    var wert = Number(knopf.dataset.wert);
    nachher = nachher === wert ? null : wert;
    setzeSkala($("skala-nachher"), nachher);
  });

  $("formular-mitnehmen").addEventListener("submit", function (ereignis) {
    ereignis.preventDefault();
    if (!abschluss) { ansicht("heute"); return; }
    var schritt = abschluss.krise ? "" : kurz($("feld-schritt").value, 160);
    var w = weg();
    w.push({
      id: neueId(),
      am: new Date().toISOString(),
      anliegen: anliegen,
      dauer: abschluss.dauer,
      fazit: abschluss.fazit,
      schritt: schritt ? { text: schritt, status: "offen" } : null,
      vorher: vorher,
      nachher: nachher,
      krise: abschluss.krise
    });
    speichereWeg(w);
    ergaenze("kraftquellen", gewaehlteChips("mitnehmen-gutgetan"));
    ergaenze("themen", gewaehlteChips("mitnehmen-therapie"));
    abschluss = null;
    vorher = null;
    anliegenGewaehlt = false;
    ansicht("heute");
    toast(schritt ? "Auf deinem Weg gespeichert. Dein nächster Schritt steht oben." : "Auf deinem Weg gespeichert.");
  });

  $("knopf-mitnehmen-verwerfen").addEventListener("click", function () {
    abschluss = null;
    vorher = null;
    anliegenGewaehlt = false;
    ansicht("heute");
  });

  // ---------------------------------------------------------------- Start
  sb.auth.getSession().then(function (ergebnis) {
    var sitzung = ergebnis.data && ergebnis.data.session;
    if (sitzung) { nachAnmeldung(sitzung.user); } else { ansicht("anmelden"); }
  }).catch(function () { ansicht("anmelden"); });

  sb.auth.onAuthStateChange(function (ereignis) {
    if (ereignis === "SIGNED_OUT" && aktuelleAnsicht !== "anmelden") { ansicht("anmelden"); }
  });
})();
