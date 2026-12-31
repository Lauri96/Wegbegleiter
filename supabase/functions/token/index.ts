// Supabase Edge Function "token"
//
// Aufgabe: Nur angemeldete (von dir angelegte) Personen bekommen eine Eintrittskarte
// für ein Gespräch. Die Funktion prüft die Anmeldung, erzeugt einen frischen Raum und
// bestellt den Agenten "wegbegleiter" dazu. Sie speichert nichts.
//
// Benötigte Secrets (Dashboard: Edge Functions > Secrets):
//   LIVEKIT_URL          z. B. wss://dein-projekt.livekit.cloud
//   LIVEKIT_API_KEY
//   LIVEKIT_API_SECRET
//   AGENT_NAME           optional, Standard: wegbegleiter
//   ERLAUBTE_HERKUNFT    optional, nur nötig, wenn die Web-App auf eine andere Adresse umzieht
//
// Beim Deployen "JWT prüfen" (verify_jwt) AUSschalten: Die Funktion prüft die Anmeldung selbst.

import "jsr:@supabase/functions-js/edge-runtime.d.ts";
import { createClient } from "npm:@supabase/supabase-js@2";
import { AccessToken, RoomAgentDispatch, RoomConfiguration } from "npm:livekit-server-sdk@2";

const AGENT_NAME = Deno.env.get("AGENT_NAME") ?? "wegbegleiter";
// Nur diese Web-Adresse darf Eintrittskarten anfordern (GitHub Pages dieses Repositories).
const ERLAUBTE_HERKUNFT = Deno.env.get("ERLAUBTE_HERKUNFT") ?? "https://lauri96.github.io";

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

  // 2) Eintrittskarte für LiveKit ausstellen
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

  return antwort(200, { serverUrl: url, participantToken: await karte.toJwt() });
});
