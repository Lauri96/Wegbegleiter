-- Gesprächszeit pro Monat (für die Kontingentgrenze im kostenlosen LiveKit-Tarif).
--
-- Gespeichert wird je Gespräch nur: eine zufällige Kennung, der Monat und die Minuten.
-- Kein Konto, keine Person, keine Uhrzeit, kein Inhalt.
-- Aus dem Browser ist die Tabelle nicht lesbar (Row Level Security ohne Regeln).
-- Zugriff nur über die drei Funktionen unten, und nur für angemeldete Konten.

create table if not exists public.gespraechszeit (
  id uuid primary key default gen_random_uuid(),
  monat text not null check (monat ~ '^\d{4}-\d{2}$'),
  minuten integer not null default 10 check (minuten between 0 and 180)
);

create index if not exists gespraechszeit_monat_idx on public.gespraechszeit (monat);

alter table public.gespraechszeit enable row level security;

comment on table public.gespraechszeit is
  'Gesprächsminuten pro Monat für die Kontingentgrenze. Ohne Bezug zu Konto, Uhrzeit oder Inhalt.';

-- Verbrauchte Minuten im laufenden Monat (UTC).
create or replace function public.gespraechszeit_verbraucht()
returns integer
language sql
stable
security definer
set search_path = ''
as $$
  select coalesce(sum(g.minuten), 0)::integer
  from public.gespraechszeit g
  where g.monat = to_char(now() at time zone 'utc', 'YYYY-MM');
$$;

-- Ein Gespräch beginnt: vorsorglich einige Minuten vormerken. Gibt die Kennung zurück.
create or replace function public.gespraechszeit_beginnen(reserve integer default 10)
returns uuid
language sql
volatile
security definer
set search_path = ''
as $$
  insert into public.gespraechszeit (monat, minuten)
  values (to_char(now() at time zone 'utc', 'YYYY-MM'), least(greatest(coalesce(reserve, 10), 1), 60))
  returning id;
$$;

-- Ein Gespräch ist zu Ende: die vorgemerkten Minuten durch die tatsächlichen ersetzen.
create or replace function public.gespraechszeit_beenden(sitzung uuid, dauer integer)
returns void
language sql
volatile
security definer
set search_path = ''
as $$
  update public.gespraechszeit
  set minuten = least(greatest(coalesce(dauer, 0), 0), 180)
  where id = sitzung;
$$;

revoke all on function public.gespraechszeit_verbraucht() from public, anon;
revoke all on function public.gespraechszeit_beginnen(integer) from public, anon;
revoke all on function public.gespraechszeit_beenden(uuid, integer) from public, anon;
grant execute on function public.gespraechszeit_verbraucht() to authenticated;
grant execute on function public.gespraechszeit_beginnen(integer) to authenticated;
grant execute on function public.gespraechszeit_beenden(uuid, integer) to authenticated;

-- Die Tabelle ist nur über die drei Funktionen erreichbar, nicht direkt aus dem Browser.
revoke all on table public.gespraechszeit from anon, authenticated;
