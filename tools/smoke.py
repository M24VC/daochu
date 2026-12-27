# -*- coding: utf-8 -*-
"""實際打開建置好的網頁：瓦片要載入、點得到建物、不能有錯誤。

先在 landscape/web 執行 npm run build，再執行 python tools/smoke.py [dist 路徑]
"""
import functools
import http.server
import sys
import threading
from pathlib import Path

from playwright.sync_api import sync_playwright

DIST = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[1] / 'landscape/web/dist'


class Handler(http.server.SimpleHTTPRequestHandler):
    # 放在子路徑，與 GitHub Pages 相同
    def translate_path(self, path):
        return super().translate_path(path[len('/daochu'):]) if path.startswith('/daochu/') else str(DIST / 'missing')

    def log_message(self, *args):
        pass


def main():
    sys.stdout.reconfigure(encoding='utf-8')
    server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), functools.partial(Handler, directory=str(DIST)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    errors = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel='chrome', args=['--use-angle=swiftshader', '--enable-unsafe-swiftshader'])
        page = browser.new_page(viewport={'width': 480, 'height': 270})
        page.set_default_timeout(180000)
        page.on('pageerror', lambda e: errors.append(str(e)[:300]))
        page.on('console', lambda m: errors.append(m.text[:300]) if m.type == 'error' else None)
        page.on('response', lambda r: errors.append('%s %s' % (r.status, r.url)) if r.status >= 400 else None)
        page.goto('http://127.0.0.1:%d/daochu/?view=0&clean' % server.server_port, wait_until='domcontentloaded')
        page.wait_for_function('window.tw')
        page.evaluate("""() => {const s = document.getElementById('quality'); s.selectedIndex = 0; s.dispatchEvent(new Event('change'))}""")
        page.wait_for_function('tw.stats().firstReady > 0')
        # 等近處瓦片的模型都建好並畫過幾次
        page.wait_for_function('tw.stats().waiting === 0')
        page.evaluate('() => new Promise(done => {let n = 0; const f = () => ++n > 3 ? done() : requestAnimationFrame(f); f()})')
        stats = page.evaluate('tw.stats()')
        info = page.evaluate("""() => {
          const c = document.querySelector('#scene canvas'), out = document.getElementById('info')
          c.setPointerCapture = () => {}
          for (let y = .2; y < .6; y += .1) for (let x = .05; x < 1; x += .1) {
            const at = {clientX: x * innerWidth, clientY: y * innerHeight, pointerId: 1}
            c.dispatchEvent(new PointerEvent('pointerdown', at)); c.dispatchEvent(new PointerEvent('pointerup', at))
            if (out.textContent) return out.textContent
          }
          return ''
        }""")
        browser.close()
    server.shutdown()
    errors += stats['errors']
    if not stats['loaded']:
        errors.append('沒有載入任何瓦片')
    if not info.startswith('B-'):
        errors.append('畫面中點不到建物')
    print('\n'.join(dict.fromkeys(errors)))
    print('載入 %d 片，點到 %s，%d 個錯誤' % (stats['loaded'], info.splitlines()[0] if info else '無', len(errors)))
    return bool(errors)


if __name__ == '__main__':
    sys.exit(main())
