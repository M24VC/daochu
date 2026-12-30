"""Verify the walkability gate, shared tile requests and recovery on port 8872."""
from collections import Counter
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright

URL = 'http://127.0.0.1:8872/'
READY = 'window.tw?.stats().firstReady > 0 && document.body.classList.contains("ready")'


def page_for(browser):
    page = browser.new_page(viewport={'width': 800, 'height': 500})
    page.set_default_timeout(30000)
    return page


def walk(page):
    page.wait_for_function(READY)
    stat = page.evaluate('tw.stats()')
    assert page.evaluate('tw.has(tw.stats().x, tw.stats().y)')
    assert page.evaluate('loading => loading.value === loading.max', page.query_selector('#loadingMeter'))
    for key in 'wsad':
        page.keyboard.down(key)
        page.evaluate('() => new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))')
        page.keyboard.up(key)
        now = page.evaluate('tw.stats()')
        if abs(now['x'] - stat['x']) + abs(now['y'] - stat['y']) > .01:
            return stat
    raise AssertionError('No movement after the ready signal')


def gate(browser, tile):
    page = page_for(browser)
    held, errors = [], []
    counts = Counter()

    def count(request):
        path = urlsplit(request.url).path
        if path.endswith('.bin') and path.startswith(('/assets/models-', '/region/')):
            counts[path] += 1

    page.on('pageerror', lambda error: errors.append(str(error)))
    page.on('request', count)
    page.route('**/region/' + tile, lambda route: held.append(route))
    page.goto(URL + '?view=0', wait_until='domcontentloaded')
    page.wait_for_function('window.tw && document.querySelector("progress").value >= 2')
    page.keyboard.down('Shift')
    page.keyboard.down('w')
    before = page.evaluate('tw.stats()')
    page.evaluate('''() => new Promise(done => {
      let n = 0; function tick(){ if (++n === 10) done(); else requestAnimationFrame(tick) }
      requestAnimationFrame(tick)
    })''')
    after = page.evaluate('tw.stats()')
    page.keyboard.up('w')
    page.keyboard.up('Shift')
    assert len(held) == 1 and not after['firstReady']
    assert all(before[key] == after[key] for key in ['x', 'y'])
    assert not any('/assets/models-' in name for name in counts)
    held[0].continue_()
    stat = walk(page)
    assert stat['waiting'] > 0, 'Optional scenery blocked walking'
    page.wait_for_function('!tw.stats().waiting && tw.traffic()?.ready')
    assert counts['/region/' + tile] == 1 and max(counts.values()) == 1, counts.most_common(5)
    assert not errors and not page.evaluate('tw.stats().errors')
    print('Movement gated, later allowed while streaming. Unique tile and pack requests:', len(counts))
    page.close()


def recovery(browser, tile, size):
    page = page_for(browser)
    attempts = []

    def unavailable(route):
        attempts.append(route.request.url)
        route.fulfill(status=503, body='Unavailable')

    pattern = '**/region/' + tile
    page.route(pattern, unavailable)
    page.goto(URL + '?view=0', wait_until='domcontentloaded')
    stat = walk(page)
    assert len(attempts) == 3
    assert f"{int(stat['x']//size)}-{int(stat['y']//size)}.bin" != tile
    assert page.is_visible('#recover') and page.inner_text('#loadWarning')
    page.unroute(pattern)
    page.click('#recover')
    stat = walk(page)
    assert f"{int(stat['x']//size)}-{int(stat['y']//size)}.bin" == tile
    assert page.is_hidden('#recover')
    print('Two retries, safe relocation and return to the requested tile passed')
    page.close()


if __name__ == '__main__':
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel='chrome')
        config = pw.request.new_context().get(URL + 'region/index.json', timeout=10000).json()
        x, y = config['views'][0][:2]
        size = config['tile']
        tile = f'{int(x//size)}-{int(y//size)}.bin'
        gate(browser, tile)
        recovery(browser, tile, size)
        browser.close()
