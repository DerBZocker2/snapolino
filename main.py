import ctypes
import json
import logging
import os
import sys
from datetime import date, datetime, timedelta
from logging.handlers import RotatingFileHandler

import cv2
from PIL import Image
from PySide6.QtCore import Qt, QSize, QTimer, QThread, Signal
from PySide6.QtGui import QIcon, QImage, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QDialog, QGridLayout, QHBoxLayout, QLabel,
    QLineEdit, QPushButton, QScrollArea, QStackedWidget, QVBoxLayout, QWidget,
)

import cloudsync
import config
import hardware
import localgallery
from camera import CameraThread
from gallery import GalleryUploadWorker
from output import OutputWorker

ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001
ES_DISPLAY_REQUIRED = 0x00000002

SW_HIDE = 0
SW_SHOW = 5

PAGE_WELCOME = 0
PAGE_READY = 1
PAGE_LIVE = 2
PAGE_SINGLE = 3
PAGE_REVIEW = 4
PAGE_COLLAGE = 5
PAGE_LOCKED = 6

EXTRA_INDIVIDUAL_PRINTS = "einzelne bilder drucken"
EXTRA_ONLINE_GALLERY = "online-galerie"
MAX_INDIVIDUAL_PRINT_COPIES = 3
REVIEW_THUMB_SIZE = 220  # Kachelgroesse in der Gesamtuebersicht, siehe _refresh_review_thumbs()
CAROUSEL_PREVIEW_SIZE = (560, 373)  # grosse Vorschau im Rahmen-Karussell, siehe _update_carousel_view()
# Rein lokale, nie in die Cloud zurueckgesyncte Ablage dafuer, welche Layouts
# der Kunde ueber "Eigene Designs verwalten" (Logo-Menue) deaktiviert hat -
# siehe load_disabled_layout_ids()/save_disabled_layout_ids().
DISABLED_LAYOUTS_FILE = os.path.join(config.CACHE_DIR, "disabled_layouts.json")


def setup_logging():
    handler = RotatingFileHandler(
        config.LOG_FILE, maxBytes=2_000_000, backupCount=3, encoding="utf-8"
    )
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)-8s %(name)s: %(message)s",
        handlers=[handler, logging.StreamHandler(sys.stdout)],
    )


log = logging.getLogger("fotobox")


def keep_awake():
    """Verhindert Standby und Bildschirmabschaltung, solange das Programm laeuft."""
    ctypes.windll.kernel32.SetThreadExecutionState(
        ES_CONTINUOUS | ES_SYSTEM_REQUIRED | ES_DISPLAY_REQUIRED
    )


def release_awake():
    ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS)


def set_dpi_aware():
    """Muss vor der ersten QApplication-Instanz aufgerufen werden. Ohne
    explizite DPI-Awareness-Deklaration behandelt Windows einen Prozess je
    nach Version/Kompatibilitaetseinstellung als nicht DPI-bewusst und
    meldet ihm eine virtualisierte (hoch-/herunterskalierte) statt der
    tatsaechlichen Bildschirmaufloesung - das fuehrte dazu, dass
    app.primaryScreen().availableGeometry() je nach Rechner/Windows-
    Skalierung einen anderen Wert lieferte als die wirkliche Bildschirmgroesse,
    wodurch das Vollbild-Fenster (siehe __main__) zu klein oder zu gross
    berechnet wurde und z.B. Buttons am unteren Rand abgeschnitten waren."""
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)  # PROCESS_PER_MONITOR_DPI_AWARE
    except (AttributeError, OSError):
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except (AttributeError, OSError):
            pass


def set_taskbar_visible(visible):
    """Blendet die Windows-Taskleiste aus/wieder ein. Kein vollstaendiger
    Kiosk-Modus (siehe CLAUDE.md "Offene Punkte" - dafuer braeuchte es Shell
    Launcher/Windows 11 Enterprise), aber verhindert, dass die Taskleiste
    waehrend des Betriebs am unteren Bildschirmrand sichtbar/bedienbar ist.
    Muss beim Beenden unbedingt wieder eingeblendet werden (siehe
    closeEvent()) - stuerzt das Programm ab, ohne dass closeEvent() laeuft,
    bleibt die Taskleiste bis zum naechsten Explorer-/Windows-Neustart
    versteckt."""
    try:
        hwnd = ctypes.windll.user32.FindWindowW("Shell_TrayWnd", None)
        if hwnd:
            ctypes.windll.user32.ShowWindow(hwnd, SW_SHOW if visible else SW_HIDE)
    except (AttributeError, OSError):
        pass


def crop_to_ratio(frame, ratio):
    """Schneidet mittig auf das Seitenverhaeltnis zu (Breite/Hoehe als Zahl)."""
    h, w = frame.shape[:2]
    target = ratio[0] / ratio[1] if isinstance(ratio, tuple) else ratio
    if w / h > target:
        new_w = int(h * target)
        x0 = (w - new_w) // 2
        return frame[:, x0:x0 + new_w]
    new_h = int(w / target)
    y0 = (h - new_h) // 2
    return frame[y0:y0 + new_h, :]


def to_pixmap(frame, max_w, max_h):
    rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
    h, w, ch = rgb.shape
    img = QImage(rgb.data, w, h, ch * w, QImage.Format_RGB888).copy()
    return QPixmap.fromImage(img).scaled(
        max_w, max_h, Qt.KeepAspectRatio, Qt.SmoothTransformation
    )


def pil_to_pixmap(img, max_w, max_h):
    qimg = QImage(
        img.tobytes(), img.width, img.height, img.width * 3, QImage.Format_RGB888
    ).copy()
    return QPixmap.fromImage(qimg).scaled(
        max_w, max_h, Qt.KeepAspectRatio, Qt.SmoothTransformation
    )


def has_extra(extras, extra_name):
    """Prueft per Namensabgleich, ob ein fest verdrahtetes Extra in dieser
    Liste steckt (siehe backend/README.md) - die Liste kommt von
    cloudsync.get_extras(), das sowohl tatsaechlich gekaufte als auch nur
    ueber ein Paket kostenlos inkludierte Extras enthaelt
    (effective_booking_extras() in includes/functions.php)."""
    for extra in extras:
        if str(extra.get("name", "")).strip().lower() == extra_name:
            return True
    return False


def extras_flags(extras):
    """Prueft, ob das fest verdrahtete Extra "Einzelne Bilder drucken"
    gebucht wurde (oder im gewaehlten Paket kostenlos inkludiert ist) -
    erlaubt dann am Ende der Session ein Foto fuer einen Zusatzdruck
    auszuwaehlen und bis zu MAX_INDIVIDUAL_PRINT_COPIES mal einzeln zu
    drucken."""
    return has_extra(extras, EXTRA_INDIVIDUAL_PRINTS)


def return_lock_active(booking):
    """Prueft, ob die Box gesperrt werden soll, weil das Event der aktuell
    hinterlegten Buchung laenger als RETURN_BUFFER_DAYS zurueckliegt (z.B.
    Event am 20.9, RETURN_BUFFER_DAYS=2 -> gesperrt ab dem 22.9). Ohne
    bekannte Buchung bzw. Eventdatum wird nie gesperrt."""
    if not booking or not booking.get("event_date"):
        return False
    try:
        event_date = date.fromisoformat(booking["event_date"])
    except ValueError:
        return False
    lock_date = event_date + timedelta(days=config.RETURN_BUFFER_DAYS)
    return date.today() >= lock_date


def load_disabled_layout_ids(booking_id):
    """Liest die vom Kunden ueber "Eigene Designs verwalten" deaktivierten
    Layout-IDs aus dem lokalen Cache - gebunden an die Buchungs-ID, damit
    eine neu synchronisierte Buchung nicht versehentlich die Auswahl der
    vorherigen erbt."""
    try:
        with open(DISABLED_LAYOUTS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return set()
    if data.get("booking_id") != booking_id:
        return set()
    return set(data.get("disabled_ids", []))


def save_disabled_layout_ids(booking_id, disabled_ids):
    """Schreibt die deaktivierten Layout-IDs atomar (os.replace) in den
    lokalen Cache - rein lokal, wird nie in die Cloud zurueckgesynct (die
    Box arbeitet offline-first, siehe CLAUDE.md)."""
    os.makedirs(config.CACHE_DIR, exist_ok=True)
    tmp_path = DISABLED_LAYOUTS_FILE + ".tmp"
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump({"booking_id": booking_id, "disabled_ids": sorted(disabled_ids)}, f)
    os.replace(tmp_path, DISABLED_LAYOUTS_FILE)


def prepare_single_print(frame_bgr, ratio):
    """Bereitet ein einzelnes aufgenommenes Bild fuers Drucken vor (auf
    Druckformat zugeschnitten, ohne Rahmen - anders als die Collage)."""
    cropped = crop_to_ratio(frame_bgr, ratio)
    rgb = cv2.cvtColor(cropped, cv2.COLOR_BGR2RGB)
    return Image.fromarray(rgb)


def compose_collage(slot_frames, layout):
    """Setzt die aufgenommenen Einzelbilder in die Slots des Rahmens ein.

    Erst werden alle Fotos auf eine leere Leinwand an ihre Slot-Position
    gesetzt, danach kommt die Rahmen-PNG obendrauf - so liegen Rahmen und
    Dekoration ueber den Fotokanten, nicht darunter.
    """
    canvas_size = (layout["canvas_width"], layout["canvas_height"])
    photo_layer = Image.new("RGBA", canvas_size, (255, 255, 255, 255))

    for slot, frame_bgr in zip(layout["slots"], slot_frames):
        w, h = slot["width"], slot["height"]
        cropped = crop_to_ratio(frame_bgr, w / h)
        rgb = cv2.cvtColor(cropped, cv2.COLOR_BGR2RGB)
        photo = Image.fromarray(rgb).convert("RGBA").resize((w, h), Image.LANCZOS)
        photo_layer.paste(photo, (slot["x"], slot["y"]))

    frame_path = layout["frame_path"]
    if os.path.exists(frame_path):
        frame_img = Image.open(frame_path).convert("RGBA").resize(canvas_size)
        photo_layer = Image.alpha_composite(photo_layer, frame_img)

    return photo_layer.convert("RGB")


class StatusDot(QWidget):
    def __init__(self, caption):
        super().__init__()
        self.caption = caption
        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 4, 10, 4)
        self.dot = QLabel("\u25cf")
        self.text = QLabel(caption)
        self.text.setStyleSheet("font-size: 15px; color: #ddd;")
        lay.addWidget(self.dot)
        lay.addWidget(self.text)
        self.set_ok(False)

    def set_ok(self, ok, detail=""):
        color = "#27ae60" if ok else "#c0392b"
        self.dot.setStyleSheet(f"color: {color}; font-size: 20px;")
        self.text.setText(f"{self.caption}{': ' + detail if detail else ''}")


class CloudSyncThread(QThread):
    """Fragt im Hintergrund die Cloud ab, ohne die GUI zu blockieren."""

    finished_sync = Signal(list)

    def run(self):
        cloudsync.sync()
        self.finished_sync.emit(cloudsync.get_layouts())


PRINTER_POLL_INTERVAL_MS = 1000  # fast sekuendlich, siehe PrinterWatcherThread


class PrinterWatcherThread(QThread):
    """Prueft den Druckerstatus in einem eigenen Thread (nicht im GUI-
    Thread), damit haeufiges Pollen - u.a. die WMI-Abfrage in
    hardware.printer_check() - die Oberflaeche nicht ausbremst. Qt-Signale
    sind zwischen Threads sicher, die Dot-Anzeige und ein etwaiges Popup
    kommen also trotzdem im GUI-Thread an."""

    status_changed = Signal(bool, str, str)  # ready, printer_name, message

    def __init__(self, interval_ms=PRINTER_POLL_INTERVAL_MS):
        super().__init__()
        self._interval_ms = interval_ms
        self._running = True

    def run(self):
        while self._running:
            name = hardware.resolve_printer_name()
            if name:
                ready, message = hardware.printer_check(name)
            else:
                ready, message = False, ""
            self.status_changed.emit(ready, name or "", message)
            self.msleep(self._interval_ms)

    def stop(self):
        self._running = False
        self.wait(3000)


class Fotobox(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Fotobox")
        self.setStyleSheet("background: #111; color: #eee;")
        self.setContextMenuPolicy(Qt.NoContextMenu)
        self.setCursor(Qt.BlankCursor)

        os.makedirs(config.OUTPUT_DIR, exist_ok=True)

        self.layouts = cloudsync.get_layouts()
        self.pending_layouts = None
        self.selected_layout = None
        self.slot_frames = []
        self.current_slot = 0
        self._pending_shot = None
        self.collage_result = None

        self.allow_individual_print = extras_flags(cloudsync.get_extras())
        # Vorher wurde JEDE Buchung automatisch in die Online-Galerie
        # hochgeladen, unabhaengig davon, ob das gleichnamige (kostenpflichtige)
        # Extra ueberhaupt gebucht war - ein Widerspruch zu AGB/FAQ, die es
        # ausdruecklich als optional beschreiben. Jetzt an denselben
        # Namensabgleich gekoppelt wie EXTRA_INDIVIDUAL_PRINTS; "inklusive"
        # durch ein Paket zaehlt ueber effective_booking_extras() genauso.
        self.gallery_enabled = has_extra(cloudsync.get_extras(), EXTRA_ONLINE_GALLERY)
        self.selected_print_index = None
        self.print_copies = 1

        self.countdown = 0
        self.busy = False          # Doppelklick-Schutz
        self.allow_close = False   # Alt+F4-Sperre
        self.cam_ok = False
        self.sync_thread = None
        self._last_printer_popup_message = None

        self._build_ui()
        self._start_camera()
        self._start_worker()
        self._start_printer_watcher()
        self._start_gallery_worker()
        self._start_local_gallery()

        QShortcut(QKeySequence("Ctrl+Shift+Q"), self, activated=self.request_exit)
        QShortcut(QKeySequence("Ctrl+Shift+S"), self, activated=self.trigger_resync)

        self.status_timer = QTimer(self)
        self.status_timer.timeout.connect(self.refresh_status)
        self.status_timer.start(2000)
        self.refresh_status()

        self.tick = QTimer(self)
        self.tick.setInterval(1000)
        self.tick.timeout.connect(self._on_tick)

        booking = cloudsync.get_booking()
        if return_lock_active(booking):
            self._show_return_lock(booking)
        elif booking and booking.get("customer_name"):
            self.welcome_label.setText(
                f"Hallo {booking['customer_name']},\ndanke für die Buchung der Box!"
            )
            self.pages.setCurrentIndex(PAGE_WELCOME)
        else:
            self.pages.setCurrentIndex(PAGE_READY)

        log.info("Fotobox gestartet mit %d Layout(s)", len(self.layouts))

    # ---------- Aufbau ----------

    def _build_ui(self):
        root = QVBoxLayout(self)

        bar = QHBoxLayout()
        self.btn_logo = QPushButton("📸 Snapolino")
        self.btn_logo.setFlat(True)
        self.btn_logo.setCursor(Qt.PointingHandCursor)
        self.btn_logo.setStyleSheet(
            "font-size: 16px; font-weight: bold; color: #eee; background: transparent; border: none;"
        )
        self.btn_logo.clicked.connect(self.open_admin_menu)
        bar.addWidget(self.btn_logo)
        self.dot_usb = StatusDot("USB-Stick")
        self.dot_printer = StatusDot("Drucker")
        self.dot_camera = StatusDot("Kamera")
        for d in (self.dot_usb, self.dot_printer, self.dot_camera):
            bar.addWidget(d)
        bar.addStretch()
        self.hint = QLabel("")
        self.hint.setStyleSheet("font-size: 14px; color: #f39c12;")
        bar.addWidget(self.hint)
        root.addLayout(bar)

        self.pages = QStackedWidget()
        root.addWidget(self.pages, 1)

        # Seite 0: WILLKOMMEN (einmalig beim Start, falls eine Buchung bekannt ist)
        pw = QWidget()
        lw = QVBoxLayout(pw)
        self.welcome_label = QLabel("")
        self.welcome_label.setAlignment(Qt.AlignCenter)
        self.welcome_label.setStyleSheet("font-size: 30px;")
        self.welcome_label.setWordWrap(True)
        self.btn_welcome_continue = QPushButton("Weiter")
        # setMinimumHeight statt setFixedHeight: ein fixiertes Widget kann
        # Qt nie verkleinern, egal wie wenig Platz uebrig ist - reicht der
        # verfuegbare Platz nicht (kleiner Bildschirm, DPI-Skalierung),
        # wird das dann trotzdem ueberstehende Widget unterhalb des
        # sichtbaren Bereichs abgeschnitten statt verkleinert. Mit einer
        # Mindestgroesse bleibt der Knopf touch-tauglich, kann aber bei
        # echtem Platzmangel etwas nachgeben statt zu verschwinden.
        self.btn_welcome_continue.setMinimumHeight(90)
        self.btn_welcome_continue.setStyleSheet(
            "font-size: 34px; background: #27ae60; color: white; border-radius: 12px;"
        )
        self.btn_welcome_continue.clicked.connect(lambda: self.pages.setCurrentIndex(PAGE_READY))
        lw.addWidget(self.welcome_label, 1)
        lw.addWidget(self.btn_welcome_continue)
        self.pages.addWidget(pw)

        # Seite 1: BEREIT - gestaltete Rahmen (Presets + individuelle Designs)
        # laufen als Karussell: ein grosses Vorschaubild, per Pfeil
        # durchblaetterbar, erst der Start-Knopf unten mittig loest die
        # Aufnahme fuer den gerade angezeigten Rahmen aus. Schlichte
        # Format-Layouts (category "Format", z.B. "1 Bild"/"2 Bilder") sind
        # keine "richtigen" Designs, sondern nur ein alternativer Zuschnitt -
        # die bleiben als einfache Liste darunter und starten weiterhin
        # sofort bei Antippen, wie vorher die gesamte Seite.
        p0 = QWidget()
        l0 = QVBoxLayout(p0)
        title0 = QLabel("Deine Rahmen")
        title0.setStyleSheet("font-size: 26px; font-weight: bold;")
        l0.addWidget(title0)
        subtitle0 = QLabel("Mit den Pfeilen durchblättern, dann Start drücken")
        subtitle0.setStyleSheet("font-size: 16px; color: #aaa;")
        l0.addWidget(subtitle0)

        carousel_row = QHBoxLayout()
        self.btn_carousel_prev = QPushButton("◀")
        self.btn_carousel_next = QPushButton("▶")
        for b in (self.btn_carousel_prev, self.btn_carousel_next):
            b.setFixedWidth(70)
            b.setMinimumHeight(CAROUSEL_PREVIEW_SIZE[1])
            b.setStyleSheet(
                "font-size: 30px; background: #34495e; color: white; border-radius: 10px;"
            )
        self.btn_carousel_prev.clicked.connect(self._carousel_show_prev)
        self.btn_carousel_next.clicked.connect(self._carousel_show_next)

        self.carousel_preview = QLabel()
        self.carousel_preview.setAlignment(Qt.AlignCenter)
        self.carousel_preview.setMinimumSize(*CAROUSEL_PREVIEW_SIZE)

        carousel_row.addWidget(self.btn_carousel_prev)
        carousel_row.addWidget(self.carousel_preview, 1)
        carousel_row.addWidget(self.btn_carousel_next)
        l0.addLayout(carousel_row)

        self.carousel_name_label = QLabel("")
        self.carousel_name_label.setAlignment(Qt.AlignCenter)
        self.carousel_name_label.setStyleSheet("font-size: 20px; font-weight: bold;")
        l0.addWidget(self.carousel_name_label)

        # Format-Liste in einer QScrollArea, damit auch mehrere zusaetzlich
        # gebuchte Formate bei wenig Bildschirmhoehe scrollen statt den
        # Bereich fuer das Karussell zu verdraengen - bewusst niedrig
        # gehalten, der Fokus soll auf dem Karussell liegen.
        self.format_choice_box = QVBoxLayout()
        format_container = QWidget()
        format_container.setLayout(self.format_choice_box)
        format_container.setStyleSheet("background: transparent;")
        self.format_choice_scroll = QScrollArea()
        self.format_choice_scroll.setWidgetResizable(True)
        self.format_choice_scroll.setWidget(format_container)
        self.format_choice_scroll.setMaximumHeight(160)
        self.format_choice_scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        l0.addWidget(self.format_choice_scroll)

        l0.addStretch()

        start_row = QHBoxLayout()
        start_row.addStretch()
        self.btn_carousel_start = QPushButton("Start")
        self.btn_carousel_start.setMinimumSize(260, 90)
        self.btn_carousel_start.setStyleSheet(
            "font-size: 34px; background: #27ae60; color: white; border-radius: 12px;"
        )
        self.btn_carousel_start.clicked.connect(self._start_carousel_layout)
        start_row.addWidget(self.btn_carousel_start)
        start_row.addStretch()
        l0.addLayout(start_row)

        self.pages.addWidget(p0)

        # Seite 2: LIVE + COUNTDOWN
        p2 = QWidget()
        l2 = QVBoxLayout(p2)
        self.live_view = QLabel()
        self.live_view.setAlignment(Qt.AlignCenter)
        l2.addWidget(self.live_view, 1)
        self.pages.addWidget(p2)

        # Seite 3: EINZELANSICHT (ein aufgenommenes Bild, Wiederholen/Weiter)
        p3 = QWidget()
        l3 = QVBoxLayout(p3)
        self.single_view = QLabel()
        self.single_view.setAlignment(Qt.AlignCenter)
        row3 = QHBoxLayout()
        self.btn_retake = QPushButton("Wiederholen")
        self.btn_accept = QPushButton("Weiter")
        for b, col in ((self.btn_retake, "#7f8c8d"), (self.btn_accept, "#27ae60")):
            b.setMinimumHeight(80)
            b.setStyleSheet(
                f"font-size: 26px; background: {col}; color: white; border-radius: 12px;"
            )
            row3.addWidget(b)
        self.btn_retake.clicked.connect(self.retake_slot)
        self.btn_accept.clicked.connect(self.accept_slot)
        l3.addWidget(self.single_view, 1)
        l3.addLayout(row3)
        self.pages.addWidget(p3)

        # Seite 4: GESAMTUEBERSICHT (alle Bilder; falls "Einzelne Bilder
        # drucken" gebucht wurde, kann eins fuer einen Zusatzdruck ausgewaehlt
        # werden, dazu die Anzahl der Abzuege bis MAX_INDIVIDUAL_PRINT_COPIES)
        p_review = QWidget()
        l_review = QVBoxLayout(p_review)
        l_review.addWidget(QLabel("Alle Bilder"))

        # In einer QScrollArea, damit viele Fotos (Layouts mit mehr Slots)
        # horizontal scrollen statt die Seite in die Breite zu sprengen oder
        # die Kacheln unkontrolliert zu verkleinern.
        self.review_thumbs_box = QHBoxLayout()
        thumbs_container = QWidget()
        thumbs_container.setLayout(self.review_thumbs_box)
        thumbs_container.setStyleSheet("background: transparent;")
        thumbs_scroll = QScrollArea()
        thumbs_scroll.setWidgetResizable(True)
        thumbs_scroll.setWidget(thumbs_container)
        thumbs_scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        thumbs_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        l_review.addWidget(thumbs_scroll, 1)

        self.review_copies_row_widget = QWidget()
        copies_row = QHBoxLayout(self.review_copies_row_widget)
        btn_copies_minus = QPushButton("-")
        btn_copies_plus = QPushButton("+")
        for b in (btn_copies_minus, btn_copies_plus):
            b.setFixedSize(60, 60)
            b.setStyleSheet(
                "font-size: 26px; background: #2980b9; color: white; border-radius: 10px;"
            )
        btn_copies_minus.clicked.connect(lambda: self._change_print_copies(-1))
        btn_copies_plus.clicked.connect(lambda: self._change_print_copies(1))
        self.review_copies_label = QLabel("Abzüge: 1")
        self.review_copies_label.setAlignment(Qt.AlignCenter)
        self.review_copies_label.setStyleSheet("font-size: 22px;")
        copies_row.addStretch()
        copies_row.addWidget(btn_copies_minus)
        copies_row.addWidget(self.review_copies_label)
        copies_row.addWidget(btn_copies_plus)
        copies_row.addStretch()
        l_review.addWidget(self.review_copies_row_widget)

        self.btn_review_continue = QPushButton("Weiter")
        self.btn_review_continue.setMinimumHeight(90)
        self.btn_review_continue.setStyleSheet(
            "font-size: 34px; background: #27ae60; color: white; border-radius: 12px;"
        )
        self.btn_review_continue.clicked.connect(self._build_collage)
        l_review.addWidget(self.btn_review_continue)
        self.pages.addWidget(p_review)

        # Seite 5: COLLAGE + Druckfrage
        p4 = QWidget()
        l4 = QVBoxLayout(p4)
        self.collage_view = QLabel()
        self.collage_view.setAlignment(Qt.AlignCenter)

        # Lokale Vor-Ort-Galerie (siehe localgallery.py): eigener QR-Code
        # je Durchgang, zeigt nur die Fotos GENAU dieser einen Aufnahme -
        # rein lokal ueber den WLAN-Hotspot der Box, unabhaengig von
        # Internet/Online-Galerie/Drucken. Standardmaessig ausgeblendet,
        # erscheint erst mit dem fertigen QR-Code in _build_collage().
        self.local_gallery_qr_row = QWidget()
        qr_row = QHBoxLayout(self.local_gallery_qr_row)
        self.local_gallery_qr_label = QLabel()
        self.local_gallery_qr_label.setFixedSize(130, 130)
        self.local_gallery_qr_label.setAlignment(Qt.AlignCenter)
        if config.LOCAL_GALLERY_WIFI_SSID:
            wifi_hint = f"Zuerst mit dem WLAN „{config.LOCAL_GALLERY_WIFI_SSID}“"
            if config.LOCAL_GALLERY_WIFI_PASSWORD:
                wifi_hint += f" (Passwort: {config.LOCAL_GALLERY_WIFI_PASSWORD})"
            wifi_hint += " verbinden,"
        else:
            wifi_hint = "Zuerst mit dem WLAN der Fotobox verbinden,"
        qr_caption = QLabel(
            f"{wifi_hint} dann den Code scannen - zeigt nur eure eigenen Fotos "
            "von diesem Durchgang, direkt hier vor Ort, kein Internet nötig."
        )
        qr_caption.setWordWrap(True)
        qr_caption.setStyleSheet("font-size: 16px;")
        qr_row.addWidget(self.local_gallery_qr_label)
        qr_row.addWidget(qr_caption, 1)
        self.local_gallery_qr_row.setVisible(False)

        row4 = QHBoxLayout()
        self.btn_restart = QPushButton("Neu starten")
        self.btn_print = QPushButton("Drucken")
        for b, col in ((self.btn_restart, "#7f8c8d"), (self.btn_print, "#27ae60")):
            b.setMinimumHeight(80)
            b.setStyleSheet(
                f"font-size: 26px; background: {col}; color: white; border-radius: 12px;"
            )
            row4.addWidget(b)
        self.btn_restart.clicked.connect(self._reset)
        self.btn_print.clicked.connect(self.finish_session)
        l4.addWidget(self.collage_view, 1)
        l4.addWidget(self.local_gallery_qr_row)
        l4.addLayout(row4)
        self.pages.addWidget(p4)

        # Seite 6: GESPERRT (Buchung laenger als RETURN_BUFFER_DAYS vorbei,
        # Box soll zurueckgeschickt werden statt weiter genutzt zu werden)
        p_locked = QWidget()
        l_locked = QVBoxLayout(p_locked)
        self.locked_label = QLabel("")
        self.locked_label.setAlignment(Qt.AlignCenter)
        self.locked_label.setWordWrap(True)
        self.locked_label.setStyleSheet("font-size: 26px;")
        l_locked.addWidget(self.locked_label, 1)
        self.pages.addWidget(p_locked)

        self._refresh_layout_choices()

    def _refresh_layout_choices(self):
        booking = cloudsync.get_booking()
        booking_id = booking.get("id") if booking else None
        disabled_ids = load_disabled_layout_ids(booking_id)
        visible_layouts = [l for l in self.layouts if l["id"] not in disabled_ids]
        if not visible_layouts:
            # Sicherheitsnetz: sollte durch die "mindestens 1 Design"-Regel
            # im Design-Manager eigentlich nie vorkommen, ausser eine neue
            # Cloud-Konfiguration hat inzwischen alle bisher bekannten
            # Layouts ersetzt - dann lieber alle zeigen statt gar keins.
            log.warning("Alle Layouts waeren deaktiviert, zeige stattdessen alle an")
            visible_layouts = self.layouts

        # Format-Layouts (category "Format") sind schlichte Zuschnitte ohne
        # eigenes Design ("1 Bild", "2 Bilder" ...) - die landen in der
        # einfachen Liste unten. Alles andere (Standard-Collage, gestaltete
        # Presets, individuelle Designs) gehoert ins Karussell.
        self.carousel_layouts = [l for l in visible_layouts if l.get("category") != "Format"]
        format_layouts = [l for l in visible_layouts if l.get("category") == "Format"]
        self.carousel_index = 0

        while self.format_choice_box.count():
            item = self.format_choice_box.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        for layout in format_layouts:
            # Kein Preis-Zusatz im Namen: der Aufpreis wurde schon bei der
            # Buchung entschieden/bezahlt, auf der Box waehrend der
            # Veranstaltung ist er fuer die Gaeste nicht mehr relevant.
            btn = QPushButton("  " + layout["name"])
            btn.setMinimumHeight(70)
            btn.setStyleSheet(
                "font-size: 18px; background: #2980b9; color: white; border-radius: 10px;"
                " text-align: left; padding-left: 10px;"
            )
            frame_path = layout.get("frame_path")
            if frame_path and os.path.exists(frame_path):
                pix = QPixmap(frame_path).scaled(110, 65, Qt.KeepAspectRatio, Qt.SmoothTransformation)
                btn.setIcon(QIcon(pix))
                btn.setIconSize(pix.size())
            btn.clicked.connect(lambda checked=False, ly=layout: self.choose_layout(ly))
            self.format_choice_box.addWidget(btn)

        self.format_choice_scroll.setVisible(bool(format_layouts))
        self._update_carousel_view()

    def _update_carousel_view(self):
        has_layouts = bool(self.carousel_layouts)
        can_scroll = has_layouts and len(self.carousel_layouts) > 1
        self.btn_carousel_prev.setEnabled(can_scroll)
        self.btn_carousel_next.setEnabled(can_scroll)
        self.btn_carousel_start.setEnabled(has_layouts)

        if not has_layouts:
            self.carousel_preview.setPixmap(QPixmap())
            self.carousel_name_label.setText("Kein Design verfügbar")
            return

        layout = self.carousel_layouts[self.carousel_index]
        frame_path = layout.get("frame_path")
        if frame_path and os.path.exists(frame_path):
            pix = QPixmap(frame_path).scaled(
                CAROUSEL_PREVIEW_SIZE[0], CAROUSEL_PREVIEW_SIZE[1],
                Qt.KeepAspectRatio, Qt.SmoothTransformation,
            )
            self.carousel_preview.setPixmap(pix)
        else:
            self.carousel_preview.setPixmap(QPixmap())

        self.carousel_name_label.setText(layout["name"])

    def _carousel_show_prev(self):
        if len(self.carousel_layouts) > 1:
            self.carousel_index = (self.carousel_index - 1) % len(self.carousel_layouts)
            self._update_carousel_view()

    def _carousel_show_next(self):
        if len(self.carousel_layouts) > 1:
            self.carousel_index = (self.carousel_index + 1) % len(self.carousel_layouts)
            self._update_carousel_view()

    def _start_carousel_layout(self):
        if self.carousel_layouts:
            self.choose_layout(self.carousel_layouts[self.carousel_index])

    def _start_camera(self):
        names = hardware.find_cameras()
        self.camera_name = names[config.CAMERA_INDEX] if names else "keine"
        self.cam = CameraThread(
            index=config.CAMERA_INDEX,
            width=config.CAM_WIDTH,
            height=config.CAM_HEIGHT,
        )
        self.cam.frame_ready.connect(self._on_frame)
        self.cam.status_changed.connect(self._on_cam_status)
        self.cam.start()

    def _start_worker(self):
        self.worker = OutputWorker()
        self.worker.job_done.connect(lambda n: self.hint.setText(""))
        self.worker.job_failed.connect(lambda e: self.hint.setText(f"Ausgabe-Fehler: {e}"))
        self.worker.print_trouble.connect(self._on_print_trouble)
        self.worker.start()

    def _start_printer_watcher(self):
        self.printer_watcher = PrinterWatcherThread()
        self.printer_watcher.status_changed.connect(self._on_printer_status)
        self.printer_watcher.start()

    def _start_gallery_worker(self):
        self.gallery_worker = GalleryUploadWorker()
        self.gallery_worker.start()

    def _start_local_gallery(self):
        self.local_gallery_server = localgallery.LocalGalleryServer()
        self.local_gallery_server.start()

    def _on_printer_status(self, ready, name, message):
        self.dot_printer.set_ok(ready, message or name)

        if ready:
            self._last_printer_popup_message = None
            return

        # Nur im eigentlichen Leerlauf (BEREIT) automatisch stoeren, nicht
        # auf der WILLKOMMEN-Seite - sonst kann das Popup direkt beim Start
        # (Drucker evtl. noch nicht hochgefahren/verbunden) den frisch
        # begruessten Kunden vor dem "Weiter"-Knopf blockieren, bevor er
        # ueberhaupt starten konnte. Der Farbpunkt "Drucker" oben in der
        # Leiste zeigt das Problem trotzdem durchgehend an. Nie mitten in
        # einer laufenden Aufnahmesession (gleiches Prinzip wie bei der
        # Rueckgabe-Sperre) - und pro neuem Problem nur einmal, nicht bei
        # jeder Pruefung erneut, solange es unveraendert fortbesteht.
        if (
            message
            and not self.busy
            and self.pages.currentIndex() == PAGE_READY
            and message != self._last_printer_popup_message
        ):
            self._last_printer_popup_message = message
            self._show_printer_problem(name, message)

    def _show_printer_problem(self, name, message):
        dialog = QDialog(self)
        dialog.setWindowTitle("Druckerproblem")
        dialog.setStyleSheet("background: #222; color: #eee;")
        # Fenster-Flag + raise()/activateWindow() vor exec(), damit der
        # Dialog auf dem Vollbild-Kiosk-Fenster sicher sichtbar obenauf
        # erscheint statt sich moeglicherweise dahinter zu verstecken.
        dialog.setWindowFlags(dialog.windowFlags() | Qt.WindowStaysOnTopHint)
        layout = QVBoxLayout(dialog)

        info = QLabel(f"Drucker '{name}':\n{message}")
        info.setWordWrap(True)
        info.setStyleSheet("font-size: 20px;")
        layout.addWidget(info)

        btn_ok = QPushButton("OK")
        btn_ok.setStyleSheet("font-size: 20px; padding: 14px;")
        btn_ok.clicked.connect(dialog.accept)
        layout.addWidget(btn_ok)

        dialog.raise_()
        dialog.activateWindow()
        dialog.exec()

    def _on_print_trouble(self, message):
        """Popup bei einem Druckfehler (z.B. Papier/Farbband leer) - der
        Worker-Thread wartet in _print_with_retry(), bis hier geantwortet
        wird, damit nach dem Beheben (Papier nachlegen etc.) ohne
        Datenverlust weitergedruckt werden kann."""
        dialog = QDialog(self)
        dialog.setWindowTitle("Druckerproblem")
        dialog.setStyleSheet("background: #222; color: #eee;")
        # Siehe _show_printer_problem() - dasselbe Absicherung gegen ein im
        # Vollbild-Kiosk-Fenster versteckt bleibendes Popup, hier sogar
        # wichtiger, weil sonst der Worker-Thread unsichtbar auf eine
        # Nutzerentscheidung wartet und die Box wie eingefroren wirkt.
        dialog.setWindowFlags(dialog.windowFlags() | Qt.WindowStaysOnTopHint)
        layout = QVBoxLayout(dialog)

        label = QLabel(message + "\n\nProblem beheben (z.B. Papier/Farbband nachlegen) und dann erneut versuchen.")
        label.setWordWrap(True)
        label.setStyleSheet("font-size: 18px;")
        layout.addWidget(label)

        btn_retry = QPushButton("Erneut versuchen")
        btn_retry.setStyleSheet("font-size: 20px; background: #27ae60; color: white; padding: 16px;")
        btn_retry.clicked.connect(dialog.accept)
        layout.addWidget(btn_retry)

        btn_skip = QPushButton("Diesen Druck überspringen")
        btn_skip.setStyleSheet("font-size: 16px; padding: 12px;")
        btn_skip.clicked.connect(dialog.reject)
        layout.addWidget(btn_skip)

        dialog.raise_()
        dialog.activateWindow()
        retry = dialog.exec() == QDialog.Accepted
        self.worker.respond_print_trouble(retry)

    # ---------- Status ----------

    def refresh_status(self):
        sticks = hardware.find_usb_sticks()
        self.dot_usb.set_ok(bool(sticks), sticks[0] if sticks else "")

        # Druckerstatus laeuft separat und haeufiger in PrinterWatcherThread
        # (siehe _on_printer_status()), damit das WMI-basierte Pollen nicht
        # den GUI-Thread ausbremst.

        self.dot_camera.set_ok(self.cam_ok, self.camera_name if self.cam_ok else "")

        # Rueckgabe-Sperre nur ausserhalb einer laufenden Aufnahmesession
        # pruefen, damit ein Event nicht mitten in der Aufnahme abbricht -
        # spaetestens beim naechsten Leerlauf (WILLKOMMEN/BEREIT) greift sie.
        if self.pages.currentIndex() in (PAGE_WELCOME, PAGE_READY):
            booking = cloudsync.get_booking()
            if return_lock_active(booking):
                self._show_return_lock(booking)

    def _show_return_lock(self, booking):
        name = booking.get("customer_name") or ""
        greeting = f"Hallo {name},\n" if name else ""
        self.locked_label.setText(
            f"{greeting}diese Fotobox ist für dieses Event bereits abgelaufen.\n\n"
            "Bitte sende die Box zeitnah an uns zurück. Bei Fragen wende dich "
            "gerne an den Vermieter."
        )
        self.pages.setCurrentIndex(PAGE_LOCKED)

    def _on_cam_status(self, ok):
        if ok != self.cam_ok:
            log.warning("Kamerastatus: %s", "OK" if ok else "kein Bild")
        self.cam_ok = ok

    # ---------- Cloud-Resync (nur zwischen Sessions) ----------

    def trigger_resync(self):
        if self.sync_thread is not None and self.sync_thread.isRunning():
            return
        log.info("Manueller Cloud-Resync angestossen")
        self.sync_thread = CloudSyncThread(self)
        self.sync_thread.finished_sync.connect(self._on_cloud_synced)
        self.sync_thread.start()

    def _on_cloud_synced(self, layouts):
        idle = self.pages.currentIndex() == PAGE_READY and not self.busy
        if idle:
            self._apply_layouts(layouts)
            log.info("Cloud-Konfiguration sofort uebernommen (Box war im Leerlauf)")
        else:
            self.pending_layouts = layouts
            log.info("Cloud-Konfiguration wird erst nach der laufenden Session uebernommen")

    def _apply_layouts(self, layouts):
        self.layouts = layouts
        self._refresh_layout_choices()

    # ---------- Ablauf ----------

    def _on_frame(self, frame):
        if self.pages.currentIndex() != PAGE_LIVE or self.selected_layout is None:
            return
        slot = self.selected_layout["slots"][self.current_slot]
        shown = crop_to_ratio(frame, slot["width"] / slot["height"])
        if config.MIRROR_PREVIEW:
            shown = cv2.flip(shown, 1)
        if self.countdown > 0:
            cv2.putText(
                shown, str(self.countdown),
                (shown.shape[1] // 2 - 80, shown.shape[0] // 2 + 80),
                cv2.FONT_HERSHEY_SIMPLEX, 7, (255, 255, 255), 14, cv2.LINE_AA,
            )
        self.live_view.setPixmap(
            to_pixmap(shown, self.live_view.width(), self.live_view.height())
        )

    def choose_layout(self, layout):
        if self.busy:
            return
        if not self.cam_ok:
            self.hint.setText("Keine Kamera – bitte Kabel prüfen")
            log.warning("Start ohne Kamera abgelehnt")
            return
        self.busy = True
        self._set_buttons(False)
        self.selected_layout = layout
        self.slot_frames = []
        self.current_slot = 0
        log.info("Layout gewaehlt: %s (%d Bilder)", layout["name"], layout["slot_count"])
        self._start_slot_capture()

    def _start_slot_capture(self):
        self.countdown = config.COUNTDOWN_START
        self.pages.setCurrentIndex(PAGE_LIVE)
        self.tick.start()

    def _on_tick(self):
        self.countdown -= 1
        if self.countdown <= 0:
            self.tick.stop()
            self.capture()

    def capture(self):
        frame = self.cam.grab()
        if frame is None:
            log.error("Aufnahme fehlgeschlagen – kein Frame")
            self.hint.setText("Aufnahme fehlgeschlagen")
            self._reset()
            return
        self._pending_shot = frame
        slot = self.selected_layout["slots"][self.current_slot]
        shown = crop_to_ratio(frame, slot["width"] / slot["height"])
        self.single_view.setPixmap(
            to_pixmap(shown, self.single_view.width(), self.single_view.height())
        )
        self.pages.setCurrentIndex(PAGE_SINGLE)
        log.info(
            "Bild %d/%d aufgenommen",
            self.current_slot + 1, self.selected_layout["slot_count"],
        )

    def retake_slot(self):
        self._pending_shot = None
        self._start_slot_capture()

    def accept_slot(self):
        # Schutz gegen ein schnelles Doppel-Tippen auf "Weiter": ohne diese
        # Pruefung wuerde ein zweiter, kurz danach eintreffender Klick
        # self._pending_shot (bereits auf None gesetzt) erneut anhaengen und
        # damit ein None in slot_frames einschleusen, was spaeter beim
        # Collagenbau (crop_to_ratio() auf None) abstuerzen wuerde.
        if self._pending_shot is None:
            return
        self.slot_frames.append(self._pending_shot)
        self._pending_shot = None
        if len(self.slot_frames) < self.selected_layout["slot_count"]:
            self.current_slot += 1
            self._start_slot_capture()
        else:
            self._enter_review()

    # ---------- Gesamtuebersicht ----------

    def _enter_review(self):
        self.selected_print_index = 0 if (self.allow_individual_print and self.slot_frames) else None
        self.print_copies = 1
        self._refresh_review_thumbs()
        self.pages.setCurrentIndex(PAGE_REVIEW)

    def _refresh_review_thumbs(self):
        while self.review_thumbs_box.count():
            item = self.review_thumbs_box.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        # Feste Kachelgroesse (REVIEW_THUMB_SIZE), unabhaengig von der tatsaechlichen
        # Groesse der skalierten Pixmap: to_pixmap() erhaelt das Seitenverhaeltnis,
        # bei Layouts mit unterschiedlichen Slot-Seitenverhaeltnissen waeren die
        # Buttons sonst unterschiedlich gross (z.B. ein breites Foto schmaler als
        # ein quadratisches) - die Kachelgroesse bleibt so fuer alle Fotos
        # gleich, das Bild wird darin nur zentriert (setIconSize/AlignCenter
        # groesser als die Pixmap selbst).
        for i, frame in enumerate(self.slot_frames):
            pix = to_pixmap(frame, REVIEW_THUMB_SIZE, REVIEW_THUMB_SIZE)
            if self.allow_individual_print:
                btn = QPushButton()
                btn.setIcon(QIcon(pix))
                btn.setIconSize(QSize(REVIEW_THUMB_SIZE, REVIEW_THUMB_SIZE))
                btn.setFixedSize(REVIEW_THUMB_SIZE + 16, REVIEW_THUMB_SIZE + 16)
                btn.setCheckable(True)
                btn.setChecked(i == self.selected_print_index)
                btn.setStyleSheet(
                    "QPushButton { border: 4px solid transparent; border-radius: 8px; }"
                    "QPushButton:checked { border: 4px solid #27ae60; }"
                )
                btn.clicked.connect(lambda checked=False, idx=i: self._select_print_photo(idx))
                self.review_thumbs_box.addWidget(btn)
            else:
                lbl = QLabel()
                lbl.setPixmap(pix)
                lbl.setAlignment(Qt.AlignCenter)
                lbl.setFixedSize(REVIEW_THUMB_SIZE + 16, REVIEW_THUMB_SIZE + 16)
                self.review_thumbs_box.addWidget(lbl)

        self.review_copies_row_widget.setVisible(self.allow_individual_print)
        self._update_copies_label()

    def _select_print_photo(self, index):
        self.selected_print_index = index
        self._refresh_review_thumbs()

    def _change_print_copies(self, delta):
        self.print_copies = max(1, min(MAX_INDIVIDUAL_PRINT_COPIES, self.print_copies + delta))
        self._update_copies_label()

    def _update_copies_label(self):
        self.review_copies_label.setText(f"Abzüge: {self.print_copies}")

    def _build_collage(self):
        self.collage_result = compose_collage(self.slot_frames, self.selected_layout)
        self.collage_view.setPixmap(
            pil_to_pixmap(
                self.collage_result, self.collage_view.width(), self.collage_view.height()
            )
        )
        self.pages.setCurrentIndex(PAGE_COLLAGE)
        self._set_buttons(True)
        log.info("Collage fertig")
        self._show_local_gallery_qr()

        if config.RESULT_SECONDS > 0:
            QTimer.singleShot(config.RESULT_SECONDS * 1000, self.finish_session)

    def _show_local_gallery_qr(self):
        """Registriert diesen einen Durchgang bei der lokalen Vor-Ort-
        Galerie (siehe localgallery.py) und zeigt den dazugehoerigen
        QR-Code an. Schlaegt das aus irgendeinem Grund fehl (Server nicht
        gestartet, QR-Erzeugung), bleibt die Collage-Seite trotzdem normal
        nutzbar, nur ohne den QR-Code - rein zusaetzliche Funktion, darf
        den eigentlichen Ablauf nie blockieren."""
        try:
            photos = [
                (f"foto{i + 1}.jpg", prepare_single_print(frame, config.RATIO))
                for i, frame in enumerate(self.slot_frames)
            ]
            photos.append(("collage.jpg", self.collage_result))
            token = localgallery.register_session(photos)
            url = localgallery.build_url(token)
            qr_img = localgallery.generate_qr_image(url)
            self.local_gallery_qr_label.setPixmap(pil_to_pixmap(qr_img, 130, 130))
            self.local_gallery_qr_row.setVisible(True)
        except Exception:
            log.exception("Lokaler Galerie-QR-Code konnte nicht erzeugt werden")
            self.local_gallery_qr_row.setVisible(False)

    def finish_session(self):
        if self.collage_result is None:
            self._reset()
            return
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")

        # Jedes einzelne aufgenommene Foto UND die Collage sollen immer
        # gespeichert werden, unabhaengig davon, ob/wie gut der Drucker
        # gerade erkannt wird (siehe CLAUDE.md "Offene Punkte") - deshalb
        # zuerst alle Speichervorgaenge einreihen (do_print=False, schnell,
        # blockiert nie), danach getrennt die eigentlichen Druckauftraege
        # (save=False, koennen bei Druckerproblemen an respond_print_trouble()
        # haengen bleiben, siehe OutputWorker.submit()). Waeren Speichern und
        # Drucken wie zuvor ein gemeinsamer Auftrag, wuerde ein haengender
        # Druck der Collage das Speichern der danach eingereihten Einzelfotos
        # verzoegern bzw. bis zur Nutzerentscheidung ganz verhindern.
        # Fuer die automatische Online-Galerie (siehe gallery.py) unabhaengig
        # vom Speichern/Drucken hochladen - welche Buchung das ist, steht im
        # zuletzt synchronisierten Cloud-Stand (leer, wenn noch nie erfolgreich
        # synchronisiert oder aktuell keine Buchung hinterlegt ist). Nur falls
        # das Extra "Online-Galerie" gebucht/im Paket inklusive ist
        # (self.gallery_enabled) - GalleryUploadWorker.submit() ohne
        # booking_id ist bereits ein sicherer No-Op (siehe gallery.py).
        booking = cloudsync.get_booking()
        gallery_booking_id = booking.get("id") if booking and self.gallery_enabled else None

        individual_images = []
        for i, frame in enumerate(self.slot_frames):
            single_img = prepare_single_print(frame, config.RATIO)
            individual_images.append(single_img)
            filename = f"{ts}_foto{i + 1}.jpg"
            self.worker.submit(single_img, filename, do_print=False)
            # .copy(): das Bild wird gleich in zwei unabhaengigen Worker-
            # Threads (Speichern hier, Galerie-Upload dort) verarbeitet -
            # PIL-Image.save() ist fuer parallele Aufrufe auf demselben
            # Objekt nicht als threadsicher dokumentiert.
            self.gallery_worker.submit(single_img.copy(), filename, gallery_booking_id)
        self.worker.submit(self.collage_result, ts + ".jpg", do_print=False)
        self.gallery_worker.submit(self.collage_result.copy(), ts + ".jpg", gallery_booking_id)

        if self.selected_print_index is not None and self.selected_print_index < len(individual_images):
            self.worker.submit(
                individual_images[self.selected_print_index], f"{ts}_foto{self.selected_print_index + 1}.jpg",
                do_print=True, copies=self.print_copies, save=False,
            )
        self.worker.submit(self.collage_result, ts + ".jpg", do_print=True, save=False)

        self.hint.setText("Wird gespeichert und gedruckt …")
        self.collage_result = None
        self._reset()

    def _reset(self):
        self.busy = False
        self.countdown = 0
        self.selected_layout = None
        self.slot_frames = []
        self.current_slot = 0
        self._pending_shot = None
        self.collage_result = None
        self.selected_print_index = None
        self.print_copies = 1
        self.local_gallery_qr_row.setVisible(False)
        self._set_buttons(True)
        self.pages.setCurrentIndex(PAGE_READY)

        if self.pending_layouts is not None:
            self._apply_layouts(self.pending_layouts)
            self.pending_layouts = None
            log.info("Zwischenzeitlich synchronisierte Cloud-Konfiguration uebernommen")

    def _set_buttons(self, enabled):
        self.btn_restart.setEnabled(enabled)
        self.btn_print.setEnabled(enabled)

    # ---------- Admin-Menue (per Logo oben links, PIN aus Cloud-Sync) ----------

    def open_admin_menu(self):
        """Fragt ueber den Logo-Knopf eine einzige PIN ab und oeffnet je
        nachdem, welche PIN sie trifft, entweder das Admin-Menue (Admin-PIN,
        cloudsync.get_admin_pin()) oder direkt "Eigene Designs verwalten"
        (Design-PIN der aktuellen Buchung, booking["customer_pin"]) - eine
        einzige Eingabe statt zwei getrennter Abfragen fuer zwei PIN-Arten
        am selben Knopf."""
        admin_pin = cloudsync.get_admin_pin()
        booking = cloudsync.get_booking()
        customer_pin = booking.get("customer_pin") if booking else None

        if not admin_pin and not customer_pin:
            # Weder Admin- noch Design-PIN vorhanden (kein Schutz
            # konfiguriert, keine Buchung bekannt) - Admin-Menue wie bisher
            # ohne jede Abfrage direkt oeffnen.
            self._show_admin_actions()
            return

        entered = self._ask_pin(title="PIN eingeben")
        if entered is None:
            return
        if customer_pin and entered == customer_pin:
            self._show_design_manager_dialog(booking["id"])
            return
        if not admin_pin or entered == admin_pin:
            self._show_admin_actions()
            return
        self.hint.setText("Falsche PIN")

    def _ask_pin(self, title="Admin-PIN"):
        """Zeigt ein Ziffernblock-Popup (keine Tastatur im Betrieb) und
        liefert die eingegebene PIN, oder None falls abgebrochen."""
        dialog = QDialog(self)
        dialog.setWindowTitle(title)
        dialog.setStyleSheet("background: #222; color: #eee;")
        dialog.setWindowFlags(dialog.windowFlags() | Qt.WindowStaysOnTopHint)
        layout = QVBoxLayout(dialog)

        display = QLineEdit()
        display.setReadOnly(True)
        display.setAlignment(Qt.AlignCenter)
        display.setEchoMode(QLineEdit.Password)
        display.setStyleSheet("font-size: 30px; padding: 10px;")
        layout.addWidget(display)

        grid = QGridLayout()
        keys = ["1", "2", "3", "4", "5", "6", "7", "8", "9", "⌫", "0", "OK"]
        for i, key in enumerate(keys):
            btn = QPushButton(key)
            btn.setFixedSize(80, 70)
            btn.setStyleSheet("font-size: 24px;")
            grid.addWidget(btn, i // 3, i % 3)
            if key == "⌫":
                btn.clicked.connect(lambda: display.setText(display.text()[:-1]))
            elif key == "OK":
                btn.clicked.connect(dialog.accept)
            else:
                btn.clicked.connect(lambda checked=False, d=key: display.setText((display.text() + d)[:20]))
        layout.addLayout(grid)

        dialog.raise_()
        dialog.activateWindow()
        accepted = dialog.exec() == QDialog.Accepted
        return display.text() if accepted else None

    def _show_admin_actions(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("Admin-Menü")
        dialog.setStyleSheet("background: #222; color: #eee;")
        dialog.setWindowFlags(dialog.windowFlags() | Qt.WindowStaysOnTopHint)
        layout = QVBoxLayout(dialog)

        booking = cloudsync.get_booking()
        if booking:
            extras = cloudsync.get_extras()
            extras_text = ", ".join(f"{e['name']} ({e['quantity']}x)" for e in extras) if extras else "keine"
            info_text = (
                f"Kunde: {booking.get('customer_name', '?')}\n"
                f"Event: {booking.get('event_date', '?')}\n"
                f"Extras: {extras_text}"
            )
        else:
            info_text = "Keine Buchungsinfos vorhanden (noch nicht synchronisiert)."
        info = QLabel(info_text)
        info.setWordWrap(True)
        info.setStyleSheet("font-size: 18px;")
        layout.addWidget(info)

        def open_design_manager():
            dialog.accept()
            self._open_design_manager()

        btn_designs = QPushButton("Eigene Designs verwalten")
        btn_designs.setStyleSheet("font-size: 20px; background: #2980b9; color: white; padding: 14px;")
        btn_designs.clicked.connect(open_design_manager)
        layout.addWidget(btn_designs)

        def close_app():
            dialog.accept()
            self.request_exit()

        btn_close_app = QPushButton("Programm beenden")
        btn_close_app.setStyleSheet("font-size: 20px; background: #c0392b; color: white; padding: 14px;")
        btn_close_app.clicked.connect(close_app)
        layout.addWidget(btn_close_app)

        btn_ok = QPushButton("Schließen")
        btn_ok.setStyleSheet("font-size: 20px; padding: 14px;")
        btn_ok.clicked.connect(dialog.accept)
        layout.addWidget(btn_ok)

        dialog.raise_()
        dialog.activateWindow()
        dialog.exec()

    # ---------- Eigene Designs verwalten (per Kunden-PIN aus der Buchung) ----------

    def _open_design_manager(self):
        """Oeffnet "Eigene Designs verwalten" ohne erneute PIN-Abfrage - wird
        nur aus dem bereits per Admin-PIN freigeschalteten Admin-Menue heraus
        aufgerufen. open_admin_menu() fragt die Design-PIN direkt selbst ab
        und oeffnet in dem Fall den Dialog ohne den Umweg ueber dieses
        Admin-Menue."""
        booking = cloudsync.get_booking()
        if not booking:
            self.hint.setText("Keine Buchung bekannt - Designverwaltung nicht verfügbar")
            return
        self._show_design_manager_dialog(booking["id"])

    def _show_design_manager_dialog(self, booking_id):
        disabled_ids = load_disabled_layout_ids(booking_id)

        dialog = QDialog(self)
        dialog.setWindowTitle("Eigene Designs verwalten")
        dialog.setStyleSheet("background: #222; color: #eee;")
        dialog.setWindowFlags(dialog.windowFlags() | Qt.WindowStaysOnTopHint)
        outer = QVBoxLayout(dialog)

        info = QLabel(
            "Wählt, welche eurer Designs während der Feier an der Box verfügbar sein sollen. "
            "Mindestens ein Design muss ausgewählt bleiben."
        )
        info.setWordWrap(True)
        info.setStyleSheet("font-size: 16px;")
        outer.addWidget(info)

        # In einer QScrollArea, damit auch mehrere zusaetzlich gebuchte
        # Formate/Designs bei wenig Platz scrollen statt den Dialog zu
        # sprengen (gleiches Muster wie bei der Format-Liste auf BEREIT).
        checklist_box = QVBoxLayout()
        checklist_container = QWidget()
        checklist_container.setLayout(checklist_box)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(checklist_container)
        scroll.setMaximumHeight(400)
        outer.addWidget(scroll)

        checkboxes = []
        for layout_item in self.layouts:
            cb = QCheckBox(layout_item["name"])
            cb.setStyleSheet("font-size: 18px; padding: 6px;")
            cb.setChecked(layout_item["id"] not in disabled_ids)
            checkboxes.append((cb, layout_item["id"]))
            checklist_box.addWidget(cb)

        warning = QLabel("")
        warning.setWordWrap(True)
        warning.setStyleSheet("font-size: 14px; color: #e74c3c;")
        outer.addWidget(warning)

        def save_and_close():
            checked_ids = [lid for cb, lid in checkboxes if cb.isChecked()]
            if not checked_ids:
                warning.setText("Mindestens ein Design muss ausgewählt bleiben.")
                return
            new_disabled = {lid for cb, lid in checkboxes if not cb.isChecked()}
            save_disabled_layout_ids(booking_id, new_disabled)
            self._refresh_layout_choices()
            dialog.accept()

        btn_row = QHBoxLayout()
        btn_cancel = QPushButton("Abbrechen")
        btn_cancel.setStyleSheet("font-size: 18px; padding: 12px;")
        btn_cancel.clicked.connect(dialog.reject)
        btn_save = QPushButton("Speichern")
        btn_save.setStyleSheet("font-size: 18px; background: #27ae60; color: white; padding: 12px;")
        btn_save.clicked.connect(save_and_close)
        btn_row.addWidget(btn_cancel)
        btn_row.addWidget(btn_save)
        outer.addLayout(btn_row)

        dialog.raise_()
        dialog.activateWindow()
        dialog.exec()

    # ---------- Beenden ----------

    def request_exit(self):
        log.info("Beenden angefordert")
        self.allow_close = True
        self.close()

    def closeEvent(self, event):
        if not self.allow_close:
            log.info("Schliessen blockiert")
            event.ignore()
            return
        self.cam.stop()
        self.worker.stop()
        self.printer_watcher.stop()
        self.gallery_worker.stop()
        self.local_gallery_server.stop()
        release_awake()
        if config.FULLSCREEN:
            set_taskbar_visible(True)
        log.info("Fotobox beendet")
        super().closeEvent(event)


if __name__ == "__main__":
    setup_logging()
    set_dpi_aware()
    keep_awake()
    cloudsync.sync()
    app = QApplication(sys.argv)
    win = Fotobox()
    if config.FULLSCREEN:
        # Qts eigener Vollbild-Fenstermodus (showFullScreen()) hat sich auf
        # manchen Windows-/Grafiktreiber-Kombinationen als unzuverlaessig
        # erwiesen: die erste Layout-Berechnung passte nicht zur tatsaechlichen
        # Bildschirmgroesse (auch nicht mit vorherigem show()), wodurch z.B.
        # der "Weiter"-Knopf auf der WILLKOMMEN-Seite unterhalb des
        # sichtbaren Bereichs haengen blieb, obwohl im normalen Fenstermodus
        # alles korrekt aussah. Stattdessen das Fenster ohne Rahmen manuell
        # auf die volle Bildschirmgeometrie setzen - das erzwingt eine ganz
        # normale Layout-Berechnung fuer eine explizit bekannte Groesse,
        # statt sich auf Qts/Windows' internen Vollbild-Zustandswechsel zu
        # verlassen. Dank set_dpi_aware() liefert geometry() jetzt zuverlaessig
        # die echte Bildschirmgroesse. Die Windows-Taskleiste wird dafuer
        # ausgeblendet (set_taskbar_visible(), wieder eingeblendet in
        # closeEvent()) - sonst wuerde sie ueber dem unteren Rand der Seite
        # liegen, da sie eigentlich immer im Vordergrund bleibt.
        set_taskbar_visible(False)
        screen_geo = app.primaryScreen().geometry()
        win.setWindowFlags(win.windowFlags() | Qt.FramelessWindowHint)
        win.setGeometry(screen_geo)
        win.show()
    else:
        win.resize(1000, 700)
        win.show()
    sys.exit(app.exec())
