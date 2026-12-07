-- grading_jobs: one grading job per completed Session, the source of truth for the Grader
-- (ADR 0006). Completing a Session inserts the job. A Supabase database webhook on INSERT
-- (set up in the dashboard, see docs/agents/modal.md) starts it on Modal, and a Modal cron
-- retries jobs stuck in `pending`. Users read their job's status; only the service role
-- moves it along (ADR 0009).

create type public.grading_job_status as enum ('pending', 'running', 'done', 'failed');

create table public.grading_jobs (
  id uuid primary key default gen_random_uuid(),
  -- One job per Session: running a Session's grading twice can never make two results.
  session_id uuid not null unique references public.sessions (id) on delete cascade,
  status public.grading_job_status not null default 'pending',
  -- The Grader's output. Set exactly when the job is done.
  result jsonb,
  -- Why the job failed. Set exactly when it failed. Users cannot read it.
  error text,
  created_at timestamptz not null default now(),
  started_at timestamptz,
  finished_at timestamptz,
  check ((status = 'done') = (result is not null)),
  check ((status = 'failed') = (error is not null))
);

-- The cron looks for old pending jobs.
create index grading_jobs_pending_created_at_idx
  on public.grading_jobs (created_at) where status = 'pending';

alter table public.grading_jobs enable row level security;

-- Status moves one way: pending -> running -> done | failed. done and failed are final, and
-- so is everything else about the row, so a result is written once. The timestamps are set
-- here, never by the caller.
create function public.enforce_grading_job_transition()
returns trigger
language plpgsql
as $$
begin
  if old.status in ('done', 'failed') then
    raise exception 'Grading job is % and cannot change', old.status
      using errcode = 'check_violation';
  end if;
  if new.status is distinct from old.status then
    if not (old.status = 'pending' and new.status = 'running'
         or old.status = 'running' and new.status in ('done', 'failed')) then
      raise exception 'Grading job cannot go from % to %', old.status, new.status
        using errcode = 'check_violation';
    end if;
    if new.status = 'running' then
      new.started_at := now();
    else
      new.finished_at := now();
    end if;
  end if;
  return new;
end;
$$;

create trigger grading_jobs_enforce_transition
  before update on public.grading_jobs
  for each row execute function public.enforce_grading_job_transition();

-- Completing a Session inserts its grading job. Runs as the table owner, because nobody
-- else may insert into grading_jobs.
create function public.create_grading_job()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
begin
  insert into public.grading_jobs (session_id) values (new.id)
  on conflict (session_id) do nothing;
  return new;
end;
$$;

create trigger sessions_create_grading_job
  after update of status on public.sessions
  for each row
  when (new.status = 'completed' and old.status is distinct from new.status)
  execute function public.create_grading_job();

-- Privileges -------------------------------------------------------------------

revoke all on public.grading_jobs from anon, authenticated, service_role;
revoke all on function public.create_grading_job() from public, anon, authenticated;

-- Users read their job's status and result, but not the error text.
grant select (id, session_id, status, result, created_at, started_at, finished_at)
  on public.grading_jobs to authenticated;
grant select on public.grading_jobs to service_role;
grant update (status, result, error) on public.grading_jobs to service_role;

create policy "grading_jobs: read own"
  on public.grading_jobs for select to authenticated
  using (exists (
    select 1 from public.sessions s
    where s.id = grading_jobs.session_id and s.owner_id = (select auth.uid())
  ));
