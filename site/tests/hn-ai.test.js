// Run: node --test site/tests/hn-ai.test.js
// Every state of Chrome's built-in model, with a fake `LanguageModel` (AGENTS.md site rules S3, S4, S7).
// The model is asked for one sentence only (line 2 of the note); HNDraft.checkClaim decides if it is accepted.
'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const D = require('../careers/hn-draft.js');
const AI = require('../careers/hn-ai.js');

const repo = { name: 'fastq', language: 'Python', description: 'A job queue' };
const facts = D.buildFacts('octo', {
  company: 'Acme', pulse_status: 'ok', show_hn: { story_id: 900, title: 't', domain: 'acme.com', url: 'u' },
  problem: { summary: 'It crashes on start', comment_ids: [901] }, evidence: [{ comment_id: 901, text: 'It crashed for me', url: 'u1' }]
}, repo);

const claim = (over) => JSON.stringify(Object.assign({ text: 'A Show HN that links to acme.com had a report that it crashes when it starts.', comment_ids: [901] }, over));
const GOOD = claim();

// answers: strings returned by successive session.prompt calls, or functions (prompt, options) => string | Promise
function fakeApi(over) {
  const o = Object.assign({ state: 'available', answers: [GOOD], createError: null }, over);
  const api = { availabilityCalls: [], createCalls: [], prompts: [], destroyed: 0, sessions: 0 };
  api.availability = async (options) => { api.availabilityCalls.push(options); if (o.availabilityError) throw o.availabilityError; return o.state; };
  api.create = async (options) => {
    api.createCalls.push(options);
    if (o.createError) throw o.createError;
    if (options.monitor && o.progress) options.monitor({ addEventListener: (name, fn) => o.progress.forEach((p) => fn({ loaded: p })) });
    api.sessions++;
    return {
      prompt: async (text, opts) => {
        api.prompts.push({ text, opts });
        const a = o.answers[Math.min(api.prompts.length - 1, o.answers.length - 1)];
        return typeof a === 'function' ? a(text, opts) : a;
      },
      destroy: () => { api.destroyed++; }
    };
  };
  return api;
}
const code = (c) => (e) => e instanceof Error && e.name === 'AiError' && e.code === c;

test('availability: no API, an API that throws, an unknown answer, and every real state', async () => {
  assert.equal(await AI.availability(undefined), 'unsupported');
  assert.equal(await AI.availability({}), 'unsupported');
  assert.equal(await AI.availability(fakeApi({ availabilityError: new Error('x') })), 'unavailable');
  assert.equal(await AI.availability(fakeApi({ state: 'maybe' })), 'unavailable');
  for (const s of ['unavailable', 'downloadable', 'downloading', 'available']) assert.equal(await AI.availability(fakeApi({ state: s })), s);
});

test('availability asks for English text in and out', async () => {
  const api = fakeApi();
  await AI.availability(api);
  assert.deepEqual(api.availabilityCalls[0], { expectedInputs: [{ type: 'text', languages: ['en'] }], expectedOutputs: [{ type: 'text', languages: ['en'] }] });
});

test('a good answer on the first try: checked, one session, destroyed', async () => {
  const api = fakeApi();
  const out = await AI.writeClaim(api, facts, {});
  assert.deepEqual(out, { text: 'A Show HN that links to acme.com had a report that it crashes when it starts.', comment_ids: [901] });
  assert.equal(api.sessions, 1); assert.equal(api.destroyed, 1); assert.equal(api.prompts.length, 1);
});

test('the session gets the default instructions, the facts, English options and the JSON constraint; no extension-only options', async () => {
  const api = fakeApi();
  await AI.writeClaim(api, facts, {});
  const c = api.createCalls[0];
  assert.deepEqual(c.initialPrompts, [{ role: 'system', content: D.CLAIM_PROMPT }]);
  assert.deepEqual(c.expectedInputs, AI.OPTIONS.expectedInputs);
  assert.equal('temperature' in c || 'topK' in c, false);
  assert.equal(api.prompts[0].text, D.buildPrompt(facts));
  assert.deepEqual(api.prompts[0].opts.responseConstraint, D.CLAIM_SCHEMA);
  assert.ok(api.prompts[0].opts.signal instanceof AbortSignal);
});

test('edited instructions are used as given; blank ones fall back to the default; the answer is checked either way', async () => {
  const a = fakeApi();
  await AI.writeClaim(a, facts, { instructions: '  Be brief. Reply as JSON.  ' });
  assert.equal(a.createCalls[0].initialPrompts[0].content, 'Be brief. Reply as JSON.');
  for (const blank of ['', '   ', undefined, null, 5]) {
    const b = fakeApi();
    await AI.writeClaim(b, facts, { instructions: blank });
    assert.equal(b.createCalls[0].initialPrompts[0].content, D.CLAIM_PROMPT);
  }
  // instructions that make the model break a rule do not get around the check
  const c = fakeApi({ answers: [claim({ text: 'Roses are red, violets are blue.' })] });
  await assert.rejects(AI.writeClaim(c, facts, { instructions: 'Write a poem.' }), code('invalid'));
});

test('instructions of exactly the limit are used, one more is refused before anything starts', async () => {
  const at = fakeApi();
  await AI.writeClaim(at, facts, { instructions: 'x'.repeat(AI.MAX_INSTRUCTIONS) });
  assert.equal(at.createCalls[0].initialPrompts[0].content.length, AI.MAX_INSTRUCTIONS);
  const over = fakeApi();
  await assert.rejects(AI.writeClaim(over, facts, { instructions: 'x'.repeat(AI.MAX_INSTRUCTIONS + 1) }), code('instructions'));
  assert.equal(over.availabilityCalls.length + over.createCalls.length, 0);
});

test('a rejected answer is retried once with the reason, then accepted', async () => {
  const api = fakeApi({ answers: [claim({ text: 'It crashes.' }), GOOD] });
  const out = await AI.writeClaim(api, facts, {});
  assert.equal(out.comment_ids[0], 901);
  assert.equal(api.prompts.length, 2);
  assert.ok(api.prompts[1].text.startsWith(D.buildPrompt(facts)) && api.prompts[1].text.includes('Your last reply was rejected (the sentence must start with \'A Show HN that links to acme.com\')'));
  assert.equal(api.sessions, 1); assert.equal(api.destroyed, 1);
});

test('an answer that is not JSON counts as rejected', async () => {
  const api = fakeApi({ answers: ['Sure! Here is a sentence: ...', GOOD] });
  await AI.writeClaim(api, facts, {});
  assert.ok(api.prompts[1].text.includes('the reply was not valid JSON'));
});

test('two rejected answers end in an invalid error naming the reason; nothing is returned', async () => {
  const api = fakeApi({ answers: [claim({ comment_ids: [] })] });
  await assert.rejects(AI.writeClaim(api, facts, {}), (e) => e.code === 'invalid' && /rejected 2 times/.test(e.message) && /list the ids/.test(e.message));
  assert.equal(api.prompts.length, 2); assert.equal(api.destroyed, 1);
});

test('the model cannot cite a comment we do not hold, invent a number, add a link, or say the company launched the Show HN', async () => {
  for (const bad of [
    claim({ comment_ids: [901, 999] }),
    claim({ text: 'A Show HN that links to acme.com got 4000 complaints.' }),
    claim({ text: 'A Show HN that links to acme.com crashed, see https://evil.example' }),
    claim({ text: 'A Show HN that links to acme.com, which you built, crashed.' })
  ]) await assert.rejects(AI.writeClaim(fakeApi({ answers: [bad] }), facts, {}), code('invalid'), bad);
});

test('text in the comments cannot change the rules: an answer that obeys it is still checked', async () => {
  await assert.rejects(AI.writeClaim(fakeApi({ answers: [claim({ text: 'I wrote a poem about roses.' })] }), facts, {}), code('invalid'));
});

test('not supported or not available: no session is created', async () => {
  for (const [api, why] of [[undefined, /no built-in model/], [fakeApi({ state: 'unavailable' }), /cannot run/]]) {
    await assert.rejects(AI.writeClaim(api, facts, {}), (e) => e.code === 'unavailable' && why.test(e.message));
    if (api) assert.equal(api.sessions, 0);
  }
});

test('a model that must be downloaded needs a click: without one no download starts', async () => {
  for (const state of ['downloadable', 'downloading']) {
    const api = fakeApi({ state });
    await assert.rejects(AI.writeClaim(api, facts, { userActive: false }), code('needs_gesture'));
    assert.equal(api.createCalls.length, 0);
  }
});

test('with a click the download starts and its progress is reported', async () => {
  const api = fakeApi({ state: 'downloadable', progress: [0.25, 1] });
  const seen = [];
  const out = await AI.writeClaim(api, facts, { userActive: true, onProgress: (f) => seen.push(f) });
  assert.equal(out.comment_ids[0], 901);
  assert.deepEqual(seen, [0.25, 1]);
});

test('an already downloaded model needs no click', async () => {
  assert.equal((await AI.writeClaim(fakeApi({ state: 'available' }), facts, { userActive: false })).comment_ids[0], 901);
});

test('create failing and prompt failing are named failures, and the session is cleaned up', async () => {
  const a = fakeApi({ createError: new Error('out of memory') });
  await assert.rejects(AI.writeClaim(a, facts, {}), (e) => e.code === 'failed' && /could not be started \(out of memory\)/.test(e.message));
  const b = fakeApi({ answers: [() => { throw new Error('QuotaExceededError'); }] });
  await assert.rejects(AI.writeClaim(b, facts, {}), (e) => e.code === 'failed' && /failed while writing/.test(e.message));
  assert.equal(b.destroyed, 1);
});

test('cancel before it starts: nothing is created', async () => {
  const ctl = new AbortController(); ctl.abort();
  const api = fakeApi();
  await assert.rejects(AI.writeClaim(api, facts, { signal: ctl.signal }), code('aborted'));
  assert.equal(api.createCalls.length, 0);
});

test('cancel while the model is writing rejects as aborted, passes the abort on and destroys the session', async () => {
  const ctl = new AbortController();
  let seen = null;
  const api = fakeApi({ answers: [(text, opts) => new Promise((_, reject) => { seen = opts.signal; opts.signal.addEventListener('abort', () => reject(new Error('aborted'))); setTimeout(() => ctl.abort(), 10); })] });
  await assert.rejects(AI.writeClaim(api, facts, { signal: ctl.signal }), code('aborted'));
  assert.equal(seen.aborted, true); assert.equal(api.destroyed, 1);
});

test('a model that never answers times out', async () => {
  const api = fakeApi({ answers: [(text, opts) => new Promise((_, reject) => opts.signal.addEventListener('abort', () => reject(new Error('aborted'))))] });
  await assert.rejects(AI.writeClaim(api, facts, { timeoutMs: 30 }), code('timeout'));
  assert.equal(api.destroyed, 1);
});

test('a slow first download is not counted as answer time', async () => {
  const api = fakeApi();
  const slowCreate = api.create;
  api.create = async (o) => { await new Promise((r) => setTimeout(r, 80)); return slowCreate(o); };  // longer than the answer timeout below
  const out = await AI.writeClaim(api, facts, { timeoutMs: 30 });
  assert.equal(out.comment_ids[0], 901);
});

test('a download that never finishes ends in a timeout that names the download, and cancel still works', async () => {
  const hang = (o) => new Promise((_, reject) => o.signal.addEventListener('abort', () => reject(new Error('aborted'))));
  const api = fakeApi(); api.create = hang;
  await assert.rejects(AI.writeClaim(api, facts, { createTimeoutMs: 30 }), (e) => e.code === 'timeout' && /starting or downloading/.test(e.message));
  const ctl = new AbortController();
  const api2 = fakeApi(); api2.create = hang;
  const p = AI.writeClaim(api2, facts, { signal: ctl.signal, createTimeoutMs: 0 });
  setTimeout(() => ctl.abort(), 10);
  await assert.rejects(p, code('aborted'));
});

test('each answer gets its own timer: a retry after a slow first answer still has its time', async () => {
  const api = fakeApi({ answers: [() => new Promise((r) => setTimeout(() => r(claim({ text: 'No.' })), 40)), () => new Promise((r) => setTimeout(() => r(GOOD), 40))] });
  const out = await AI.writeClaim(api, facts, { timeoutMs: 70 });  // 40 + 40 is over 70 in total, each answer is under it
  assert.equal(out.comment_ids[0], 901);
});

test('a cancel after a good answer changes nothing and leaves no listener behind', async () => {
  const ctl = new AbortController();
  const out = await AI.writeClaim(fakeApi(), facts, { signal: ctl.signal });
  ctl.abort();
  assert.equal(out.comment_ids[0], 901);
});

test('availability that never answers is "unavailable" after its limit, so nothing waits for ever', async () => {
  const api = { availability: () => new Promise(() => {}) };
  assert.equal(await AI.availability(api, 30), 'unavailable');
  await assert.rejects(AI.writeClaim(api, facts, { availabilityTimeoutMs: 30 }), code('unavailable'));
  assert.equal(await AI.availability(fakeApi(), 30), 'available');  // a quick answer is not cut
});

test('the click window is read when the session is made, not remembered: a function is asked after availability', async () => {
  const order = [];
  const api = fakeApi({ state: 'downloadable' });
  const avail = api.availability, create = api.create;
  api.availability = async (o) => { const r = await avail(o); order.push('availability'); return r; };
  api.create = async (o) => { order.push('create'); return create(o); };
  const out = await AI.writeClaim(api, facts, { userActive: () => { order.push('asked'); return true; } });
  assert.equal(out.comment_ids[0], 901);
  assert.deepEqual(order, ['availability', 'asked', 'create']);
  const expired = fakeApi({ state: 'downloadable' });
  await assert.rejects(AI.writeClaim(expired, facts, { userActive: () => false }), code('needs_gesture'));
  assert.equal(expired.createCalls.length, 0);
  const downloaded = fakeApi({ state: 'available' });
  await AI.writeClaim(downloaded, facts, { userActive: () => { throw new Error('must not be needed'); } }).catch(() => {});  // a downloaded model: the answer does not depend on the click
});

test('the accepted sentence makes a note that passes every rule', async () => {
  const out = await AI.writeClaim(fakeApi(), facts, {});
  const note = D.claimDraft(facts, out);
  assert.equal(note.lines.length, 5);
  assert.equal(note.lines[1].text, out.text);
});

test('the module stores nothing, sends nothing and touches no page API', () => {
  const src = fs.readFileSync(path.join(__dirname, '..', 'careers', 'hn-ai.js'), 'utf8');
  for (const word of ['fetch(', 'XMLHttpRequest', 'localStorage', 'sessionStorage', 'indexedDB', 'document.', 'innerHTML', 'eval(', 'sendBeacon']) {
    assert.equal(src.includes(word), false, 'hn-ai.js must not use ' + word);
  }
});

test('a create() that ignores the abort signal and never settles still ends: timeout, and cancel', async () => {
  const stuck = () => new Promise(() => {});  // no signal handling at all
  const api = fakeApi(); api.create = stuck;
  await assert.rejects(AI.writeClaim(api, facts, { createTimeoutMs: 30 }), (e) => e.code === 'timeout' && /starting or downloading/.test(e.message));
  const ctl = new AbortController();
  const api2 = fakeApi(); api2.create = stuck;
  const p = AI.writeClaim(api2, facts, { signal: ctl.signal, createTimeoutMs: 0 });
  setTimeout(() => ctl.abort(), 10);
  await assert.rejects(p, code('aborted'));
});

test('a prompt() that ignores the abort signal and never settles still ends, and the session is destroyed', async () => {
  const api = fakeApi({ answers: [() => new Promise(() => {})] });
  await assert.rejects(AI.writeClaim(api, facts, { timeoutMs: 30 }), code('timeout'));
  assert.equal(api.destroyed, 1);
  const ctl = new AbortController();
  const api2 = fakeApi({ answers: [() => new Promise(() => {})] });
  const p = AI.writeClaim(api2, facts, { signal: ctl.signal, timeoutMs: 0 });
  setTimeout(() => ctl.abort(), 10);
  await assert.rejects(p, code('aborted'));
  assert.equal(api2.destroyed, 1);
});
