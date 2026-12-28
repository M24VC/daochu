from common import *
from playwright.sync_api import sync_playwright
from PIL import Image, ImageDraw
import os, time, io, psutil, subprocess, contextlib, tempfile

URL = f"http://127.0.0.1:{int(os.environ.get('DAOCHU_PORT', 8871))}/"


@contextlib.contextmanager
def browser(w, h, headless=False):
    with tempfile.TemporaryDirectory(
        dir=WORK / "tmp", ignore_cleanup_errors=True
    ) as cache, sync_playwright() as pw:
        with pw.chromium.launch(
            channel="chrome",
            headless=headless,
            args=[
                "--force-device-scale-factor=1",
                "--no-first-run",
                "--disable-background-timer-throttling",
                "--disable-renderer-backgrounding",
                "--disable-backgrounding-occluded-windows",
                "--force-high-performance-gpu",
                "--disable-component-update",
                f"--disk-cache-dir={cache}",
                f"--window-size={w},{h+80}",
            ],
        ) as b:
            page = b.new_page(viewport=dict(width=w, height=h), device_scale_factor=1)
            page.on(
                "console",
                lambda m: page.evaluate("window.loss=true") if "Shader Error" in m.text else None,
            )
            page.on("pageerror", lambda e: print("PAGE", e, flush=True))
            page.on(
                "console", lambda m: print(m.text[:1200], flush=True) if m.type == "error" else None
            )
            yield b, page


def load(page, path):
    page.add_init_script(
        "window.loss=false;window.addEventListener('webglcontextlost',()=>window.loss=true,true)"
    )
    page.goto(URL + path, wait_until="domcontentloaded")
    page.wait_for_function("window.tw && tw.stats().firstReady>0", timeout=30000)
    return page.evaluate(
        """()=>{const g=document.querySelector('main canvas').getContext('webgl2');if(window.loss || g.isContextLost())throw Error('WebGL context loss at start');return [innerWidth,innerHeight,g.getParameter(g.getExtension('WEBGL_debug_renderer_info').UNMASKED_RENDERER_WEBGL),tw.stats()]}"""
    )


def shots(label, opts=""):
    assert Path(label).name == label and label not in (".", "..")
    d = WORK / label
    d.mkdir(exist_ok=True)
    pilot = label.startswith("pilot")
    stats = []
    with browser(1280, 720, False) as (_, page):
        print(load(page, "?clean&" + ("pilot&" if pilot else "") + opts), flush=True)
        vs = page.evaluate("tw.config.views")
        save(d / "views.json", vs)
        import hashlib

        seen = set()
        page.on("crash", lambda _: print("Browser page crashed", flush=True))
        page.on(
            "console",
            lambda m: print(m.text[:350], flush=True) if "context" in m.text.lower() else None,
        )
        page.evaluate(
            """document.querySelector('main canvas').addEventListener('webglcontextlost',()=>window.loss=true)"""
        )
        for i, v in enumerate(vs):
            page.evaluate("v=>tw.go(v)", v)
            page.wait_for_function("tw.stats().waiting===0", timeout=60000)
            page.wait_for_timeout(350)
            assert not page.evaluate(
                "window.loss || document.querySelector('main canvas').getContext('webgl2').isContextLost()"
            ), ("WebGL context loss", i + 1)
            data = page.screenshot(type="jpeg", quality=94)
            im = Image.open(io.BytesIO(data))
            im.thumbnail((800, 800), Image.Resampling.LANCZOS)
            assert im.size == (800, 450) and max(b - a for a, b in im.getextrema()) > 50, (
                "blank",
                i + 1,
            )
            key = hashlib.sha256(im.tobytes()).hexdigest()
            assert key not in seen, ("duplicate", i + 1)
            seen.add(key)
            im.save(d / f"{i+1:02}.jpg", quality=91)
            if pilot:
                name = ["urban", "farm", "hill"][i // 2] + f"-{i%2+1}.jpg"
                shutil.copyfile(d / f"{i+1:02}.jpg", OUT / "pilot" / name)
                preview = ROOT / "web/dist/pilot"
                if preview.is_dir():
                    shutil.copyfile(OUT / "pilot" / name, preview / name)
            s = page.evaluate("tw.stats()")
            assert not s["errors"] and s["bad"] == 0 and s["loaded"] and s["tris"] > 0, s
            stats.append(s)
            print(i + 1, s["loaded"], s["bad"], s["tris"], flush=True)
        save(d / "stats.json", stats)
    for k in range(0, len(vs), 4):
        nn = min(len(vs) - k, 4)
        sheet = Image.new("RGB", (1600 if nn == 4 else 800, 450 * (2 if nn == 4 else nn)))
        for j in range(nn):
            im = Image.open(d / f"{k+j+1:02}.jpg")
            sheet.paste(im, (800 * (j % 2) if nn == 4 else 0, 450 * (j // 2 if nn == 4 else j)))
        sheet.save(d / f"sheet{k+1}.jpg", quality=92)


if __name__ == "__main__":
    shots(*sys.argv[1:])
