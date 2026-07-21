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
assert.equal(vietnamese.t('settings_and_voices_saved', { count: 4 }), 'Đã lưu settings và 4 voice vào trình duyệt.');
assert.equal(vietnamese.t('batch_progress', { current: 2, total: 5, name: 'tap02.mp4', status: 'đang chạy' }), 'Batch 2/5: tap02.mp4 đang chạy');

const english = loadI18n('en');
assert.equal(english.locale, 'en');
assert.equal(english.lookup('Lịch sử'), 'History');
assert.equal(english.t('jobs_found', { count: 3 }), 'Found 3 jobs.');
assert.equal(english.t('settings_and_voices_saved', { count: 4 }), 'Saved settings and 4 voices in this browser.');
assert.equal(english.t('batch_progress', { current: 2, total: 5, name: 'ep02.mp4', status: 'running' }), 'Batch 2/5: ep02.mp4 running');
assert.equal(
  english.lookup('Dùng trực tiếp subtitle đã dịch/mark; vẫn cho phép LLM rewrite câu quá dài'),
  'Use translated/tagged subtitles directly while still allowing the LLM to rewrite overlong lines',
);
assert.equal(vietnamese.lookup('Translation source language'), 'Ngôn ngữ nguồn để dịch');

console.log('i18n runtime OK');
