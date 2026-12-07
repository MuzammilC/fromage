begin;
create extension if not exists pgtap with schema extensions;
select plan(23);

insert into auth.users (id, instance_id, aud, role, email, email_confirmed_at)
values
  ('aaaaaaaa-0000-0000-0000-000000000001', '00000000-0000-0000-0000-000000000000', 'authenticated', 'authenticated', 'alice@example.com', now()),
  ('bbbbbbbb-0000-0000-0000-000000000002', '00000000-0000-0000-0000-000000000000', 'authenticated', 'authenticated', 'bob@example.com', now());

insert into public.sessions (id, owner_id, exam_definition_ref, mode, medium)
values
  ('aaaaaaaa-1111-0000-0000-000000000001', 'aaaaaaaa-0000-0000-0000-000000000001', 'delf-a2-tp@1', 'mock', 'text'),
  ('bbbbbbbb-1111-0000-0000-000000000002', 'bbbbbbbb-0000-0000-0000-000000000002', 'delf-a2-tp@1', 'mock', 'text');

-- The Grader (service role) writes Alice's and Bob's Judgements.
set local role service_role;

select lives_ok(
  $$insert into public.judgements
      (session_id, criterion_key, sample, band, evidence, missing, flagged, prompt_version, model)
    values
      ('aaaaaaaa-1111-0000-0000-000000000001', 'lexique', 0, 2,
       '[{"quote":"J''habite à Lyon","turn_seq":2,"timestamp":"2026-01-01T00:00:00Z"}]',
       '["connectors"]', false, 'judge-v1', 'claude-sonnet-5-5')$$,
  'the service role can write a Judgement');
select lives_ok(
  $$insert into public.judgements
      (session_id, criterion_key, sample, band, flagged, prompt_version, model)
    values
      ('aaaaaaaa-1111-0000-0000-000000000001', 'lexique', 1, 1, true, 'judge-v1', 'claude-sonnet-5-5')$$,
  'a Judgement with no Evidence can be written when it is flagged');
select lives_ok(
  $$insert into public.judgements
      (session_id, criterion_key, sample, band, evidence, flagged, prompt_version, model)
    values
      ('bbbbbbbb-1111-0000-0000-000000000002', 'lexique', 0, 3,
       '[{"quote":"Bonjour","turn_seq":1,"timestamp":"2026-01-01T00:00:00Z"}]',
       false, 'judge-v1', 'claude-sonnet-5-5')$$,
  'the service role can write a Judgement for another Session');
select lives_ok(
  $$insert into public.band_distributions
      (session_id, criterion_key, n, counts, modal_band, expected_points, spread)
    values
      ('aaaaaaaa-1111-0000-0000-000000000001', 'lexique', 2, '{"0":0,"1":1,"2":1,"3":0}', 1, 2, 1)$$,
  'the service role can write a Band Distribution');

-- Written once, never twice.
select throws_ok(
  $$insert into public.judgements
      (session_id, criterion_key, sample, band, evidence, flagged, prompt_version, model)
    values
      ('aaaaaaaa-1111-0000-0000-000000000001', 'lexique', 0, 3,
       '[{"quote":"x","turn_seq":1,"timestamp":"2026-01-01T00:00:00Z"}]',
       false, 'judge-v1', 'claude-sonnet-5-5')$$,
  '23505', null, 'a sample cannot be written twice');
select lives_ok(
  $$insert into public.judgements
      (session_id, criterion_key, sample, band, flagged, prompt_version, model)
    values
      ('aaaaaaaa-1111-0000-0000-000000000001', 'lexique', 0, 3, true, 'judge-v1', 'claude-sonnet-5-5')
    on conflict (session_id, criterion_key, sample) do nothing$$,
  'writing a sample again with ON CONFLICT DO NOTHING is allowed');
select is(
  (select band::int from public.judgements
    where session_id = 'aaaaaaaa-1111-0000-0000-000000000001' and sample = 0),
  2, 'writing a sample again leaves the first one unchanged');
select throws_ok(
  $$insert into public.band_distributions
      (session_id, criterion_key, n, counts, modal_band, expected_points, spread)
    values
      ('aaaaaaaa-1111-0000-0000-000000000001', 'lexique', 3, '{}', 2, 3, 0)$$,
  '23505', null, 'a Criterion has one Band Distribution per Session');

-- Shape checks.
select throws_ok(
  $$insert into public.judgements
      (session_id, criterion_key, sample, band, flagged, prompt_version, model)
    values
      ('aaaaaaaa-1111-0000-0000-000000000001', 'lexique', 5, 4, true, 'judge-v1', 'claude-sonnet-5-5')$$,
  '23514', null, 'a Band is 0 to 3');
select throws_ok(
  $$insert into public.judgements
      (session_id, criterion_key, sample, band, flagged, prompt_version, model)
    values
      ('aaaaaaaa-1111-0000-0000-000000000001', 'lexique', 6, 2, false, 'judge-v1', 'claude-sonnet-5-5')$$,
  '23514', null, 'a Judgement with no Evidence must be flagged');
select throws_ok(
  $$insert into public.judgements
      (session_id, criterion_key, sample, band, evidence, flagged, prompt_version, model)
    values
      ('aaaaaaaa-1111-0000-0000-000000000001', 'lexique', 7, 2,
       '[{"quote":"x","turn_seq":1,"timestamp":"2026-01-01T00:00:00Z"}]',
       true, 'judge-v1', 'claude-sonnet-5-5')$$,
  '23514', null, 'a Judgement with Evidence cannot be flagged');

-- Final: no edits, no deletes.
select throws_ok(
  $$update public.judgements set band = 3$$,
  '42501', null, 'the service role cannot change a Judgement');
select throws_ok(
  $$delete from public.judgements$$,
  '42501', null, 'the service role cannot delete a Judgement');
select throws_ok(
  $$update public.band_distributions set modal_band = 3$$,
  '42501', null, 'the service role cannot change a Band Distribution');
select throws_ok(
  $$delete from public.band_distributions$$,
  '42501', null, 'the service role cannot delete a Band Distribution');

-- Alice reads her own Judgements and Band Distribution, and only those.
reset role;
set local role authenticated;
select set_config('request.jwt.claims', '{"sub":"aaaaaaaa-0000-0000-0000-000000000001","role":"authenticated"}', true);

select is((select count(*)::int from public.judgements), 2, 'Alice reads only her own Judgements');
select is((select count(*)::int from public.band_distributions), 1, 'Alice reads only her own Band Distribution');
select is(
  (select count(*)::int from public.judgements where session_id = 'bbbbbbbb-1111-0000-0000-000000000002'),
  0, 'Alice cannot read Bob''s Judgements');
select throws_ok(
  $$insert into public.judgements
      (session_id, criterion_key, sample, band, flagged, prompt_version, model)
    values
      ('aaaaaaaa-1111-0000-0000-000000000001', 'lexique', 9, 3, true, 'judge-v1', 'claude-sonnet-5-5')$$,
  '42501', null, 'a User cannot write a Judgement, even for their own Session');
select throws_ok(
  $$update public.judgements set band = 3$$,
  '42501', null, 'a User cannot change a Judgement');
select throws_ok(
  $$delete from public.band_distributions$$,
  '42501', null, 'a User cannot delete a Band Distribution');

-- Bob sees only his.
select set_config('request.jwt.claims', '{"sub":"bbbbbbbb-0000-0000-0000-000000000002","role":"authenticated"}', true);
select is(
  (select count(*)::int from public.judgements where session_id = 'aaaaaaaa-1111-0000-0000-000000000001'),
  0, 'Bob cannot read Alice''s Judgements');

-- Signed-out visitors get nothing.
reset role;
set local role anon;
select throws_ok(
  $$select count(*) from public.judgements$$,
  '42501', null, 'anon cannot read Judgements');

select * from finish();
rollback;
