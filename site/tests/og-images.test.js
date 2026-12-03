// Run: node --test site/tests/og-images.test.js
// The share images of the three HN Radar pages: each page names an image by its live address, the file is in the repository,
// it is a PNG of exactly 1200x630 (what LinkedIn, Facebook and X show in full), and the width, height, alt and card tags agree with it.
'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

const DIR = path.join(__dirname, '..', 'hn-jobs');
const README = fs.readFileSync(path.join(__dirname, '..', 'README.md'), 'utf8');
// Where the publish step puts the pictures of hn-jobs/images/ is written in the README table ("| Pictures | `hn-jobs/images/` | `images/hn-jobs/` |"):
// the address in the tags is built from that row, so a tag can never name a folder the publish step does not fill.
const ROW = README.match(/^\| Pictures \| `hn-jobs\/images\/` \| `([^`]+)` \|/m);
const LIVE_FOLDER = ROW && ROW[1];
const LIVE = 'https://rawweights.com/' + LIVE_FOLDER;
const PAGES = { 'index.html': 'og-home.png', 'insights.html': 'og-insights.png', 'check.html': 'og-check.png' };
const MAX_BYTES = 600 * 1024;                              // a share image should stay small (LinkedIn and X limits are far higher)

function meta(html, attr, name) {
  const found = [...html.matchAll(new RegExp('<meta\\s+' + attr + '="' + name + '"\\s+content="([^"]*)"', 'g'))].map((m) => m[1]);
  return found;
}

function pngSize(file) {
  const bytes = fs.readFileSync(file);
  assert.equal(bytes.subarray(0, 8).toString('hex'), '89504e470d0a1a0a', file + ' is not a PNG');
  return { width: bytes.readUInt32BE(16), height: bytes.readUInt32BE(20), bytes: bytes.length };
}

test('the README says where the publish step puts the pictures, and the tags use that folder', () => {
  assert.ok(ROW, 'the Pictures row of the table in site/README.md was not found');
  assert.equal(LIVE_FOLDER, 'images/hn-jobs/');
  assert.ok(LIVE.endsWith('/'), LIVE);
});

for (const [page, image] of Object.entries(PAGES)) {
  const html = fs.readFileSync(path.join(DIR, page), 'utf8');

  test(page + ' names its share image once, by the live address', () => {
    assert.deepEqual(meta(html, 'property', 'og:image'), [LIVE + image]);
    assert.deepEqual(meta(html, 'name', 'twitter:image'), [LIVE + image]);
  });

  test(page + ' share image is a 1200x630 PNG that is in the repository and small', () => {
    const size = pngSize(path.join(DIR, 'images', image));
    assert.equal(size.width, 1200);
    assert.equal(size.height, 630);
    assert.ok(size.bytes < MAX_BYTES, image + ' is ' + size.bytes + ' bytes');
  });

  test(page + ' size, alt, card and the basic og tags are there and agree with the image', () => {
    assert.deepEqual(meta(html, 'property', 'og:image:width'), ['1200']);
    assert.deepEqual(meta(html, 'property', 'og:image:height'), ['630']);
    const alt = meta(html, 'property', 'og:image:alt');
    assert.equal(alt.length, 1);
    assert.ok(alt[0].length >= 20 && alt[0].length <= 200, 'alt: ' + alt[0]);
    assert.deepEqual(meta(html, 'name', 'twitter:card'), ['summary_large_image']);
    assert.deepEqual(meta(html, 'property', 'og:type'), ['website']);
    assert.deepEqual(meta(html, 'property', 'og:site_name'), ['RawWeights']);
    const canonical = html.match(/<link rel="canonical" href="([^"]+)"/)[1];
    assert.deepEqual(meta(html, 'property', 'og:url'), [canonical]);
    assert.equal(meta(html, 'property', 'og:title').length, 1);
    assert.equal(meta(html, 'property', 'og:description').length, 1);
  });
}

test('the three pages use three different images', () => {
  assert.equal(new Set(Object.values(PAGES)).size, 3);
  const hashes = new Set(Object.values(PAGES).map((image) => fs.readFileSync(path.join(DIR, 'images', image)).toString('base64')));
  assert.equal(hashes.size, 3, 'two share images are the same picture');
});

test('no word of the share images or their tags claims a link is safe', () => {
  for (const page of Object.keys(PAGES)) {
    const html = fs.readFileSync(path.join(DIR, page), 'utf8');
    const tags = [...html.matchAll(/<meta\s+(?:property|name)="(?:og|twitter):[^"]*"\s+content="([^"]*)"/g)].map((m) => m[1]).join(' ');
    assert.doesNotMatch(tags, /\b(safe|verified|trusted|secure|guaranteed)\b/i, page);
  }
});
