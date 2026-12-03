/* HN Radar shared helpers. Plain script, no build. Exposes window.HN.
   Everything that comes from Hacker News (or from a user's file) is untrusted:
   it is only ever written with textContent, never innerHTML. */
(function () {
  'use strict';

  // WHERE FILES LIVE. The only place a page learns the location of data, pictures and videos.
  // Here (dev) they sit inside hn-jobs/. On the live site they are shared at the site root; the move script
  // (site/_private/publish-to-site.ps1) rewrites this one line in the copy, or change it by hand: see site/README.md.
  var PATHS = { data: './data/', images: './images/', videos: './videos/', search: './pagefind/' };

  // Control characters, DEL and C1, zero-width and bidirectional/format characters.
  var BAD = /[\u0000-\u0008\u000b-\u001f\u007f-\u009f\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff]/g;

  // One line: every run of whitespace becomes a single space.
  function clean(text) {
    return String(text == null ? '' : text).replace(BAD, ' ').replace(/\s+/g, ' ').trim();
  }

  // Several lines: keeps line breaks (for pre-wrap), removes the same characters, caps blank runs.
  function cleanBlock(text) {
    return String(text == null ? '' : text).replace(/\r\n?/g, '\n').replace(BAD, ' ')
      .replace(/[ \t]+/g, ' ').replace(/ ?\n ?/g, '\n').replace(/\n{3,}/g, '\n\n').trim();
  }

  // HN item id -> link. Returns null for anything that is not a positive integer.
  function hnItemUrl(id) {
    var n = parseInt(id, 10);
    return Number.isFinite(n) && n > 0 && String(n) === String(id).trim() ? 'https://news.ycombinator.com/item?id=' + n : null;
  }

  // Only http(s) links are ever used as href. Returns {href, host} or null.
  function safeUrl(raw) {
    try {
      var u = new URL(String(raw == null ? '' : raw).trim());
      if (u.protocol !== 'https:' && u.protocol !== 'http:') return null;
      return { href: u.href, host: u.hostname.replace(/^www\./, '') };
    } catch (e) { return null; }
  }

  // Create an element: el('p', {className, ...attrs}, 'text' | node | [children]). Text is always a text node.
  function el(tag, attrs, kids) {
    var n = document.createElement(tag);
    Object.keys(attrs || {}).forEach(function (k) {
      if (k === 'className') n.className = attrs[k]; else n.setAttribute(k, attrs[k]);
    });
    [].concat(kids == null ? [] : kids).forEach(function (k) {
      n.appendChild(typeof k === 'string' || typeof k === 'number' ? document.createTextNode(String(k)) : k);
    });
    return n;
  }

  function extLink(href, text, label) {
    var a = el('a', { className: 'rw-hn-link', href: href, rel: 'noopener noreferrer', target: '_blank' }, text);
    if (label) a.setAttribute('aria-label', label + ' (opens in a new tab)');
    return a;
  }

  // Citation chip list for HN comment ids. Every claim about what users said must use this.
  function citations(ids) {
    var ul = el('ul', { className: 'rw-hn-chips', 'aria-label': 'Sources on Hacker News' });
    (ids || []).forEach(function (id) {
      var u = hnItemUrl(id);
      if (u) ul.appendChild(el('li', {}, extLink(u, 'HN #' + id, 'Hacker News comment ' + id)));
    });
    return ul;
  }

  // Replace the contents of a container with a designed state: title, text, optional button.
  function state(container, title, text, action) {
    container.textContent = '';
    container.hidden = false;
    container.appendChild(el('strong', {}, title));
    container.appendChild(el('span', {}, text));
    if (action) {
      var b = el('button', { type: 'button', className: 'rw-hn-btn' }, action.label);
      b.addEventListener('click', action.run);
      container.appendChild(el('div', {}, b));
    }
  }

  // When the jobs file was last updated on the server (its Last-Modified header). That is the day the file was deployed,
  // which equals the crawl day only if it is deployed the same day, so the note says "updated", not "crawled".
  // Pages that have <p id="hn-crawled" hidden> (in a slot that already holds its height, so nothing moves when it appears) get it filled; no header, no note.
  function showCrawled(r) {
    var node = document.getElementById('hn-crawled'), when = new Date(r.headers.get('Last-Modified') || '');
    if (!node || isNaN(when.getTime())) return;
    node.textContent = '';
    node.appendChild(el('span', { className: 'rw-hn-dot', 'aria-hidden': 'true' }));
    node.appendChild(el('span', { className: 'rw-hn-muted' }, 'Job posts from Hacker News'));
    node.appendChild(el('span', { className: 'rw-hn-updated-sep', 'aria-hidden': 'true' }, '\u00b7'));
    node.appendChild(el('span', { className: 'rw-hn-updated-when' }, 'Data last updated ' + when.toLocaleDateString('en-GB', { day: 'numeric', month: 'long', year: 'numeric', timeZone: 'UTC' })));
    node.hidden = false;
  }

  // Fetch JSON with a visible failure. validate(data) may throw to reject the shape.
  function loadJSON(path, validate) {
    return fetch(path, { cache: 'no-cache' })
      .then(function (r) {
        if (!r.ok) throw new Error('HTTP ' + r.status);
        if (/(^|\/)jobs\.json$/.test(path)) showCrawled(r);
        return r.json();
      })
      .then(function (d) { if (validate) validate(d); return d; });
  }

  // Full-text search over the jobs-only Pagefind index (built by site/tools/build_careers_index.py into hn-jobs/pagefind/).
  // It is a separate index from the site search and is loaded with the Pagefind JS API, so the two share nothing.
  // Resolves to a Map comment_id -> rank (0 = best match), or to null when the index cannot be loaded or queried:
  // the caller then falls back to its own plain match. Only the comment id of each result is read: no excerpt or
  // other text from the index is ever inserted into the page.
  var pagefind = null, metaById = {};
  function loadPagefind() {
    if (!pagefind) {
      // Resolved against the page, not this script: after the move this file lives in /includes/, the index in /hn-jobs/pagefind/.
      var url = new URL(PATHS.search + 'pagefind.js', document.baseURI).href;
      pagefind = import(url).then(function (pf) { return pf.options({ excerptLength: 0 }).then(function () { return pf; }); });
    }
    return pagefind;
  }
  function search(query) {
    return loadPagefind().then(function (pf) {
      return pf.search(query).then(function (found) {
        return Promise.all(found.results.map(function (r) {
          // the id is stored as meta; each indexed page is also named <comment_id>.html, which is the backup
          if (!metaById[r.id]) metaById[r.id] = r.data().then(function (d) {
            var id = d && d.meta ? parseInt(d.meta.comment_id, 10) : NaN;
            if (!(id > 0)) { var m = /(\d+)\.html$/.exec(d && d.url || ''); id = m ? parseInt(m[1], 10) : NaN; }
            return id;
          });
          return metaById[r.id];
        }));
      });
    }).then(function (ids) {
      var ranks = new Map();
      ids.forEach(function (id, i) { if (id > 0 && !ranks.has(id)) ranks.set(id, i); });
      return ranks;
    }).catch(function () { pagefind = null; metaById = {}; return null; });
  }

  function jobsList(d) {
    if (!Array.isArray(d)) throw new Error('not a list');
    return d.filter(function (j) { return j && typeof j === 'object' && hnItemUrl(j.comment_id); });
  }

  // work_mode (issue 76) only adds "hybrid": the header says hybrid and not remote. Every other value mirrors `remote`, and a file made before
  // work_mode existed has none, so it never counts as hybrid. A prepared job keeps it as workMode, a raw one as work_mode.
  function isHybrid(j) { return j.work_mode === 'hybrid' || j.workMode === 'hybrid'; }
  function remoteKey(j) { return isHybrid(j) ? 'hybrid' : j.remote === true ? 'yes' : j.remote === false ? 'no' : 'unknown'; }
  function remoteLabel(j) { return isHybrid(j) ? 'Hybrid' : j.remote === true ? 'Remote' : j.remote === false ? 'Not remote' : 'Remote not stated'; }

  // The month a post is under (issue 112): "YYYY-MM", written by `fetch-hiring` from the thread title. Anything else is no month,
  // so a value from a file is never shown unless it is exactly a month, and never used as markup.
  var MONTH = /^[0-9]{4}-(0[1-9]|1[0-2])$/;
  var MONTH_NAMES = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];
  function validMonth(m) { return typeof m === 'string' && MONTH.test(m) ? m : null; }
  function monthOf(j) { return j && typeof j === 'object' ? validMonth(j.month) : null; }
  function monthLabel(m) { var v = validMonth(m); return v ? MONTH_NAMES[parseInt(v.slice(5, 7), 10) - 1] + ' ' + v.slice(0, 4) : null; }
  // The distinct valid months of a list of jobs, newest first.
  function monthsIn(list) {
    var seen = {};
    (Array.isArray(list) ? list : []).forEach(function (j) { var m = monthOf(j); if (m) seen[m] = true; });
    return Object.keys(seen).sort().reverse();
  }
  // "December 2026", "December 2026 and November 2026", "A, B and C".
  function monthsText(months) {
    var names = (Array.isArray(months) ? months : []).map(monthLabel).filter(Boolean);
    return names.length < 2 ? names.join('') : names.slice(0, -1).join(', ') + ' and ' + names[names.length - 1];
  }
  // A filter value that is not a valid month (including "all") matches every job; a valid one matches only jobs of that month.
  function matchesMonth(j, wanted) { var w = validMonth(wanted); return !w || monthOf(j) === w; }
  // A month from a link is used only when the file holds it.
  function monthFromQuery(value, months) { var v = validMonth(value); return v && Array.isArray(months) && months.indexOf(v) !== -1 ? v : 'all'; }
  // The story id of the thread a post is under (raw `thread_id` or prepared `threadId`): a positive integer, else none.
  function threadOf(j) {
    var n = j && typeof j === 'object' ? (j.thread_id !== undefined ? j.thread_id : j.threadId) : null;
    return typeof n === 'number' && Number.isInteger(n) && n > 0 ? n : null;
  }

  // The "Showing:" chips (issue 118): one per active filter, in a fixed order (search, remote, month, job link, then each technology in the
  // order it was picked). `f` is {q, remote, month, link}; `stacks` maps a lower-case key to the name shown. A value that is not a known filter
  // value gives no chip. The search text is cut to 40 characters in the label only; `full` is the whole text, for the accessible name and the tooltip.
  var REMOTE_LABELS = { yes: 'Remote', hybrid: 'Hybrid', no: 'Not remote', unknown: 'Not stated' };
  function filterChips(f, stacks) {
    var out = [], q = clean(f && f.q);
    if (q) out.push({ kind: 'q', value: q, label: 'Search: ' + (Array.from(q).length > 40 ? Array.from(q).slice(0, 39).join('') + '\u2026' : q), full: 'Search: ' + q });
    if (f && Object.prototype.hasOwnProperty.call(REMOTE_LABELS, f.remote)) out.push({ kind: 'remote', value: f.remote, label: REMOTE_LABELS[f.remote], full: REMOTE_LABELS[f.remote] });
    var m = validMonth(f && f.month);
    if (m) out.push({ kind: 'month', value: m, label: monthLabel(m), full: monthLabel(m) });
    if (f && f.link === true) out.push({ kind: 'link', value: '1', label: 'Has a job link', full: 'Has a job link' });
    if (f && f.hideReported === true) out.push({ kind: 'reported', value: '1', label: 'Hide links with reports', full: 'Hide links with reports' });
    var picked = stacks && typeof stacks === 'object' && !Array.isArray(stacks) ? stacks : {};
    Object.keys(picked).forEach(function (k) { var name = clean(picked[k]); if (name) out.push({ kind: 'stack', value: k, label: name, full: name }); });
    return out;
  }

  // The filters without one chip's filter (issue 118): the same state, nothing else touched. `chip` is {kind, value} as filterChips makes it; a chip of an
  // unknown kind, or a technology that is not picked, removes nothing. The arguments are not changed. Returns {f: {q, remote, month, link, hideReported}, stacks}.
  function withoutFilter(f, stacks, chip) {
    var next = { q: f && typeof f.q === 'string' ? f.q : '', remote: f && f.remote ? f.remote : 'all', month: f && f.month ? f.month : 'all', link: !!(f && f.link === true), hideReported: !!(f && f.hideReported === true) };
    var kept = {}, picked = stacks && typeof stacks === 'object' && !Array.isArray(stacks) ? stacks : {};
    Object.keys(picked).forEach(function (k) { kept[k] = picked[k]; });
    var kind = chip && chip.kind;
    if (kind === 'q') next.q = '';
    else if (kind === 'remote') next.remote = 'all';
    else if (kind === 'month') next.month = 'all';
    else if (kind === 'link') next.link = false;
    else if (kind === 'reported') next.hideReported = false;
    else if (kind === 'stack' && Object.prototype.hasOwnProperty.call(kept, chip.value)) delete kept[chip.value];
    return { f: next, stacks: kept };
  }

  // ---- the link check (issue 129): what the page may say about a job's `link_check` ----
  // The data is untrusted: the words on the page are ours, never the data's. The status must be one of four; the evidence link must be a urlscan.io result
  // page; the reason of an `unknown` is never shown (our own sentence for the reasons we know, a generic one for any other); and a check whose link is not
  // this job's link (as the producer normalises it) is ignored, as the Python side drops such a check. Nothing here says a link is safe: "no known reports" is not that.
  var LINK_STATUS = {
    clean: { label: 'Link: no known reports', tone: 'ok' },
    suspicious: { label: 'Link reported: suspicious', tone: 'warn' },
    malicious: { label: 'Link reported: malicious', tone: 'bad' },
    unknown: { label: 'Link not checked', tone: 'muted' }
  };
  var REPORT_URL = /^https:\/\/urlscan\.io\/result\/[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\/$/;
  var SHORT_MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  var UNKNOWN_WHY = [
    [/link shortener/i, 'it is a link shortener, and its destination is not checked'],
    [/scan prevented/i, 'urlscan.io does not scan this site'],
    [/no verdict/i, 'urlscan.io has no verdict for this page']
  ];
  // The link as the Python side stores it (urlscan.normalize_link): scheme, host, port and path, and of the query only a job id; no fragment. A check is
  // shown only when its stored `link` and the job's link are the same after both go through this, so two postings that differ only in a job id (?gh_jid=1, ?gh_jid=2)
  // never share a verdict, while the same resource written another way (:443, café or %C3%A9, a punycode host) still matches: the producer keeps the link as written,
  // the page's URL parser does not.
  var JOB_PARAMS = { gh_jid: 1, ashby_jid: 1, jid: 1, job: 1, job_id: 1, jobid: 1, id: 1, posting: 1, posting_id: 1, req: 1, req_id: 1, reqid: 1, requisition: 1 };
  var JOB_ID_VALUE = /^(?:[0-9]{1,12}|[A-Za-z]{1,4}[-_]?[0-9]{1,12}|[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})$/i;
  function normalizeLink(raw) {
    var u;
    try { u = new URL(String(raw).trim()); } catch (e) { return ''; }
    if ((u.protocol !== 'http:' && u.protocol !== 'https:') || !u.hostname || u.username || u.password) return '';
    var kept = {};
    u.searchParams.forEach(function (value, name) {
      var n = name.toLowerCase();
      if (Object.prototype.hasOwnProperty.call(JOB_PARAMS, n) && JOB_ID_VALUE.test(value) && !Object.prototype.hasOwnProperty.call(kept, n)) kept[n] = value;
    });
    var query = Object.keys(kept).sort().map(function (n) { return n + '=' + kept[n]; }).join('&');
    return u.protocol + '//' + u.host + u.pathname + (query ? '?' + query : '');
  }
  function dateLabel(raw) {   // "2 Dec 2026", in UTC; '' when it is not an ISO date
    var m = typeof raw === 'string' && raw.length <= 40 ? /^(\d{4})-(\d{2})-(\d{2})(?:[T ].*)?$/.exec(raw) : null;
    if (!m || +m[2] < 1 || +m[2] > 12 || +m[3] < 1 || +m[3] > new Date(Date.UTC(+m[1], +m[2], 0)).getUTCDate()) return '';   // a day that is not on the calendar (2026-02-30) is left out
    var t = Date.parse(raw);
    if (isNaN(t)) return '';
    var d = new Date(t);
    return d.getUTCDate() + ' ' + SHORT_MONTHS[d.getUTCMonth()] + ' ' + d.getUTCFullYear();
  }
  function linkCheckInfo(raw, jobUrl) {
    if (!raw || typeof raw !== 'object') return null;   // an array has no string `status`, so the next test refuses it too
    var def = typeof raw.status === 'string' && Object.prototype.hasOwnProperty.call(LINK_STATUS, raw.status) ? LINK_STATUS[raw.status] : null;
    if (!def) return null;
    if (raw.source !== 'urlscan') return null;   // the words are urlscan's: a check of another source, or with none, is not shown as one
    var want = typeof jobUrl === 'string' ? normalizeLink(jobUrl) : '', have = typeof raw.link === 'string' ? normalizeLink(raw.link) : '';   // both through the same parser: a default port, a percent-encoded path or a punycode host is not a difference
    if (!want || have !== want) return null;
    var on = dateLabel(raw.checked_at);
    var report = typeof raw.report_url === 'string' && REPORT_URL.test(raw.report_url) ? raw.report_url : '';
    var detail;
    if (raw.status === 'unknown') {
      var why = typeof raw.reason === 'string' ? UNKNOWN_WHY.filter(function (w) { return w[0].test(raw.reason); })[0] : null;
      detail = why ? 'Not checked: ' + why[1] + '.' : 'This link could not be checked by urlscan.io.';
    } else if (raw.status === 'clean') {
      detail = 'urlscan.io checked this link' + (on ? ' on ' + on : '') + ' and has no reports about it. That is not a guarantee: a page can change, and a service that has seen nothing says nothing. It is about the link only, not the company or the job.';
    } else {
      detail = 'urlscan.io reports this link as ' + raw.status + (on ? ' (checked ' + on + ')' : '') + '. Open the report before you click.';
    }
    return { status: raw.status, label: def.label, tone: def.tone, checkedOn: on, reportUrl: report, detail: detail };
  }
  function isReported(info) { return !!info && typeof info === 'object' && (info.status === 'suspicious' || info.status === 'malicious'); }
  // The counts for the Insights line over raw jobs; null when no job has a usable check, so the page then says nothing.
  function summarizeLinkChecks(list) {
    if (!Array.isArray(list)) return null;
    var s = { links: 0, checked: 0, clean: 0, reported: 0, notChecked: 0 }, any = false;
    list.forEach(function (j) {
      if (!j || typeof j !== 'object' || !safeUrl(j.url)) return;
      s.links++;
      var info = linkCheckInfo(j.link_check, j.url);
      if (info) any = true;
      if (info && info.status !== 'unknown') { s.checked++; if (info.status === 'clean') s.clean++; else s.reported++; } else s.notChecked++;
    });
    return any ? s : null;
  }
  function linkChecksText(s) {
    if (!s) return '';
    return 'Link checks: ' + s.checked + ' of ' + s.links + ' ' + (s.links === 1 ? 'link' : 'links') + ' checked by urlscan.io, ' + s.reported + ' with reports, ' + s.notChecked + ' not checked.';
  }

  // The badge for a job's link check: the label (always from our own table, never from the object), a glyph that screen readers skip, the sentence as a tooltip,
  // and, when it is a urlscan result page, the badge itself is the external link to the report. `full` adds the sentence under the badge. Text nodes only.
  var LINK_GLYPH = { ok: '✓', warn: '⚠', bad: '✕', muted: '–' };
  function linkBadge(info, full) {
    if (!info || typeof info !== 'object' || typeof info.status !== 'string' || !Object.prototype.hasOwnProperty.call(LINK_STATUS, info.status)) return null;
    var def = LINK_STATUS[info.status];
    var detail = typeof info.detail === 'string' ? info.detail.slice(0, 300) : '';
    var kids = [el('span', { 'aria-hidden': 'true' }, LINK_GLYPH[def.tone] + ' '), def.label], cls = 'rw-hn-badge rw-hn-badge--' + def.tone, badge;
    if (typeof info.reportUrl === 'string' && REPORT_URL.test(info.reportUrl)) {   // the badge is itself the link to the evidence: one thing to click, not two
      badge = extLink(info.reportUrl, kids, def.label + ', urlscan.io report');
      badge.className = cls + ' rw-hn-badge--link'; badge.setAttribute('title', detail);
    } else badge = el('span', { className: cls, title: detail }, kids);
    var box = el('span', { className: 'rw-hn-linkcheck' }, badge);
    if (full && detail) box.appendChild(el('span', { className: 'rw-hn-small rw-hn-muted rw-hn-linkcheck-note' }, detail));
    return box;
  }

  // The page switcher shown on every page. current = file name of this page.
  function pages(current) {
    var items = [['index.html', 'Jobs'], ['insights.html', 'Insights'], ['company.html', 'Companies'], ['journey.html', 'How this was built'], ['check.html', 'Check yours']];
    var ul = el('ul', { className: 'rw-hn-pages', role: 'list', 'aria-label': 'HN Radar pages' });
    items.forEach(function (it) {
      var a = el('a', { className: 'rw-hn-pagelink', href: './' + it[0] }, it[1]);
      if (it[0] === current) a.setAttribute('aria-current', 'page');
      ul.appendChild(el('li', {}, a));
    });
    return ul;
  }

  window.HN = { paths: PATHS, search: search, clean: clean, cleanBlock: cleanBlock, hnItemUrl: hnItemUrl, safeUrl: safeUrl, el: el, extLink: extLink,
    citations: citations, state: state, loadJSON: loadJSON, jobsList: jobsList, remoteKey: remoteKey, remoteLabel: remoteLabel, pages: pages,
    monthOf: monthOf, monthLabel: monthLabel, monthsIn: monthsIn, monthsText: monthsText, matchesMonth: matchesMonth, monthFromQuery: monthFromQuery, threadOf: threadOf, filterChips: filterChips, withoutFilter: withoutFilter,
    linkCheckInfo: linkCheckInfo, isReported: isReported, summarizeLinkChecks: summarizeLinkChecks, linkChecksText: linkChecksText, linkBadge: linkBadge };
})();
