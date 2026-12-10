import io
import logging
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import qrcode

import config

log = logging.getLogger(__name__)

# Haelt die Fotos einer einzelnen Aufnahme-Session (ein Durchgang einer
# Gruppe) im Speicher vor, bis sie vom lokalen Galerie-Server unter ihrem
# eigenen Token ausgeliefert werden - komplett unabhaengig von Speichern/
# Drucken (OutputWorker) und Online-Upload (GalleryUploadWorker), damit der
# QR-Code sofort funktioniert, auch ganz ohne Internetverbindung.
_lock = threading.Lock()
_sessions = {}  # token -> {"created": float (time.monotonic()), "photos": {filename: jpeg_bytes}}

_TOKEN_NBYTES = 8  # secrets.token_urlsafe(8) -> ~11 Zeichen, genug um nicht erratbar zu sein


def register_session(photos):
    """Erzeugt einen zufaelligen, nur fuer GENAU diese eine Aufnahme-Session
    gueltigen Token und haelt die uebergebenen Bilder als JPEG-Bytes im
    Speicher vor. photos: Liste aus (dateiname, PIL.Image)-Tupeln (die
    Einzelbilder plus die Collage). Gibt den Token zurueck, aus dem
    build_url() die QR-Code-URL baut."""
    token = secrets.token_urlsafe(_TOKEN_NBYTES)
    encoded = {}
    for filename, img in photos:
        buf = io.BytesIO()
        img.convert("RGB").save(buf, format="JPEG", quality=90)
        encoded[filename] = buf.getvalue()
    with _lock:
        _sessions[token] = {"created": time.monotonic(), "photos": encoded}
        _purge_expired_locked()
    return token


def _purge_expired_locked():
    # Nur ein Sicherheitsnetz gegen unbegrenztes Anwachsen bei sehr langen
    # Veranstaltungen - realistisch ist ein Durchgang nach spaetestens ein
    # paar Stunden laengst uninteressant.
    cutoff = time.monotonic() - config.LOCAL_GALLERY_SESSION_TTL_SECONDS
    expired = [t for t, s in _sessions.items() if s["created"] < cutoff]
    for t in expired:
        del _sessions[t]


def _get_session(token):
    with _lock:
        return _sessions.get(token)


def build_url(token):
    return f"http://{config.LOCAL_GALLERY_HOST}:{config.LOCAL_GALLERY_PORT}/s/{token}"


def generate_qr_image(url):
    """Baut ein QR-Code-Bild (PIL, RGB-Modus fuer main.pil_to_pixmap)
    zur uebergebenen URL."""
    qr = qrcode.QRCode(border=1)
    qr.add_data(url)
    qr.make(fit=True)
    return qr.make_image(fill_color="black", back_color="white").convert("RGB")


_PAGE_HEAD = """<!doctype html>
<html lang="de"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Eure Fotos</title>
<style>
body{background:#15151f;color:#eee;font-family:-apple-system,"Segoe UI",Roboto,sans-serif;
    margin:0;padding:24px 16px;text-align:center;}
h1{font-size:22px;margin:0 0 20px;}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:14px;
    max-width:720px;margin:0 auto;}
.card{background:#1f1f2e;border-radius:12px;padding:10px;}
.card img{width:100%;border-radius:8px;display:block;}
.card a{display:block;margin-top:8px;color:#fff;background:#d81b5f;border-radius:8px;
    padding:8px;text-decoration:none;font-size:14px;}
p.muted{color:#9a93b0;font-size:13px;margin-top:28px;}
</style></head><body>
"""
_PAGE_FOOT = "</body></html>"


class _GalleryRequestHandler(BaseHTTPRequestHandler):
    server_version = "SnapolinoLocalGallery/1"

    def log_message(self, fmt, *args):
        log.debug("Lokale Galerie: " + fmt, *args)

    def do_GET(self):
        parts = [p for p in self.path.split("?")[0].split("/") if p]
        if len(parts) == 2 and parts[0] == "s":
            self._serve_gallery_page(parts[1])
        elif len(parts) == 4 and parts[0] == "s" and parts[2] == "foto":
            self._serve_photo(parts[1], parts[3], download="download" in self.path)
        else:
            self._send_text(404, "Nicht gefunden.")

    def _serve_gallery_page(self, token):
        session = _get_session(token)
        if session is None:
            self._send_text(
                404, "Dieser Code ist abgelaufen oder ungueltig - er gilt nur fuer "
                "eine einzelne Aufnahme und nur eine begrenzte Zeit."
            )
            return
        items = "".join(
            f'<div class="card"><img src="/s/{token}/foto/{name}" alt="{name}">'
            f'<a href="/s/{token}/foto/{name}?download=1" download>Herunterladen</a></div>'
            for name in session["photos"]
        )
        body = (
            _PAGE_HEAD
            + "<h1>Eure Fotos von Snapolino</h1>"
            + f'<div class="grid">{items}</div>'
            + "<p class=\"muted\">Dieser Link zeigt nur eure eigenen Fotos "
              "und funktioniert nur hier vor Ort, ohne Internet.</p>"
            + _PAGE_FOOT
        )
        self._send_html(200, body)

    def _serve_photo(self, token, filename, download):
        session = _get_session(token)
        data = session["photos"].get(filename) if session else None
        if data is None:
            self._send_text(404, "Foto nicht gefunden.")
            return
        self.send_response(200)
        self.send_header("Content-Type", "image/jpeg")
        self.send_header("Content-Length", str(len(data)))
        if download:
            self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.end_headers()
        self.wfile.write(data)

    def _send_html(self, status, body):
        data = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _send_text(self, status, text):
        self._send_html(status, _PAGE_HEAD + f"<p>{text}</p>" + _PAGE_FOOT)


class LocalGalleryServer:
    """Eigener kleiner HTTP-Server (Standardbibliothek, keine neue
    Server-Abhaengigkeit), der NUR ueber das von der Box selbst aufgespannte
    lokale WLAN (Windows "Mobiler Hotspot", siehe deploy/KIOSK_SETUP.md)
    erreichbar ist - komplett ohne Internetverbindung nutzbar
    (Offline-First). Faellt config.LOCAL_GALLERY_ENABLED aus oder ist der
    Port belegt, bleibt die Box trotzdem voll funktionsfaehig, nur ohne
    diese Zusatzfunktion."""

    def __init__(self):
        self._httpd = None
        self._thread = None

    def start(self):
        if not config.LOCAL_GALLERY_ENABLED:
            return
        try:
            self._httpd = ThreadingHTTPServer(
                ("0.0.0.0", config.LOCAL_GALLERY_PORT), _GalleryRequestHandler
            )
        except OSError as exc:
            log.warning(
                "Lokaler Galerie-Server konnte nicht gestartet werden (Port %s belegt?): %s",
                config.LOCAL_GALLERY_PORT, exc,
            )
            return
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()
        log.info("Lokaler Galerie-Server laeuft auf Port %s", config.LOCAL_GALLERY_PORT)

    def stop(self):
        if self._httpd is not None:
            self._httpd.shutdown()
            self._httpd.server_close()
            self._httpd = None
