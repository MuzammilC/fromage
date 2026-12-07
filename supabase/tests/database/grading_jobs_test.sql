begin;
create extension if not exists pgtap with schema extensions;
select plan(30);

insert into auth.users (id, instance_id, aud, role, email, email_confirmed_at)
values
  ('aaaaaaaa-0000-0000-0000-000000000001', '00000000-0000-0000-0000-000000000000', 'authenticated', 'authenticated', 'alice@example.com', now()),
  ('bbbbbbbb-0000-0000-0000-000000000002', '00000000-0000-0000-0000-000000000000', 'authenticated', 'authenticated', 'bob@example.com', now());

insert into public.sessions (id, owner_id, exam_definition_ref, mode, medium)
values
  ('aaaaaaaa-1111-0000-0000-000000000001', 'aaaaaaaa-0000-0000-0000-000000000001', 'delf-a2@1', 'mock', 'text'),
  ('bbbbbbbb-1111-0000-0000-000000000002', 'bbbbbbbb-0000-0000-0000-000000000002', 'delf-a2@1', 'mock', 'text'),
  ('bbbbbbbb-1111-0000-0000-000000000003', 'bbbbbbbb-0000-0000-0000-000000000002', 'delf-a2@1', 'mock', 'text');

select is((select count(*)::int from public.grading_jobs), 0, 'a Session in progress has no grading job');

-- Completing a Session, as the agent does (service role), inserts its job.
set local role service_role;
update public.sessions set status = 'completed' where id = 'aaaaaaaa-1111-0000-0000-000000000001';
update public.sessions set status = 'completed' where id = 'bbbbbbbb-1111-0000-0000-000000000002';
update public.sessions set status = 'abandoned' where id = 'bbbbbbbb-1111-0000-0000-000000000003';

select is((select count(*)::int from public.grading_jobs), 2, 'completing a Session inserts one job');
select is(
  (select count(*)::int from public.grading_jobs where session_id = 'bbbbbbbb-1111-0000-0000-000000000003'),
  0, 'abandoning a Session inserts no job');
select is(
  (select status::text from public.grading_jobs where session_id = 'aaaaaaaa-1111-0000-0000-000000000001'),
  'pending', 'a new job is pending');

-- The Grader moves a job along: pending -> running -> done.
select is_empty(
  $$update public.grading_jobs set status = 'running'
    where session_id = 'aaaaaaaa-1111-0000-0000-000000000001' and status = 'running' returning 1$$,
  'claiming a job that is not pending changes nothing');
select isnt_empty(
  $$update public.grading_jobs set status = 'running'
    where session_id = 'aaaaaaaa-1111-0000-0000-000000000001' and status = 'pending' returning 1$$,
  'the service role can claim a pending job');
select isnt(
  (select started_at from public.grading_jobs where session_id = 'aaaaaaaa-1111-0000-0000-000000000001'),
  null, 'claiming a job sets started_at');
select throws_ok(
  $$update public.grading_jobs set status = 'done'
    where session_id = 'aaaaaaaa-1111-0000-0000-000000000001'$$,
  '23514', null, 'a job cannot be done without a result');
select lives_ok(
  $$update public.grading_jobs set status = 'done', result = '{"judge":"placeholder"}'
    where session_id = 'aaaaaaaa-1111-0000-0000-000000000001'$$,
  'a running job can be finished with a result');
select isnt(
  (select finished_at from public.grading_jobs where session_id = 'aaaaaaaa-1111-0000-0000-000000000001'),
  null, 'finishing a job sets finished_at');
select throws_ok(
  $$update public.grading_jobs set result = '{"judge":"other"}'
    where session_id = 'aaaaaaaa-1111-0000-0000-000000000001'$$,
  '23514', null, 'a finished job''s result cannot be rewritten');
select throws_ok(
  $$update public.grading_jobs set status = 'running'
    where session_id = 'aaaaaaaa-1111-0000-0000-000000000001'$$,
  '23514', null, 'a done job cannot run again');

-- Other transitions.
select throws_ok(
  $$update public.grading_jobs set status = 'failed', error = 'boom'
    where session_id = 'bbbbbbbb-1111-0000-0000-000000000002'$$,
  '23514', null, 'a pending job cannot fail without having run');
select lives_ok(
  $$update public.grading_jobs set status = 'running'
    where session_id = 'bbbbbbbb-1111-0000-0000-000000000002'$$,
  'the second job is claimed');
select throws_ok(
  $$update public.grading_jobs set status = 'failed'
    where session_id = 'bbbbbbbb-1111-0000-0000-000000000002'$$,
  '23514', null, 'a job cannot fail without a reason');
select lives_ok(
  $$update public.grading_jobs set status = 'failed', error = 'RuntimeError: boom'
    where session_id = 'bbbbbbbb-1111-0000-0000-000000000002'$$,
  'a running job can fail with a reason');
select throws_ok(
  $$update public.grading_jobs set status = 'pending'
    where session_id = 'bbbbbbbb-1111-0000-0000-000000000002'$$,
  '23514', null, 'a failed job stays failed');

-- The service role cannot create, delete or re-point jobs.
select throws_ok(
  $$insert into public.grading_jobs (session_id) values ('bbbbbbbb-1111-0000-0000-000000000003')$$,
  '42501', null, 'the service role cannot insert a job');
select throws_ok(
  $$delete from public.grading_jobs$$,
  '42501', null, 'the service role cannot delete a job');
select throws_ok(
  $$update public.grading_jobs set session_id = 'bbbbbbbb-1111-0000-0000-000000000003'$$,
  '42501', null, 'the service role cannot move a job to another Session');

-- Users read their own job's status, and nobody else's.
reset role;
set local role authenticated;
select set_config('request.jwt.claims', '{"sub":"aaaaaaaa-0000-0000-0000-000000000001","role":"authenticated"}', true);

select is((select count(*)::int from public.grading_jobs), 1, 'Alice reads only her own job');
select is((select status::text from public.grading_jobs), 'done', 'Alice sees the status of her job');
select is((select result ->> 'judge' from public.grading_jobs), 'placeholder', 'Alice sees the result of her job');
select throws_ok(
  $$select error from public.grading_jobs$$,
  '42501', null, 'Alice cannot read the error text');
select throws_ok(
  $$insert into public.grading_jobs (session_id) values ('bbbbbbbb-1111-0000-0000-000000000003')$$,
  '42501', null, 'a User cannot insert a job');
select throws_ok(
  $$update public.grading_jobs set status = 'pending'$$,
  '42501', null, 'a User cannot change a job');
select throws_ok(
  $$delete from public.grading_jobs$$,
  '42501', null, 'a User cannot delete a job');

-- Bob sees his own job, not Alice''s.
select set_config('request.jwt.claims', '{"sub":"bbbbbbbb-0000-0000-0000-000000000002","role":"authenticated"}', true);
select is(
  (select count(*)::int from public.grading_jobs where session_id = 'aaaaaaaa-1111-0000-0000-000000000001'),
  0, 'Bob cannot read Alice''s job');

-- Signed-out visitors get nothing.
reset role;
set local role anon;
select throws_ok(
  $$select count(*) from public.grading_jobs$$,
  '42501', null, 'anon cannot read jobs');

-- One job per Session, even for the table owner.
reset role;
select throws_ok(
  $$insert into public.grading_jobs (session_id) values ('aaaaaaaa-1111-0000-0000-000000000001')$$,
  '23505', null, 'a Session has at most one job');

select * from finish();
rollback;
