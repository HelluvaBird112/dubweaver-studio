const form = document.getElementById('jobForm');
const tr = (key, params = {}) => window.I18n?.t(key, params) ?? key;
const startBtn = document.getElementById('startBtn');
const stopBtn = document.getElementById('stopBtn');
const hint = document.getElementById('formHint');
const jobStatus = document.getElementById('jobStatus');
const jobIdBox = document.getElementById('jobId');
const logBox = document.getElementById('logBox');
const steps = [...document.querySelectorAll('#steps li')];
const meterBar = document.getElementById('meterBar');
const ttsProgress = document.getElementById('ttsProgress');
const downloads = document.getElementById('downloads');
const segmentsBody = document.querySelector('#segmentsTable tbody');
const refreshSegmentsBtn = document.getElementById('refreshSegmentsBtn');
const clearLogBtn = document.getElementById('clearLogBtn');
const timeline = document.getElementById('timeline');
const timelineSummary = document.getElementById('timelineSummary');
const saveSettingsBtn = document.getElementById('saveSettingsBtn');
const loadSettingsBtn = document.getElementById('loadSettingsBtn');
const exportSettingsBtn = document.getElementById('exportSettingsBtn');
const importSettingsInput = document.getElementById('importSettingsInput');
const clearSettingsBtn = document.getElementById('clearSettingsBtn');
const loadEdgeVoicesBtn = document.getElementById('loadEdgeVoicesBtn');
const refreshEdgeVoicesBtn = document.getElementById('refreshEdgeVoicesBtn');
const edgeVoiceLocale = document.getElementById('edgeVoiceLocale');
const edgeVoicesStatus = document.getElementById('edgeVoicesStatus');
const edgeVoicesBody = document.querySelector('#edgeVoicesTable tbody');
const voiceRefsInput = document.getElementById('voiceRefsInput');
const voiceRefsList = document.getElementById('voiceRefsList');
const referenceAudioInput = document.getElementById('referenceAudio');
const referenceTextInput = form.elements.namedItem('reference_text');
const defaultVoiceStatus = document.getElementById('defaultVoiceStatus');
const clearDefaultVoiceBtn = document.getElementById('clearDefaultVoiceBtn');
const videoFile = document.getElementById('videoFile');
const batchMode = document.getElementById('batchMode');
const batchUseSubtitleDirect = document.getElementById('batchUseSubtitleDirect');
const batchStatus = document.getElementById('batchStatus');
const subtitleSource = document.getElementById('subtitleSource');
const subtitleFile = document.getElementById('subtitleFile');
const subtitleUploadField = document.getElementById('subtitleUploadField');
const whisperOptions = document.getElementById('whisperOptions');
const SETTINGS_KEY = 'dub_ui_voxcpm2_settings_v4_3';
const VOICE_DB_NAME = 'dub_ui_voxcpm2_voice_library';
const VOICE_DB_VERSION = 1;
const VOICE_STORE = 'libraries';
const ACTIVE_VOICE_LIBRARY = 'active';
document.documentElement.classList.add('js-enabled');

let currentJobId = null;
let eventSource = null;
let pollTimer = null;
let autoLoadedFinal = false;
let voiceReferences = [];
let defaultReferenceFile = null;
let activeBatch = false;
let batchCancelled = false;

function updateSubtitleSourceUI() {
  const useWhisper = subtitleSource?.value === 'whisper';
  whisperOptions?.classList.toggle('is-hidden', !useWhisper);
  subtitleUploadField?.classList.toggle('is-hidden', useWhisper);
  if (subtitleFile) subtitleFile.required = !useWhisper;
}

function updateBatchUI() {
  const enabled = !!batchMode?.checked;
  if (videoFile) videoFile.multiple = enabled;
  if (subtitleFile) subtitleFile.multiple = enabled;
  if (!enabled && batchStatus) batchStatus.classList.add('is-hidden');
}

function openModal(layer, trigger) {
  if (!layer) return;
  layer._trigger = trigger || document.activeElement;
  bootstrap.Modal.getOrCreateInstance(layer).show();
}

function createModal({ id, title, owner = document.body, className = '' }) {
  const layer = document.createElement('div');
  layer.id = id;
  layer.className = `modal fade ${className}`.trim();
  layer.tabIndex = -1;
  layer.innerHTML = `
    <div class="modal-dialog modal-dialog-centered modal-dialog-scrollable">
      <section class="modal-content" aria-labelledby="${id}Title">
        <header class="modal-header">
          <div><div class="eyebrow">Workspace panel</div><h2 id="${id}Title">${title}</h2></div>
          <button type="button" class="btn-close btn-close-white" data-bs-dismiss="modal" aria-label="Đóng"></button>
        </header>
        <div class="modal-body"></div>
      </section>
    </div>`;
  owner.appendChild(layer);
  layer.addEventListener('hidden.bs.modal', () => layer._trigger?.focus?.());
  return layer;
}

function setupCompactWorkspace() {
  if (document.documentElement.dataset.workspaceReady === 'true') return;
  document.documentElement.dataset.workspaceReady = 'true';
  const openSettingsBtn = document.getElementById('openSettingsBtn');
  const openJobsBtn = document.getElementById('openJobsBtn');
  const openTimelineBtn = document.getElementById('openTimelineBtn');
  const inputSection = form.querySelector('.input-section');
  const settingsToolbar = form.querySelector('.settings-toolbar');
  const advancedSections = [...form.querySelectorAll('.section-box:not(.input-section)')];

  const settingsModal = createModal({ id: 'settingsModal', title: 'Cài đặt nâng cao', className: 'settings-modal' });
  const settingsContent = settingsModal.querySelector('.modal-body');
  [settingsToolbar, ...advancedSections].filter(Boolean).forEach(node => {
    node.querySelectorAll('input, select, textarea, button').forEach(control => {
      if (!control.hasAttribute('form')) control.setAttribute('form', 'jobForm');
    });
  });
  if (settingsToolbar) settingsContent.appendChild(settingsToolbar);
  advancedSections.forEach(section => settingsContent.appendChild(section));
  openSettingsBtn?.addEventListener('click', () => openModal(settingsModal, openSettingsBtn));

  if (inputSection) {
    const summary = document.createElement('div');
    summary.className = 'quick-config-summary';
    inputSection.insertAdjacentElement('afterend', summary);
    const llmProviderSelect = form.elements.namedItem('llm_provider');
    const ttsBackendSelect = form.elements.namedItem('tts_backend');
    const mixModeSelect = form.elements.namedItem('mix_mode');
    const updateSummary = () => {
      const provider = llmProviderSelect?.value || 'none';
      const tts = ttsBackendSelect?.value || 'voxcpm';
      const mix = mixModeSelect?.value || 'duck';
      summary.innerHTML = `<span>LLM: <b>${escapeHtml(provider)}</b></span><span>TTS: <b>${escapeHtml(tts)}</b></span><span>Mix: <b>${escapeHtml(mix)}</b></span>`;
      document.querySelectorAll('.cliproxy-field').forEach(field => {
        field.classList.toggle('is-hidden', provider !== 'cliproxyapi');
      });
    };
    // Advanced controls live inside a body-level modal. They remain associated
    // with jobForm through form="jobForm", but their DOM events do not bubble
    // through the form element, so listen on the controls themselves.
    [llmProviderSelect, ttsBackendSelect, mixModeSelect]
      .filter(Boolean)
      .forEach(control => control.addEventListener('change', updateSummary));
    updateSummary();
  }

  const historyCard = document.querySelector('.job-history-card');
  const jobsModal = createModal({ id: 'jobsModal', title: 'Job history & resume', className: 'wide-modal' });
  if (historyCard) jobsModal.querySelector('.modal-body').appendChild(historyCard);
  openJobsBtn?.addEventListener('click', () => {
    openModal(jobsModal, openJobsBtn);
    loadJobsHistory().catch(() => {});
  });

  const timelineCard = document.querySelector('.timeline-card');
  const timelineModal = createModal({ id: 'timelineModal', title: 'Timeline QA', className: 'wide-modal' });
  if (timelineCard) timelineModal.querySelector('.modal-body').appendChild(timelineCard);
  openTimelineBtn?.addEventListener('click', () => {
    openModal(timelineModal, openTimelineBtn);
    if (currentJobId && !timeline.children.length) loadTimelineAndSegments().catch(() => {});
  });
}


function showToast(message) {
  let toast = document.getElementById('settingsToast');
  if (!toast) {
    toast = document.createElement('div');
    toast.id = 'settingsToast';
    toast.className = 'toast position-fixed end-0 bottom-0 m-3 text-bg-dark border-info';
    toast.setAttribute('role', 'status');
    toast.innerHTML = '<div class="toast-body"></div>';
    document.body.appendChild(toast);
  }
  toast.querySelector('.toast-body').textContent = message;
  bootstrap.Toast.getOrCreateInstance(toast, { delay: 2600 }).show();
}

function syncVoiceReferenceFields() {
  voiceRefsList?.querySelectorAll('.voice-ref-row').forEach(row => {
    const ref = voiceReferences[Number(row.dataset.index)];
    if (!ref) return;
    ref.name = row.querySelector('.voice-ref-name')?.value?.trim() || '';
    ref.text = row.querySelector('.voice-ref-text')?.value?.trim() || '';
  });
}

function renderVoiceReferences() {
  if (!voiceRefsList) return;
  if (!voiceReferences.length) {
    voiceRefsList.innerHTML = `<p class="hint">${escapeHtml(tr('no_voice_refs'))}</p>`;
    return;
  }
  voiceRefsList.innerHTML = voiceReferences.map((ref, index) => `
    <div class="voice-ref-row" data-index="${index}">
      <div class="voice-ref-file" title="${escapeHtml(ref.file.name)}">${escapeHtml(ref.file.name)}</div>
      <input type="text" class="voice-ref-name" value="${escapeHtml(ref.name)}" placeholder="male_1" aria-label="${escapeHtml(tr('speaker_name_label', { name: ref.file.name }))}" />
      <input type="text" class="voice-ref-text" value="${escapeHtml(ref.text)}" placeholder="${escapeHtml(tr('reference_transcript_placeholder'))}" aria-label="${escapeHtml(tr('reference_text_label', { name: ref.file.name }))}" />
      <button type="button" class="secondary remove-voice-ref" aria-label="${escapeHtml(tr('remove_voice_ref'))}">×</button>
    </div>`).join('');
}

function addVoiceReferenceFiles(files) {
  syncVoiceReferenceFields();
  for (const file of files) {
    const basename = file.name.replace(/\.[^.]+$/, '').toLowerCase();
    const suggested = /^(male|female)_[1-9]\d*$/.test(basename) ? basename : `male_${voiceReferences.length + 1}`;
    voiceReferences.push({ file, name: suggested, text: '' });
  }
  renderVoiceReferences();
}

function appendVoiceReferences(fd) {
  syncVoiceReferenceFields();
  const seen = new Set();
  for (const ref of voiceReferences) {
    const name = ref.name.toLowerCase();
    if (!/^(male|female)_[1-9]\d*$/.test(name)) {
      throw new Error(tr('invalid_voice', { name: ref.name }));
    }
    if (seen.has(name)) throw new Error(tr('duplicate_voice', { name }));
    seen.add(name);
    fd.append('voice_ref_names', name);
    fd.append('voice_ref_texts', ref.text || '');
    fd.append('voice_ref_audios', ref.file, ref.file.name);
  }
}

function updateDefaultVoiceStatus() {
  if (defaultVoiceStatus) {
    defaultVoiceStatus.textContent = defaultReferenceFile
      ? tr('default_voice_selected', { name: defaultReferenceFile.name })
      : tr('no_default_voice');
  }
  clearDefaultVoiceBtn?.classList.toggle('is-hidden', !defaultReferenceFile);
}

function openVoiceDatabase() {
  return new Promise((resolve, reject) => {
    if (!window.indexedDB) {
      reject(new Error(tr('indexeddb_unavailable')));
      return;
    }
    const request = indexedDB.open(VOICE_DB_NAME, VOICE_DB_VERSION);
    request.onupgradeneeded = () => {
      const db = request.result;
      if (!db.objectStoreNames.contains(VOICE_STORE)) db.createObjectStore(VOICE_STORE, { keyPath: 'id' });
    };
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error || new Error('IndexedDB open failed'));
  });
}

async function withVoiceStore(mode, operation) {
  const db = await openVoiceDatabase();
  try {
    return await new Promise((resolve, reject) => {
      const tx = db.transaction(VOICE_STORE, mode);
      const store = tx.objectStore(VOICE_STORE);
      let result;
      try { result = operation(store); } catch (err) { reject(err); return; }
      tx.oncomplete = () => resolve(result?.result);
      tx.onerror = () => reject(tx.error || new Error('IndexedDB transaction failed'));
      tx.onabort = () => reject(tx.error || new Error('IndexedDB transaction aborted'));
    });
  } finally {
    db.close();
  }
}

function serializeVoiceFile(file) {
  if (!file) return null;
  return {
    blob: file.slice(0, file.size, file.type || 'audio/wav'),
    fileName: file.name,
    type: file.type || 'audio/wav',
    lastModified: file.lastModified || Date.now(),
  };
}

function restoreVoiceFile(saved) {
  if (!saved?.blob) return null;
  return new File([saved.blob], saved.fileName || 'reference.wav', {
    type: saved.type || saved.blob.type || 'audio/wav',
    lastModified: saved.lastModified || Date.now(),
  });
}

async function saveVoiceLibrary() {
  syncVoiceReferenceFields();
  const defaultFile = defaultReferenceFile || referenceAudioInput?.files?.[0] || null;
  const record = {
    id: ACTIVE_VOICE_LIBRARY,
    savedAt: new Date().toISOString(),
    defaultVoice: serializeVoiceFile(defaultFile),
    defaultText: referenceTextInput?.value?.trim() || '',
    voices: voiceReferences.map(ref => ({
      ...serializeVoiceFile(ref.file),
      name: ref.name,
      text: ref.text || '',
    })),
  };
  await withVoiceStore('readwrite', store => store.put(record));
}

async function loadVoiceLibrary() {
  const record = await withVoiceStore('readonly', store => store.get(ACTIVE_VOICE_LIBRARY));
  if (!record) {
    updateDefaultVoiceStatus();
    return 0;
  }
  defaultReferenceFile = restoreVoiceFile(record.defaultVoice);
  if (referenceTextInput && typeof record.defaultText === 'string') referenceTextInput.value = record.defaultText;
  if (referenceAudioInput) referenceAudioInput.value = '';
  voiceReferences = (record.voices || []).map(saved => ({
    file: restoreVoiceFile(saved),
    name: saved.name || '',
    text: saved.text || '',
  })).filter(ref => ref.file);
  updateDefaultVoiceStatus();
  renderVoiceReferences();
  return voiceReferences.length + (defaultReferenceFile ? 1 : 0);
}

async function clearVoiceLibrary() {
  await withVoiceStore('readwrite', store => store.delete(ACTIVE_VOICE_LIBRARY));
  defaultReferenceFile = null;
  voiceReferences = [];
  if (referenceAudioInput) referenceAudioInput.value = '';
  updateDefaultVoiceStatus();
  renderVoiceReferences();
}

async function applyRuntimeConfig() {
  const res = await fetch('/api/runtime-config');
  if (!res.ok) return;
  const config = await res.json();
  const input = form.elements.namedItem('cliproxy_base_url');
  const current = input?.value?.trim() || '';
  const isLocalDefault = /^http:\/\/(127\.0\.0\.1|localhost):8317\/v1\/?$/i.test(current);
  if (input && config.cliproxy_base_url && (!current || isLocalDefault)) {
    input.value = config.cliproxy_base_url;
    input.dispatchEvent(new Event('change', { bubbles: true }));
  }
}

function collectSettings() {
  const data = { version: 2, savedAt: new Date().toISOString(), values: {} };
  const fields = [...form.elements];
  for (const el of fields) {
    if (!el.name) continue;
    if (el.type === 'file') continue;
    if (el.name === 'api_key') continue;
    if (el.type === 'password') continue;
    if (el.type === 'checkbox') data.values[el.name] = !!el.checked;
    else data.values[el.name] = el.value;
  }
  return data;
}

function applySettings(data) {
  const values = data?.values || data || {};
  let applied = 0;
  for (const [name, value] of Object.entries(values)) {
    const els = [...form.elements].filter(el => el.name === name);
    for (const el of els) {
      if (el.type === 'file' || el.type === 'password') continue;
      if (el.type === 'checkbox') el.checked = Boolean(value);
      else el.value = value ?? '';
      el.dispatchEvent(new Event('change', { bubbles: true }));
      applied++;
    }
  }
  return applied;
}

async function saveSettings() {
  localStorage.setItem(SETTINGS_KEY, JSON.stringify(collectSettings(), null, 2));
  try {
    await saveVoiceLibrary();
    showToast(tr('settings_and_voices_saved', { count: voiceReferences.length + (defaultReferenceFile || referenceAudioInput?.files?.[0] ? 1 : 0) }));
  } catch (err) {
    showToast(tr('settings_saved_voice_failed', { error: err.message }));
  }
}

async function loadSettings() {
  const raw = localStorage.getItem(SETTINGS_KEY);
  if (!raw) {
    showToast(tr('settings_missing'));
    return 0;
  }
  const count = applySettings(JSON.parse(raw));
  let voiceCount = 0;
  try { voiceCount = await loadVoiceLibrary(); } catch (err) { console.warn('Failed to load voice library', err); }
  showToast(tr('settings_and_voices_loaded', { count, voiceCount }));
  return count;
}

function exportSettings() {
  const blob = new Blob([JSON.stringify(collectSettings(), null, 2)], { type: 'application/json' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = `dub-ui-settings-${new Date().toISOString().slice(0, 10)}.json`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
  showToast(tr('settings_exported'));
}

async function importSettings(file) {
  if (!file) return;
  const text = await file.text();
  const data = JSON.parse(text);
  const count = applySettings(data);
  localStorage.setItem(SETTINGS_KEY, JSON.stringify(data, null, 2));
  showToast(tr('settings_imported', { count }));
  importSettingsInput.value = '';
}

async function clearSettings() {
  localStorage.removeItem(SETTINGS_KEY);
  try { await clearVoiceLibrary(); } catch (err) { console.warn('Failed to clear voice library', err); }
  showToast(tr('settings_and_voices_cleared'));
}

async function loadEdgeVoices(refresh = false) {
  if (!edgeVoicesBody) return;
  const locale = edgeVoiceLocale?.value?.trim() || '';
  edgeVoicesStatus.textContent = tr('voices_loading');
  edgeVoicesBody.innerHTML = `<tr><td colspan="4">${escapeHtml(tr('loading'))}</td></tr>`;
  try {
    const res = await fetch(`/api/edge/voices?locale=${encodeURIComponent(locale)}&refresh=${refresh ? 'true' : 'false'}`);
    if (!res.ok) throw new Error(await res.text());
    const data = await res.json();
    renderEdgeVoices(data.voices || []);
    const localeLabel = locale ? (window.I18n?.locale === 'en' ? ` for "${locale}"` : ` cho "${locale}"`) : '';
    edgeVoicesStatus.textContent = tr('voices_found', { count: data.count || 0, locale: localeLabel });
  } catch (err) {
    edgeVoicesStatus.textContent = tr('voices_failed', { error: err.message });
    edgeVoicesBody.innerHTML = `<tr><td colspan="4">${escapeHtml(tr('voices_failed_help'))}</td></tr>`;
  }
}

function renderEdgeVoices(voices) {
  edgeVoicesBody.innerHTML = '';
  if (!voices.length) {
    edgeVoicesBody.innerHTML = `<tr><td colspan="4">${escapeHtml(tr('voices_empty'))}</td></tr>`;
    return;
  }
  for (const v of voices) {
    const shortName = v.ShortName || v.Name || '';
    const tr = document.createElement('tr');
    tr.innerHTML = `
      <td><code>${escapeHtml(shortName)}</code><br><span class="hint">${escapeHtml(v.FriendlyName || v.Name || '')}</span></td>
      <td>${escapeHtml(v.Locale || '')}</td>
      <td>${escapeHtml(v.Gender || '')}</td>
      <td><div class="voice-actions"><button type="button" class="secondary use-primary">Primary</button><button type="button" class="secondary use-fallback">Fallback</button></div></td>
    `;
    tr.querySelector('.use-primary').addEventListener('click', () => {
      const input = form.elements.namedItem('edge_voice');
      if (input) input.value = shortName;
      showToast(tr('voice_primary', { name: shortName }));
    });
    tr.querySelector('.use-fallback').addEventListener('click', () => {
      const input = form.elements.namedItem('edge_fallback_voice');
      if (input) input.value = shortName;
      showToast(tr('voice_fallback', { name: shortName }));
    });
    edgeVoicesBody.appendChild(tr);
  }
}

function appendLog(evt) {
  const line = `[${evt.time || '--:--:--'}] ${evt.kind || 'log'}: ${evt.message || ''}\n`;
  logBox.textContent += line;
  logBox.scrollTop = logBox.scrollHeight;
}

function setSteps(current, status) {
  steps.forEach(li => {
    const pass = Number(li.dataset.pass);
    li.classList.remove('active', 'done', 'error');
    if (status === 'error' && pass === current) li.classList.add('error');
    else if (pass < current || status === 'done') li.classList.add('done');
    else if (pass === current) li.classList.add('active');
  });
  const pct = status === 'done' ? 100 : Math.max(0, Math.min(100, (current / 9) * 100));
  meterBar.style.width = `${pct}%`;
}

function renderDownloads(files) {
  downloads.innerHTML = '';
  if (!files || Object.keys(files).length === 0) {
    downloads.innerHTML = `<p class="hint">${escapeHtml(tr('no_outputs'))}</p>`;
    return;
  }
  const labels = {
    output_video: 'Output video',
    whisper_subtitle_srt: 'Whisper subtitle (raw SRT)',
    speaker_tagged_subtitle_srt: 'Speaker-tagged source SRT',
    dub_track_wav: 'Dub WAV',
    final_audio_wav: 'Final audio',
    background_no_vocals_wav: 'Background no-vocals',
    segments_initial_json: 'Initial segments',
    segments_translated_json: 'Translated segments',
    segments_final_json: 'Final segments',
    timeline_report_json: 'Timeline report',
    manual_review_srt: 'Manual review SRT',
    dub_subtitle_actual_srt: 'Dub subtitle SRT (actual timing)',
    dub_subtitle_original_srt: 'Dub subtitle SRT (original timing)',
    translation_template_json: 'Translation template',
    pipeline_log: 'Pipeline log',
    run_config_json: 'Run config'
  };
  const preferredOrder = [
    'output_video',
    'speaker_tagged_subtitle_srt',
    'whisper_subtitle_srt',
    'dub_subtitle_actual_srt',
    'dub_subtitle_original_srt',
    'dub_track_wav',
    'final_audio_wav',
    'background_no_vocals_wav',
    'segments_final_json',
    'timeline_report_json',
    'manual_review_srt',
    'pipeline_log',
    'run_config_json',
    'segments_translated_json',
    'segments_initial_json',
    'translation_template_json',
  ];
  const ordered = [
    ...preferredOrder.filter(k => files[k]),
    ...Object.keys(files).filter(k => !preferredOrder.includes(k)),
  ];
  for (const key of ordered) {
    const url = files[key];
    const a = document.createElement('a');
    a.href = url;
    a.textContent = labels[key] || key;
    a.target = '_blank';
    a.setAttribute('download', '');
    if (key === 'output_video') a.classList.add('primary-download');
    if (key.includes('subtitle') || key === 'manual_review_srt') a.classList.add('subtitle-download');
    downloads.appendChild(a);
  }
}

function baseName(fileName) {
  return String(fileName || '').replace(/\.[^.]+$/, '').trim().toLowerCase();
}

function createBatchOutputGroup() {
  const stamp = new Date().toISOString().replace(/[^0-9]/g, '').slice(0, 14);
  const suffix = Math.random().toString(36).slice(2, 8);
  return `batch_${stamp}_${suffix}`;
}

function buildBatchItems() {
  const videos = [...(videoFile?.files || [])];
  const subtitles = [...(subtitleFile?.files || [])];
  if (!videos.length) throw new Error(tr('video_required'));
  if (!batchMode?.checked && videos.length > 1) throw new Error(tr('single_video_only'));
  if (subtitleSource?.value === 'whisper') return videos.map(video => ({ video, subtitle: null }));
  if (!subtitles.length) throw new Error(tr('subtitle_required'));
  if (!batchMode?.checked) return [{ video: videos[0], subtitle: subtitles[0] }];

  const subtitleByBase = new Map();
  for (const subtitle of subtitles) {
    const key = baseName(subtitle.name);
    if (subtitleByBase.has(key)) throw new Error(tr('duplicate_batch_name', { name: key }));
    subtitleByBase.set(key, subtitle);
  }
  const used = new Set();
  const items = videos.map(video => {
    const subtitle = subtitleByBase.get(baseName(video.name)) || null;
    if (subtitle) used.add(subtitle);
    return { video, subtitle };
  });
  const missingItems = items.filter(item => !item.subtitle);
  const unusedSubtitles = subtitles.filter(subtitle => !used.has(subtitle));
  if (missingItems.length) {
    if (missingItems.length !== unusedSubtitles.length || videos.length !== subtitles.length) {
      const missing = missingItems.map(item => item.video.name).join(', ');
      throw new Error(tr('batch_pair_failed', { names: missing }));
    }
    missingItems.forEach((item, index) => { item.subtitle = unusedSubtitles[index]; });
  }
  return items;
}

function buildJobFormData(item) {
  const fd = new FormData(form);
  fd.delete('video');
  fd.delete('subs');
  fd.delete('reference_audio');
  fd.delete('voice_ref_names');
  fd.delete('voice_ref_texts');
  fd.delete('voice_ref_audios');
  fd.delete('batch_output_group');
  fd.delete('batch_output_name');
  fd.append('video', item.video, item.video.name);
  if (item.subtitle) fd.append('subs', item.subtitle, item.subtitle.name);
  if (item.batchOutputGroup) {
    fd.set('batch_output_group', item.batchOutputGroup);
    fd.set('batch_output_name', item.video.name);
  }
  const defaultFile = defaultReferenceFile || referenceAudioInput?.files?.[0] || null;
  if (defaultFile) fd.append('reference_audio', defaultFile, defaultFile.name);
  if (!form.load_denoiser.checked) fd.set('load_denoiser', 'false');
  if (!form.strict_voice_lock.checked) fd.set('strict_voice_lock', 'false');
  if (!form.reference_preprocess.checked) fd.set('reference_preprocess', 'false');
  if (!form.force_fit.checked) fd.set('force_fit', 'false');
  if (!form.whisper_vad_filter.checked) fd.set('whisper_vad_filter', 'false');
  if (!form.auto_speaker_tags.checked) fd.set('auto_speaker_tags', 'false');
  if (batchMode?.checked && batchUseSubtitleDirect?.checked && item.subtitle) {
    fd.set('skip_translation', 'true');
    fd.set('auto_speaker_tags', 'false');
  }
  appendVoiceReferences(fd);
  return fd;
}

async function postJob(item) {
  const res = await fetch('/api/jobs', { method: 'POST', body: buildJobFormData(item) });
  if (!res.ok) throw new Error(await res.text());
  return res.json();
}

async function waitForJobTerminal(jobId) {
  while (true) {
    const res = await fetch(`/api/jobs/${jobId}`);
    if (!res.ok) throw new Error(await res.text());
    const snap = await res.json();
    updateSnapshot(snap);
    if (['done', 'error', 'cancelled'].includes(snap.status)) return snap;
    await new Promise(resolve => setTimeout(resolve, 2000));
  }
}

function showBatchProgress(current, total, name, status = '') {
  if (!batchStatus) return;
  batchStatus.classList.remove('is-hidden');
  batchStatus.textContent = tr('batch_progress', { current, total, name, status });
}

async function runBatch(items) {
  activeBatch = true;
  batchCancelled = false;
  const batchOutputGroup = createBatchOutputGroup();
  startBtn.disabled = true;
  stopBtn.disabled = true;
  const results = [];
  try {
    for (let index = 0; index < items.length; index++) {
      if (batchCancelled) break;
      const item = { ...items[index], batchOutputGroup };
      showBatchProgress(index + 1, items.length, item.video.name, tr('uploading'));
      autoLoadedFinal = false;
      const snap = await postJob(item);
      currentJobId = snap.id;
      updateSnapshot(snap);
      connectEvents(currentJobId);
      showBatchProgress(index + 1, items.length, item.video.name, tr('running'));
      const terminal = await waitForJobTerminal(currentJobId);
      if (terminal.status === 'done') {
        results.push(terminal);
      } else if (batchCancelled) {
        break;
      } else {
        throw new Error(tr('batch_job_failed', { name: item.video.name, status: terminal.status }));
      }
    }
    if (batchCancelled) {
      hint.textContent = tr('batch_cancelled', { count: results.length, total: items.length });
    } else {
      hint.textContent = tr('batch_done', { count: results.length });
      showBatchProgress(results.length, items.length, '', tr('done'));
      autoLoadedFinal = true;
      await loadTimelineAndSegments();
    }
  } finally {
    activeBatch = false;
    startBtn.disabled = false;
    stopBtn.disabled = true;
  }
}

function updateSnapshot(snap) {
  jobStatus.textContent = `${snap.status} — ${snap.current_pass_name || '-'}`;
  jobIdBox.textContent = snap.id || '-';
  setSteps(Number(snap.current_pass || 0), snap.status);
  if (snap.tts_total) ttsProgress.textContent = `TTS: ${snap.tts_current}/${snap.tts_total}`;
  renderDownloads(snap.files || {});
  stopBtn.disabled = snap.status !== 'running';
  startBtn.disabled = activeBatch || snap.status === 'running';
  if (snap.status === 'done' && !activeBatch && !autoLoadedFinal) {
    autoLoadedFinal = true;
    loadTimelineAndSegments();
  }
}

async function fetchStatus() {
  if (!currentJobId) return;
  const res = await fetch(`/api/jobs/${currentJobId}`);
  if (!res.ok) return;
  const snap = await res.json();
  updateSnapshot(snap);
  if (['done', 'error', 'cancelled'].includes(snap.status) && pollTimer) {
    clearInterval(pollTimer);
    pollTimer = null;
  }
}

function connectEvents(jobId) {
  if (eventSource) eventSource.close();
  eventSource = new EventSource(`/api/jobs/${jobId}/events`);
  eventSource.addEventListener('message', ev => {
    const data = JSON.parse(ev.data);
    appendLog(data);
    fetchStatus();
    if (['done', 'error', 'cancelled'].includes(data.status)) eventSource.close();
  });
  eventSource.onerror = () => {
    appendLog({ time: new Date().toLocaleTimeString(), kind: 'warn', message: 'SSE disconnected. Polling status only.' });
    eventSource.close();
  };
}


saveSettingsBtn?.addEventListener('click', () => saveSettings());
loadSettingsBtn?.addEventListener('click', () => loadSettings());
exportSettingsBtn?.addEventListener('click', exportSettings);
importSettingsInput?.addEventListener('change', (ev) => importSettings(ev.target.files?.[0]));
clearSettingsBtn?.addEventListener('click', () => clearSettings());
loadEdgeVoicesBtn?.addEventListener('click', () => loadEdgeVoices(false));
refreshEdgeVoicesBtn?.addEventListener('click', () => loadEdgeVoices(true));
edgeVoiceLocale?.addEventListener('keydown', (ev) => { if (ev.key === 'Enter') { ev.preventDefault(); loadEdgeVoices(false); } });
voiceRefsInput?.addEventListener('change', () => {
  addVoiceReferenceFiles([...(voiceRefsInput.files || [])]);
  voiceRefsInput.value = '';
});
voiceRefsList?.addEventListener('click', ev => {
  const button = ev.target.closest('.remove-voice-ref');
  if (!button) return;
  syncVoiceReferenceFields();
  voiceReferences.splice(Number(button.closest('.voice-ref-row').dataset.index), 1);
  renderVoiceReferences();
});
referenceAudioInput?.addEventListener('change', () => {
  defaultReferenceFile = referenceAudioInput.files?.[0] || null;
  updateDefaultVoiceStatus();
});
clearDefaultVoiceBtn?.addEventListener('click', () => {
  defaultReferenceFile = null;
  if (referenceAudioInput) referenceAudioInput.value = '';
  updateDefaultVoiceStatus();
});
batchMode?.addEventListener('change', updateBatchUI);
subtitleSource?.addEventListener('change', updateSubtitleSourceUI);
updateSubtitleSourceUI();
updateBatchUI();
updateDefaultVoiceStatus();

// Load saved settings automatically only when the user has previously saved them.
document.addEventListener('DOMContentLoaded', () => {
  if (localStorage.getItem(SETTINGS_KEY)) {
    loadSettings().catch(err => console.warn('Failed to auto-load settings', err));
  } else {
    loadVoiceLibrary().catch(err => console.warn('Failed to auto-load voice library', err));
  }
  applyRuntimeConfig().catch(err => console.warn('Failed to load runtime config', err));
});

form.addEventListener('submit', async (e) => {
  e.preventDefault();
  hint.textContent = tr('upload_starting');
  startBtn.disabled = true;
  autoLoadedFinal = false;
  logBox.textContent = '';
  segmentsBody.innerHTML = '';
  timeline.innerHTML = '';
  timelineSummary.innerHTML = '';

  try {
    const items = buildBatchItems();
    if (batchMode?.checked || items.length > 1) {
      await runBatch(items);
    } else {
      const snap = await postJob(items[0]);
      currentJobId = snap.id;
      updateSnapshot(snap);
      connectEvents(currentJobId);
      if (pollTimer) clearInterval(pollTimer);
      pollTimer = setInterval(fetchStatus, 2500);
      hint.textContent = tr('job_started', { id: currentJobId });
    }
  } catch (err) {
    hint.textContent = tr('failed', { error: err.message });
    startBtn.disabled = false;
  }
});

stopBtn.addEventListener('click', async () => {
  if (activeBatch) batchCancelled = true;
  if (!currentJobId) return;
  await fetch(`/api/jobs/${currentJobId}/stop`, { method: 'POST' });
  fetchStatus();
});

clearLogBtn.addEventListener('click', () => { logBox.textContent = ''; });
refreshSegmentsBtn.addEventListener('click', loadTimelineAndSegments);

async function loadTimelineAndSegments() {
  if (!currentJobId) return;
  segmentsBody.innerHTML = `<tr><td colspan="11">${escapeHtml(tr('loading'))}</td></tr>`;
  timeline.innerHTML = `<p class="hint">${escapeHtml(tr('timeline_loading'))}</p>`;

  const res = await fetch(`/api/jobs/${currentJobId}/segments?stage=final`);
  if (!res.ok) {
    segmentsBody.innerHTML = `<tr><td colspan="11">${escapeHtml(tr('final_not_ready'))}</td></tr>`;
    timeline.innerHTML = `<p class="hint">${escapeHtml(tr('timeline_not_ready'))}</p>`;
    return;
  }
  const rows = await res.json();
  renderSegmentsTable(rows);
  renderTimeline(rows);
}

function renderSegmentsTable(rows) {
  segmentsBody.innerHTML = '';
  if (!rows.length) {
    segmentsBody.innerHTML = `<tr><td colspan="11">${escapeHtml(tr('no_segments'))}</td></tr>`;
    return;
  }
  for (const s of rows) {
    const actualEnd = s.actual_audio_end_ms ?? s.end_ms;
    const over = Number(s.over_available_end_ms || 0);
    const overCls = over > 0 ? 'over-bad' : Number(s.over_original_end_ms || 0) > 0 ? 'over-warn' : '';
    const tr = document.createElement('tr');
    tr.innerHTML = `
      <td>${s.id}<br><span class="speaker-label">${escapeHtml(s.speaker || 'default')}</span></td>
      <td>${msToTime(s.start_ms)}</td>
      <td>${msToTime(s.original_end_ms || s.end_ms)}</td>
      <td>${msToTime(s.available_end_ms || s.end_ms)}</td>
      <td>${msToTime(actualEnd)}</td>
      <td class="${overCls}">${formatOver(s)}</td>
      <td class="source"></td>
      <td class="dub"></td>
      <td>${formatTtsDur(s)}</td>
      <td>${escapeHtml(s.fit_method || '')}<br><span class="hint">ratio ${s.fit_ratio ?? ''}</span></td>
      <td class="status-${escapeHtml(s.status || '')}">${escapeHtml(s.status || '')}${s.tts_truncated_suspected ? `<br><span class="danger-text">${escapeHtml(tr('suspect_short'))}</span>` : ''}</td>
    `;
    tr.children[6].textContent = s.source_text || '';
    tr.children[7].textContent = s.adapted_text || s.target_text || '';
    segmentsBody.appendChild(tr);
  }
}

function renderTimeline(rows) {
  timeline.innerHTML = '';
  const usable = rows.filter(s => Number.isFinite(Number(s.start_ms)));
  if (!usable.length) {
    timeline.innerHTML = `<p class="hint">${escapeHtml(tr('no_timeline'))}</p>`;
    return;
  }

  const maxEnd = Math.max(...usable.map(s => Math.max(
    Number(s.end_ms || 0),
    Number(s.actual_audio_end_ms || 0),
    Number(s.available_end_ms || 0),
    Number(s.next_start_ms || 0)
  )), 1000);

  const ok = usable.filter(s => s.status === 'ok').length;
  const review = usable.length - ok;
  const extended = usable.filter(s => Number(s.over_original_end_ms || 0) > 0).length;
  const overAvail = usable.filter(s => Number(s.over_available_end_ms || 0) > 0 || s.over_next_start).length;
  timelineSummary.innerHTML = `
    <div class="summary-card"><b>${usable.length}</b><span>segments</span></div>
    <div class="summary-card"><b>${ok}</b><span>ok</span></div>
    <div class="summary-card"><b>${extended}</b><span>${escapeHtml(tr('audio_over'))}</span></div>
    <div class="summary-card"><b>${overAvail}</b><span>${escapeHtml(tr('over_available'))}</span></div>
  `;

  const frag = document.createDocumentFragment();
  for (const s of usable) {
    const row = document.createElement('div');
    row.className = 'timeline-row';
    const label = document.createElement('div');
    label.className = 'timeline-label';
    label.title = `${s.id}: ${s.adapted_text || s.source_text || ''}`;
    label.textContent = `#${s.id} ${(s.speaker || 'default')} ${msToTime(s.start_ms)}`;
    const lane = document.createElement('div');
    lane.className = 'timeline-lane';

    const start = Number(s.start_ms || 0);
    const originalEnd = Number(s.original_end_ms || s.end_ms || start);
    const availableEnd = Number(s.available_end_ms || originalEnd);
    const actualEnd = Number(s.actual_audio_end_ms || s.end_ms || originalEnd);

    lane.appendChild(makeBar('available', start, Math.max(availableEnd, start + 1), maxEnd, s));
    lane.appendChild(makeBar('original', start, Math.max(originalEnd, start + 1), maxEnd, s));
    const actualClass = (Number(s.over_available_end_ms || 0) > 0 || s.over_next_start) ? 'actual bad' : (Number(s.over_original_end_ms || 0) > 0 ? 'actual warn' : 'actual');
    lane.appendChild(makeBar(actualClass, start, Math.max(actualEnd, start + 1), maxEnd, s));

    row.appendChild(label);
    row.appendChild(lane);
    frag.appendChild(row);
  }
  timeline.appendChild(frag);
}

function makeBar(cls, start, end, maxEnd, s) {
  const div = document.createElement('div');
  div.className = `tbar ${cls}`;
  div.style.left = `${(start / maxEnd) * 100}%`;
  div.style.width = `${Math.max(0.08, ((end - start) / maxEnd) * 100)}%`;
  div.title = `#${s.id}\nstart ${msToTime(start)}\noriginal ${msToTime(s.original_end_ms || s.end_ms)}\navailable ${msToTime(s.available_end_ms || s.end_ms)}\nactual ${msToTime(s.actual_audio_end_ms || s.end_ms)}\n${s.fit_method || ''}`;
  return div;
}

function formatTtsDur(s) {
  const raw = s.raw_tts_duration_ms ?? '';
  const trim = s.tts_duration_ms ?? '';
  const removed = s.trim_removed_ms ? `-${s.trim_removed_ms}ms` : '';
  const minp = s.min_plausible_duration_ms ? `<br><span class="hint">min≈${s.min_plausible_duration_ms}ms ${removed}</span>` : '';
  return `raw ${raw}<br>trim ${trim}${minp}`;
}

function formatOver(s) {
  const overOriginal = Number(s.over_original_end_ms || 0);
  const overAvail = Number(s.over_available_end_ms || 0);
  const next = s.over_next_start ? ' / hits next' : '';
  if (overAvail > 0) return `+${overAvail}ms avail${next}`;
  if (overOriginal > 0) return `+${overOriginal}ms orig${next}`;
  return next ? 'hits next' : '-';
}

function msToTime(ms) {
  ms = Number(ms || 0);
  const sign = ms < 0 ? '-' : '';
  ms = Math.abs(ms);
  const s = Math.floor(ms / 1000);
  const hh = Math.floor(s / 3600);
  const mm = String(Math.floor((s % 3600) / 60)).padStart(2, '0');
  const ss = String(s % 60).padStart(2, '0');
  const mmm = String(ms % 1000).padStart(3, '0');
  return hh ? `${sign}${hh}:${mm}:${ss}.${mmm}` : `${sign}${mm}:${ss}.${mmm}`;
}

function escapeHtml(v) {
  return String(v).replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
}

// -----------------------------
// Job history / resume
// -----------------------------
const refreshJobsBtn = document.getElementById('refreshJobsBtn');
const resumeJobBtn = document.getElementById('resumeJobBtn');
const resumeFromSelect = document.getElementById('resumeFromSelect');
const jobsTableBody = document.querySelector('#jobsTable tbody');
const jobHistoryStatus = document.getElementById('jobHistoryStatus');
const jobDetailBox = document.getElementById('jobDetailBox');
let selectedHistoryJobId = null;

function fmtDate(ts) {
  if (!ts) return '-';
  try { return new Date(Number(ts) * 1000).toLocaleString(); } catch { return '-'; }
}

async function loadJobsHistory() {
  if (!jobsTableBody) return;
  jobHistoryStatus.textContent = tr('jobs_loading');
  jobsTableBody.innerHTML = `<tr><td colspan="7">${escapeHtml(tr('loading'))}</td></tr>`;
  try {
    const res = await fetch('/api/jobs');
    if (!res.ok) throw new Error(await res.text());
    const rows = await res.json();
    renderJobsHistory(rows);
    jobHistoryStatus.textContent = tr('jobs_found', { count: rows.length });
  } catch (err) {
    jobHistoryStatus.textContent = tr('jobs_failed', { error: err.message });
    jobsTableBody.innerHTML = `<tr><td colspan="7">${escapeHtml(tr('jobs_failed', { error: err.message }))}</td></tr>`;
  }
}

function renderJobsHistory(rows) {
  jobsTableBody.innerHTML = '';
  if (!rows.length) {
    jobsTableBody.innerHTML = `<tr><td colspan="7">${escapeHtml(tr('jobs_empty'))}</td></tr>`;
    return;
  }
  for (const j of rows) {
    const files = j.files || {};
    const fileCount = Object.keys(files).length;
    const tr = document.createElement('tr');
    tr.className = j.id === selectedHistoryJobId ? 'selected-row' : '';
    tr.innerHTML = `
      <td><input type="radio" name="history_job" value="${escapeHtml(j.id)}" ${j.id === selectedHistoryJobId ? 'checked' : ''}></td>
      <td><code>${escapeHtml(j.id)}</code></td>
      <td><span class="status-pill status-${escapeHtml(j.status || '')}">${escapeHtml(j.status || '')}</span></td>
      <td>${fmtDate(j.created_at)}</td>
      <td>${escapeHtml(j.current_pass_name || '-')}</td>
      <td>${fileCount}</td>
      <td><div class="button-row small"><button type="button" class="secondary load-job">Load</button><button type="button" class="secondary open-log">Log</button></div></td>
    `;
    tr.querySelector('input[type="radio"]').addEventListener('change', () => { selectedHistoryJobId = j.id; renderJobsHistory(rows); });
    tr.querySelector('.load-job').addEventListener('click', () => loadOldJob(j.id));
    tr.querySelector('.open-log').addEventListener('click', () => window.open(`/api/jobs/${j.id}/files/pipeline_log`, '_blank'));
    jobsTableBody.appendChild(tr);
  }
}

async function loadOldJob(jobId) {
  selectedHistoryJobId = jobId;
  currentJobId = jobId;
  autoLoadedFinal = false;
  logBox.textContent = '';
  segmentsBody.innerHTML = '';
  timeline.innerHTML = '';
  timelineSummary.innerHTML = '';
  try {
    const res = await fetch(`/api/jobs/${jobId}/details`);
    if (!res.ok) throw new Error(await res.text());
    const data = await res.json();
    const snap = data.snapshot || {};
    updateSnapshot(snap);
    renderDownloads(snap.files || {});
    const detail = {
      snapshot: snap,
      stats: data.stats || {},
      config: redactConfigForDisplay(data.config || {}),
      log_tail: data.log_tail || '',
    };
    jobDetailBox.textContent = JSON.stringify(detail, null, 2);
    if ((snap.files || {}).segments_final_json) await loadTimelineAndSegments();
    await loadJobsHistory();
    showToast(tr('job_loaded', { id: jobId }));
  } catch (err) {
    showToast(tr('job_load_failed', { error: err.message }));
  }
}

function redactConfigForDisplay(cfg) {
  const copy = { ...cfg };
  if (copy.api_key) copy.api_key = '***';
  if (copy.runtime_path) copy.runtime_path = '(hidden)';
  return copy;
}

async function resumeSelectedJob() {
  const jobId = selectedHistoryJobId || currentJobId;
  if (!jobId) {
    showToast(tr('resume_missing'));
    return;
  }
  const fd = new FormData();
  fd.set('resume_from', resumeFromSelect?.value || 'auto');
  const apiKeyInput = form.elements.namedItem('api_key');
  if (apiKeyInput?.value) fd.set('api_key', apiKeyInput.value);
  resumeJobBtn.disabled = true;
  try {
    const res = await fetch(`/api/jobs/${jobId}/resume`, { method: 'POST', body: fd });
    if (!res.ok) throw new Error(await res.text());
    const snap = await res.json();
    currentJobId = snap.id;
    selectedHistoryJobId = snap.id;
    autoLoadedFinal = false;
    logBox.textContent = '';
    updateSnapshot(snap);
    connectEvents(currentJobId);
    if (pollTimer) clearInterval(pollTimer);
    pollTimer = setInterval(fetchStatus, 2500);
    showToast(tr('resuming', { id: jobId, stage: resumeFromSelect?.value || 'auto' }));
  } catch (err) {
    showToast(tr('resume_failed', { error: err.message }));
  } finally {
    resumeJobBtn.disabled = false;
  }
}

refreshJobsBtn?.addEventListener('click', loadJobsHistory);
resumeJobBtn?.addEventListener('click', resumeSelectedJob);
if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', setupCompactWorkspace);
else setupCompactWorkspace();


function initTooltips() {
  document.querySelectorAll('.tip[data-tip]').forEach(tip => {
    bootstrap.Tooltip.getInstance(tip)?.dispose();
    tip.tabIndex = 0;
    tip.title = tip.dataset.tip;
    tip.setAttribute('aria-label', tr('parameter_help', { text: tip.dataset.tip }));
    new bootstrap.Tooltip(tip, { container: 'body', trigger: 'hover focus click' });
  });
}

if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', initTooltips);
else initTooltips();
document.addEventListener('i18n:change', initTooltips);
