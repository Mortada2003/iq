"""Build menu-offline.html: ONE file with fonts and photos inside it.
It opens with no internet and no server — send it by WhatsApp / Bluetooth / USB,
or put it on a local Wi-Fi server.   Usage:  python3 build_offline.py
"""
import base64, re, pathlib
here = pathlib.Path(__file__).parent
def data(path, mime):
    return f"data:{mime};base64," + base64.b64encode((here / path).read_bytes()).decode()

html = (here / "index.html").read_text(encoding="utf-8")
css = (here / "fonts/fonts.css").read_text(encoding="utf-8")
css = re.sub(r"url\(([^)]+\.woff2)\)", lambda m: f"url({data('fonts/' + m.group(1), 'font/woff2')})", css)
html = html.replace('<link rel="stylesheet" href="fonts/fonts.css">', f"<style>{css}</style>")
html = re.sub(r'<link rel="(manifest|icon|apple-touch-icon)"[^>]*>\n?', "", html)
html = re.sub(r"img/[\w-]+\.(webp|png)", lambda m: data(m.group(0), "image/" + m.group(1)), html)
(here / "menu-offline.html").write_text(html, encoding="utf-8")
print("menu-offline.html", round(len(html) / 1024), "KB")
