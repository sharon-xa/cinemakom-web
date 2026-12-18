// The player: one <video> with our own controls. Streams are plain MP4 files,
// so the browser's decoder does all the work and no player library is needed.
import * as api from './api.js';
import * as store from './store.js';
import { pickQuality } from './parse.js';
import { t, local, episodeName } from './i18n.js';
import { h, add, clear, icon, loader, select, toast, errorBox } from './ui.js';

const clock = s => {
  s = Math.max(0, Math.floor(s || 0));
  const two = n => String(n).padStart(2, '0');
  const hours = Math.floor(s / 3600);
  return (hours ? hours + ':' + two(Math.floor(s / 60) % 60) : Math.floor(s / 60)) + ':' + two(s % 60);
};
const qualityName = n => (n === 2160 ? '4K' : n + 'p');

// Automatic: what the screen can show and the connection can likely carry.
function wantedHeight() {
  const chosen = Number(store.pref('quality'));
  if (chosen) return chosen;
  const c = navigator.connection || {};
  if (c.saveData || /2g/.test(c.effectiveType || '')) return 360;
  if (c.effectiveType === '3g') return 480;
  return Math.min(screen.width, screen.height) < 600 ? 720 : 1080;
}

export function watch(firstId) {
  // No crossorigin attribute: the CDN's redirect has no CORS header.
  const video = h('video', { playsinline: true, 'webkit-playsinline': true, preload: 'auto' });
  const cues = h('div', { class: 'cues size-' + store.pref('subtitleSize'), 'aria-hidden': 'true' });
  const busy = h('div', { class: 'player-busy' }, loader());
  const heading = h('div', { class: 'player-title' });
  const chips = h('div', { class: 'player-chips' });
  const offer = h('div', { class: 'offer' });
  const failure = h('div', { class: 'failure' });
  const button = (name, label, run, cls) => h('button', { class: cls || 'ctl', 'aria-label': t(label), title: t(label), onclick: run }, icon(name));
  const playButton = button('play', 'play', () => toggle(), 'big');
  const muteButton = button('volume', 'mute', () => { video.muted = !video.muted; });
  const volume = h('input', { type: 'range', class: 'volume', min: 0, max: 1, step: 0.05, 'aria-label': t('volume') });
  const nextButton = button('skip', 'nextEpisode', () => playNext());
  const seek = h('input', { type: 'range', class: 'seek', min: 0, max: 1, step: 'any', value: 0, 'aria-label': t('position') });
  const played = h('i', { class: 'played' }), buffered = h('i', { class: 'buffered' });
  const preview = h('div', { class: 'preview' }, h('i'), h('span'));
  const bar = h('div', { class: 'seekbar' }, buffered, played, seek, preview);
  const now = h('span', { class: 'time' }, '0:00'), left = h('span', { class: 'time' });
  const el = h('div', { class: 'player', tabindex: -1 },
    video, cues, busy,
    h('div', { class: 'shade' }),
    h('div', { class: 'player-top' }, button('prev', 'back', () => window.goBack(), 'ctl back'), heading, chips),
    h('div', { class: 'player-mid', dir: 'ltr' },
      h('button', { class: 'ctl ten', 'aria-label': t('back10'), onclick: () => jump(-10) }, '−10'), playButton,
      h('button', { class: 'ctl ten', 'aria-label': t('forward10'), onclick: () => jump(10) }, '+10')),
    h('div', { class: 'player-bottom', dir: 'ltr' }, now, bar, left, muteButton, volume, nextButton, button('full', 'fullScreen', () => fullScreen())),
    offer, failure);

  const page = { el, title: '', keep: false };
  let id = firstId, turn = 0, dead = false;
  let info = null, show = null, list = [], episode = null, next = null;
  let sources = [], source = null, plan = [], wanted = wantedHeight(), auto = store.pref('quality') === 'auto';
  let resumeTo = 0, shouldPlay = true, savedAt = 0, steadyFrom = 0, stalls = [], watchdog, hideTimer;
  let subtitle = store.pref('subtitles'), textTrack = null, trackEl = null, blob = '', sheets = null;

  // ---- Opening a video ----

  async function open(videoId) {
    const mine = ++turn;
    const stale = () => dead || mine !== turn;
    id = videoId;
    info = episode = next = null;
    sheets = null;
    clear(offer); clear(failure);
    setSubtitle(null);
    el.classList.add('loading');
    wake();
    try {
      // Streams and details together: the picture doesn't wait for the rest.
      const [found, details] = await Promise.all([api.streams(videoId), api.details(videoId).catch(() => null)]);
      if (stale()) return;
      if (!found.length) return fail(t('notPlayable'));
      info = details;
      sources = found;
      const row = store.progress(videoId);
      resumeTo = store.resumeAt(row);
      if (resumeTo) toast(t('resuming', clock(resumeTo)), el);
      show = info;
      draw();
      use(pickQuality(sources, wanted));
      pickSubtitle(subtitle);
      api.sprites(videoId).then(s => { if (!stale()) sheets = s; }, () => {});
      if (info && info.series) {
        const [root, all] = await Promise.all([api.details(info.titleId).catch(() => info), api.episodes(info.titleId).catch(() => [])]);
        if (stale()) return;
        show = root;
        list = all;
        const i = list.findIndex(e => e.id === videoId);
        episode = list[i] || { id: videoId, s: info.season || 1, e: info.episode || 1, label: { first: info.episode || 1, last: info.episode || 1 } };
        next = i >= 0 ? list[i + 1] || null : null;
        draw();
      }
    } catch (e) {
      if (stale()) return;
      el.classList.remove('loading');
      clear(failure).appendChild(errorBox(e, () => open(videoId)));
    }
  }

  function draw() {
    clear(heading);
    const name = show ? local(show) : '';
    page.title = name;
    if (page.retitle) page.retitle();
    add(heading, [h('b', { dir: 'auto' }, name), episode && h('small', {}, t('season', episode.s) + ' · ' + episodeName(episode.label))]);
    clear(chips);
    const tracks = info ? info.subtitles : [];
    add(chips, [
      tracks.length > 0 && select(t('subtitles'), tracks.map(s => [s.lang, t(s.lang)]).concat([['off', t('off')]]),
        tracks.some(s => s.lang === subtitle) ? subtitle : 'off', v => { subtitle = v; pickSubtitle(v); }, 'chip'),
      source && select(t('quality'), sources.map(s => [String(s.height), qualityName(s.height)]), String(source.height), v => {
        auto = false;
        wanted = Number(v);
        resumeTo = video.currentTime || resumeTo;
        use(pickQuality(sources, wanted));
      }, 'chip'),
      select(t('speed'), ['0.5', '0.75', '1', '1.25', '1.5', '2'].map(s => [s, s + '×']), String(video.playbackRate), v => { video.playbackRate = video.defaultPlaybackRate = Number(v); }, 'chip')]);
    nextButton.hidden = !next;
    if ('mediaSession' in navigator && typeof MediaMetadata === 'function') {
      navigator.mediaSession.metadata = new MediaMetadata({
        title: name, artist: episode ? `${t('season', episode.s)} · ${episodeName(episode.label)}` : 'Cinemakom',
        artwork: show && show.poster ? [{ src: show.poster }] : [],
      });
    }
  }

  function use(s) {
    source = s;
    // What to try if this file fails: the same file from each CDN node
    // (one node often answers 503), then the next quality down.
    plan = api.onNodes(s.url);
    start(s.url);
    draw();
  }
  function start(url) {
    el.classList.add('loading');
    video.src = url;
    video.load();
    guard();
    if (shouldPlay) play();
  }
  function play() {
    shouldPlay = true;
    const p = video.play();
    // Browsers may want a tap first: the play button is on screen for it.
    if (p) p.catch(e => { if (e.name === 'NotAllowedError') { el.classList.remove('loading'); shouldPlay = false; clearTimeout(watchdog); wake(); } });
  }

  // ---- When it doesn't load ----

  let refreshed = 0;
  async function recover() {
    if (dead || !source) return;
    clearTimeout(watchdog);
    const mine = turn;
    if (video.currentTime > 0) resumeTo = video.currentTime;
    // First a fresh link (they expire), once a minute at most.
    if (Date.now() - refreshed > 60000) {
      refreshed = Date.now();
      el.classList.add('loading');
      try {
        const found = await api.streams(id);
        if (dead || mine !== turn) return;
        if (found.length) { sources = found; return use(pickQuality(sources, source.height)); }
      } catch (e) {
        if (dead || mine !== turn) return;
        if (e.kind !== 'server') { el.classList.remove('loading'); clear(failure).appendChild(errorBox(e, () => { clear(failure); refreshed = 0; recover(); })); return; }
      }
    }
    if (plan.length) return start(plan.shift());
    const lower = sources.find(s => s.height < source.height);
    if (!lower) return fail(t('playFailed'));
    toast(t('lowered', qualityName(source.height), qualityName(lower.height)), el);
    wanted = lower.height;
    use(lower);
  }
  // A silent connection raises no error, so a wait that long counts as one.
  function guard() {
    clearTimeout(watchdog);
    watchdog = setTimeout(recover, 20000);
  }
  function fail(text) {
    el.classList.remove('loading');
    clearTimeout(watchdog);
    clear(failure).appendChild(h('div', { class: 'message', role: 'alert' }, h('p', {}, text),
      h('button', { class: 'btn', onclick: () => { refreshed = 0; open(id); } }, t('retry'))));
  }
  function slowDown() {
    // On Automatic, three stops to load within two minutes lower the quality.
    const at = Date.now();
    stalls = stalls.filter(s => at - s < 120000).concat(at);
    const lower = source && sources.find(s => s.height < source.height);
    if (!auto || stalls.length < 3 || !lower) return;
    stalls = [];
    wanted = lower.height;
    resumeTo = video.currentTime;
    toast(t('loweredSlow', qualityName(lower.height)), el);
    use(lower);
  }

  // ---- Subtitles: the browser times them, we draw them (the same on every
  // device). In an iPhone's own full screen the system draws them. ----

  function setSubtitle(text) {
    if (trackEl) { trackEl.remove(); trackEl = null; }
    if (blob) { URL.revokeObjectURL(blob); blob = ''; }
    textTrack = null;
    clear(cues);
    if (!text) return;
    blob = URL.createObjectURL(new Blob([text], { type: 'text/vtt' }));
    trackEl = h('track', { kind: 'subtitles', src: blob, srclang: subtitle, label: t(subtitle) });
    video.appendChild(trackEl);
    textTrack = trackEl.track;
    textTrack.mode = video.webkitDisplayingFullscreen ? 'showing' : 'hidden';
    const mine = textTrack;
    mine.addEventListener('cuechange', () => { if (mine === textTrack) drawCues(); });
  }
  function drawCues() {
    clear(cues);
    const active = textTrack && textTrack.activeCues;
    for (let i = 0; active && i < active.length; i++) {
      cues.appendChild(h('p', { dir: 'auto' }, active[i].getCueAsHTML ? active[i].getCueAsHTML() : active[i].text));
    }
  }
  async function pickSubtitle(lang) {
    const mine = turn;
    const track = info && info.subtitles.find(s => s.lang === lang);
    setSubtitle(null);
    if (!track) return;
    try {
      const text = await api.subtitleText(track);
      if (!dead && mine === turn && subtitle === lang) setSubtitle(text);
    } catch (e) {
      if (!dead && mine === turn) toast(t('subtitlesFailed'), el);
    }
  }

  // ---- Controls ----

  function toggle() {
    if (video.paused) play(); else { shouldPlay = false; video.pause(); }
    wake();
  }
  function jump(by) { seekTo(video.currentTime + by); }
  function seekTo(s) {
    if (!(video.duration > 0)) return;
    video.currentTime = Math.min(Math.max(0, s), video.duration - 1);
    wake();
  }
  function playNext() {
    if (!next) return;
    save();
    shouldPlay = true;
    const to = next.id;
    // In place, so full screen stays; Back still leaves the player.
    page.replacePath('/watch/' + to);
    video.pause();
    open(to);
  }
  const fullElement = () => document.fullscreenElement || document.webkitFullscreenElement;
  function fullScreen() {
    if (fullElement()) return void (document.exitFullscreen || document.webkitExitFullscreen).call(document);
    const ask = el.requestFullscreen || el.webkitRequestFullscreen;
    if (!ask) { if (video.webkitEnterFullscreen) video.webkitEnterFullscreen(); return; }
    const p = ask.call(el);
    if (p && p.then) p.then(() => screen.orientation && screen.orientation.lock && screen.orientation.lock('landscape').catch(() => {}), () => {});
  }
  function wake() {
    el.classList.remove('idle');
    clearTimeout(hideTimer);
    hideTimer = setTimeout(() => {
      const menu = document.activeElement && document.activeElement.tagName === 'SELECT';
      if (!video.paused && !menu && !dragging) el.classList.add('idle');
    }, 3000);
  }
  const save = () => {
    if (!show || !(video.duration > 0) || video.currentTime < 1 || el.classList.contains('loading')) return;
    // A short look at something already watched doesn't un-watch it.
    const old = store.progress(id);
    if (old && old.done && video.currentTime < 30) return;
    if (show.series && !episode) return;
    store.saveProgress(show, show.series ? episode : null, video.currentTime, video.duration, next);
    savedAt = Date.now();
  };

  let dragging = false;
  const paint = () => {
    const d = video.duration || 0, at = dragging ? Number(seek.value) : video.currentTime;
    if (!dragging) seek.value = at;
    played.style.width = (d ? 100 * at / d : 0) + '%';
    now.textContent = clock(at);
    left.textContent = '-' + clock(d - at);
    seek.setAttribute('aria-valuetext', clock(at));
    const b = video.buffered;
    let end = 0;
    for (let i = 0; i < b.length; i++) if (b.start(i) <= video.currentTime + 1 && b.end(i) > end) end = b.end(i);
    buffered.style.width = (d ? 100 * end / d : 0) + '%';
  };
  const showPreview = (x, s) => {
    const n = Math.floor(s / 10), sheet = sheets && sheets[Math.floor(n / 100)], frame = n % 100;
    const pic = preview.firstChild;
    const has = sheet && sheet.url && Math.floor(frame / 10) < sheet.rows;
    pic.hidden = !has;
    if (has) {
      pic.style.backgroundImage = `url("${sheet.url}")`;
      pic.style.backgroundPosition = `${-120 * (frame % 10)}px ${-68 * Math.floor(frame / 10)}px`;
    }
    preview.lastChild.textContent = clock(s);
    preview.style.left = Math.min(Math.max(x, 60), bar.clientWidth - 60) + 'px';
    preview.classList.add('on');
  };
  const previewAt = s => showPreview(bar.clientWidth * s / (video.duration || 1), s);
  bar.addEventListener('mousemove', e => {
    if (!(video.duration > 0)) return;
    const r = bar.getBoundingClientRect();
    showPreview(e.clientX - r.left, Math.min(1, Math.max(0, (e.clientX - r.left) / r.width)) * video.duration);
  });
  bar.addEventListener('mouseleave', () => preview.classList.remove('on'));
  seek.addEventListener('input', () => { dragging = true; previewAt(Number(seek.value)); paint(); wake(); });
  seek.addEventListener('change', () => { dragging = false; preview.classList.remove('on'); seekTo(Number(seek.value)); });

  video.volume = store.pref('volume');
  const paintVolume = () => {
    volume.value = video.muted ? 0 : video.volume;
    clear(muteButton).appendChild(icon(video.muted || !video.volume ? 'muted' : 'volume'));
  };
  volume.addEventListener('input', () => { video.volume = Number(volume.value); video.muted = false; });
  volume.addEventListener('change', () => store.setPref('volume', video.volume || 1));
  video.addEventListener('volumechange', paintVolume);
  paintVolume();

  let offered = '';
  function offers() {
    const at = video.currentTime, d = video.duration;
    const intro = info && info.intros.find(r => at >= r.start && at < r.end - 1);
    const want = intro ? 'intro' : next && d - at < 30 ? 'next' : '';
    if (want === offered && (want === '') === !offer.firstChild) return;
    offered = want;
    el.classList.toggle('offering', !!want); // subtitles move above the button
    clear(offer);
    if (want === 'intro') offer.appendChild(h('button', { class: 'btn', onclick: () => seekTo(intro.end) }, t('skipIntro')));
    if (want === 'next') offer.appendChild(h('button', { class: 'btn primary', onclick: playNext }, icon('skip'), t('nextEpisode')));
  }

  const on = (name, run) => video.addEventListener(name, run);
  on('loadedmetadata', () => {
    // Sound without a picture: a browser that can't decode this file (HEVC).
    if (!video.videoHeight) { plan = []; refreshed = Date.now(); return void recover(); }
    seek.max = video.duration;
    if (resumeTo) video.currentTime = Math.min(resumeTo, video.duration - 1);
    paint();
  });
  on('timeupdate', () => {
    if (!video.seeking && !video.paused) { el.classList.remove('loading'); clearTimeout(watchdog); }
    // A few good seconds: the next failure starts from the top again.
    if (!steadyFrom) steadyFrom = video.currentTime;
    if (video.currentTime - steadyFrom > 5 && source) { resumeTo = 0; plan = api.onNodes(source.url); }
    if (!el.classList.contains('idle')) paint();
    offers();
    if (!video.paused && Date.now() - savedAt > 10000) save();
  });
  on('progress', () => { if (el.classList.contains('loading') && !video.paused) guard(); });
  on('waiting', () => {
    el.classList.add('loading');
    steadyFrom = 0;
    guard();
    if (!video.seeking && video.currentTime > 5 && Date.now() - soughtAt > 4000) slowDown();
  });
  let soughtAt = 0;
  on('seeking', () => { soughtAt = Date.now(); steadyFrom = 0; });
  on('canplay', () => { el.classList.remove('loading'); clearTimeout(watchdog); });
  on('playing', () => { el.classList.remove('loading'); clearTimeout(watchdog); wake(); });
  const paintPlay = () => {
    clear(playButton).appendChild(icon(video.paused ? 'play' : 'pause'));
    playButton.setAttribute('aria-label', t(video.paused ? 'play' : 'pause'));
    playButton.title = t(video.paused ? 'play' : 'pause');
  };
  on('play', paintPlay);
  on('pause', () => { paintPlay(); save(); wake(); });
  on('error', () => { if (video.getAttribute('src')) recover(); });
  on('ended', () => {
    save();
    if (next) playNext(); else { shouldPlay = false; wake(); }
  });
  on('webkitbeginfullscreen', () => { if (textTrack) textTrack.mode = 'showing'; clear(cues); });
  on('webkitendfullscreen', () => { if (textTrack) textTrack.mode = 'hidden'; drawCues(); });

  // A tap shows the controls and a double tap at a side jumps; a click pauses
  // and a double click fills the screen.
  let tapAt = 0, tapX = 0, touched = 0;
  const surface = e => e.target === video || e.target.classList.contains('shade') || e.target.classList.contains('player-mid');
  el.addEventListener('touchend', e => {
    if (!surface(e)) { touched = 0; wake(); return; }
    touched = Date.now();
    const x = e.changedTouches[0].clientX, w = el.clientWidth;
    const twice = touched - tapAt < 300 && Math.abs(x - tapX) < 80;
    tapAt = touched; tapX = x;
    // The tap is handled here. Without this, the click that follows it lands
    // on whatever control the tap has just revealed under the finger.
    if (e.cancelable) e.preventDefault();
    if (twice && x < w * 0.4) jump(-10);
    else if (twice && x > w * 0.6) jump(10);
    else if (el.classList.contains('idle') || video.paused) wake();
    else el.classList.add('idle');
  });
  el.addEventListener('click', e => { if (surface(e) && Date.now() - touched > 700) toggle(); });
  el.addEventListener('dblclick', e => { if (surface(e) && Date.now() - touched > 700) fullScreen(); });
  el.addEventListener('mousemove', () => { if (Date.now() - touched > 700) wake(); });
  el.addEventListener('focusin', wake);

  function key(e) {
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    const tag = e.target.tagName;
    const hidden = el.classList.contains('idle');
    const code = e.code || '', k = e.key;
    if (tag === 'SELECT') return;
    let used = true;
    if (k === 'MediaPlayPause' || k === 'MediaPlay' || k === 'MediaPause' || code === 'KeyK') toggle();
    else if ((k === ' ' || k === 'Enter') && (hidden || tag !== 'BUTTON')) toggle();
    else if (k === 'ArrowLeft' && (hidden || tag !== 'BUTTON' || !document.body.classList.contains('tv')) && e.target !== volume) jump(-10);
    else if (k === 'ArrowRight' && (hidden || tag !== 'BUTTON' || !document.body.classList.contains('tv')) && e.target !== volume) jump(10);
    else if ((k === 'ArrowUp' || k === 'ArrowDown') && !document.body.classList.contains('tv') && e.target !== volume) {
      video.muted = false;
      video.volume = Math.min(1, Math.max(0, video.volume + (k === 'ArrowUp' ? 0.05 : -0.05)));
      wake();
    } else if (code === 'KeyF') fullScreen();
    else if (code === 'KeyM') video.muted = !video.muted;
    else if (code === 'KeyN' && next) playNext();
    else if (k === 'Escape' && !fullElement()) window.goBack();
    else { used = false; wake(); }
    if (used) { e.preventDefault(); e.stopPropagation(); }
  }
  const leaving = () => { if (document.hidden) save(); };
  document.addEventListener('keydown', key, true);
  document.addEventListener('visibilitychange', leaving);
  window.addEventListener('pagehide', save);
  const mediaActions = [];
  if ('mediaSession' in navigator) {
    for (const [name, run] of [['play', play], ['pause', () => video.pause()], ['seekbackward', () => jump(-10)], ['seekforward', () => jump(10)], ['nexttrack', () => playNext()]]) {
      try {
        navigator.mediaSession.setActionHandler(name, run);
        mediaActions.push(name);
      } catch (e) { /* not on this browser */ }
    }
  }

  page.destroy = () => {
    save();
    dead = true;
    turn++;
    clearTimeout(watchdog); clearTimeout(hideTimer);
    document.removeEventListener('keydown', key, true);
    document.removeEventListener('visibilitychange', leaving);
    window.removeEventListener('pagehide', save);
    if (fullElement()) (document.exitFullscreen || document.webkitExitFullscreen).call(document);
    setSubtitle(null);
    video.pause();
    video.removeAttribute('src'); // stops the download and frees the decoder
    video.load();
    if ('mediaSession' in navigator) {
      for (const name of mediaActions) navigator.mediaSession.setActionHandler(name, null);
      navigator.mediaSession.metadata = null;
    }
  };
  page.show = () => el.focus({ preventScroll: true });
  open(firstId);
  return page;
}
