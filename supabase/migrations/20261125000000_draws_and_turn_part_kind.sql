-- Session records for grading: the Draws offered for each Part, and which Part and
-- kind each Transcript turn belongs to. Users read; only the service role writes (ADR 0009).

create type public.turn_kind as enum ('reply', 'transition', 'relance', 'move_on');

-- Existing turns (the echo Examiner's) are plain replies outside any Part.
alter table public.transcript_turns
  add column part_key text check (part_key is null or part_key ~ '^[a-z0-9]+(_[a-z0-9]+)*$'),
  add column kind public.turn_kind not null default 'reply';

-- draws: the Items offered for a Part of a Session ---------------------------------

create table public.draws (
  id uuid primary key default gen_random_uuid(),
  session_id uuid not null references public.sessions (id) on delete cascade,
  part_key text not null check (part_key ~ '^[a-z0-9]+(_[a-z0-9]+)*$'),
  item_id text not null,
  version integer not null check (version >= 1),
  -- The Item the Candidate kept, when the Part lets them choose.
  chosen boolean not null default false,
  created_at timestamptz not null default now(),
  unique (session_id, part_key, item_id)
);

-- At most one chosen Item per Part of a Session.
create unique index draws_one_chosen_per_part_idx
  on public.draws (session_id, part_key) where chosen;

alter table public.draws enable row level security;

revoke all on public.draws from anon, authenticated, service_role;

grant select on public.draws to authenticated;
grant select, insert, update (chosen) on public.draws to service_role;

create policy "draws: read own"
  on public.draws for select to authenticated
  using (exists (
    select 1 from public.sessions s
    where s.id = draws.session_id and s.owner_id = (select auth.uid())
  ));
