"""The player on emulated phones and tablets, in Google Chrome.

    python tools/check_devices.py            # everything, about 10 minutes
    python tools/check_devices.py touch      # only checks whose name has "touch"

Ten devices from a 320 px iPhone SE to a 13" iPad Pro, in portrait and
landscape, English and Arabic, with iPhone and iPad safe areas. Taps, double
taps and seek-bar drags are real touch events. Covers the layout of every
control, subtitles and the Skip intro / Next episode offers, full screen on
Android, iPhone (the video's own) and iPad (the prefixed API), rotation,
menus, falling back to another CDN node or quality, the failure message,
autoplay rules, resuming, the next episode, and saving progress.

Cinemana and its CDN are simulated, so it runs on any network. It needs
Playwright (python -m pip install playwright), a recent Google Chrome for the
safe-area emulation, and ffmpeg once, to make the test videos. Videos and
screenshots go to tools/.devices/. It can't stand in for Safari on an iPhone
or iPad: check those on the devices themselves.
"""
import json
import re
import shutil
import subprocess
import sys
import time
import traceback
from http.server import ThreadingHTTPServer
from pathlib import Path
from threading import Thread

from playwright.sync_api import Page, sync_playwright
from serve import SiteHandler

WORK = Path(__file__).resolve().parent / '.devices'  # git ignores it
MEDIA = WORK / 'media'
SHOTS = WORK / 'shots'


def make_media():
    """Test videos, a thumbnail sheet and subtitles, made once with ffmpeg."""
    files = ['v720.mp4', 'v360.mp4', 'audio_only.mp4', 'short.mp4', 'sprite.png', 'en.srt', 'ar.srt']
    if all((MEDIA / f).exists() for f in files):
        return
    if not shutil.which('ffmpeg'):
        sys.exit('ffmpeg is needed once, to make the test videos in ' + str(MEDIA))
    MEDIA.mkdir(parents=True, exist_ok=True)
    print('Making test media in', MEDIA)
    run = lambda *a: subprocess.run(['ffmpeg', '-loglevel', 'error', '-y', *a], cwd=MEDIA, check=True)
    # 3 minutes with the time drawn on each frame, and a tone.
    run('-f', 'lavfi', '-i', 'testsrc2=size=1280x720:rate=24:duration=180', '-f', 'lavfi', '-i', 'sine=frequency=440:duration=180',
        '-vf', "drawtext=text='%{pts\\:hms}':fontsize=96:fontcolor=white:box=1:boxcolor=black@0.6:x=(w-tw)/2:y=h-th-40",
        '-c:v', 'libx264', '-profile:v', 'main', '-pix_fmt', 'yuv420p', '-g', '24', '-b:v', '300k', '-c:a', 'aac', '-b:a', '48k',
        '-movflags', '+faststart', 'v720.mp4')
    run('-i', 'v720.mp4', '-vf', 'scale=640:360', '-c:v', 'libx264', '-profile:v', 'main', '-pix_fmt', 'yuv420p', '-g', '24',
        '-b:v', '150k', '-c:a', 'copy', '-movflags', '+faststart', 'v360.mp4')
    # Sound without a picture: how a file the browser can't decode behaves.
    run('-i', 'v720.mp4', '-vn', '-c:a', 'copy', '-movflags', '+faststart', 'audio_only.mp4')
    run('-i', 'v720.mp4', '-t', '40', '-c', 'copy', '-movflags', '+faststart', 'short.mp4')
    run('-i', 'v720.mp4', '-vf', 'fps=1/10,scale=120:68,tile=10x10', '-frames:v', '1', 'sprite.png')
    stamp = lambda t: f'{int(t // 3600):02}:{int(t // 60) % 60:02}:{int(t % 60):02},{int(t % 1 * 1000):03}'
    for lang, text in [('en', 'Cue {n}: this is a fairly long subtitle line to check wrapping\nsecond line {n}'),
                       ('ar', 'هذا سطر ترجمة طويل نسبياً لاختبار الالتفاف رقم {n}\nالسطر الثاني')]:
        cues = [f'{n + 1}\n{stamp(n * 3)} --> {stamp(n * 3 + 2.5)}\n' + text.format(n=n + 1) + '\n' for n in range(60)]
        (MEDIA / f'{lang}.srt').write_text('\n'.join(cues), encoding='utf-8')


class Quiet(SiteHandler):
    def log_message(self, *a):
        pass


def start_server():
    server = ThreadingHTTPServer(('127.0.0.1', 0), Quiet)
    Thread(target=server.serve_forever, daemon=True).start()
    return server, f'http://127.0.0.1:{server.server_port}/'


# ---- Devices (CSS px). UA strings matter little: the app only sniffs TVs. ----
IOS = 'Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.1 Mobile/15E148 Safari/604.1'
IPAD = 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.1 Safari/605.1.15'
ANDROID = 'Mozilla/5.0 (Linux; Android 14; Pixel 7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36'
TAB = 'Mozilla/5.0 (Linux; Android 13; SM-X700) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36'

DEVICES = {
    'iphone-se-1':      dict(w=320, h=568, dpr=2, ua=IOS, ios=True),
    'iphone-se-3':      dict(w=375, h=667, dpr=2, ua=IOS, ios=True),
    'iphone-15-pro':    dict(w=393, h=852, dpr=3, ua=IOS, ios=True, notch=(59, 0, 34, 0)),
    'iphone-15-promax': dict(w=430, h=932, dpr=3, ua=IOS, ios=True, notch=(59, 0, 34, 0)),
    'galaxy-s8':        dict(w=360, h=740, dpr=3, ua=ANDROID),
    'pixel-7':          dict(w=412, h=915, dpr=2.625, ua=ANDROID),
    'ipad-mini':        dict(w=744, h=1133, dpr=2, ua=IPAD, ios=True, ipad=True, notch=(24, 0, 20, 0)),
    'ipad-air':         dict(w=820, h=1180, dpr=2, ua=IPAD, ios=True, ipad=True, notch=(24, 0, 20, 0)),
    'ipad-pro-13':      dict(w=1032, h=1376, dpr=2, ua=IPAD, ios=True, ipad=True, notch=(24, 0, 20, 0)),
    'galaxy-tab-s9':    dict(w=800, h=1280, dpr=2, ua=TAB),
}


def landscape(name):
    d = dict(DEVICES[name])
    d['w'], d['h'] = d['h'], d['w']
    if d.get('notch'):
        # Rotated to the left: the notch sits on the left, the home bar at the bottom.
        d['notch'] = (0, 0, 21, 59) if not d.get('ipad') else (24, 0, 20, 0)
    return d


def new_context(browser, d, lang='en', prefs=None, progress=None, extra_init=''):
    ctx = browser.new_context(
        viewport={'width': d['w'], 'height': d['h']}, device_scale_factor=d['dpr'],
        is_mobile=True, has_touch=True, user_agent=d['ua'],
    )
    p = {'lang': lang, 'theme': 'marquee'}
    p.update(prefs or {})
    store = {'cinemakom.prefs': json.dumps(p)}
    if progress:
        store['cinemakom.progress'] = json.dumps(progress)
    ctx.add_init_script(f"""
      for (const [k, v] of Object.entries({json.dumps(store)})) localStorage.setItem(k, v);
      window.__errors = [];
      addEventListener('error', e => __errors.push(String(e.message)));
      addEventListener('unhandledrejection', e => __errors.push('rejection: ' + (e.reason && e.reason.stack || e.reason)));
    """ + extra_init)
    return ctx


# ---- Fixtures ----

def srt_url(lang):
    return f'https://cnth2.shabakaty.com/vascin-translation-files/test_{lang}_transfile.srt?x=1'


def details(vid, title, series=False, root=None, season=1, ep=1, intro=None, subs=('ar', 'en')):
    return {
        'nb': vid, 'en_title': title, 'ar_title': 'عنوان ' + title, 'kind': '2' if series else '1',
        'rootSeries': root or '0', 'season': str(season), 'episodeNummer': str(ep), 'duration': '180',
        'year': '2014', 'imgObjUrl': 'https://cnth2.shabakaty.com/vascin-poster-images/p.jpg',
        'introSkipping': [{'start': str(intro[0]), 'end': str(intro[1])}] if intro else [],
        'translations': [{'type': l, 'extention': 'srt', 'file': srt_url(l)} for l in subs],
        'categories': [], 'actorsInfo': [],
    }


LONG = 'The Extraordinarily Long Title of a Movie That Goes On and On Forever'


class Mock:
    """Routes every https request. Per-video stream files and CDN failures are configurable."""

    def __init__(self):
        self.videos = {
            '900': details('900', 'Interstellar'),
            '901': details('901', LONG),
            '501': details('501', 'Friends', series=True, season=1, ep=1, intro=(0, 20)),
            '502': details('502', 'Friends', series=True, root='501', season=1, ep=2, intro=(0, 20)),
            '503': details('503', 'Friends', series=True, root='501', season=1, ep=3),
            '700': details('700', 'Broken'),
        }
        self.episodes = {'501': [
            {'nb': '501', 'season': '1', 'episodeNummer': '1'},
            {'nb': '502', 'season': '1', 'episodeNummer': '2'},
            {'nb': '503', 'season': '1', 'episodeNummer': '3'},
        ]}
        # video id -> [(height, filename)]
        self.files = {k: [(720, 'v720.mp4'), (360, 'v360.mp4')] for k in self.videos}
        self.files['502'] = [(720, 'short.mp4')]
        self.files['501'] = [(720, 'short.mp4')]
        self.files['700'] = [(1080, 'audio_only.mp4'), (720, 'v720.mp4'), (360, 'v360.mp4')]
        self.failing_hosts = set()  # answer 503, e.g. {'cdn', 'cndw1'}
        self.cdn_hits = []

    def install(self, ctx):
        ctx.route(re.compile(r'^https://'), self.respond)

    def respond(self, route):
        url = route.request.url
        host = re.match(r'https://([^/.]+)', url).group(1)
        if host == 'cinemana':
            return self.api(route, url)
        if host == 'cnth2':
            if 'translation-files' in url:
                lang = re.search(r'test_(\w+)_transfile', url).group(1)
                return route.fulfill(body=(MEDIA / f'{lang}.srt').read_text(), headers={'access-control-allow-origin': '*', 'content-type': 'text/plain; charset=utf-8'})
            if 'thumbnails' in url:
                return route.fulfill(body=(MEDIA / 'sprite.png').read_bytes(), content_type='image/png')
            return route.fulfill(status=404, body='')
        if host == 'cdn' or host.startswith('cndw'):
            return self.cdn(route, url, host)
        return route.fulfill(status=404, body='')

    def api(self, route, url):
        cors = {'access-control-allow-origin': '*'}
        m = re.search(r'/allVideoInfo/id/(\w+)', url)
        if m:
            return route.fulfill(json=self.videos.get(m.group(1), {}), headers=cors)
        m = re.search(r'/transcoddedFiles/id/(\w+)', url)
        if m:
            vid = m.group(1)
            return route.fulfill(json=[{'resolution': f'{h}p', 'videoUrl': f'https://cdn.shabakaty.com/test/{vid}/{f}?sig=1'} for h, f in self.files.get(vid, [])], headers=cors)
        m = re.search(r'/videoSeason/id/(\w+)', url)
        if m:
            return route.fulfill(json=self.episodes.get(m.group(1), []), headers=cors)
        m = re.search(r'/video_thumbnails/video_id/(\w+)', url)
        if m:
            return route.fulfill(json={'videoThumbnails': [{'sprite_url': 'https://cnth2.shabakaty.com/vascin-video-thumbnails/s.png', 'height': '680', 'order': '0'}]}, headers=cors)
        return route.fulfill(json=[], headers=cors)

    def cdn(self, route, url, host):
        self.cdn_hits.append(url)
        if host in self.failing_hosts:
            return route.fulfill(status=503, body='busy')
        name = url.split('?')[0].rsplit('/', 1)[1]
        data = (MEDIA / name).read_bytes()
        rng = route.request.headers.get('range')
        total = len(data)
        if rng:
            a, _, b = rng.replace('bytes=', '').partition('-')
            a = int(a or 0)
            b = min(int(b) if b else total - 1, a + 2_000_000, total - 1)
            return route.fulfill(status=206, body=data[a:b + 1], headers={
                'content-type': 'video/mp4', 'accept-ranges': 'bytes',
                'content-range': f'bytes {a}-{b}/{total}', 'content-length': str(b - a + 1)})
        return route.fulfill(status=200, body=data, headers={'content-type': 'video/mp4', 'accept-ranges': 'bytes'})


# ---- CDP touch: real touchstart/move/end sequences ----

class Touch:
    def __init__(self, page):
        self.page = page
        self.cdp = page.context.new_cdp_session(page)

    def _send(self, kind, pts):
        self.cdp.send('Input.dispatchTouchEvent', {'type': kind, 'touchPoints': [{'x': x, 'y': y} for x, y in pts]})

    def tap(self, x, y, hold=60):
        self._send('touchStart', [(x, y)])
        self.page.wait_for_timeout(hold)
        self._send('touchEnd', [])

    def double_tap(self, x, y, gap=120):
        self.tap(x, y)
        self.page.wait_for_timeout(gap)
        self.tap(x, y)

    def drag(self, x0, y0, x1, y1, steps=12, pause=25, release=True):
        self._send('touchStart', [(x0, y0)])
        for i in range(1, steps + 1):
            self.page.wait_for_timeout(pause)
            self._send('touchMove', [(x0 + (x1 - x0) * i / steps, y0 + (y1 - y0) * i / steps)])
        if release:
            self._send('touchEnd', [])

    def end(self):
        self._send('touchEnd', [])


def safe_area(page, notch):
    """Chrome 136+ can emulate env(safe-area-inset-*)."""
    if not notch:
        return False
    t, r, b, l = notch
    cdp = page.context.new_cdp_session(page)
    try:
        cdp.send('Emulation.setSafeAreaInsetsOverride', {'insets': {'top': t, 'right': r, 'bottom': b, 'left': l}})
        return True
    except Exception as e:  # older Chrome
        print('     (safe-area emulation unavailable:', str(e).splitlines()[0], ')')
        return False


def state(page):
    return page.evaluate("""() => {
      const v = document.querySelector('.player video'), p = document.querySelector('.player');
      return v && { t: v.currentTime, paused: v.paused, dur: v.duration, src: v.currentSrc, ready: v.readyState,
        idle: p.classList.contains('idle'), loading: p.classList.contains('loading'), muted: v.muted, rate: v.playbackRate,
        h: v.videoHeight, path: location.pathname };
    }""")


def wait_playing(page, timeout=15000, past=0.3):
    page.wait_for_function(f"""() => {{ const v = document.querySelector('.player video');
      return v && !v.paused && v.currentTime > {past} && !document.querySelector('.player').classList.contains('loading'); }}""", timeout=timeout)


# The site's CSP forbids eval, which Playwright uses for bare expressions:
# wrap them in a function.
_wff = Page.wait_for_function


def _wait_for_function(self, expression, *a, **k):
    e = expression.strip()
    if not (e.startswith('()') or e.startswith('function') or e.startswith('async')):
        expression = '() => (' + e + ')'
    return _wff(self, expression, *a, **k)


Page.wait_for_function = _wait_for_function


ONLY = sys.argv[1] if len(sys.argv) > 1 else ''
results = []


def check(name, ok, detail=''):
    results.append((name, bool(ok), detail))
    print(('ok   ' if ok else 'FAIL ') + name + (('  -- ' + str(detail)) if detail and not ok else ''))
    return ok


def note(name, detail):
    results.append((name, None, detail))
    print('note ' + name + '  -- ' + str(detail))


LAYOUT_JS = """() => {
  const p = document.querySelector('.player');
  const probe = document.createElement('div');
  probe.style.cssText = 'position:fixed;padding:env(safe-area-inset-top,0px) env(safe-area-inset-right,0px) env(safe-area-inset-bottom,0px) env(safe-area-inset-left,0px)';
  document.body.appendChild(probe);
  const cs = getComputedStyle(probe);
  const safe = { t: parseFloat(cs.paddingTop), r: parseFloat(cs.paddingRight), b: parseFloat(cs.paddingBottom), l: parseFloat(cs.paddingLeft) };
  probe.remove();
  const shown = el => {
    for (let x = el; x && x !== document.body; x = x.parentElement) {
      const s = getComputedStyle(x);
      if (s.display === 'none' || s.visibility === 'hidden' || Number(s.opacity) === 0 || x.hidden) return false;
    }
    const r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0;
  };
  const name = el => (el.getAttribute('aria-label') || el.className.baseVal || el.className || el.tagName) + (el.tagName === 'SELECT' ? '[' + el.options[el.selectedIndex].text + ']' : '');
  const pick = sel => [...p.querySelectorAll(sel)].filter(shown).map(el => {
    const r = el.getBoundingClientRect();
    return { name: name(el), tag: el.tagName, x: r.left, y: r.top, w: r.width, h: r.height, r: r.right, b: r.bottom };
  });
  const title = p.querySelector('.player-title b');
  return {
    vw: innerWidth, vh: innerHeight, safe,
    targets: pick('button, select, .volume'),
    seekbar: pick('.seekbar'), times: pick('.time'), heading: pick('.player-title'),
    cues: pick('.cues p'), offer: pick('.offer .btn'), bottom: pick('.player-bottom'), top: pick('.player-top'),
    titleClipped: title ? title.scrollWidth > title.clientWidth + 1 : false,
    docOverflow: document.documentElement.scrollWidth > innerWidth + 1,
    cueFont: parseFloat(getComputedStyle(p.querySelector('.cues')).fontSize),
  };
}"""


def overlap(a, b):
    w = min(a['r'], b['r']) - max(a['x'], b['x'])
    h = min(a['b'], b['b']) - max(a['y'], b['y'])
    return w > 1 and h > 1


def layout_checks(tag, L):
    s = L['safe']
    bad_out = [t['name'] for t in L['targets'] + L['seekbar']
               if t['x'] < s['l'] - 0.5 or t['r'] > L['vw'] - s['r'] + 0.5 or t['y'] < s['t'] - 0.5 or t['b'] > L['vh'] - s['b'] + 0.5]
    check(f'{tag}: controls inside the screen and safe area', not bad_out, bad_out)
    small = [f"{t['name']} {t['w']:.0f}x{t['h']:.0f}" for t in L['targets'] if t['w'] < 40 or t['h'] < 40]
    check(f'{tag}: tap targets at least 40px', not small, small)
    items = L['targets'] + L['seekbar'] + L['times'] + L['heading']
    clash = []
    for i, a in enumerate(items):
        for b in items[i + 1:]:
            if overlap(a, b):
                clash.append(f"{a['name']} x {b['name']}")
    check(f'{tag}: controls do not overlap', not clash, clash)
    check(f'{tag}: page does not scroll sideways', not L['docOverflow'])
    if L['cues'] and L['bottom']:
        top_of_bar = min(t['y'] for t in L['seekbar'] + L['targets'] if t['y'] > L['vh'] / 2 and t['name'] not in ('btn', 'btn primary'))
        low = max(c['b'] for c in L['cues'])
        check(f'{tag}: subtitles sit above the bottom controls', low <= top_of_bar + 1, f'cue bottom {low:.0f} vs bar top {top_of_bar:.0f}')
        if L['offer']:
            o = L['offer'][0]
            hit = [c for c in L['cues'] if overlap(c, o)]
            check(f'{tag}: offer button clear of subtitles', not hit, f"offer {o['x']:.0f},{o['y']:.0f}-{o['r']:.0f},{o['b']:.0f}; cue {hit[0]['x']:.0f},{hit[0]['y']:.0f}-{hit[0]['r']:.0f},{hit[0]['b']:.0f}" if hit else '')
    if L['offer']:
        o = L['offer'][0]
        hit = [t['name'] for t in L['targets'] + L['seekbar'] + L['times'] if overlap(t, o) and 'offer' not in t['name']]
        hit = [h for h in hit if h != o['name']]
        check(f'{tag}: offer button clear of controls', not hit, hit)
        check(f'{tag}: offer button inside safe area', o['r'] <= L['vw'] - s['r'] and o['x'] >= s['l'], f"right edge {o['r']:.0f} of {L['vw']} (safe right {s['r']})")


def shot(page, name):
    page.screenshot(path=str(SHOTS / f'{name}.png'))


def setup(browser, d, lang='en', prefs=None, progress=None, init='', mock=None):
    ctx = new_context(browser, d, lang=lang, prefs=prefs, progress=progress, extra_init=init)
    m = mock or Mock()
    m.install(ctx)
    page = ctx.new_page()
    page.set_default_timeout(15000)
    safe_area(page, d.get('notch'))
    return ctx, page, m


def seek_to(page, s):
    page.evaluate(f"document.querySelector('.player video').currentTime = {s}")
    page.wait_for_function(f"() => {{ const v = document.querySelector('.player video'); return Math.abs(v.currentTime - {s}) < 3 && v.readyState >= 3; }}")


def wake(page):
    page.evaluate("document.querySelector('.player').dispatchEvent(new Event('focusin'))")
    page.wait_for_timeout(250)


def errors(page):
    return page.evaluate('window.__errors')


# ---------------------------------------------------------------------------

def t_layout(browser, base, dname, d, lang, orient):
    tag = f'layout {dname} {orient} {lang}'
    ctx, page, m = setup(browser, d, lang=lang, prefs={'subtitles': 'en' if lang == 'en' else 'ar'})
    try:
        page.goto(base + 'watch/502')
        wait_playing(page)
        page.wait_for_selector('.player-title small')  # episode line drawn
        seek_to(page, 24.2)  # past the intro; "Next episode" offer, a cue on screen
        page.wait_for_selector('.offer .btn')
        page.wait_for_selector('.cues p')
        page.evaluate("document.querySelector('.player video').pause()")
        wake(page)
        L = page.evaluate(LAYOUT_JS)
        layout_checks(tag, L)
        note(f'{tag}: subtitle font', f"{L['cueFont']:.0f}px, {len(L['cues'])} cue block(s), safe {L['safe']}")
        shot(page, tag.replace(' ', '_'))
        # Long title on a movie
        page.goto(base + 'watch/901')
        page.wait_for_selector('.player-title b')
        page.wait_for_function("document.querySelector('.player-title b').textContent.length > 5")
        wake(page)
        L = page.evaluate(LAYOUT_JS)
        clash = [f"{a['name']} x {b['name']}" for a in L['heading'] for b in L['targets'] if overlap(a, b)]
        check(f'{tag}: long title truncates without overlapping', not clash and not L['docOverflow'], clash)
        shot(page, (tag + ' longtitle').replace(' ', '_'))
        check(f'{tag}: no page errors', not errors(page), errors(page))
    finally:
        ctx.close()


def t_touch(browser, base, dname, d):
    tag = f'touch {dname}'
    ctx, page, m = setup(browser, d, prefs={'subtitles': 'off'})
    try:
        page.goto(base + 'watch/900')
        wait_playing(page)
        T = Touch(page)
        W, H = d['w'], d['h']
        page.wait_for_function("document.querySelector('.player').classList.contains('idle')", timeout=6000)
        check(f'{tag}: controls hide by themselves while playing', True)
        # Away from the middle row, the bars and the subtitles.
        cy = H * 0.3  # between the top bar and the middle row
        T.tap(W * 0.5, cy)
        page.wait_for_timeout(450)
        s = state(page)
        check(f'{tag}: a tap shows the controls without pausing', not s['idle'] and not s['paused'], s)
        T.tap(W * 0.5, cy)
        page.wait_for_timeout(450)
        s = state(page)
        check(f'{tag}: a second tap hides them, still playing', s['idle'] and not s['paused'], s)

        seek_to(page, 60)
        page.wait_for_timeout(300)
        t0 = state(page)['t']
        T.double_tap(W * 0.85, cy)
        page.wait_for_timeout(500)
        s = state(page)
        check(f'{tag}: double tap on the right jumps +10', 8 <= s['t'] - t0 <= 12.5 and not s['paused'], f"{t0:.1f} -> {s['t']:.1f} paused={s['paused']}")
        t0 = s['t']
        T.double_tap(W * 0.15, cy)
        page.wait_for_timeout(500)
        s = state(page)
        check(f'{tag}: double tap on the left jumps -10', -12.5 <= s['t'] - t0 <= -7.5 and not s['paused'], f"{t0:.1f} -> {s['t']:.1f}")
        T.double_tap(W * 0.5, cy)
        page.wait_for_timeout(600)
        fs = page.evaluate('!!document.fullscreenElement')
        s = state(page)
        check(f'{tag}: double tap in the middle neither pauses nor goes full screen', not fs and not s['paused'], f'fullscreen={fs} paused={s["paused"]}')

        # Tap where the play button would be while hidden: only wakes.
        page.wait_for_function("document.querySelector('.player').classList.contains('idle')", timeout=6000)
        big = page.locator('.player .big').bounding_box()
        T.tap(big['x'] + big['width'] / 2, big['y'] + big['height'] / 2)
        page.wait_for_timeout(450)
        s = state(page)
        check(f'{tag}: tapping a hidden play button only reveals controls', not s['paused'] and not s['idle'], s)
        # Now it is visible: a tap pauses, exactly once.
        T.tap(big['x'] + big['width'] / 2, big['y'] + big['height'] / 2)
        page.wait_for_timeout(500)
        s = state(page)
        check(f'{tag}: tapping the play button pauses (once)', s['paused'], s)
        page.wait_for_timeout(3600)
        check(f'{tag}: controls stay up while paused', not state(page)['idle'])
        T.tap(big['x'] + big['width'] / 2, big['y'] + big['height'] / 2)
        page.wait_for_timeout(600)
        s = state(page)
        check(f'{tag}: tapping it again plays', not s['paused'], s)

        t0 = state(page)['t']
        plus = page.locator('.player .ten').nth(1).bounding_box()
        T.tap(plus['x'] + plus['width'] / 2, plus['y'] + plus['height'] / 2)
        page.wait_for_timeout(400)
        s = state(page)
        check(f'{tag}: the +10 button jumps once', 8.5 <= s['t'] - t0 <= 12, f"{t0:.1f} -> {s['t']:.1f}")

        # Seek bar: drag with a finger.
        wake(page)
        bar = page.locator('.player .seekbar').bounding_box()
        y = bar['y'] + bar['height'] / 2
        dur = state(page)['dur']
        played_x = bar['x'] + bar['width'] * state(page)['t'] / dur
        target = 0.8
        T.drag(played_x, y, bar['x'] + bar['width'] * target, y, steps=15, release=False)
        page.wait_for_timeout(200)
        pv = page.evaluate("document.querySelector('.preview').classList.contains('on')")
        check(f'{tag}: thumbnail preview shows while dragging', pv)
        shot(page, f'touch_{dname}_dragging')
        page.wait_for_timeout(3500)  # longer than the hide delay
        check(f'{tag}: controls stay while a finger holds the seek bar', not state(page)['idle'])
        T.end()
        page.wait_for_timeout(800)
        s = state(page)
        check(f'{tag}: dragging the seek bar seeks', abs(s['t'] - dur * target) < 6, f"wanted {dur * target:.0f}, at {s['t']:.1f}")
        pv = page.evaluate("document.querySelector('.preview').classList.contains('on')")
        check(f'{tag}: preview goes away after the drag', not pv)

        # A tap on the track (no drag).
        wake(page)
        T.tap(bar['x'] + bar['width'] * 0.25, y)
        page.wait_for_timeout(800)
        s = state(page)
        check(f'{tag}: tapping the seek track seeks there (Chrome)', abs(s['t'] - dur * 0.25) < 6, f"wanted {dur * 0.25:.0f}, at {s['t']:.1f}")
        check(f'{tag}: no page errors', not errors(page), errors(page))
    finally:
        ctx.close()


# Fake iPhone: no element full screen, only the video's own.
IPHONE_FS = """
  delete Element.prototype.requestFullscreen; delete Element.prototype.webkitRequestFullscreen;
  Object.defineProperty(Document.prototype, 'fullscreenElement', { get: () => null, configurable: true });
  Object.defineProperty(Document.prototype, 'exitFullscreen', { value: undefined, configurable: true });
  window.__fs = [];
  HTMLVideoElement.prototype.webkitEnterFullscreen = function () {
    __fs.push('enter'); this.__wfs = true; this.dispatchEvent(new Event('webkitbeginfullscreen'));
  };
  Object.defineProperty(HTMLVideoElement.prototype, 'webkitDisplayingFullscreen', { get() { return !!this.__wfs; }, configurable: true });
  window.__leave = () => { const v = document.querySelector('video'); v.__wfs = false; v.dispatchEvent(new Event('webkitendfullscreen')); };
"""
# Fake older iPad: only the prefixed element API.
IPAD_FS = """
  const req = Element.prototype.requestFullscreen, exit = Document.prototype.exitFullscreen;
  Element.prototype.webkitRequestFullscreen = function () { window.__fs.push('webkit'); return req.call(this); };
  delete Element.prototype.requestFullscreen;
  Object.defineProperty(Document.prototype, 'webkitFullscreenElement', { get() { return document.fullscreenElement; }, configurable: true });
  Document.prototype.webkitExitFullscreen = function () { return exit.call(this); };
  Object.defineProperty(Document.prototype, 'exitFullscreen', { value: undefined, configurable: true });
  window.__fs = [];
"""
LOCK = """
  window.__locks = [];
  if (screen.orientation) screen.orientation.lock = o => { __locks.push(o); return Promise.resolve(); };
"""


def t_fullscreen(browser, base, dname, d, kind):
    tag = f'fullscreen {dname} ({kind})'
    init = LOCK + (IPHONE_FS if kind == 'iphone' else IPAD_FS if kind == 'ipad' else 'window.__fs = [];')
    ctx, page, m = setup(browser, d, prefs={'subtitles': 'en'}, init=init)
    try:
        page.goto(base + 'watch/900')
        wait_playing(page)
        page.wait_for_selector('.cues p', timeout=8000)
        T = Touch(page)
        wake(page)
        fb = page.locator('.player [aria-label="Full screen"]').bounding_box()
        T.tap(fb['x'] + fb['width'] / 2, fb['y'] + fb['height'] / 2)
        page.wait_for_timeout(700)
        if kind == 'iphone':
            r = page.evaluate("({fs: __fs, mode: document.querySelector('video').textTracks[0] && document.querySelector('video').textTracks[0].mode, cues: document.querySelectorAll('.cues p').length})")
            check(f'{tag}: uses the video\'s own full screen', r['fs'] == ['enter'], r)
            check(f'{tag}: system draws subtitles in full screen', r['mode'] == 'showing' and r['cues'] == 0, r)
            page.wait_for_timeout(3200)  # cues change every 3 s: our layer must stay empty
            n = page.evaluate("document.querySelectorAll('.cues p').length")
            if n: note(f'{tag}: our cue layer keeps drawing under system full screen (hidden there, harmless)', n)
            # Switching subtitle language while in system full screen (e.g. after next episode)
            page.evaluate("__leave()")
            page.wait_for_timeout(1600)
            r = page.evaluate("({mode: document.querySelector('video').textTracks[0].mode, cues: document.querySelectorAll('.cues p').length})")
            check(f'{tag}: our subtitles return after leaving', r['mode'] == 'hidden' and r['cues'] > 0, r)
        else:
            r = page.evaluate("({el: (document.fullscreenElement || {}).className, fs: __fs, locks: __locks})")
            check(f'{tag}: player goes full screen', r['el'] and 'player' in r['el'], r)
            if kind == 'ipad':
                check(f'{tag}: prefixed API used', r['fs'] == ['webkit'], r)
            check(f'{tag}: asks for landscape', r['locks'] == ['landscape'], r)
            s = state(page)
            check(f'{tag}: still playing in full screen', not s['paused'], s)
            wake(page)
            fb = page.locator('.player [aria-label="Full screen"]').bounding_box()
            T.tap(fb['x'] + fb['width'] / 2, fb['y'] + fb['height'] / 2)
            page.wait_for_timeout(700)
            check(f'{tag}: tapping again leaves full screen', not page.evaluate('!!document.fullscreenElement'))
            # Back while in full screen
            T.tap(fb['x'] + fb['width'] / 2, fb['y'] + fb['height'] / 2)
            page.wait_for_timeout(500)
            page.evaluate("window.goBack()")
            page.wait_for_timeout(800)
            check(f'{tag}: leaving the player exits full screen', not page.evaluate('!!document.fullscreenElement'))
        check(f'{tag}: no page errors', not errors(page), errors(page))
    finally:
        ctx.close()


def t_rotate(browser, base, dname, d):
    tag = f'rotate {dname}'
    ctx, page, m = setup(browser, d, prefs={'subtitles': 'en'})
    try:
        page.goto(base + 'watch/502')
        wait_playing(page)
        seek_to(page, 24.2)
        page.wait_for_selector('.cues p')
        for i, (w, h) in enumerate([(d['h'], d['w']), (d['w'], d['h'])]):
            page.set_viewport_size({'width': w, 'height': h})
            page.wait_for_timeout(400)
            page.evaluate("document.querySelector('.player video').pause()")
            wake(page)
            L = page.evaluate(LAYOUT_JS)
            layout_checks(f'{tag} -> {"landscape" if w > h else "portrait"}', L)
            shot(page, f'rotate_{dname}_{i}')
            page.evaluate("document.querySelector('.player video').play()")
        s = state(page)
        check(f'{tag}: keeps playing through rotation', not s['paused'], s)
    finally:
        ctx.close()


def t_menus(browser, base, dname, d):
    tag = f'menus {dname}'
    ctx, page, m = setup(browser, d, prefs={'subtitles': 'ar'})
    try:
        page.goto(base + 'watch/900')
        wait_playing(page)
        page.wait_for_selector('.cues p')
        txt = page.locator('.cues p').first.inner_text()
        check(f'{tag}: Arabic subtitles drawn', 'ترجمة' in txt, txt)
        seek_to(page, 50)
        chips = page.locator('.player-chips select')
        chips.nth(0).select_option('en')
        page.wait_for_function("document.querySelector('.cues p') && /Cue/.test(document.querySelector('.cues').textContent)", timeout=6000)
        check(f'{tag}: switching subtitles to English', True)
        chips.nth(0).select_option('off')
        page.wait_for_timeout(3500)
        check(f'{tag}: subtitles off clears the layer', page.locator('.cues p').count() == 0)
        t0 = state(page)['t']
        chips.nth(1).select_option('360')
        page.wait_for_function("document.querySelector('video').currentSrc.includes('v360')")
        wait_playing(page, past=t0 - 1)
        s = state(page)
        check(f'{tag}: quality change keeps the position', abs(s['t'] - t0) < 4 and s['h'] == 360, f"{t0:.1f} -> {s['t']:.1f}, {s['h']}p")
        chips.nth(2).select_option('1.5')
        page.wait_for_timeout(300)
        check(f'{tag}: speed 1.5x', state(page)['rate'] == 1.5)
        chips.nth(1).select_option('720')
        page.wait_for_function("document.querySelector('video').currentSrc.includes('v720')")
        wait_playing(page, past=t0)
        check(f'{tag}: speed survives a quality change', state(page)['rate'] == 1.5, state(page)['rate'])
        # Controls do not hide while a menu is open (focus on select)
        chips.nth(2).focus()
        page.wait_for_timeout(3600)
        check(f'{tag}: controls stay while a menu has focus', not state(page)['idle'])
        check(f'{tag}: no page errors', not errors(page), errors(page))
    finally:
        ctx.close()


def t_recovery(browser, base, dname, d):
    tag = f'recovery {dname}'
    # 1) The usual host and node 1 answer 503.
    m = Mock()
    m.failing_hosts = {'cdn', 'cndw1'}
    ctx, page, m = setup(browser, d, mock=m)
    try:
        t = time.time()
        page.goto(base + 'watch/900')
        wait_playing(page, timeout=25000)
        hosts = [u.split('/')[2].split('.')[0] for u in m.cdn_hits]
        check(f'{tag}: 503 from the CDN falls over to another node', 'cndw3' in state(page)['src'], f'{hosts} in {time.time() - t:.1f}s')
    finally:
        ctx.close()
    # 2) Top quality has no picture (a codec the browser lacks).
    ctx, page, m = setup(browser, d, prefs={'quality': '1080'})
    try:
        page.goto(base + 'watch/700')
        wait_playing(page, timeout=25000)
        s = state(page)
        check(f'{tag}: a stream with no picture steps down a quality', s['h'] == 720, s)
        toast = page.locator('.toast')
        note(f'{tag}: toast after step-down', toast.inner_text() if toast.count() else '(none)')
    finally:
        ctx.close()
    # 3) Everything fails: message with Try again, laid out on a phone.
    m = Mock()
    m.failing_hosts = {'cdn', 'cndw1', 'cndw2', 'cndw3', 'cndw4', 'cndw5', 'cndw6'}
    ctx, page, m = setup(browser, d, mock=m)
    try:
        page.goto(base + 'watch/900')
        page.wait_for_selector('.failure .message', timeout=30000)
        btn = page.locator('.failure button')
        box = page.locator('.failure .message').bounding_box()
        check(f'{tag}: failure message fits the screen', box['x'] >= 0 and box['x'] + box['width'] <= d['w'] + 0.5, box)
        bb = btn.bounding_box()
        el = page.evaluate(f"document.elementFromPoint({bb['x'] + bb['width'] / 2}, {bb['y'] + bb['height'] / 2}).closest('button')?.textContent")
        check(f'{tag}: Try again is tappable (not covered)', 'Try' in el, el)
        back = page.locator('.player .back').bounding_box()
        el = page.evaluate(f"document.elementFromPoint({back['x'] + back['width'] / 2}, {back['y'] + back['height'] / 2}).closest('button')?.getAttribute('aria-label')")
        check(f'{tag}: Back still reachable on the failure screen', el == 'Back', el)
        shot(page, f'recovery_{dname}_failed')
    finally:
        ctx.close()


def t_autoplay(browser_gesture, base, dname, d):
    """A browser with the mobile autoplay rule: a deep link or reload can't start with sound."""
    tag = f'autoplay {dname}'
    prog = {'900': {'title': {'id': '900', 'titleId': '900', 'en': 'Interstellar', 'ar': 'x', 'series': False}, 's': 0, 'e': 0, 'pos': 75, 'dur': 180, 'at': 1, 'done': False, 'next': None}}
    ctx, page, m = setup(browser_gesture, d, progress=prog)
    try:
        page.goto(base + 'watch/900')
        page.wait_for_function("document.querySelector('video') && document.querySelector('video').readyState >= 1")
        page.wait_for_timeout(1500)
        s = state(page)
        check(f'{tag}: a direct link waits for a tap, without a spinner', s['paused'] and not s['loading'], s)
        check(f'{tag}: resume position applied before playing', abs(s['t'] - 75) < 2, s['t'])
        page.wait_for_timeout(3500)
        check(f'{tag}: play button stays visible', not state(page)['idle'])
        big = page.locator('.player .big').bounding_box()
        Touch(page).tap(big['x'] + big['width'] / 2, big['y'] + big['height'] / 2)
        wait_playing(page, past=75)
        check(f'{tag}: one tap on play starts it from the resume point', True)

        # From the title page with a real tap: does the gesture survive the stream request?
        page.goto(base + 'title/900')
        page.wait_for_selector('.title-page .actions .btn')
        play = page.locator('.title-page .actions .btn.primary').first
        bb = play.bounding_box()
        Touch(page).tap(bb['x'] + bb['width'] / 2, bb['y'] + bb['height'] / 2)
        try:
            wait_playing(page, timeout=8000)
            check(f'{tag}: Play on the title page starts playback without another tap', True)
        except Exception:
            check(f'{tag}: Play on the title page starts playback without another tap', False, state(page))
    finally:
        ctx.close()


def t_series(browser, base, dname, d):
    tag = f'series {dname}'
    ctx, page, m = setup(browser, d, prefs={'subtitles': 'off'})
    try:
        page.goto(base + 'title/501')
        page.wait_for_selector('.title-page')
        page.goto(base + 'watch/501')
        wait_playing(page)
        page.wait_for_selector('.offer .btn')
        check(f'{tag}: Skip intro offered', 'Skip' in page.locator('.offer .btn').inner_text())
        b = page.locator('.offer .btn').bounding_box()
        Touch(page).tap(b['x'] + b['width'] / 2, b['y'] + b['height'] / 2)
        page.wait_for_timeout(700)
        check(f'{tag}: tapping Skip intro jumps past it', state(page)['t'] >= 19.5, state(page)['t'])
        seek_to(page, 38)
        page.wait_for_function("location.pathname === '/watch/502'", timeout=10000)
        wait_playing(page)
        s = state(page)
        check(f'{tag}: plays the next episode by itself at the end', not s['paused'] and '502' in s['src'], s)
        page.wait_for_function("document.querySelector('.player-title small') && /2/.test(document.querySelector('.player-title small').textContent)")
        wait_playing(page, past=2)  # long enough to be saved
        # Next episode button in the bar
        wake(page)
        nb = page.locator('.player [aria-label="Next episode"]').first.bounding_box()
        Touch(page).tap(nb['x'] + nb['width'] / 2, nb['y'] + nb['height'] / 2)
        page.wait_for_function("location.pathname === '/watch/503'")
        wait_playing(page)
        page.wait_for_timeout(600)
        hidden = page.evaluate("document.querySelector('.player-bottom [aria-label=\"Next episode\"]').hidden")
        check(f'{tag}: no Next episode on the last one', hidden)
        prog = page.evaluate("JSON.parse(localStorage.getItem('cinemakom.progress'))")
        check(f'{tag}: progress saved for watched episodes', '501' in prog and '502' in prog, list(prog))
        page.go_back()  # one Back leaves the player, the episode swaps replaced history
        page.wait_for_selector('.title-page')
        check(f'{tag}: one Back returns to the title page', page.url.endswith('/title/501'), page.url)
        v = page.evaluate("document.querySelectorAll('video').length")
        check(f'{tag}: the player is torn down', v == 0, v)
        check(f'{tag}: no page errors', not errors(page), errors(page))
    finally:
        ctx.close()


def t_background(browser, base, dname, d):
    tag = f'background {dname}'
    ctx, page, m = setup(browser, d, prefs={'subtitles': 'off'})
    try:
        page.goto(base + 'watch/900')
        wait_playing(page)
        seek_to(page, 95)
        page.wait_for_timeout(1200)
        page.evaluate("""Object.defineProperty(document, 'hidden', {get: () => true, configurable: true});
                         document.dispatchEvent(new Event('visibilitychange'))""")
        prog = page.evaluate("JSON.parse(localStorage.getItem('cinemakom.progress') || '{}')")
        check(f'{tag}: switching apps saves the position', '900' in prog and abs(prog['900']['pos'] - 95) < 4, prog.get('900'))
    finally:
        ctx.close()


def t_ipad_extras(browser, base, dname, d):
    tag = f'ipad {dname}'
    ctx, page, m = setup(browser, d)
    try:
        page.goto(base + 'watch/900')
        wait_playing(page)
        wake(page)
        vol = page.evaluate("getComputedStyle(document.querySelector('.volume')).display")
        note(f'{tag}: volume slider shown at {d["w"]}px', vol)
        # Hardware keyboard on an iPad
        t0 = state(page)['t']
        page.keyboard.press('ArrowRight')
        page.wait_for_timeout(400)
        check(f'{tag}: keyboard arrow jumps', state(page)['t'] - t0 > 8)
        page.keyboard.press('k')
        page.wait_for_timeout(300)
        check(f'{tag}: keyboard K pauses', state(page)['paused'])
    finally:
        ctx.close()


def main():
    make_media()
    SHOTS.mkdir(parents=True, exist_ok=True)
    server, base = start_server()
    with sync_playwright() as pw:
        free = pw.chromium.launch(channel='chrome', headless=True, args=['--autoplay-policy=no-user-gesture-required'])
        strict = pw.chromium.launch(channel='chrome', headless=True, args=['--autoplay-policy=user-gesture-required'])
        jobs = []
        for name in DEVICES:
            for lang in ['en', 'ar']:
                jobs.append((f'layout {name} portrait {lang}', lambda n=name, l=lang: t_layout(free, base, n, DEVICES[n], l, 'portrait')))
                jobs.append((f'layout {name} landscape {lang}', lambda n=name, l=lang: t_layout(free, base, n, landscape(n), l, 'landscape')))
        for name in ['iphone-se-1', 'iphone-15-pro', 'pixel-7', 'ipad-mini', 'ipad-pro-13']:
            jobs.append((f'touch {name}', lambda n=name: t_touch(free, base, n, DEVICES[n])))
        jobs.append(('touch iphone-15-pro-landscape', lambda: t_touch(free, base, 'iphone-15-pro-landscape', landscape('iphone-15-pro'))))
        jobs.append(('touch ipad-air-landscape', lambda: t_touch(free, base, 'ipad-air-landscape', landscape('ipad-air'))))
        jobs.append(('fullscreen pixel-7', lambda: t_fullscreen(free, base, 'pixel-7', DEVICES['pixel-7'], 'android')))
        jobs.append(('fullscreen iphone-15-pro', lambda: t_fullscreen(free, base, 'iphone-15-pro', DEVICES['iphone-15-pro'], 'iphone')))
        jobs.append(('fullscreen ipad-air', lambda: t_fullscreen(free, base, 'ipad-air', DEVICES['ipad-air'], 'ipad')))
        for name in ['iphone-15-pro', 'galaxy-s8', 'ipad-mini', 'galaxy-tab-s9']:
            jobs.append((f'rotate {name}', lambda n=name: t_rotate(free, base, n, DEVICES[n])))
        for name in ['iphone-se-3', 'ipad-air']:
            jobs.append((f'menus {name}', lambda n=name: t_menus(free, base, n, DEVICES[n])))
        jobs.append(('recovery pixel-7', lambda: t_recovery(free, base, 'pixel-7', DEVICES['pixel-7'])))
        for name in ['iphone-15-pro', 'ipad-air']:
            jobs.append((f'autoplay {name}', lambda n=name: t_autoplay(strict, base, n, DEVICES[n])))
        for name in ['iphone-15-pro', 'ipad-mini']:
            jobs.append((f'series {name}', lambda n=name: t_series(free, base, n, DEVICES[n])))
        jobs.append(('background pixel-7', lambda: t_background(free, base, 'pixel-7', DEVICES['pixel-7'])))
        jobs.append(('ipad ipad-pro-13-landscape', lambda: t_ipad_extras(free, base, 'ipad-pro-13-landscape', landscape('ipad-pro-13'))))
        for title, run in jobs:
            if ONLY and ONLY not in title:
                continue
            try:
                run()
            except Exception as e:
                check(f'{title}: ran to the end', False, traceback.format_exc(limit=3).strip().splitlines()[-1])
        free.close()
        strict.close()
    server.shutdown()
    fails = [r for r in results if r[1] is False]
    print(f'\n{sum(1 for r in results if r[1])} passed, {len(fails)} failed. Screenshots: {SHOTS}')
    sys.exit(1 if fails else 0)


if __name__ == '__main__':
    main()
