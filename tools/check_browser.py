"""Offline browser regression checks. Run with python tools/check_browser.py."""
import re
from http.server import ThreadingHTTPServer
from pathlib import Path
from serve import SiteHandler
from threading import Thread

from playwright.sync_api import expect, sync_playwright


class Handler(SiteHandler):
    def log_message(self, *args):
        pass


def check(page, base):
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    pending = []

    def respond(route):
        url = route.request.url
        if "mainCategories" in url:
            pending.append(route)
        elif "video_title_search" in url and "/pageNumber/0/" in url:
            route.fulfill(json=[{"nb": i, "title": f"Movie {i}"} for i in range(1, 61)])
        else:
            route.fulfill(json=[])

    page.route(re.compile(r"^https://"), respond)
    page.set_default_timeout(5000)
    page.add_init_script("""
      window.actions = new Set();
      const session = navigator.mediaSession;
      const register = session.setActionHandler.bind(session);
      session.setActionHandler = (name, handler) => {
        register(name, handler);
        if (handler) actions.add(name); else actions.delete(name);
      };
    """)
    page.goto(base + "#/genre-name/Action")
    expect(page).to_have_url(base + "genre-name/Action")
    arabic = page.locator("button[lang=ar]")
    arabic.click()
    expect(arabic).to_be_focused()
    page.locator("button[lang=en]").click()
    with page.expect_request("**/mainCategories*"):
        page.locator("button.primary").click()
    library = page.locator("[data-tab=library]")
    library.click()
    expect(library).to_have_attribute("aria-current", "page")
    pending.pop().fulfill(json=[{"nb": 84, "title": "Action"}])
    page.wait_for_load_state("networkidle")
    expect(page).to_have_url(base + "library")
    page.go_back()
    expect(page).to_have_url(base + "genre/84")
    print("ok   language focus and delayed genre navigation")

    page.locator("[data-tab=search]").click()
    field = page.locator("input[type=search]")
    field.fill("unfinished")
    library.click()
    page.wait_for_timeout(500)  # Past the 400 ms search debounce.
    expect(page).to_have_url(base + "library")
    page.go_back()
    expect(field).to_have_value("")
    field.fill("movie")
    expect(page).to_have_url(base + "search?q=movie")
    movies = page.locator('.segmented [data-v="1"]')
    movies.click()
    card = page.locator(".grid .card").nth(40)
    card.scroll_into_view_if_needed()
    y = page.evaluate("scrollY")
    assert y > 0
    card.click()
    expect(page.locator(".title-page")).to_be_attached()
    page.go_back()
    expect(movies).to_have_attribute("aria-pressed", "true")
    assert page.evaluate("scrollY") == y
    print("ok   search debounce, filter and scroll restoration")

    page.goto(base + "watch/4328")
    expect(page.locator("video")).to_be_attached()
    assert page.evaluate("actions.size") == 5
    page.keyboard.press("Escape")
    expect(page).to_have_url(base)
    assert page.evaluate("actions.size") == 0
    for path in ["settings", "library", "search", ""]:
        page.locator(f'[data-tab="{path}"]').click()
        expect(page).to_have_url(base + path)
    page.go_back()
    expect(page).to_have_url(base + "search")
    page.go_forward()
    expect(page).to_have_url(base)
    page.goto(base + "#/search?q=movie%20night")
    expect(page).to_have_url(base + "search?q=movie%20night")
    expect(field).to_have_value("movie night")
    page.locator(".grid .card").first.click()
    expect(page.locator(".title-page")).to_be_attached()
    assert page.url.startswith(base + "title/")
    page.reload()
    expect(page.locator(".title-page")).to_be_attached()
    print("ok   clean paths, history, bookmarks and deep reload")
    assert not errors, errors
    print("ok   media session cleanup")


CLIP = (Path(__file__).parent / "clip.mp4").read_bytes()  # 40 s, no sound
SUBTITLE = "1\n00:00:00,000 --> 00:10:00,000\nA subtitle line long enough to wrap on a phone\nand a second line\n"


def play_route(route):
    """Episode 1 of 2 with Arabic subtitles, an intro, and a ranged CDN."""
    url = route.request.url
    if "/transcoddedFiles/" in url:
        return route.fulfill(json=[{"resolution": "720p", "videoUrl": "https://cdn.shabakaty.com/clip.mp4"}])
    if "/allVideoInfo/" in url:
        return route.fulfill(json={
            "nb": "1", "en_title": "Series", "kind": "2", "season": "1", "episodeNummer": "1",
            "introSkipping": [{"start": "0", "end": "8"}],
            "translations": [{"type": "ar", "extention": "srt", "file": "https://cnth2.shabakaty.com/vascin-translation-files/ar.srt"}]})
    if "/videoSeason/" in url:
        return route.fulfill(json=[{"nb": "1", "season": "1", "episodeNummer": "1"}, {"nb": "2", "season": "1", "episodeNummer": "2"}])
    if url.endswith(".srt"):
        return route.fulfill(body=SUBTITLE, headers={"access-control-allow-origin": "*"})
    if url.startswith("https://cdn."):
        start, _, end = (route.request.headers.get("range") or "bytes=0-").removeprefix("bytes=").partition("-")
        start, end = int(start or 0), int(end or len(CLIP) - 1)
        return route.fulfill(status=206, body=CLIP[start:end + 1], headers={
            "content-type": "video/mp4", "accept-ranges": "bytes", "content-range": f"bytes {start}-{end}/{len(CLIP)}"})
    route.fulfill(json=[])


RECT = "e => { const r = e.getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom]; }"


def apart(a, b):
    return a[2] <= b[0] or b[2] <= a[0] or a[3] <= b[1] or b[3] <= a[1]


def check_touch(browser, base, width, height, lang, insets):
    """A phone or tablet: taps, and what sits where near the bottom edge."""
    context = browser.new_context(viewport={"width": width, "height": height}, is_mobile=True, has_touch=True)
    context.add_init_script(f"localStorage.setItem('cinemakom.prefs', JSON.stringify({{lang: '{lang}'}}))")
    page = context.new_page()
    page.route(re.compile(r"^https://"), play_route)
    page.set_default_timeout(8000)
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    cdp = context.new_cdp_session(page)
    top, right, bottom, left = insets
    cdp.send("Emulation.setSafeAreaInsetsOverride", {"insets": {"top": top, "right": right, "bottom": bottom, "left": left}})

    def tap(x, y):
        cdp.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": x, "y": y}]})
        cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})

    video = page.locator(".player video")
    page.goto(base + "watch/1")
    page.wait_for_function("() => { const v = document.querySelector('.player video'); return v && !v.paused && v.currentTime > 0.5; }")
    player = page.locator(".player")
    expect(player).to_have_class(re.compile(r"\bidle\b"))
    box = page.locator(".player .big").bounding_box()
    tap(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    page.wait_for_timeout(400)
    expect(player).not_to_have_class(re.compile(r"\bidle\b"))
    assert not video.evaluate("v => v.paused"), "a tap that reveals the controls also pressed Pause"

    for at, offer in [(2, "Skip intro"), (25, "Next episode")]:
        video.evaluate(f"v => {{ v.currentTime = {at}; v.pause(); }}")
        expect(page.locator(".offer .btn")).to_contain_text(offer if lang == "en" else re.compile("."))
        expect(page.locator(".cues p")).to_have_count(1)
        button = page.locator(".offer .btn").evaluate(RECT)
        cue = page.locator(".cues").evaluate(RECT)
        controls = page.locator(".player-bottom > *").evaluate_all(f"all => all.filter(e => e.offsetWidth).map({RECT})")
        assert all(apart(button, c) for c in controls), f"{offer} covers the bottom controls"
        assert apart(button, cue), f"{offer} covers the subtitles"
        assert button[2] <= width - right and button[3] <= height - bottom, f"{offer} is under the {width}px screen's edge"
    chips = page.locator(".player-chips select").evaluate_all(f"all => all.map({RECT})")
    assert all(c[0] >= left and c[2] <= width - right for c in chips), f"menus run off a {width}px screen"
    assert not errors, errors
    context.close()


if __name__ == "__main__":
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server, sync_playwright() as pw:
        Thread(target=server.serve_forever, daemon=True).start()
        browser = pw.chromium.launch(channel="chrome", headless=True, args=["--autoplay-policy=no-user-gesture-required"])
        try:
            base = f"http://127.0.0.1:{server.server_port}/"
            check(browser.new_page(), base)
            # A home-indicator iPhone, its landscape, a small Android phone in Arabic, an iPad.
            check_touch(browser, base, 393, 852, "en", (59, 0, 34, 0))
            check_touch(browser, base, 852, 393, "ar", (0, 59, 21, 59))
            check_touch(browser, base, 320, 568, "ar", (0, 0, 0, 0))
            check_touch(browser, base, 820, 1180, "en", (24, 0, 20, 0))
            print("ok   phone and tablet taps, offers, subtitles and menus")
        finally:
            browser.close()
            server.shutdown()
