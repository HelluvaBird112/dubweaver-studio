'use strict';

const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');

const source = fs.readFileSync(path.join(__dirname, '..', 'static', 'i18n.js'), 'utf8');

function loadI18n(savedLocale) {
  const storage = new Map(savedLocale ? [['dub_ui_language', savedLocale]] : []);
  const context = {
    window: {},
    localStorage: {
      getItem: key => storage.get(key) || null,
      setItem: (key, value) => storage.set(key, value),
    },
    document: {
      readyState: 'loading',
      addEventListener: () => {},
    },
  };
  vm.runInNewContext(source, context, { filename: 'i18n.js' });
  return context.window.I18n;
}

const vietnamese = loadI18n();
assert.equal(vietnamese.locale, 'vi');
assert.equal(vietnamese.lookup('Job history / resume'), 'Lịch sử / tiếp tục job');
assert.equal(vietnamese.t('jobs_found', { count: 3 }), 'Tìm thấy 3 job.');

const english = loadI18n('en');
assert.equal(english.locale, 'en');
assert.equal(english.lookup('Lịch sử'), 'History');
assert.equal(english.t('jobs_found', { count: 3 }), 'Found 3 jobs.');

console.log('i18n runtime OK');
