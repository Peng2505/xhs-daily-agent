"""Robust card screenshotter for the xhs daily run.

Renders out/<date>/{cover,points}.html to 1080x1440 PNG via the dedicated Edge,
retrying Page.captureScreenshot and falling back to JPEG (skill pitfall 18).
"""
import base64
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _cdp import CDP, pick_page  # noqa: E402

DATE = sys.argv[1] if len(sys.argv) > 1 else "2026-10-04"
OUT = os.path.join(r"D:\Hermes Project\xhs-daily\out", DATE)


def fit_cover_title(c):
    """封面标题若换行，自动降字号直到单行（2026-12-01：「事」单独掉到第二行）。"""
    lines = 0
    for _ in range(6):
        lines = c.js(r"""
        (() => {
          const h = document.querySelector('h1');
          if (!h) return 0;
          const cs = getComputedStyle(h);
          const fs = parseFloat(cs.fontSize);
          const lh = parseFloat(cs.lineHeight) || fs * 1.22;
          return Math.round(h.getBoundingClientRect().height / lh);
        })()
        """) or 0
        if lines <= 1:
            return lines
        c.js(r"""
        (() => {
          const h = document.querySelector('h1');
          const fs = parseFloat(getComputedStyle(h).fontSize);
          h.style.fontSize = Math.max(40, fs * 0.9) + 'px';
          return h.style.fontSize;
        })()
        """)
    return lines


def shot(c, name):
    url = "file:///D:/Hermes%20Project/xhs-daily/out/{}/{}.html".format(DATE, name)
    c.navigate(url, wait=2.5)
    if name == "cover":
        lines = fit_cover_title(c)
        print("  cover h1 lines:", lines, "(1 = 单行正常)")
    path = os.path.join(OUT, name + ".png")
    for attempt in range(3):
        try:
            r = c.send("Page.captureScreenshot", timeout=90, format="png")
            with open(path, "wb") as f:
                f.write(base64.b64decode(r["data"]))
            return "png"
        except Exception as e:
            print("  png attempt %d failed: %s" % (attempt + 1, str(e)[:80]))
            time.sleep(2)
    # jpeg fallback, smaller payload
    r = c.send("Page.captureScreenshot", timeout=90, format="jpeg", quality=85)
    with open(path.replace(".png", ".jpg"), "wb") as f:
        f.write(base64.b64decode(r["data"]))
    return "jpg-fallback"


def main():
    t = pick_page()
    c = CDP(ws_url=t["webSocketDebuggerUrl"])
    c.send("Page.enable")
    c.send("Emulation.setDeviceMetricsOverride", width=1080, height=1440,
           deviceScaleFactor=1, mobile=False)
    for name in ("cover", "points"):
        kind = shot(c, name)
        p = os.path.join(OUT, name + ".png")
        print(name, kind, os.path.getsize(p) if os.path.exists(p) else "-",
              "scroll:", c.js("document.documentElement.scrollHeight"),
              "inner:", c.js("window.innerWidth"), c.js("window.innerHeight"))
    c.send("Emulation.clearDeviceMetricsOverride")
    print("cleared; dpr now", c.js("window.devicePixelRatio"))
    print(sorted(os.listdir(OUT)))
    c.close()


if __name__ == "__main__":
    main()
