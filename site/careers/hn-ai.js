/* hn-ai.js: write the five-line note with Chrome's built-in model (the Prompt API, `LanguageModel`), on this computer.
 *
 * The model runs inside the browser: nothing about the note leaves the page. Its answer is only a proposal: it is
 * parsed and checked by HNDraft.checkDraft (five lines, the claim line cites a comment, the repo is named, no "your
 * Show HN"), and a rejected answer is retried once with the reason, like the Python client does, and then given up
 * (AGENTS.md rules 1, 2 and 9). The page falls back to HNDraft.templateDraft when this file cannot give a draft.
 *
 * The browser API is passed in (`api`), so the Node tests (site/tests/hn-ai.test.js) drive every state with a fake.
 * What the Chrome docs say, as of the build of this file (developer.chrome.com/docs/ai/prompt-api): the API is for
 * web pages from Chrome 148 on desktop (Windows 10/11, macOS 13+, Linux); it needs 22 GB free and a GPU with more than
 * 4 GB of VRAM or 16 GB of RAM and 4 cores; the first download needs a user gesture; English output is supported;
 * `temperature` and `topK` are for extensions only, so none is passed here.
 */
(function (root, factory) {
  var api = factory(typeof require === 'function' && typeof module === 'object' ? require('./hn-draft.js') : root.HNDraft);
  if (typeof module === 'object' && module.exports) module.exports = api;
  else root.HNAi = api;
})(typeof self !== 'undefined' ? self : this, function (HNDraft) {
  'use strict';

  var ATTEMPTS = 2;             // the same as the Python client
  var TIMEOUT_MS = 120000;      // for each answer; it starts when the session exists, so a first download is never counted in it
  var CREATE_TIMEOUT_MS = 1800000;  // 30 minutes for starting the session, which includes the first download (progress is shown); Clear cancels sooner
  var OPTIONS = { expectedInputs: [{ type: 'text', languages: ['en'] }], expectedOutputs: [{ type: 'text', languages: ['en'] }] };

  // code: unavailable | needs_gesture | aborted | timeout | failed | invalid
  function AiError(code, message) {
    var e = new Error(message);
    e.name = 'AiError';
    e.code = code;
    return e;
  }

  // 'unsupported' (this browser has no such API), 'unavailable' (it has, but this computer cannot run it),
  // 'downloadable', 'downloading' or 'available'.
  function availability(api) {
    if (!api || typeof api.availability !== 'function') return Promise.resolve('unsupported');
    return Promise.resolve().then(function () { return api.availability(OPTIONS); }).then(function (state) {
      return ['unavailable', 'downloadable', 'downloading', 'available'].indexOf(state) === -1 ? 'unavailable' : state;
    }, function () { return 'unavailable'; });
  }

  // opts: { signal, onProgress(fraction 0..1), userActive (boolean: a click or key press is in progress), timeoutMs, attempts }
  // Resolves to { lines } (checked). Rejects with an AiError; the session is always destroyed.
  function writeDraft(api, facts, opts) {
    opts = opts || {};
    var outer = opts.signal, attempts = opts.attempts || ATTEMPTS, timeoutMs = opts.timeoutMs === undefined ? TIMEOUT_MS : opts.timeoutMs;
    var createTimeoutMs = opts.createTimeoutMs === undefined ? CREATE_TIMEOUT_MS : opts.createTimeoutMs;
    var known = facts.cited.map(function (c) { return c.id; });
    var user = HNDraft.buildPrompt(facts);

    return availability(api).then(function (state) {
      if (state === 'unsupported' || state === 'unavailable') throw AiError('unavailable', state === 'unsupported' ? 'This browser has no built-in model.' : 'This computer cannot run the built-in model.');
      if ((state === 'downloadable' || state === 'downloading') && !opts.userActive) throw AiError('needs_gesture', 'The model has to be downloaded first. Click the button again to start it.');
      if (outer && outer.aborted) throw AiError('aborted', 'Stopped.');

      var ctl = new AbortController(), timedOut = '', timer = null, session = null;
      var onAbort = function () { ctl.abort(); };
      if (outer) outer.addEventListener('abort', onAbort, { once: true });
      var finish = function () {
        if (timer) clearTimeout(timer);
        if (outer) outer.removeEventListener('abort', onAbort);
        if (session && typeof session.destroy === 'function') { try { session.destroy(); } catch (e) { /* already gone */ } }
      };
      var classify = function (e, what) {
        if (outer && outer.aborted) return AiError('aborted', 'Stopped.');
        if (timedOut === 'create') return AiError('timeout', 'The built-in model did not finish starting or downloading within ' + Math.round(createTimeoutMs / 60000) + ' minutes.');
        if (timedOut) return AiError('timeout', 'The model did not answer within ' + Math.round(timeoutMs / 1000) + ' seconds.');
        return AiError('failed', what + (e && e.message ? ' (' + String(e.message).slice(0, 160) + ')' : '.'));
      };
      var arm = function (ms, what) {  // one timer at a time: starting the session, then each answer
        if (timer) clearTimeout(timer);
        timer = ms > 0 ? setTimeout(function () { timedOut = what; ctl.abort(); }, ms) : null;
      };
      arm(createTimeoutMs, 'create');

      return Promise.resolve().then(function () {
        return api.create(Object.assign({}, OPTIONS, {
          initialPrompts: [{ role: 'system', content: HNDraft.SYSTEM_PROMPT }],
          signal: ctl.signal,
          monitor: function (m) {
            if (typeof opts.onProgress === 'function' && m && typeof m.addEventListener === 'function') {
              m.addEventListener('downloadprogress', function (e) { opts.onProgress(typeof e.loaded === 'number' ? e.loaded : 0); });
            }
          }
        }));
      }).catch(function (e) { throw classify(e, 'The built-in model could not be started'); })
        .then(function (s) {
          session = s;
          arm(0, '');
          var reason = '';
          function attempt(n) {
            var prompt = reason ? user + '\n\nYour last reply was rejected (' + reason + '). Reply again, as instructed.' : user;
            arm(timeoutMs, 'answer');
            return Promise.resolve().then(function () { return session.prompt(prompt, { responseConstraint: HNDraft.RESPONSE_SCHEMA, signal: ctl.signal }); })
              .catch(function (e) { throw classify(e, 'The built-in model failed while writing'); })
              .then(function (raw) {
                try { return HNDraft.checkDraft(JSON.parse(raw), known, facts.repo.name, facts.domain); } catch (e) {
                  reason = e instanceof SyntaxError ? 'the reply was not valid JSON' : e.message;
                  if (n >= attempts) throw AiError('invalid', 'The model\'s answer was rejected ' + attempts + ' times: ' + reason + '.');
                  return attempt(n + 1);
                }
              });
          }
          return attempt(1);
        })
        .then(function (v) { finish(); return v; }, function (e) { finish(); throw e; });
    });
  }

  return { OPTIONS: OPTIONS, ATTEMPTS: ATTEMPTS, AiError: AiError, availability: availability, writeDraft: writeDraft };
});
