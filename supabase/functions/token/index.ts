// Supabase Edge Function "token"
//
// Aufgabe: Nur angemeldete (von dir angelegte) Personen bekommen eine Eintrittskarte
// für ein Gespräch. Die Funktion prüft die Anmeldung, erzeugt einen frischen Raum und
// bestellt den Agenten "wegbegleiter" dazu.
//
// Gesprächszeit: Im kostenlosen LiveKit-Tarif ist das Guthaben pro Monat hart begrenzt.
// Ist es aufgebraucht, bricht ein Gespräch einfach ab. Damit das nicht mitten in einem
// Gespräch passiert, zählt die Funktion die Gesprächsminuten aller Konten zusammen
// (Tabelle "gespraechszeit": nur Monat und Minuten, ohne Konto, Uhrzeit oder Inhalt)
// und stellt keine Eintrittskarte mehr aus, wenn das Monatsbudget erreicht ist.
// Testszenarien verbrauchen dasselbe Guthaben und werden hier NICHT mitgezählt.
// Das Budget deshalb eher vorsichtig ansetzen.
//
// Aufrufe (POST, JSON):
//   {}                                   Eintrittskarte holen (zählt als Gesprächsbeginn)
//   {"aktion":"stand"}                   nur die verbleibende Gesprächszeit abfragen
//   {"aktion":"ende","sitzung":"…","minuten":12}   Dauer eines beendeten Gesprächs melden
//
// Benötigte Secrets (Dashboard: Edge Functions > Secrets):
//   LIVEKIT_URL          z. B. wss://dein-projekt.livekit.cloud
//   LIVEKIT_API_KEY
//   LIVEKIT_API_SECRET
//   AGENT_NAME           optional, Standard: wegbegleiter
//   ERLAUBTE_HERKUNFT    optional, nur nötig, wenn die Web-App auf eine andere Adresse umzieht
//   MONATS_MINUTEN       optional, Gesprächsminuten pro Monat für alle zusammen. Standard: 40.
//                        0 schaltet die Grenze ab (zum Beispiel nach einem Tarifwechsel).
//
// Beim Deployen "JWT prüfen" (verify_jwt) AUSschalten: Die Funktion prüft die Anmeldung selbst.

import "jsr:@supabase/functions-js/edge-runtime.d.ts";
import { createClient } from "npm:@supabase/supabase-js@2";
import { AccessToken, RoomAgentDispatch, RoomConfiguration } from "npm:livekit-server-sdk@2";

const AGENT_NAME = Deno.env.get("AGENT_NAME") ?? "wegbegleiter";
// Nur diese Web-Adresse darf Eintrittskarten anfordern (GitHub Pages dieses Repositories).
const ERLAUBTE_HERKUNFT = Deno.env.get("ERLAUBTE_HERKUNFT") ?? "https://lauri96.github.io";

// Gesprächszeit pro Monat (alle Konten zusammen). 0 = keine Grenze.
const MONATS_MINUTEN = Math.max(0, Number.parseInt(Deno.env.get("MONATS_MINUTEN") ?? "40", 10) || 0);
// Unter so vielen Restminuten beginnt kein neues Gespräch mehr.
const MINDEST_REST = 3;
// So viele Minuten werden beim Start vorgemerkt, bis die tatsächliche Dauer gemeldet ist.
const RESERVE = 10;

const corsHeaders = {
  "Access-Control-Allow-Origin": ERLAUBTE_HERKUNFT,
  "Access-Control-Allow-Headers": "authorization, x-client-info, apikey, content-type",
  "Access-Control-Allow-Methods": "POST, OPTIONS",
  "Vary": "Origin",
};

function antwort(status: number, inhalt: Record<string, unknown>): Response {
  return new Response(JSON.stringify(inhalt), {
    status,
    headers: { ...corsHeaders, "Content-Type": "application/json", "Cache-Control": "no-store" },
  });
}

// Neue Projekte haben "publishable keys", ältere den "anon key". Beides funktioniert.
function oeffentlicherSchluessel(): string {
  const neu = Deno.env.get("SUPABASE_PUBLISHABLE_KEYS");
  if (neu) {
    try {
      const schluessel = JSON.parse(neu);
      if (typeof schluessel?.default === "string") return schluessel.default;
    } catch (_) {
      // weiter mit dem alten Schlüssel
    }
  }
  return Deno.env.get("SUPABASE_ANON_KEY") ?? "";
}

Deno.serve(async (req: Request) => {
  if (req.method === "OPTIONS") return new Response("ok", { headers: corsHeaders });
  if (req.method !== "POST") return antwort(405, { fehler: "Nur POST erlaubt" });

  // 1) Ist die Person angemeldet?
  const kopf = req.headers.get("Authorization") ?? "";
  const nutzerToken = kopf.startsWith("Bearer ") ? kopf.slice(7) : "";
  if (!nutzerToken) return antwort(401, { fehler: "Nicht angemeldet" });

  const supabase = createClient(Deno.env.get("SUPABASE_URL") ?? "", oeffentlicherSchluessel(), {
    auth: { persistSession: false, autoRefreshToken: false },
  });
  const { data, error } = await supabase.auth.getUser(nutzerToken);
  if (error || !data?.user) return antwort(401, { fehler: "Anmeldung ungültig oder abgelaufen" });

  // 2) Gesprächszeit. Die Datenbank-Funktionen laufen mit der Anmeldung der Person,
  //    gespeichert wird aber nichts, was auf sie zeigt.
  let auftrag: Record<string, unknown> = {};
  try {
    const roh = await req.json();
    if (roh && typeof roh === "object") auftrag = roh as Record<string, unknown>;
  } catch (_) {
    // kein oder kein gültiger Inhalt: normaler Gesprächsbeginn
  }
  const zeit = createClient(Deno.env.get("SUPABASE_URL") ?? "", oeffentlicherSchluessel(), {
    auth: { persistSession: false, autoRefreshToken: false },
    global: { headers: { Authorization: `Bearer ${nutzerToken}` } },
  });

  if (auftrag.aktion === "ende") {
    const sitzung = typeof auftrag.sitzung === "string" ? auftrag.sitzung : "";
    const minuten = Number.isFinite(auftrag.minuten) ? Math.round(auftrag.minuten as number) : 0;
    if (/^[0-9a-f-]{36}$/i.test(sitzung)) {
      await zeit.rpc("gespraechszeit_beenden", { sitzung, dauer: minuten });
    }
    return antwort(200, { ok: true });
  }

  // Restminuten in diesem Monat. null: keine Grenze oder gerade nicht ermittelbar.
  let rest: number | null = null;
  if (MONATS_MINUTEN > 0) {
    const { data: verbraucht, error: zeitFehler } = await zeit.rpc("gespraechszeit_verbraucht");
    if (zeitFehler || typeof verbraucht !== "number") {
      // Lieber ein Gespräch ohne Zeitangabe als gar keines. Ohne Inhalt protokollieren.
      console.warn("Gesprächszeit nicht ermittelbar");
    } else {
      rest = Math.max(0, MONATS_MINUTEN - verbraucht);
    }
  }

  if (auftrag.aktion === "stand") {
    return antwort(200, { kontingent: { rest_minuten: rest, monat_minuten: MONATS_MINUTEN || null } });
  }

  if (rest !== null && rest < MINDEST_REST) {
    return antwort(429, { fehler: "kontingent", kontingent: { rest_minuten: rest } });
  }

  // 3) Eintrittskarte für LiveKit ausstellen
  const url = Deno.env.get("LIVEKIT_URL");
  const key = Deno.env.get("LIVEKIT_API_KEY");
  const secret = Deno.env.get("LIVEKIT_API_SECRET");
  if (!url || !key || !secret) {
    return antwort(500, { fehler: "LiveKit-Secrets fehlen in den Edge-Function-Secrets" });
  }

  // Zufällige Namen: LiveKit erfährt weder E-Mail noch Nutzer-ID.
  const raum = `sitzung-${crypto.randomUUID()}`;
  const identitaet = `gast-${crypto.randomUUID().slice(0, 8)}`;

  const karte = new AccessToken(key, secret, { identity: identitaet, ttl: "10m" });
  karte.addGrant({
    room: raum,
    roomJoin: true,
    canPublish: true,
    canPublishData: true,
    canSubscribe: true,
  });
  karte.roomConfig = new RoomConfiguration({
    agents: [new RoomAgentDispatch({ agentName: AGENT_NAME })],
  });

  // Gesprächsbeginn vormerken. Die tatsächliche Dauer meldet der Browser am Ende.
  let sitzung: string | null = null;
  if (rest !== null) {
    const { data: kennung } = await zeit.rpc("gespraechszeit_beginnen", { reserve: Math.min(RESERVE, Math.max(1, rest)) });
    if (typeof kennung === "string") sitzung = kennung;
  }

  return antwort(200, {
    serverUrl: url,
    participantToken: await karte.toJwt(),
    kontingent: { rest_minuten: rest, sitzung },
  });
});
