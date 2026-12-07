-- Judgements and Band Distributions: what the Judge decided for each Criterion of a Session.
-- The Grader (service role) writes them once; the owner of the Session reads them for the
-- Report. Nobody can edit or delete them (ADR 0009).

-- One Judge sample of one Criterion in one Session. A Criterion is judged several times to get
-- a Band Distribution (ADR 0004), so there is one row per sample.
create table public.judgements (
  id uuid primary key default gen_random_uuid(),
  session_id uuid not null references public.sessions (id) on delete cascade,
  criterion_key text not null check (criterion_key ~ '^[a-z0-9]+(_[a-z0-9]+)*$'),
  sample smallint not null check (sample >= 0),
  band smallint not null check (band between 0 and 3),
  -- Quotes that passed the Evidence check: [{quote, turn_seq, timestamp}].
  evidence jsonb not null default '[]'::jsonb check (jsonb_typeof(evidence) = 'array'),
  -- Quotes the Judge gave that failed the check: [{quote, reason}]. Kept for debugging, never shown.
  rejected_quotes jsonb not null default '[]'::jsonb check (jsonb_typeof(rejected_quotes) = 'array'),
  -- What the Judge says is missing from the Candidate's answer.
  missing jsonb not null default '[]'::jsonb check (jsonb_typeof(missing) = 'array'),
  -- True exactly when no quote survived the Evidence check.
  flagged boolean not null,
  -- Which prompt and model produced it, for example `judge-v1`.
  prompt_version text not null,
  model text not null,
  created_at timestamptz not null default now(),
  -- Re-running a grading job can never make a second copy of a sample.
  unique (session_id, criterion_key, sample),
  check (flagged = (jsonb_array_length(evidence) = 0))
);

-- The Band Distribution of one Criterion in one Session, computed in code from its Judgements.
create table public.band_distributions (
  session_id uuid not null references public.sessions (id) on delete cascade,
  criterion_key text not null check (criterion_key ~ '^[a-z0-9]+(_[a-z0-9]+)*$'),
  -- How many samples counted.
  n smallint not null check (n >= 1),
  -- Samples per Band, for example {"0": 0, "1": 1, "2": 2, "3": 0}.
  counts jsonb not null check (jsonb_typeof(counts) = 'object'),
  modal_band smallint not null check (modal_band between 0 and 3),
  expected_points numeric not null check (expected_points >= 0),
  -- Highest minus lowest Band seen: 0 means the Judge agreed with itself.
  spread smallint not null check (spread between 0 and 3),
  created_at timestamptz not null default now(),
  primary key (session_id, criterion_key)
);

alter table public.judgements enable row level security;
alter table public.band_distributions enable row level security;

-- Privileges -------------------------------------------------------------------

revoke all on public.judgements, public.band_distributions
  from anon, authenticated, service_role;

grant select on public.judgements, public.band_distributions to authenticated;
-- The service role writes a row once. It cannot update or delete, so a Judgement is final.
grant select, insert on public.judgements, public.band_distributions to service_role;

-- Row-level security -----------------------------------------------------------

create policy "judgements: read own"
  on public.judgements for select to authenticated
  using (exists (
    select 1 from public.sessions s
    where s.id = judgements.session_id and s.owner_id = (select auth.uid())
  ));

create policy "band_distributions: read own"
  on public.band_distributions for select to authenticated
  using (exists (
    select 1 from public.sessions s
    where s.id = band_distributions.session_id and s.owner_id = (select auth.uid())
  ));
