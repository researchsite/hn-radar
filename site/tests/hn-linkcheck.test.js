// Run: node --test site/tests/hn-linkcheck.test.js
// The link-check helpers in site/hn-jobs/hn.js (issue 129): what the page may say about a job's `link_check`. hn.js is a plain browser script run in a stub
// window; every helper tested is a pure function. The data is untrusted: the words on the page are ours, never the data's.
'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const source = fs.readFileSync(path.join(__dirname, '..', 'hn-jobs', 'hn.js'), 'utf8');
const sandbox = { window: {}, document: {}, URL };
vm.runInNewContext(source, sandbox);
const H = sandbox.window.HN;
const plain = (value) => JSON.parse(JSON.stringify(value));

const UUID = '01a235e3-2bf9-76ae-a954-322d52a91771';
const REPORT = 'https://urlscan.io/result/' + UUID + '/';
const LINK = 'https://acme.example/jobs/1';
const check = (over) => Object.assign({ status: 'clean', source: 'urlscan', checked_at: '2026-12-02T08:00:00+00:00', link: LINK, report_url: REPORT, reason: null }, over || {});

// ---- the four statuses ----

test('clean says "Link: no known reports", with the date and the evidence, and is not a promise', () => {
  const info = plain(H.linkCheckInfo(check(), LINK));
  assert.equal(info.status, 'clean');
  assert.equal(info.label, 'Link: no known reports');
  assert.equal(info.tone, 'ok');
  assert.equal(info.checkedOn, '2 Dec 2026');
  assert.equal(info.reportUrl, REPORT);
  assert.match(info.detail, /urlscan\.io/);
  assert.match(info.detail, /2 Dec 2026/);
  assert.match(info.detail, /not a guarantee/);
});

test('suspicious and malicious are named as reports, in a warning tone, with the evidence', () => {
  const suspicious = plain(H.linkCheckInfo(check({ status: 'suspicious' }), LINK));
  assert.equal(suspicious.label, 'Link reported: suspicious');
  assert.equal(suspicious.tone, 'warn');
  assert.equal(suspicious.reportUrl, REPORT);
  const malicious = plain(H.linkCheckInfo(check({ status: 'malicious' }), LINK));
  assert.equal(malicious.label, 'Link reported: malicious');
  assert.equal(malicious.tone, 'bad');
  assert.match(malicious.detail, /report/i);
});

test('unknown says "Link not checked" in a muted tone', () => {
  const info = plain(H.linkCheckInfo(check({ status: 'unknown', reason: 'urlscan has no verdict for this page', report_url: null }), LINK));
  assert.equal(info.label, 'Link not checked');
  assert.equal(info.tone, 'muted');
  assert.equal(info.reportUrl, '');
});

test('no string the page can show ever says a link is safe', () => {
  ['clean', 'suspicious', 'malicious', 'unknown'].forEach((status) => {
    const info = plain(H.linkCheckInfo(check({ status }), LINK));
    assert.ok(!/\bsafe\b/i.test(JSON.stringify(info)), status);
  });
});

// ---- the reason of an unknown is ours, never the data's ----

test('an unknown from a shortener, a blocked site or a missing verdict gets our own wording', () => {
  const said = (reason) => H.linkCheckInfo(check({ status: 'unknown', reason, report_url: null }), LINK).detail;
  assert.match(said('dtdg.co is a link shortener: its destination is not checked'), /link shortener/);
  assert.match(said('urlscan would not scan this link: Scan prevented ...'), /does not scan this site/);
  assert.match(said('urlscan has no verdict for this page'), /no verdict/);
});

test('any other reason, markup included, is never shown: a generic sentence takes its place', () => {
  ['<img src=x onerror=alert(1)>', 'x'.repeat(5000), 'a\u0000b\u001b[31mc', '', null, 5, { toString: 'x' }].forEach((reason) => {
    const info = plain(H.linkCheckInfo(check({ status: 'unknown', reason, report_url: null }), LINK));
    assert.match(info.detail, /could not be checked/i, JSON.stringify(reason));
    assert.ok(!/[<>\u0000\u001b]/.test(info.detail), JSON.stringify(reason));
    assert.ok(info.detail.length < 200);
  });
});

// ---- data that is not a link check, or not this job's ----

test('anything that is not a link check gives null', () => {
  [null, undefined, 'clean', 5, [], {}, { status: 'safe' }, { status: 'CLEAN' }, { status: 'ok' }, { status: '' }, { status: ['clean'] }, check({ status: 'Clean' })].forEach((raw) => {
    assert.equal(H.linkCheckInfo(raw, LINK), null, JSON.stringify(raw));
  });
  // names that exist on every object are not statuses (a plain lookup would find them)
  ['constructor', 'toString', '__proto__', 'hasOwnProperty', 'valueOf'].forEach((status) => {
    assert.equal(H.linkCheckInfo(check({ status }), LINK), null, status);
  });
});

test('a check with no link, or a link that is not one, gives null', () => {
  [undefined, null, '', 5, 'not a url', 'javascript:alert(1)', 'ftp://acme.example/jobs/1'].forEach((link) => {
    assert.equal(H.linkCheckInfo(check({ link }), LINK), null, JSON.stringify(link));
  });
});

test('no job link, or one that is not a web link, gives null whatever the check says', () => {
  [undefined, null, '', 'mailto:a@b.example', 'javascript:alert(1)', 'nope'].forEach((jobUrl) => {
    assert.equal(H.linkCheckInfo(check(), jobUrl), null, JSON.stringify(jobUrl));
  });
});

test('a verdict about another host or another path is not shown for this job', () => {
  assert.equal(H.linkCheckInfo(check({ link: 'https://other.example/jobs/1' }), LINK), null);
  assert.equal(H.linkCheckInfo(check({ link: 'https://acme.example/jobs/2' }), LINK), null);
  assert.equal(H.linkCheckInfo(check({ link: 'https://acme.example/' }), LINK), null);
  assert.equal(H.linkCheckInfo(check({ link: 'https://acme.example.evil.example/jobs/1' }), LINK), null);
});

test('the same link matches as the producer sees it: the case of the host, the fragment, tracking parameters and a bare host are not differences', () => {
  const same = (checked, job) => assert.notEqual(H.linkCheckInfo(check({ link: checked }), job), null, checked + ' vs ' + job);
  same('https://acme.example/jobs/1', 'https://ACME.example/jobs/1');
  same('https://acme.example/jobs/1', 'https://acme.example/jobs/1?utm_source=hn#apply');
  same('https://acme.example/', 'https://acme.example');
  same('https://boards.example/acme?gh_jid=123', 'https://boards.example/acme?utm_source=hn&gh_jid=123#top');
  same('https://boards.example/acme?gh_jid=123', 'https://boards.example/acme?GH_JID=123');
  same('https://boards.example/acme', 'https://boards.example/acme?token=abcdefghijklmnopqrstuvwxyz0123456789');
  same('https://boards.example/acme', 'https://boards.example/acme?gh_jid=abcdefghijklmnopqrstuvwxyz0123456789');
  // the producer keeps the link as written, the page's parser normalises it: the same resource is not a different link
  same('https://acme.example:443/jobs/1', 'https://acme.example/jobs/1');
  same('https://acme.example/jobs/1', 'https://acme.example:443/jobs/1');
  same('http://acme.example:80/jobs/1', 'http://acme.example/jobs/1');
  same('https://acme.example/caf%C3%A9', 'https://acme.example/café');
  same('https://acme.example/café', 'https://acme.example/caf%C3%A9');
  same('https://xn--bcher-kva.example/x', 'https://bücher.example/x');
  same('https://bücher.example/x', 'https://xn--bcher-kva.example/x');
  same('https://boards.example/acme?gh_jid=123', new URL('https://boards.example/acme?gh_jid=123').href);   // the job link given as the parsed href   // a job-id name with a value that is not shaped like an id is dropped as well   // a long value is not a job id: dropped on both sides
});
test('a verdict about a different link is not shown: scheme, www, port, trailing slash and a different job id are differences', () => {
  const differ = (checked, job) => assert.equal(H.linkCheckInfo(check({ link: checked }), job), null, checked + ' vs ' + job);
  differ('https://acme.example/jobs/1', 'http://acme.example/jobs/1');
  differ('https://acme.example/jobs/1', 'https://www.acme.example/jobs/1');
  differ('https://www.acme.example/jobs/1', 'https://acme.example/jobs/1');
  differ('https://acme.example/jobs/1', 'https://acme.example:8443/jobs/1');
  differ('https://acme.example/jobs/1', 'https://acme.example/jobs/1/');
  differ('https://boards.example/acme?gh_jid=123', 'https://boards.example/acme?gh_jid=124');   // two postings on one page
  differ('https://boards.example/acme?gh_jid=123', 'https://boards.example/acme');
  differ('https://boards.example/acme', 'https://boards.example/acme?gh_jid=123');
  differ('https://boards.example/acme?gh_jid=123', 'https://boards.example/acme?job=123');
  differ('https://acme.example/jobs/1', 'https://user:pw@acme.example/jobs/1');
});
test('only a urlscan check is shown as one: any other source, or none, is ignored', () => {
  [undefined, null, '', 'URLSCAN', 'urlscan.io', 'virustotal', 5, ['urlscan'], {}].forEach((source) => assert.equal(H.linkCheckInfo(check({ source }), LINK), null, JSON.stringify(source)));
  const noSource = check(); delete noSource.source;
  assert.equal(H.linkCheckInfo(noSource, LINK), null);
  const jobs = [{ url: LINK, link_check: check({ source: 'virustotal' }) }];
  assert.equal(H.summarizeLinkChecks(jobs), null, 'a check of another source is not counted');
});
test('a date that is not on the calendar is left out, a real one is kept', () => {
  const on = (checked_at) => H.linkCheckInfo(check({ checked_at }), LINK).checkedOn;
  ['2026-02-30', '2026-02-29', '2026-04-31', '2026-00-10', '2026-12-32', '2026-13-01', '2026-02-30T08:00:00Z', '2026-06-00'].forEach((v) => assert.equal(on(v), '', v));
  assert.equal(on('2026-02-28'), '28 Feb 2026');
  assert.equal(on('2028-02-29'), '29 Feb 2028');
  assert.equal(on('2026-12-02T23:30:00-05:00'), '3 Dec 2026');   // the offset moves the UTC day; the calendar check is on the date as written
});

// ---- the evidence link ----

test('only a urlscan.io result page is offered as the evidence', () => {
  const bad = [
    'https://evil.example/result/' + UUID + '/',
    'http://urlscan.io/result/' + UUID + '/',
    'https://urlscan.io.evil.example/result/' + UUID + '/',
    'https://evil.example/https://urlscan.io/result/' + UUID + '/',
    'https://urlscan.io/result/' + UUID,
    'https://urlscan.io/result/' + UUID + '/?x=1',
    'https://urlscan.io/result/not-a-uuid/',
    'https://urlscan.io/result/' + UUID.toUpperCase() + '/',
    'javascript:alert(1)',
    '',
    null,
    5,
    {},
  ];
  bad.forEach((report_url) => assert.equal(H.linkCheckInfo(check({ report_url }), LINK).reportUrl, '', JSON.stringify(report_url)));
  assert.equal(H.linkCheckInfo(check(), LINK).reportUrl, REPORT);
});

// ---- the date ----

test('the date of the check is written for people, in UTC, and a bad date is left out without breaking the badge', () => {
  const on = (checked_at) => H.linkCheckInfo(check({ checked_at }), LINK);
  assert.equal(on('2026-12-02T08:00:00+00:00').checkedOn, '2 Dec 2026');
  assert.equal(on('2026-12-02').checkedOn, '2 Dec 2026');
  assert.equal(on('2026-01-09T23:59:59Z').checkedOn, '9 Jan 2026');
  assert.equal(on('2026-12-02T23:30:00-05:00').checkedOn, '3 Dec 2026');
  assert.equal(on('2019-06-30T00:00:00Z').checkedOn, '30 Jun 2019');
  assert.equal(on('2026-12-02T08:00:00.' + '1'.repeat(30) + 'Z').checkedOn, '', 'a date of 51 characters is refused, though it parses');
  // a date that is not ISO is refused although the browser would parse it
  ['Dec 2, 2026', 'Tue, 02 Dec 2026 08:00:00 GMT', '12/02/2026', '2026/12/02', ' 2026-12-02'].forEach((odd) => assert.equal(on(odd).checkedOn, '', odd));
  ['yesterday', '', null, 5, {}, '0000-00-00', '2026-13-45'].forEach((bad) => {
    const info = plain(on(bad));
    assert.equal(info.checkedOn, '', JSON.stringify(bad));
    assert.equal(info.status, 'clean');
    assert.ok(!/Checked\s+on|undefined|NaN|Invalid/.test(info.detail), JSON.stringify(bad) + ' ' + info.detail);
  });
});

// ---- which statuses hide a job ----

test('only suspicious and malicious count as a report', () => {
  const is = (status) => H.isReported(H.linkCheckInfo(check({ status }), LINK));
  assert.equal(is('suspicious'), true);
  assert.equal(is('malicious'), true);
  assert.equal(is('clean'), false);
  assert.equal(is('unknown'), false);
  [null, undefined, {}, 'malicious', { status: 'malicious' }.status].forEach((v) => assert.equal(H.isReported(v), false, JSON.stringify(v)));
  assert.equal(H.isReported({ status: 'malicious' }), true);
});

// ---- the filter "Hide links with reports" ----

test('filterChips: the filter is one chip, after the link chip and before the technologies', () => {
  const chips = plain(H.filterChips({ q: '', remote: 'all', month: 'all', link: true, hideReported: true }, { rust: 'Rust' }));
  assert.deepEqual(chips.map((c) => c.kind), ['link', 'reported', 'stack']);
  assert.deepEqual(chips[1], { kind: 'reported', value: '1', label: 'Hide links with reports', full: 'Hide links with reports' });
});

test('filterChips: no chip when the filter is off or not exactly true', () => {
  [false, undefined, null, 0, 1, 'true', '1', [], {}].forEach((v) => assert.deepEqual(plain(H.filterChips({ hideReported: v }, {})), [], JSON.stringify(v)));
});

test('withoutFilter: removing the chip turns only this filter off and touches nothing else', () => {
  const f = { q: 'go', remote: 'yes', month: '2026-12', link: true, hideReported: true };
  const out = plain(H.withoutFilter(f, { rust: 'Rust' }, { kind: 'reported', value: '1' }));
  assert.deepEqual(out.f, { q: 'go', remote: 'yes', month: '2026-12', link: true, hideReported: false });
  assert.deepEqual(out.stacks, { rust: 'Rust' });
  assert.equal(f.hideReported, true);  // the argument is not changed
});

test('withoutFilter: the other chips leave hideReported as it is, and it is false when it was never set', () => {
  assert.equal(plain(H.withoutFilter({ hideReported: true }, {}, { kind: 'link', value: '1' })).f.hideReported, true);
  assert.equal(plain(H.withoutFilter({}, {}, { kind: 'q', value: 'x' })).f.hideReported, false);
  assert.equal(plain(H.withoutFilter(null, null, null)).f.hideReported, false);
});

// ---- the line on the Insights page ----

const job = (id, link_check, url) => ({ comment_id: id, url: url === undefined ? LINK : url, link_check });

test('summarizeLinkChecks counts the links, the checked ones, the reports and the rest', () => {
  const s = plain(H.summarizeLinkChecks([
    job(1, check()),
    job(2, check({ status: 'clean' })),
    job(3, check({ status: 'suspicious' })),
    job(4, check({ status: 'malicious' })),
    job(5, check({ status: 'unknown', report_url: null })),
    job(6, null),
    job(7, check({ link: 'https://other.example/x' })),
    job(8, undefined, null),
  ]));
  assert.deepEqual(s, { links: 7, checked: 4, clean: 2, reported: 2, notChecked: 3 });
});

test('summarizeLinkChecks gives null when no job has a usable check, so the page says nothing', () => {
  assert.equal(H.summarizeLinkChecks([]), null);
  assert.equal(H.summarizeLinkChecks(null), null);
  assert.equal(H.summarizeLinkChecks('x'), null);
  assert.equal(H.summarizeLinkChecks([job(1, null), job(2, undefined), job(3, check({ link: 'https://other.example/x' }))]), null);
  assert.equal(H.summarizeLinkChecks([job(1, check({ status: 'unknown', report_url: null }))]) === null, false);  // an unknown is a result
});

test('the line says what is in the file and nothing more', () => {
  const line = (list) => H.linkChecksText(H.summarizeLinkChecks(list));
  assert.equal(line([job(1, check()), job(2, check({ status: 'suspicious' })), job(3, null)]), 'Link checks: 2 of 3 links checked by urlscan.io, 1 with reports, 1 not checked.');
  assert.equal(line([job(1, check())]), 'Link checks: 1 of 1 link checked by urlscan.io, 0 with reports, 0 not checked.');
  assert.equal(H.linkChecksText(null), '');
  assert.ok(!/\bsafe\b/i.test(line([job(1, check())])));
});

// ---- the badge (the DOM that a card, a detail row and the company page show) ----
// A small fake DOM: enough for el() and extLink(). A node that gets an innerHTML would show up as one, and no test below lets that pass.
function fakeDom() {
  const make = (tag) => ({ tag, attrs: {}, className: '', children: [], setAttribute(k, v) { this.attrs[k] = String(v); }, appendChild(c) { this.children.push(c); return c; } });
  return { createElement: make, createTextNode: (text) => ({ text: String(text) }) };
}
const domSandbox = { window: {}, document: fakeDom(), URL };
vm.runInNewContext(source, domSandbox);
const D = domSandbox.window.HN;
const textOf = (n) => (n.text !== undefined ? n.text : n.children.map(textOf).join(''));
const walk = (n, fn) => { fn(n); (n.children || []).forEach((c) => walk(c, fn)); };
const find = (n, pred) => { let hit = null; walk(n, (x) => { if (!hit && pred(x)) hit = x; }); return hit; };
const info = (over, jobUrl) => D.linkCheckInfo(check(over), jobUrl || LINK);

test('linkBadge gives null for anything that is not a link-check info', () => {
  [null, undefined, 'clean', 5, [], {}, { status: 'safe' }, { status: 'CLEAN' }, { status: 'constructor' }, { status: '__proto__' }, { status: 'toString' }].forEach((v) => assert.equal(D.linkBadge(v), null, JSON.stringify(v)));
});

test('the badge is a span with the label, a glyph that screen readers skip, and the detail as its tooltip', () => {
  const box = D.linkBadge(info({ report_url: null }));
  assert.equal(box.tag, 'span');
  assert.equal(box.className, 'rw-hn-linkcheck');
  const badge = box.children[0];
  assert.equal(badge.className, 'rw-hn-badge rw-hn-badge--ok');
  assert.equal(badge.tag, 'span');
  assert.equal(badge.attrs.title, info().detail);
  assert.equal(textOf(badge).replace(/^\S+\s/, ''), 'Link: no known reports');
  const glyph = find(badge, (x) => x.attrs && x.attrs['aria-hidden'] === 'true');
  assert.ok(glyph && /\S/.test(textOf(glyph)), 'a glyph that is not colour alone');
});

test('each tone has its own class, so colour is never the only difference', () => {
  const cls = (over) => D.linkBadge(info({ ...over, report_url: null })).children[0].className;
  assert.equal(cls({ status: 'clean' }), 'rw-hn-badge rw-hn-badge--ok');
  assert.equal(cls({ status: 'suspicious' }), 'rw-hn-badge rw-hn-badge--warn');
  assert.equal(cls({ status: 'malicious' }), 'rw-hn-badge rw-hn-badge--bad');
  assert.equal(cls({ status: 'unknown', report_url: null }), 'rw-hn-badge rw-hn-badge--muted');
  const glyphs = ['clean', 'suspicious', 'malicious', 'unknown'].map((status) => textOf(find(D.linkBadge(info({ status })), (x) => x.attrs && x.attrs['aria-hidden'] === 'true')).trim());
  assert.equal(new Set(glyphs).size, 4, 'four different glyphs: ' + glyphs.join(' '));
});

test('the badge is itself the external link to the urlscan result, or a plain label', () => {
  const box = D.linkBadge(info());
  const link = find(box, (x) => x.tag === 'a');
  assert.equal(link, box.children[0], 'the badge is the link, not a second link next to it');
  assert.equal(box.children.length, 1);
  assert.equal(link.className, 'rw-hn-badge rw-hn-badge--ok rw-hn-badge--link');
  assert.equal(link.attrs.title, info().detail);
  assert.equal(link.attrs.href, REPORT);
  assert.equal(link.attrs.rel, 'noopener noreferrer');
  assert.equal(link.attrs.target, '_blank');
  assert.equal(link.attrs['aria-label'], 'Link: no known reports, urlscan.io report (opens in a new tab)');
  assert.equal(textOf(link).replace(/^\S+\s/, ''), 'Link: no known reports');
  assert.equal(find(box, (x) => textOf(x) === 'urlscan report'), null, 'no separate report link');
  assert.equal(find(D.linkBadge(info({ status: 'unknown', report_url: null })), (x) => x.tag === 'a'), null);
  assert.equal(find(D.linkBadge(info({ report_url: 'https://evil.example/x' })), (x) => x.tag === 'a'), null);
});

test('a hand-made info cannot put its own words, link or markup on the page', () => {
  const forged = { status: 'clean', label: '<b>SAFE</b>', tone: 'ok" onclick="x', detail: 'x'.repeat(5000), reportUrl: 'javascript:alert(1)', checkedOn: '' };
  const box = D.linkBadge(forged);
  assert.equal(textOf(box.children[0]).replace(/^\S+\s/, ''), 'Link: no known reports');   // the label comes from the status, not from the object
  assert.equal(box.children[0].className, 'rw-hn-badge rw-hn-badge--ok');
  assert.equal(find(box, (x) => x.tag === 'a'), null);
  assert.ok(box.children[0].attrs.title.length <= 300);
});

test('the full form adds the sentence under the badge, as text', () => {
  const compact = D.linkBadge(info());
  const full = D.linkBadge(info(), true);
  assert.equal(find(compact, (x) => x.className && x.className.indexOf('rw-hn-linkcheck-note') !== -1), null);
  const note = find(full, (x) => x.className && x.className.indexOf('rw-hn-linkcheck-note') !== -1);
  assert.equal(textOf(note), info().detail);
});

test('no node of the badge has an innerHTML or an on* attribute, and no text carries markup, whatever the data says', () => {
  const hostile = D.linkCheckInfo({ status: 'unknown', source: 'urlscan', reason: '<img src=x onerror=alert(1)>', link: LINK, checked_at: '"><script>', report_url: '"><script>' }, LINK);
  [info(), info({ status: 'malicious' }), hostile].forEach((i) => {
    walk(D.linkBadge(i, true), (n) => {
      assert.ok(!('innerHTML' in n));
      Object.keys(n.attrs || {}).forEach((k) => assert.ok(!/^on/i.test(k), k));
      if (n.text !== undefined) assert.ok(!/[<>]/.test(n.text), n.text);
    });
  });
});

// ---- the two caps, exactly at them and one over ----

test('a date of exactly 40 characters is read and one of 41 is refused', () => {
  const at40 = '2026-12-02T08:00:00.' + '1'.repeat(19) + 'Z';
  const at41 = '2026-12-02T08:00:00.' + '1'.repeat(20) + 'Z';
  assert.equal(at40.length, 40);
  assert.equal(at41.length, 41);
  assert.equal(H.linkCheckInfo(check({ checked_at: at40 }), LINK).checkedOn, '2 Dec 2026');
  assert.equal(H.linkCheckInfo(check({ checked_at: at41 }), LINK).checkedOn, '');
});

test('the tooltip of the badge is cut at exactly 300 characters: 300 stays whole, 301 is cut', () => {
  const title = (n) => D.linkBadge({ status: 'clean', detail: 'x'.repeat(n), reportUrl: '' }).children[0].attrs.title.length;
  assert.equal(title(299), 299);
  assert.equal(title(300), 300);
  assert.equal(title(301), 300);
  assert.equal(title(5000), 300);
});

test('every label names the link, so it cannot be read as being about the company or the job', () => {
  const labels = ['clean', 'suspicious', 'malicious', 'unknown'].map((status) => H.linkCheckInfo({ status, source: 'urlscan', link: LINK }, LINK).label);
  labels.forEach((label) => assert.match(label, /^Link[: ]/));
  assert.match(H.linkCheckInfo({ status: 'clean', source: 'urlscan', link: LINK }, LINK).detail, /about the link only, not the company or the job/);
});
