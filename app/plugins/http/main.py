"""A canvas action that sends an HTTP request to an allowed host."""
import urllib.parse
import urllib.request

from pngstreamer import Plugin

plugin = Plugin()


def allowed(url: str, hosts: str) -> bool:
    parsed = urllib.parse.urlparse(url)
    wanted = {h.strip().lower() for h in (hosts or "").split(",") if h.strip()}
    return parsed.scheme in ("http", "https") and (parsed.hostname or "").lower() in wanted


@plugin.action("request", title={"ru": "HTTP-запрос", "en": "HTTP request"},
               props=[{"id": "url", "type": "text", "default": "http://127.0.0.1/", "label": {"ru": "Адрес", "en": "Address"}},
                      {"id": "method", "type": "choice", "default": "GET", "choices": ["GET", "POST"],
                       "label": {"ru": "Метод", "en": "Method"}},
                      {"id": "body", "type": "text", "default": "", "label": {"ru": "Тело (для POST)", "en": "Body (POST)"}}])
def request(props, event):
    url = str(props.get("url") or "")
    if not allowed(url, plugin.settings.get("allowed", "")):
        plugin.log("warning", f"not an allowed host: {url}")
        return False
    data = str(props.get("text") or props.get("body") or "").encode("utf-8") if props.get("method") == "POST" else None
    req = urllib.request.Request(url, data=data, method=props.get("method") or "GET",
                                 headers={"User-Agent": "PNGStreamer"})
    with urllib.request.urlopen(req, timeout=10) as response:
        return 200 <= response.status < 300


if __name__ == "__main__":
    plugin.run()
