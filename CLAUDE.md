# Snapolino – Fotobox-Software

## Kontext
Fotobox-Vermietung (Einzelunternehmen, Region Verden/Bremen, später Versand
deutschlandweit). Diese Software läuft auf der Box selbst.

## Zielhardware
- Windows 11, x86 (aktuell Surface Go, geplant Lenovo ThinkPad X12 Detachable)
- Webcam Logitech Brio (kein DSLR)
- Canon Selphy CP1500, Thermosublimation, 10x15 cm, ~41 s pro Druck
- Touchscreen, Vollbild, keine Tastatur im Betrieb

## Stack
Python 3.10, PySide6 (Qt), OpenCV, Pillow, pywin32, pygrabber, requests,
qrcode. Build mit PyInstaller `--onedir --windowed`.

## Dateien
- `main.py` – Qt-Oberfläche, Zustandsautomat
- `camera.py` – CameraThread, hält die Kamera dauerhaft offen
- `hardware.py` – USB-, Drucker- und Kameraerkennung über Windows-APIs
- `output.py` – OutputWorker: Speichern, USB-Kopie, Drucken in Warteschlange
  (als getrennte Auftraege, damit ein haengender Druck nicht das Speichern
  spaeter eingereihter Fotos blockiert)
- `gallery.py` – GalleryUploadWorker: laedt Fotos/Collagen automatisch in
  die Online-Galerie der Cloud hoch (siehe "Online-Galerie" unten)
- `localgallery.py` – LocalGalleryServer: lokaler, rein offline nutzbarer
  Vor-Ort-Galerie-Server pro Aufnahme-Durchgang (siehe "Lokale
  Vor-Ort-Galerie" unten)
- `cloudsync.py` – Konfiguration und Rahmen vom Server holen, Preflight
- `config.py` – Konstanten, liest `box.ini` (nicht im Repo)

## Ablauf
WILLKOMMEN (einmalig beim Start, nur falls eine Buchung bekannt ist -
"Hallo Name, danke fuer die Buchung") → BEREIT (zeigt "Deine Rahmen" -
siehe eigener Absatz unten fuer den genauen Aufbau) → LIVE →
COUNTDOWN → AUFNAHME → EINZELANSICHT
(Wiederholen/Weiter) → nächstes Bild oder GESAMTUEBERSICHT (alle Bilder;
falls Extra "Einzelne Bilder drucken" gebucht ist, zusaetzlich ein Bild
fuer Extra-Druck auswaehlbar samt Anzahl der Abzuege (1 bis
`MAX_INDIVIDUAL_PRINT_COPIES`, aktuell 3, fest in main.py - keine zweite
Extra-Buchung fuer die Menge noetig)) → COLLAGE → Druckfrage mit gruenem
Knopf → speichern/drucken → BEREIT. Gespeichert werden dabei immer **alle**
Einzelbilder der Session (`<Zeitstempel>_foto1.jpg` usw.) und die Collage
(`<Zeitstempel>.jpg`) - unabhaengig davon, ob/wie gut der Drucker gerade
erkannt wird. Gedruckt wird weiterhin nur die Collage sowie, falls das
Extra "Einzelne Bilder drucken" gebucht und ein Bild dafuer ausgewaehlt
wurde, zusaetzlich dieses eine Einzelbild. `finish_session()` reiht dafuer
bewusst zuerst alle Speichervorgaenge in die `OutputWorker`-Warteschlange
ein und erst danach die eigentlichen Druckauftraege (`OutputWorker.submit(...,
save=False)`) - sonst wuerde ein an einem Druckerproblem haengender
Collage-Druck (siehe naechster Absatz) das Speichern der danach
eingereihten Einzelbilder verzoegern bzw. verhindern.

**BEREIT-Seite ("Deine Rahmen")**: gestaltete Rahmen (alle Layouts ausser
`category = "Format"` - also Presets mit Design sowie individuelle
Buchungs-Designs) laufen als Karussell: ein grosses Vorschaubild, per
Pfeil-Knopf links/rechts durchblaetterbar (`_carousel_show_prev()`/
`_carousel_show_next()` in main.py, umlaufend), erst der **Start-Knopf
unten mittig** (`_start_carousel_layout()`) loest die Aufnahme fuer den
gerade angezeigten Rahmen aus. Schlichte Format-Layouts (`category
"Format"`, z.B. "1 Bild"/"2 Bilder"/"3 Bilder" - reiner Fotoanzahl-
Zuschnitt ohne eigenes Design) sind bewusst **kein** Teil des Karussells,
sondern eine einfache Liste darunter, die nur erscheint, wenn mindestens
ein solches Format tatsaechlich gebucht wurde - Antippen startet dort
weiterhin sofort, ohne Umweg ueber den Start-Knopf (unveraendert zum
bisherigen Verhalten). `api.php` liefert dafuer zusaetzlich `category` und
`is_custom` je Layout mit, `cloudsync.get_layouts()` reicht beide
unveraendert durch. Weder Karussell noch Format-Liste zeigen einen
`surcharge_cents`-Aufpreis im Namen an - der wurde schon bei der Buchung
entschieden/bezahlt und ist waehrend der Veranstaltung fuer die Gaeste
nicht mehr relevant, nur reine Optik. Ueber "Eigene Designs verwalten" (siehe
naechster Absatz) vom Kunden deaktivierte Layouts filtert `_refresh_layout_choices()`
bereits vor dieser Karussell-/Format-Aufteilung heraus - beide Bereiche zeigen
also nur noch die vom Kunden aktuell freigegebenen Designs.

Oben links ein Logo-Knopf (`open_admin_menu()`) fragt ueber denselben
Ziffernblock-Dialog (`_ask_pin()`) **eine einzige PIN** ab und oeffnet je
nachdem, welche PIN sie trifft, entweder das **Admin-Menue** (Admin-PIN, kommt
per Cloud-Sync von der jeweiligen Box - Panel unter **Boxen → Layouts &
Zugang**, leer = kein Schutz) oder direkt **"Eigene Designs verwalten"**
(**Design-PIN** der aktuellen Buchung, `booking.customer_pin` - eine eigene,
andere PIN als die Admin-PIN, siehe Buchungssystem/Online-Galerie unten) -
keine zwei getrennten Abfragen fuer zwei PIN-Arten am selben Knopf. Ist weder
eine Admin-PIN konfiguriert noch eine Buchung (und damit eine Design-PIN)
bekannt, entfaellt die Abfrage komplett und das Admin-Menue oeffnet direkt
(unveraendert zum bisherigen "kein Schutz"-Verhalten); ist nur die Admin-PIN
leer, aber eine Design-PIN bekannt, oeffnet jede nicht zur Design-PIN passende
Eingabe (auch eine leere) weiterhin ohne weitere Pruefung das Admin-Menue.
Das Admin-Menue selbst bietet: Programm beenden, die aktuell
zwischengespeicherten Buchungsinfos (Kundenname, Eventdatum, gebuchte Extras)
ansehen, sowie denselben Design-Manager nochmal ueber einen eigenen Knopf
**ohne erneute PIN-Abfrage** (der Admin ist an dieser Stelle ja schon per
Admin-PIN freigeschaltet, `_open_design_manager()` prueft dort nur noch, ob
ueberhaupt eine Buchung bekannt ist). Der Design-Manager selbst zeigt eine
Checkliste aller der Buchung zugeordneten Layouts (Karussell- **und**
Format-Layouts zusammen). Damit kann der Kunde selbst noch waehrend der Feier
einzelne gebuchte Designs abwaehlen (z.B. weil eines nicht gefaellt), ohne
dafuer den Admin/das Buchungssystem zu bemuehen - **mindestens ein Design muss
dabei ausgewaehlt bleiben**, "Speichern" lehnt eine komplett leere Auswahl mit
einer Fehlermeldung ab. Die Auswahl wird **rein lokal** unter
`config.CACHE_DIR/disabled_layouts.json` gespeichert (atomar per `os.replace()`),
gebunden an die jeweilige Buchungs-ID - eine neu synchronisierte Buchung startet
also automatisch wieder mit allen Layouts aktiv, statt versehentlich die Auswahl
der vorherigen Buchung zu erben. Bewusst **nie in die Cloud zurueckgesynct** (Offline-First,
siehe Architekturentscheidungen) - die Funktion muss live waehrend eines Events
ganz ohne Internetverbindung funktionieren. Sollte eine neue Cloud-Konfiguration
zufaellig alle bisher bekannten Layout-IDs deaktiviert vorfinden (z.B. weil das
Buchungssystem inzwischen alle Layouts dieser Buchung ausgetauscht hat), zeigt
`_refresh_layout_choices()` als Sicherheitsnetz trotzdem wieder alle Layouts an,
statt die Box designlos daliegen zu lassen.

Standard sind 4 Bilder als Collage. Andere Layouts (bis zu 3 zusaetzliche
pro Buchung waehlbar) nur, wenn der Kunde sie zur Buchung dazugewaehlt
hat - alle kostenlos (siehe Buchungssystem unten, `layouts.surcharge_cents`
existiert zwar noch in der DB, laesst sich im Admin-Panel aber nicht mehr
setzen).

Schlaegt ein Druckauftrag fehl (Drucker aus, Papier/Farbband leer,
Papierstau...), haengt sich der `OutputWorker` an einem Popup auf
("Erneut versuchen"/"Diesen Druck überspringen") statt den Job stillschweigend
zu verwerfen - nach dem Beheben und "Erneut versuchen" wird derselbe
Ausdruck (aus dem Speicher, kein erneutes Foto noetig) einfach fortgesetzt.
Die Meldung enthaelt nach Moeglichkeit einen konkreten Hinweis
(`hardware.printer_status_message()`), ist aber je nach Treiber nicht
immer praezise (siehe Offene Punkte).

Unabhaengig davon prueft `PrinterWatcherThread` (main.py) den Druckerstatus
im Hintergrund fast sekuendlich (`PRINTER_POLL_INTERVAL_MS`, `hardware.printer_check()`)
und aktualisiert damit sofort den Punkt "Drucker" oben in der Leiste
(Farbe + Klartext als Detailtext). Erkennt es dabei ein Problem, poppt
zusaetzlich ein Hinweisfenster auf - aber nur in BEREIT (nicht auf
WILLKOMMEN, damit ein Druckerproblem direkt beim Start - Drucker evtl. noch
nicht hochgefahren/verbunden - nicht den frisch begruessten Kunden vor dem
"Weiter"-Knopf blockiert, bevor er ueberhaupt starten konnte; der Punkt
"Drucker" oben zeigt das Problem trotzdem durchgehend an) und nie mitten in
einer laufenden Aufnahmesession, sowie nur einmal pro neuem Problem, nicht
bei jeder Pruefung erneut, solange es unveraendert fortbesteht. Sowohl
dieses als auch das Druckfehler-Popup (`_on_print_trouble()`) setzen
`Qt.WindowStaysOnTopHint` und rufen vor `exec()` `raise_()`/`activateWindow()`
auf, damit sie im Vollbild-Kiosk-Fenster sicher sichtbar erscheinen statt
sich moeglicherweise unsichtbar dahinter zu verstecken.

Liegt das Eventdatum der aktuell hinterlegten Buchung mehr als
`return_buffer_days` Tage zurueck (box.ini, Standard 2 - Event 20.9 also
gesperrt ab dem 22.9), zeigt die Box statt WILLKOMMEN/BEREIT eine
Sperrbildschirm mit der Bitte um Ruecksendung (`return_lock_active()` in
main.py). Die Pruefung greift nur im Leerlauf, nie mitten in einer
laufenden Aufnahmesession. Admin-Menue bleibt ueber den Logo-Knopf
weiterhin erreichbar. Die Zuordnung laesst sich im Panel unter **Boxen**
per "Zuordnung aufheben" wieder entfernen (z.B. um die Box fuer den
naechsten Kunden vorzubereiten).

## Architekturentscheidungen (bitte beibehalten)
- **Offline-First.** Die Box muss ohne Internet voll funktionieren. Cloud-Sync
  passiert nur im Vorbereitungsmodus vor dem Versand, nie während eines Events.
- **Kamera einmal öffnen und offen lassen.** Wiederholtes Öffnen/Schließen
  hängt Webcams nach einigen hundert Zyklen auf.
- **Nie `time.sleep()`** in der GUI. Alles über QTimer.
- **Drucken im Worker-Thread**, damit die Box während der 41 s weiterläuft.
- **Konfigurationswechsel nur zwischen Sessions**, nie mitten im Ablauf
  (`pending_cfg`).
- **Kein echtes `showFullScreen()` verwenden** (im
  `if __name__ == "__main__":`-Block), sondern das Fenster randlos
  (`Qt.FramelessWindowHint`) manuell per `setGeometry()` auf
  `app.primaryScreen().geometry()` setzen. Qts eigener Vollbild-
  Fenstermodus hat sich auf manchen Windows-/Grafiktreiber-Kombinationen
  als unzuverlaessig erwiesen (auch mit vorherigem `show()` vor
  `showFullScreen()` half es nicht) - die erste Layout-Berechnung passte
  dann nicht zur tatsaechlichen Bildschirmgroesse, wodurch z.B. der
  "Weiter"-Knopf auf der WILLKOMMEN-Seite unterhalb des sichtbaren Bereichs
  haengen blieb, obwohl im normalen Fenstermodus (Testen mit
  `fullscreen = false` in `box.ini`) alles korrekt aussah.
  `geometry()` statt `availableGeometry()`, weil die Windows-Taskleiste
  dafuer bewusst per `set_taskbar_visible(False)` ausgeblendet wird (siehe
  unten) - mit `availableGeometry()` (Bildschirm ohne Taskleiste) waere die
  Taskleiste stattdessen weiterhin sichtbar am unteren Rand geblieben.
- **`set_dpi_aware()`** (main.py, `SetProcessDpiAwareness`/`SetProcessDPIAware`
  per ctypes) **vor der ersten QApplication-Instanz aufrufen.** Ohne explizite
  DPI-Awareness meldet Windows je nach Version/Kompatibilitaetseinstellung
  eine virtualisierte (skalierte) statt der tatsaechlichen Bildschirm-
  aufloesung - das war die eigentliche Ursache dafuer, dass
  `availableGeometry()`/`geometry()` je nach Rechner/Skalierung einen
  anderen Wert lieferte und das Vollbild-Fenster falsch berechnet wurde.
- **`set_taskbar_visible()`** blendet die Windows-Taskleiste beim Start
  aus (`FindWindowW("Shell_TrayWnd")` + `ShowWindow` per ctypes) und in
  `closeEvent()` beim sauberen Beenden wieder ein. Kein vollstaendiger
  Kiosk-Modus (dafuer braeuchte es Shell Launcher/Windows 11 Enterprise,
  siehe Offene Punkte), aber verhindert, dass die Taskleiste waehrend des
  Betriebs sichtbar/bedienbar ist. Stuerzt das Programm ab, ohne dass
  `closeEvent()` laeuft, bleibt die Taskleiste bis zum naechsten Explorer-/
  Windows-Neustart versteckt (akzeptiertes Restrisiko, siehe Offene Punkte).
- **Aktionsbuttons per `setMinimumHeight()` statt `setFixedHeight()`**
  (WILLKOMMEN-Weiter, Wiederholen/Weiter, Neu starten/Drucken,
  Rahmenauswahl, Uebersicht-Weiter). Ein fixiertes Widget kann Qt nie
  verkleinern, egal wie wenig Platz uebrig ist (kleiner Bildschirm, DPI-
  Skalierung) - dann wird stattdessen das zuletzt hinzugefuegte Widget
  (meist der Haupt-Button) unterhalb des sichtbaren Bereichs abgeschnitten.
  Mit einer Mindestgroesse bleiben die Buttons touch-tauglich, koennen bei
  echtem Platzmangel aber nachgeben statt zu verschwinden.
- **Rahmenauswahl (BEREIT) und Fotouebersicht (GESAMTUEBERSICHT) laufen in
  einer `QScrollArea`**, nicht direkt im Layout - bei vielen Rahmen/Fotos
  (z.B. mehrere Zusatzformate oder ein Layout mit vielen Slots) wuerde die
  Summe der Mindestgroessen sonst den Bildschirm uebersteigen koennen, ohne
  Ausweichmoeglichkeit. Die Fotouebersicht-Kacheln haben ausserdem eine
  feste Groesse (`REVIEW_THUMB_SIZE`) unabhaengig vom Seitenverhaeltnis des
  jeweiligen Fotos, sonst waeren sie je nach Rahmenformat unterschiedlich
  gross.
- Dateien atomar schreiben (`os.replace`), kein halber Zustand nach Stromausfall.

## Cloud-Backend
PHP 8 + MySQL auf snapolino.de, liegt in `backend/` (siehe `backend/README.md`
für Deployment). Docroot ist `backend/public`, alles andere
(`includes/`, `sql/`, `storage/`, `bin/`) ist nicht über HTTP erreichbar.

**Saubere URLs ohne `.php`-Endung**: `backend/public/.htaccess` (Apache
`mod_rewrite`, muss auf dem Server aktiviert sein - `AllowOverride FileInfo`
fuer den Docroot, siehe `backend/deploy/apache-snapolino.de.conf`) loest `/faq`, `/buchen`, `/admin/bookings` usw. intern auf die
passende `<name>.php`-Datei auf (Adresszeile bleibt dabei unveraendert) und
leitet umgekehrt einen direkten Aufruf einer `.php`-URL per 301 auf ihre
saubere Form um - alte Lesezeichen/Links bleiben dadurch gueltig, **aber
nur fuer GET/HEAD, nie fuer POST** (`RewriteCond %{REQUEST_METHOD}
^(GET|HEAD)$`): Formulare mit relativem `action="xxx.php"` werden beim
Anzeigen der sauberen URL (z.B. `/admin/login`) gegen genau diese
`.php`-Datei aufgeloest - ein 301 auf einen POST wandeln Browser
traditionell in ein GET ohne Formulardaten um, das Admin-Login (und jedes
andere Formular mit relativem `.php`-Ziel) schlug dadurch beim Absenden
**lautlos fehl**: man landete zurueck auf dem leeren Formular, ohne dass
Benutzername/Passwort den Server je erreicht haetten - sah fuer den Admin
wie falsche Zugangsdaten aus, war aber der Redirect. POST-Requests an eine
bestehende `.php`-Datei werden deshalb ganz normal direkt ausgeliefert,
ohne jede Umleitung. Technische
Endpunkte, zu denen nie ein Mensch per Klick navigiert, sondern nur der
Python-Box-Client (`api.php`, `frame.php`), JS-Fetch-Aufrufe
(`gallery_photo.php`, `upload_photo.php`, `booking_availability.php`,
`layout_preview.php`) oder der Stripe-Webhook (`stripe_webhook.php`) sind
davon bewusst ausgenommen, damit sich an ihren URLs nichts aendert. `/admin`
(ohne Slash) wird zunaechst auf `/admin/` umgeleitet (damit relative Links
im Panel korrekt dagegen aufgeloest werden) und zeigt dann - genau wie jede
andere Admin-Unterseite auch clean erreichbar ist (`/admin/bookings`,
`/admin/login`, ...) - `admin/dashboard.php`; ohne Login greift dort wie
gewohnt `require_login()` und leitet auf `/admin/login` weiter. Die interne
Weiterleitungsregel braucht in `.htaccess` das `END`-Flag statt `L` - in
Apaches Pro-Verzeichnis-Kontext (`.htaccess`) startet `L` die Regelpruefung
sonst von vorn mit der neuen URL und wuerde dadurch sofort wieder die
.php-zu-clean-Umleitungsregel treffen (Endlosschleife). Interne relative
Links/Formulare im Code (`href="coupons.php"`, `header('Location:
bookings.php')` usw.) muessen dafuer **nicht** einzeln angepasst werden -
sie werden vom Browser gegen die aktuelle (bereits saubere) URL aufgeloest
und laufen transparent durch dieselben beiden Regeln; nur die absoluten,
sitebreiten Links (Navigation/Footer in `_site_header.php`/`_site_footer.php`,
sowie alle von PHP aus der Konfiguration zusammengesetzten URLs wie die
Stripe-Erfolgs-/Abbruch-Links, die Mail-Links zu Konto/Buchung/Galerie in
`mailer.php`/`functions.php`) wurden direkt auf die saubere Form umgestellt.

Panel (`backend/public/admin/`, Login-geschützt) zum Anlegen von Layouts
(Rahmen-PNG, Leinwandgröße, Slot-Koordinaten per Hand) und Zuordnung zu
Boxen. Jede Box bekommt beim Anlegen automatisch das Standard-Layout
(4er-Collage), zusätzliche Formate werden pro Box angehakt (Aufpreis wird
im Panel angezeigt).
- `api.php?box=<box_key>` mit Header `X-API-Key` → Konfigurations-JSON
  (Layouts inkl. Slot-Koordinaten, `admin_pin`, sowie `booking`/`extras` der
  naechsten bestaetigten Buchung dieser Box, falls vorhanden - fuer den
  Willkommens-Screen und Extra-Verhalten auf der Box). Optional
  `?since=<config_version>` für einen günstigen Preflight-Check (`304`
  wenn unverändert).
- `frame.php?file=<name>.png` mit Header `X-API-Key` → Rahmen-Download,
  nur wenn die Box das Layout mit dieser Datei zugeordnet hat.
- Jede Änderung an einer Box-Layout-Zuordnung oder an einem Layout selbst
  erhöht `config_version` der betroffenen Box(en).
- DB-Zugangsdaten in `backend/includes/config.php` (nicht im Repo, siehe
  `config.php.example`), analog zu `box.ini` auf der Box.
- Admin-Panel im Sidebar-Layout (Übersicht/Buchungen/Boxen/Layouts), eigenes
  Design-System in `admin/assets/style.css` (einzige Farbdatei fürs gesamte
  Panel - anders als die bunte öffentliche Webseite mit `assets/site.css`),
  bewusst mehrfach ueberarbeitet (zunaechst "nuechtern-professionell" mit
  einem Blauton, dann stark an Shopifys helle Admin-Oberflaeche angelehnt,
  aktuell eine **dunkle Sidebar mit indigo-violetter Markenfarbe** -
  Geschichte bewusst nicht im Detail nachgefuehrt, da sich das Design per
  Nutzerwunsch weiterhin aendern kann; massgeblich ist immer der
  tatsaechliche Stand von `admin/assets/style.css`). Aktuelle Eckpunkte:
  - **Dunkle Sidebar** (`--dark`, `#15151f`) mit **gruppierter Navigation**:
    `admin/_header.php` teilt die Sidebar-Punkte in benannte Abschnitte
    (`.sidebar-group-label`, z.B. "Verkauf", "Finanzen", "Box & Logistik",
    "Katalog", "Marketing", "System") statt einer einzigen langen, flachen Liste -
    sollte sich die Zahl der Admin-Seiten weiter erhoehen, verschlechtert
    sich die Uebersichtlichkeit dadurch nicht linear mit jeder neuen Seite.
    Jeder Punkt hat ein **Icon** (`nav_icon()` in `admin/_header.php` -
    schlichte, selbst gezeichnete Strich-Icons im Outline-Stil, inline
    `<svg>` im PHP statt externer Icon-Bibliothek/Icon-Font, analog zur
    Begruendung bei den Unicode-Emoji-Stickern im Online-Designer: kein
    Asset-/Lizenzthema). Aktive Eintraege bekommen eine volle, satte
    Hintergrund-Pille in der Markenfarbe (`--accent`) statt eines
    Akzent-Balkens oder einer blassen Soft-Variante.
  - **Topbar** (`.topbar` in `admin/_header.php`, direkt um die bisherige
    `<h1>` herum) zeigt Seitentitel und eine **globale Suche**
    (`.topbar-search`) nebeneinander statt die Ueberschrift allein - auf
    jeder Admin-Seite verfuegbar, nicht nur auf einer eigenen Suchseite.
  - **`admin/search.php`**: globale Volltextsuche ueber Kunden
    (`customer_number`/`name`/`email`/`phone`) UND Buchungen
    (`customer_name`/`customer_email`/`customer_phone`) gleichzeitig, als
    zwei getrennte Ergebnislisten auf einer Seite (je bis zu 25 Treffer,
    neueste zuerst) - die Topbar-Suche jeder Seite sendet dorthin. Bewusst
    zwei separate `LIKE`-Abfragen statt einer `UNION`, da Kunden und
    Buchungen unterschiedliche Spalten/Linkziele haben.
  - Primaere Aktions-Buttons, Filter-Tabs und aktive Sidebar-Punkte nutzen
    durchgaengig dieselbe Markenfarbe (`--accent`) mit weissem Text -
    anders als die vorherige Shopify-Phase, die bewusst zwischen
    schwarzen Haupt-Buttons und einer separaten Gruen-Markenfarbe trennte.
  - Badges/Status-Pillen (`.badge`, `.status-pill`, `.nav-badge`) sind
    **voll abgerundet** (`border-radius: 999px`), Eckenradien bei Panels/
    Karten/Buttons/Eingabefeldern durchgaengig 8-14px.
  - Schriftfamilie ist der generische Systemfont-Stack `-apple-system,
    BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif`
    (kein lizenzpflichtiger Webfont-Import noetig).
  - Gilt fuer das gesamte Panel (jede Seite bindet dieselbe `style.css`
    ein), nicht nur fuer `dashboard.php`; auch `login.php` zieht
    automatisch dieselbe Palette.
  - `h1`, Tabellen-Spaltenkoepfe (`th`) sowie die kleinen
    Kachel-Beschriftungen (`.card-label`, `.stat-card-label`) tragen
    dezente `letter-spacing`-Werte, `th` sowie diese beiden Label-Klassen
    zusaetzlich `text-transform: uppercase`. Der Login-Knopf (`login.php`)
    ist bewusst `width: 100%` (vorher inline-breit und dadurch optisch
    "verloren" neben den volle-Breite-Eingabefeldern), dazu eine kurze
    Unterzeile "Anmeldung für Mitarbeiter" unter der Panel-Ueberschrift.

  **Bei einer erneuten Design-Aenderung**: Farben/Formensprache sitzen
  zentral in den `:root`-Variablen von `admin/assets/style.css` (einmal
  anpassen wirkt ueberall) - bei einem neuen Farbschema immer den
  Text-auf-Hintergrund-Kontrast neu pruefen (mind. 4,5:1 fuer normale,
  3:1 fuer grosse/fette Textgroesse ab 18,66px), nicht nur auf
  Markenkonsistenz achten (siehe Konventionen unten, dort schon einmal
  als Lektion aus einem zu hellen Farbverlauf auf der oeffentlichen Seite
  dokumentiert - gilt hier genauso).
- Aktions-Buttons einer Tabellenzeile (`bookings.php`, `coupons.php`,
  `extras.php`, `layouts.php`) stehen in einem `<div class="actions-row">`
  *innerhalb* der `<td class="actions">`, nicht direkt als `display: flex`
  auf der `<td>` selbst - `display: flex` auf einem Tabellenzellenelement
  bricht dessen Teilnahme am Tabellenlayout, wodurch der Inhalt sichtbar in
  die naechste Spalte ueberlappt (fiel v.a. bei `bookings.php` auf, wo eine
  Zeile bis zu drei Aktionen hat). Tabellen mit potenziell breitem Inhalt
  (`bookings.php`) stehen zusaetzlich in einem `<div class="table-responsive">`
  (`overflow-x: auto`), damit sie auf schmalen Bildschirmen horizontal
  scrollen statt das Seitenlayout zu sprengen.
- **`label.checkbox` (`site.css`) ist `display: flex`** - der Beschriftungstext
  **muss** deshalb in einem einzigen `<span>` stehen, sobald er einen Link
  oder sonst ein Element enthaelt (z.B. die AGB-Checkbox in `buchen.php`
  Schritt 5, "Ich habe die `<a>`AGB`</a>` und die `<a>`Datenschutzerklaerung`</a>`
  gelesen..."). Ohne diesen Span wird jeder Text-/Link-Abschnitt zu einem
  eigenen Flex-Item nebeneinander statt normal als Fliesstext zu umbrechen -
  sichtbares Symptom war eine auf zwei ueberlappende Zeilen "zusammen-
  gequetschte" Beschriftung mit scheinbar fehlenden Leerzeichen zwischen
  Wort und Link. Reiner Text ohne eingebettete Elemente (die ueberwiegende
  Mehrheit der Checkbox-Labels im Projekt) ist davon nicht betroffen, da er
  ohnehin nur ein einziges (anonymes) Flex-Item ergibt.
- Logo: `backend/public/assets/logo-icon.png` (Kamera-Icon, aus dem
  offiziellen Snapolino-Logo freigestellt, transparenter Hintergrund),
  dazu `favicon.ico`/`apple-touch-icon.png` im selben Ordner - eingebunden
  in `_site_header.php` (oeffentliche Seiten), `admin/_header.php`
  (Sidebar) und `admin/login.php`, jeweils per `asset_url()` mit
  Cache-Busting.
- Alle Transaktionsmails (`includes/mailer.php`, PHPMailer/SMTP) sind
  HTML mit `AltBody`-Fallback fuer Clients ohne HTML-Anzeige: zentrierte
  Karte (tabellenbasiert statt CSS `margin:auto`, damit es auch in Outlook
  Desktop - rendert HTML-Mails mit der Word-Engine - zuverlaessig
  zentriert bleibt), Logo oben per `addEmbeddedImage()`/`cid:` direkt in
  die Mail eingebettet statt extern verlinkt (funktioniert unabhaengig von
  Bilderblockierung, wirkt nicht wie eine nachladende externe Ressource).
  Gemeinsame Bausteine `render_email_html()`/`email_p()`/`email_button()`/
  `email_muted()`/`email_signoff()`, jede `send_*_email()`-Funktion baut
  daraus ihren HTML-Body und behaelt parallel eine reine Textversion fuer
  `AltBody`. `font-family: 'Segoe UI', Arial, sans-serif` steht dabei nicht
  nur einmal am `<body>`-Tag, sondern bewusst zusaetzlich an jedem einzelnen
  Element (jede `<table>`/`<td>`-Ebene in `render_email_html()`, sowie direkt
  in `email_p()`/`email_muted()`/`email_button()`) - manche E-Mail-Clients
  (allen voran wieder Outlook Desktop mit seiner Word-Engine) vererben CSS
  vom `<body>` nicht zuverlaessig in verschachtelte Tabellenzellen. Die zwei
  `font-family:monospace;`-Stellen fuer angezeigte Zahlencodes/PINs in
  Mails bleiben bewusst Monospace (Lesbarkeit von Ziffern), nicht Sans-Serif.
  Ein "Profilbild" neben der Absenderadresse (z.B. in Gmail)
  ist keine Sache des Mailinhalts, sondern des Postfachs/der Domain -
  siehe Offene Punkte.

## Pakete
Ersetzen seit Migration `0035_packages.sql` den frueheren einzigen globalen
Basispreis (`settings.base_price_cents`/`base_price_label`) fuer **neue**
Buchungen: der Kunde waehlt in Schritt 2 des Buchungsassistenten genau
**ein** Paket (`packages`-Tabelle, `bookings.package_id`), das den
Gesamtpreis bestimmt - zusaetzliche Extras (siehe "Extras" oben) bleiben
daneben weiterhin einzeln dazubuchbar, nur eben nicht mehr der Basispreis
selbst. Im Panel unter **Pakete** (`admin/packages.php`/`package_form.php`,
eigener Sidebar-Punkt im Katalog-Bereich, Icon `layers`) legt der Admin sie
frei an/bearbeitet sie: Name, Beschreibung, Preis, **Packliste**
(`supplies_note`, reiner Freitext wie "1x Fotopapier (108 Blatt) + 1x
Farbband" - rein informativ fuers Einpacken vor dem Versand, keine
Lagerbestandsverwaltung), Sortierreihenfolge, aktiv/inaktiv, sowie eine
Checkliste **welche bestehenden Extras in diesem Paket kostenlos
enthalten sind** (`package_extras`-Zuordnungstabelle, analog zu
`promotion_extras` bei den Rabattaktionen - es gibt bewusst **kein**
eigenes Paket-Feature-Flag wie `includes_gallery`, sondern das bestehende
Extras-System wird einfach kostenlos mitgebunden, das deckt sowohl
"Online-Galerie inklusive" als auch "bis zu 3 Extra-Ausdrucke inklusive"
identisch ab).

Mitgelieferter Standard-Vorschlag (frei im Panel anpassbar, auch in Name/
Preis/Inhalt): **Basic** (nur Sofortdruck der Collage, kein Extra
inklusive), **Premium** (zusaetzlich Online-Galerie inklusive) und
**Deluxe** (zusaetzlich auch "Einzelne Bilder drucken" inklusive, Gaeste
duerfen ihr Foto also noch bis zu `MAX_INDIVIDUAL_PRINT_COPIES` mal extra
ausdrucken lassen - es gibt dafuer **kein** gesondertes "unbegrenzt
drucken", die Grenze bleibt dieselbe feste Konstante wie bisher). Je hoeher
das Paket, desto mehr Papier/Farbband wird laut Packliste mitgeschickt.

- **Bestehende Buchungen bleiben unberuehrt**: `bookings.package_id` ist
  `NULL`able, jede Preis-/Anzeigefunktion (`calc_booking_total()`,
  `calc_booking_pricing()`, `booking_invoice_items()`, die Preisteaser auf
  `index.php`/`faq.php`) faellt ohne Paket automatisch auf den alten
  globalen Basispreis zurueck (`base_price_cents()`/`base_price_label()`) -
  keine rueckwirkende Neuberechnung/Migration alter Buchungen noetig.
  `index.php`/`faq.php` zeigen als "ab"-Preis inzwischen den guenstigsten
  **aktiven** Paketpreis (`cheapest_active_package()`) statt des alten
  Basispreises, fallen aber ebenso auf den alten Wert zurueck, falls aus
  irgendeinem Grund kein aktives Paket existiert.
- **`effective_booking_extras(int $bookingId): array`** (`includes/
  functions.php`) ist die gemeinsame Quelle fuer "welche Extras gelten fuer
  diese Buchung" - mischt tatsaechlich gekaufte `booking_extras`-Zeilen mit
  den ueber das Paket kostenlos inkludierten (`package_included_extra_ids()`,
  Flag `included_free`). Genutzt von `api.php` (liefert der Box damit auch
  nur-im-Paket-inkludierte Extras im `extras`-Feld mit, nicht nur
  tatsaechlich gekaufte) sowie als Vorbild fuer die Buchungsassistent-
  Anzeige in Schritt 4/5.
- **Schritt 4 (Extras, `buchen.php`)**: ein ueber das Paket kostenloses
  Extra erscheint weiterhin in der Liste (Transparenz, der Kunde soll
  sehen was er schon hat), aber als deaktivierte, bereits angehaeklete
  Karte ohne Namens-`name`-Attribut am Eingabefeld (`.extra-row-included`,
  Badge "Im Paket inklusive" statt Preis) - ohne `name` wird das Feld vom
  Browser gar nicht erst mitgesendet, es entsteht also bewusst **keine**
  `booking_extras`-Zeile dafuer (dieselbe inklusive-aber-nie-gekauft-Logik
  wie beim Admin-Pfad in `booking_new.php`). `effective_booking_extras()`
  sorgt trotzdem dafuer, dass es ueberall sonst (Box, Rechnung) als
  inkludiert gilt. Die Live-Preisberechnung per JS (`recalc()`) ignoriert
  Zeilen mit `data-included="1"` komplett.
- **Schritt 5 (Zusammenfassung)**: die Preisuebersicht zeigt den
  Paketnamen+-preis als erste Zeile statt des alten Basispreis-Labels; ein
  tatsaechlich gekauftes UND zufaellig paketinkludiertes Extra (kommt z.B.
  vor, wenn ein Admin es nachtraeglich in `booking_extras` eintraegt) wird
  mit 0 EUR und dem Zusatz "(im Paket inklusive)" angezeigt statt doppelt
  zu berechnen.
- **`booking_invoice_items()`** (Stripe-Rechnung/Checkout) folgt derselben
  Logik: Paket als erste Position statt Basispreis-Label, ein gekauftes aber
  paketinkludiertes Extra als eigene Position mit 0 EUR und demselben
  "(im Paket inklusive)"-Zusatz - fuer Transparenz auf der tatsaechlichen
  Stripe-Rechnung, auch wenn es nichts kostet.
- **Admin-Buchungsanlage/-bearbeitung** (`admin/booking_new.php`,
  `admin/booking_detail.php`): beide verlangen jetzt ein Pflichtfeld
  "Paket" (Dropdown aus `fetch_active_packages()`) genau wie Layouts/
  Extras, `calc_booking_pricing()` erhaelt die Paket-ID als zusaetzliches
  Argument. Eine Aenderung des Pakets einer bereits **bestaetigten**
  Buchung laeuft ueber denselben bestehenden Mechanismus wie eine
  Layout-/Extra-Aenderung (sofort bei "kostenlos uebernehmen", sonst erst
  nach Zahlungseingang ueber `pending_changes_json`/
  `mark_addon_charge_paid()`, siehe Buchungssystem unten) - `package_id`
  wird dafuer an allen betroffenen Stellen (Pending-Array, JSON, finale
  `UPDATE`) mitgefuehrt.
- Preis-Eingabefeld (`price_euro`) im Paket-Formular folgt derselben
  Konvention wie bei Extras/Rabattaktionen: `is_numeric()`-Pruefung
  verlangt einen Punkt als Dezimaltrennzeichen (`269.00`), auch wenn das
  Platzhalter-Beispiel ein Komma zeigt - vorbestehende, nicht durch Pakete
  verursachte Inkonsistenz in mehreren Admin-Formularen, hier nicht extra
  behoben (ausserhalb des Aufgabenumfangs).
- **Paket-Karten-Markierung (`buchen.php` Schritt 2) braucht zusaetzlich
  JS, nicht nur CSS `:has()`.** `.package-card:has(input:checked)` allein
  markiert beim Umschalten zwischen Paketen zuverlaessig nur in manchen
  Browser-Engines die neu gewaehlte Karte UND loest gleichzeitig die alte -
  in anderen (per Playwright/Chromium-Test reproduziert) bleibt die vorher
  gewaehlte Karte optisch markiert, weil das implizite Abwaehlen der
  anderen Radios in derselben Gruppe keine zuverlaessige Style-Neuberechnung
  fuer `:has()` ausloest. Ein kleines Inline-`<script>` haelt deshalb
  zusaetzlich eine `.selected`-Klasse per `change`-Listener synchron
  (`site.css` hat dieselbe Hervorhebung dafuer doppelt unter
  `:has(input:checked), .selected` definiert) - die CSS-Loesung bleibt als
  Fallback bestehen, ist aber nicht mehr die einzige Quelle der Wahrheit.

## Buchungssystem
Kunden buchen öffentlich unter `/buchen.php`, ein 5-Schritte-Assistent
(Datum → Kontaktdaten → Design → Extras → Zusammenfassung, siehe
`backend/README.md`). Es gibt keine unverbindliche Zwischenstufe mehr -
bereits Schritt 2 (Name/E-Mail) legt die Buchung direkt mit Status
`angefragt` an, da aktuell nur eine Box existiert und sich eine
automatisch verfallende Reservierung (frueher `RESERVATION_HOLD_DAYS`
Tage, Status `reserviert`) dafuer nicht lohnt. Der Kalender blockiert auf
`angefragt`/`bestätigt`, inkl. `BOOKING_BUFFER_DAYS` Tage Puffer vor/nach
dem Event für Versand - eine abgebrochene Anfrage bleibt also bis zum
manuellen Ablehnen/Stornieren im Panel blockiert (kein Cronjob). Zusaetzlich
muss ein Wunschtermin mindestens `booking_min_lead_days()` Tage in der
Zukunft liegen (Einstellung `booking_min_lead_days`, Panel unter
Einstellungen, Standard 3) - unabhaengig davon, ob der Tag sonst frei waere.
Der JS-Kalender in Schritt 1 markiert zu kurzfristige Tage genauso als
`cal-disabled` wie bereits vergangene (per `MIN_BOOKING_LEAD_DAYS`,
inline aus `booking_min_lead_days()` gerendert), `buchen.php` Schritt 2
prueft es serverseitig zusaetzlich nochmal (`booking_min_lead_date()` in
`functions.php`), damit ein manuell abgeschicktes POST die Sperre nicht
umgehen kann.

**Buchung direkt im Panel anlegen** (`admin/booking_new.php`, Knopf
"+ Neue Buchung" auf `admin/bookings.php`) - fuer telefonische/persoenliche
Anfragen, unabhaengig vom oeffentlichen Buchungsassistenten und bewusst
**ohne** dessen Mindestvorlauf (`booking_min_lead_days()`) - der Admin kennt
den Kontext und soll hier nicht ausgebremst werden (liegt das Datum bereits
auf einer anderen aktiven Buchung, wird das vor dem Anlegen nur als Hinweis
angezeigt, nicht blockiert). Zweistufig wie die nachtraegliche Bearbeitung
in `booking_detail.php`: erst Kontaktdaten/Eventdatum/Layouts/Extras/
Gutscheincode eingeben, `calc_booking_pricing()` berechnet den Gesamtpreis
fuer eine Zusammenfassung, und **erst dann** entscheidet der Admin per
Knopf, wie die Buchung tatsaechlich angelegt wird:
- **"Zahlungslink per Mail senden"**: Buchung wird mit Status `angefragt`
  angelegt (wie eine oeffentliche Anfrage), dieselbe
  `create_stripe_checkout_session()`-Mechanik wie im Buchungsassistenten
  Schritt 5 erzeugt einen Checkout-Link, der per Mail
  (`send_booking_payment_link_email()`) verschickt wird -
  `stripe_webhook.php` bestaetigt die Buchung anhand derselben
  `booking_id`-Metadata ganz normal, kein Sonderfall noetig. Schlaegt die
  Stripe-Session fehl (z.B. fehlende Konfiguration), bleibt die Buchung
  trotzdem bestehen (nur `angefragt`) - der Admin bekommt einen Hinweis
  statt dass die ganze Eingabe verloren geht.
- **"Kostenlos bestaetigen"**: ruft direkt `assign_box_and_confirm()` auf
  (dieselbe Funktion, die sonst nach Zahlungseingang laeuft) - Buchung wird
  sofort `bestaetigt` und (bei genau einer Box) automatisch zugeordnet,
  `total_price_cents` wird dabei bewusst auf 0 gesetzt (kein Gutschein-/
  Stammkunden-/Aktionsrabatt eingefroren) statt des eigentlich berechneten
  Preises - die Buchung war ja tatsaechlich kostenlos, nicht nur rabattiert.
  `send_admin_confirmed_booking_email()` informiert den Kunden (inkl.
  Design-PIN), ohne faelschlich von einer Zahlung zu sprechen.

Im Panel unter **Buchungen** ablehnen/stornieren. Eine Box zuordnen (und
damit gleichzeitig bestätigen) passiert unter **Boxen** per Drag & Drop:
Buchungskarte auf eine Box-Karte ziehen (`assign_box.php` ruft dieselbe
`assign_box_and_confirm()` auf, die auch nach Zahlungseingang automatisch
läuft) - ersetzt dabei `box_layouts` dieser Box komplett durch die vom
Kunden gewuenschten Layouts dieser Buchung (erst `DELETE FROM box_layouts
WHERE box_id = ?`, dann neu einfuegen - nicht additiv) und erhöht
`config_version`. Ohne das vorherige Loeschen blieben Zusatzformate einer
frueher zugeordneten Buchung dauerhaft auf der Box sichtbar, auch nach
"Zuordnung aufheben" und Neuzuordnung an eine andere Buchung, da
"Zuordnung aufheben" selbst `box_layouts` nicht anfasst (nur `box_id` auf
`NULL`). `sync_booking_to_box()` (Admin-Bearbeitung, siehe unten) macht es
aus demselben Grund identisch. Aktuell fest auf eine Box ausgelegt (kein
Verfügbarkeits-Overbooking-Schutz über mehrere Boxen). Über "Zuordnung
aufheben" auf der Box-Karte lässt sich die Zuordnung wieder entfernen
(`box_id` auf `NULL`, Status bleibt `bestätigt`, `config_version` wird
ebenfalls erhöht) - die Buchung erscheint danach wieder unter "Buchungen
ohne Box".

**Eine Box gehoert immer nur genau einer Buchung** - `assign_box_and_confirm()`
setzt deshalb vor der eigentlichen Zuordnung per `UPDATE bookings SET box_id
= NULL WHERE box_id = ? AND id != ?` jede andere Buchung zurueck, die
bisher auf dieselbe Box zeigte. Ohne das blieb eine Box per Drag & Drop
direkt einer neuen Buchung zuweisbar, OHNE vorher "Zuordnung aufheben" bei
der alten anzuklicken - dann zeigten zwei `bestaetigt`-Buchungen gleichzeitig
auf dieselbe Box. `api.php` waehlt die "aktuelle" Buchung einer Box ueber
`WHERE box_id = ? AND status = 'bestaetigt' AND event_date >= CURDATE()
ORDER BY event_date ASC LIMIT 1` - lag das Eventdatum der alten Buchung vor
dem der neuen, lieferte die Box der Kundschaft am Event-Tag faelschlich
weiterhin die Begruessung/Extras der laengst ueberholten alten Buchung
("eine alte Buchung, die nicht mehr existiert", so wie vom Kunden
beschrieben), statt der tatsaechlich aktuell zugewiesenen.

Jede Buchung bekommt bei der Erstellung (Schritt 2) automatisch eine
**Design-PIN** (`bookings.customer_pin`, 4-stellig, `generate_customer_pin()`
in `functions.php` - anders als `boxes.admin_pin` je Buchung statt je Box,
keine Eindeutigkeitspruefung noetig, da keine Login-Zugangsdaten). Sie
schuetzt auf der Box selbst den Bereich "Eigene Designs verwalten" (siehe
Ablauf/BEREIT-Seite oben) und wird direkt bei der Buchung per Mail an den
Kunden verschickt: bei einer sofort per Stripe bezahlten Buchung in
`send_booking_confirmation_email()`, bei einer nur angefragten
("nur ein schriftliches Angebot") in der eigens dafuer neu hinzugefuegten
`send_booking_request_email()` (`mailer.php`) - ohne diese zweite Mail
haette eine Angebots-Buchung sonst ueberhaupt keine Mail zum Zeitpunkt der
Buchung bekommen (die einzige Bestaetigungsmail im System haengt sonst am
Zahlungs-Webhook), die PIN muss aber unabhaengig vom Zahlweg sofort beim
Kunden ankommen. `api.php` liefert `customer_pin` zusaetzlich im
`booking`-Objekt an die Box mit, im Admin-Panel steht sie in
`booking_detail.php` neben der E-Mail-Adresse.

Eine bereits **bestätigte** Buchung bleibt fuer den Kunden nur noch bis
`design_edit_deadline_days()` Tage (Einstellung `design_edit_deadline_days`,
Panel unter Einstellungen, Standard 7) **vor dem Eventdatum** selbst
aenderbar (`booking_customer_editable()` in `includes/customer_auth.php`) -
danach nicht mehr, ausser ein Admin hat die Bearbeitung fuer diese eine
Buchung ausdruecklich wieder freigeschaltet (`edit_unlocked_by_admin`, siehe
Kundenkonten unten - diese Freischaltung umgeht die Frist vollstaendig,
unabhaengig davon wie kurz vor dem Event das Event bereits liegt). Eine noch
nicht bestaetigte Anfrage (`angefragt`) bleibt davon unberuehrt, immer
aenderbar. Vorher war eine bestaetigte Buchung ausschliesslich per
Admin-Freischaltung aenderbar - die Frist ist die neue Standard-Regel dafuer,
ersetzt aber nicht die Freischaltung fuer Ausnahmefaelle.

Die Buchungsliste (`admin/bookings.php`) zeigt neben dem Eventdatum
zusaetzlich das spaeteste **Versanddatum** (`booking_ship_date()` in
`functions.php`, rein rechnerisch aus Eventdatum minus `BOOKING_BUFFER_DAYS`
- keine eigene DB-Spalte), jeweils mit Wochentag. Eine Zeile wird optisch
hervorgehoben (`.row-urgent`), wenn die Buchung bestaetigt ist, das Event
noch bevorsteht und der Versand innerhalb der naechsten 3 Tage faellig ist
- Badge "bald versenden" daneben. Bei abgelehnten/stornierten Buchungen
entfaellt die Versand-Spalte (kein Versand mehr relevant). Die
Status-Filter-Tabs zeigen zusaetzlich die Anzahl je Status. Der Kundenname
ist direkt zur Detailseite verlinkt (wie auf `dashboard.php`).

**Laengst abgeschlossene vergangene Buchungen werden standardmaessig
ausgeblendet**, damit die Liste nicht endlos mit Altlasten zuwaechst - eine
Buchung gilt dafuer nur dann als "abgeschlossen", wenn ihr Eventdatum in
der Vergangenheit liegt UND zusaetzlich entweder `abgelehnt`/`storniert`
ist oder `bestaetigt` mit bereits zurueckgegebener Box (`box_id IS NULL`,
siehe "Zuordnung aufheben" unter Boxen). Eine vergangene, nie entschiedene
Anfrage (`angefragt`) oder eine vergangene bestaetigte Buchung, deren Box
noch nicht zurueckgegeben wurde, bleiben also sichtbar - da ist noch etwas
zu tun. Ein Link **"Vergangene anzeigen (N)"** (nur sichtbar, wenn
tatsaechlich etwas ausgeblendet ist) schaltet die Filterung testierweise
ab (`?vergangene=1`, bleibt beim Wechsel der Status-Tabs erhalten) - die
Daten werden dadurch nie geloescht, nur auf Wunsch eingeblendet. Die
Status-Tab-Zahlen zaehlen konsistent dazu nur das gerade Sichtbare (ohne
ausgeblendete vergangene Buchungen, solange "Vergangene anzeigen" nicht
aktiv ist). `bookings_export.php` (CSV-Export) ist davon bewusst
**nicht** betroffen - der Export ist fuer Buchhaltung/Archivierung
gedacht, da darf nichts stillschweigend fehlen.

Im Panel unter **Kalender** (`admin/calendar.php`) zeigt eine
Monats-Rasteransicht (Montag als Wochenstart, wie der Kalender in
`buchen.php`) auf einen Blick, was diesen Monat ansteht - Ergaenzung zur
Listenansicht in `bookings.php`, nicht deren Ersatz. Jeder Tag zeigt zwei
Arten von Eintraegen nebeneinander: **Events** (`bookings.event_date`, als
farbiger Chip je Status - angefragt/bestaetigt/abgelehnt/storniert in
denselben Farben wie die `status-pill`-Badges) und **Versand-Faelligkeiten**
(`booking_ship_date()`, nur fuer noch aktive Buchungen `angefragt`/
`bestaetigt` - abgelehnte/stornierte blockieren wie in `bookings.php` keinen
Versand mehr, siehe oben) als eigene, schmaler gestaltete Zeile mit
Akzentfarbe, da beide Termine sich stark unterscheiden koennen (ein Event am
Monatsende kann seine Versand-Faelligkeit noch im aktuellen Raster zeigen,
auch wenn das Event selbst schon im naechsten Monat liegt - die Abfrage laedt
dafuer bewusst bis zu `BOOKING_BUFFER_DAYS` Tage ueber das sichtbare
Monatsraster hinaus). Navigation per `?month=YYYY-MM`-Parameter (Vormonat/
Heute/naechster Monat), Tage ausserhalb des aktuellen Monats werden dezent
abgesetzt (heller Hintergrund, duennere Schrift), der heutige Tag farblich
hervorgehoben. Jeder Eintrag verlinkt direkt zu `booking_detail.php`.

`admin/booking_detail.php` zeigt zusaetzlich dieselbe Versanddatum-Zeile
sowie einen eigenen Bereich **"Weitere Buchungen dieser E-Mail-Adresse"**
(alle anderen Buchungen derselben `customer_email`, mit bereits bezahlter
Gesamtsumme als kurze Zusammenfassung) - blendet komplett weg, wenn es
keine weiteren gibt, gibt dem Admin aber sonst auf einen Blick Kontext zu
Stammkunden, ohne extra in der Buchungsliste danach suchen zu muessen.

Design-Schritt: fertige Vorlage aus der Galerie (nach Kategorie
filterbar, inkl. Formate mit 1/2/3 statt 4 Fotos, bis zu 3 Zusatzformate
gleichzeitig ankreuzbar - clientseitig deaktiviert das JS weitere
Checkboxen, serverseitig kappt `buchen.php` zusaetzlich auf 3). **Alle
Layouts sind kostenlos** - die 1-Bild- und 2-Bilder-Formate hatten bis
Migration `0028_free_layouts_and_plain_format_presets.sql` noch einen
Aufpreis (`layouts.surcharge_cents`), der ist seitdem auf 0 zurueckgesetzt
und im Admin-Formular (`layout_form.php`) laesst sich kein Aufpreis mehr
eintragen - will der Admin fuer etwas einen Aufpreis verlangen, gehoert das
stattdessen als **Extra** angelegt (siehe "Extras" oben/unten). Die Spalte
`surcharge_cents` existiert in der DB weiterhin (Pricing-Code behandelt sie
generisch als "immer 0"), nur die Moeglichkeit sie zu setzen wurde entfernt.
Online-Designer
(Canvas-Editor für Farbe/Muster, dazu beliebig viele frei platzierbare
Text-, Sticker- und Bild-Elemente sowie Freihand-Striche mit dem Stift -
alles per Maus im Bild platzier-/verschiebbar; auch um eine Vorlage per
"Anpassen" umzugestalten) in `buchen.php` Schritt 3 bietet:
- **Fotoflächen**: nicht mehr nur verschieb-/größenveränderbar, sondern
  auch frei hinzufügbar/entfernbar ("+ Fotofläche", Liste mit
  Entfernen-Knopf je Fläche in `designer-slots-list`, serverseitig
  unbegrenzt - `validate_custom_slots()` in `functions.php` kennt keine
  feste Anzahl) - die Anzahl der Fotos richtet sich direkt danach, statt
  nur ueber die Wahl eines vorgefertigten Basis-Layouts (1/2/3/4 Bilder)
  gesteuert werden zu koennen.
- **Sticker**: grosse, nach Themen kategorisierte Bibliothek
  (`STICKER_CATEGORIES`, ~200 Unicode-Emoji in sieben Kategorien mit
  eigener Tab-Navigation `.sticker-cat-tab` statt der Design-Kategorie-
  Tabs) statt vorher 23 einzelner Emoji in einer flachen Liste. Bewusst
  Unicode-Emoji statt externer Bild-Icons - kein Asset-/Lizenz-Thema,
  skaliert verlustfrei wie Text und funktioniert identisch in Vorschau-
  und Export-Canvas.
- **Eigene Bilder**: "+ Bild" liest eine Datei per `FileReader` ein (max.
  8 MB, nur clientseitig geprueft) und fuegt sie als frei verschieb-/
  skalierbares Element hinzu (Ecken-Ziehpunkt haelt dabei bewusst das
  Seitenverhaeltnis, damit ein Foto nicht gestaucht wirkt). Braucht keinen
  eigenen Server-Endpunkt, da alle Elemente (Text/Sticker/Bild/Striche)
  beim Speichern gemeinsam in das eine finale PNG gerastert werden, das
  wie bisher per `custom_design_data` gepostet wird.
- **Stift**: Freihand-Zeichnen per Maus (`strokes[]`, Punktlisten statt in
  die Vorschau gebrannt, damit sie bei Export in voller Aufloesung scharf
  bleiben), Farbe/Staerke waehlbar, letzten Strich oder alle loeschen.
  Solange der Zeichenmodus aktiv ist, sind Verschieben/Groesse-Aendern von
  Elementen/Fotoflaechen bewusst deaktiviert (ein Mausklick wuerde sonst
  nicht eindeutig sein) - eigener Umschalt-Knopf dafuer.

Der Canvas-Editor selbst ist rein Maus-/Touch-gesteuert (kein
Tastatur-Aequivalent fuer Verschieben/Skalieren/Zeichnen - ein
grundsaetzlich schwer loesbares Problem bei einem Freihand-Editor). Ein
kurzer Hinweistext direkt darueber ("Ohne Maus oder mit Screenreader? Waehle
stattdessen oben eine fertige Vorlage...") macht den barrierefreien
Alternativweg (fertige Vorlage ohne Editor) sichtbar, statt den Editor
kommentarlos unbedienbar zu lassen.

oder
eigenes PNG mit transparenten Fotoflächen hochladen (Server erkennt die
Flächen automatisch per Connected-Component-Analyse). Beide Wege legen
bei einer Aenderung ein `is_custom=1`-Layout an, das nur dieser einen
Buchung zugeordnet ist und weder in der öffentlichen Galerie noch im
allgemeinen Panel bei anderen Kunden auftaucht - ein vorheriges eigenes
Design derselben Buchung wird dabei ersetzt statt angehaeuft
(`save_custom_layout_for_booking()`/`delete_custom_layouts_for_booking()`).
Online-Designer und Upload verlangen dafuer je ein Pflichtfeld "Name für
dein Design" (max. 60 Zeichen, HTML5 `required` sowie serverseitige
Pruefung in `buchen.php`) statt eines generischen Namens wie "Eigenes
Design (Upload)" - der von der Kundschaft selbst vergebene Name erscheint
so auch auf der BEREIT-Seite der Box wieder. Admin legt neue
Layout-Vorlagen (auch mit anderer Fotoanzahl) im Panel per Drag-Editor an
(`layout_form.php`) statt Pixel-Koordinaten von Hand einzutippen.

Die 22 mitgelieferten Preset-Rahmen (`storage/frames/preset_*.png`, die
meisten `_v2`, die drei Format-Rahmen inzwischen `_v3`, siehe unten) werden
per `backend/tools/generate_presets.py` (PIL, kein Laufzeit-Bestandteil)
erzeugt: vier unterschiedliche Foto-Anordnungen (`grid`/`hero`/`strip`/`stack`
in `ARRANGEMENTS`, je mit eigenem, ausserhalb aller Fotoflaechen liegendem
Beschriftungsband) statt eines einzigen geteilten 2x2-Rasters, dazu passend
zum Anlass Text (verschiedene Google-Fonts, siehe `tools/fonts/`) und
gezeichnete Icons (Herz, Stern, Schneeflocke, Ringe, Sonne, Blatt, Konfetti)
bei einem Teil der Designs. Die drei schlichten Format-Layouts (1/2/3 Bilder,
`arr` beginnend mit `format_`) haben bewusst **kein** `decorate` mehr (bis
Migration `0028_free_layouts_and_plain_format_presets.sql` hatten sie noch
ein Herz-Icon/"Snapolino"-Schriftzug bzw. eine Filmstreifen-Perforation,
siehe Git-Historie von `generate_presets.py`) - reiner Fotoanzahl-Zuschnitt
ohne eigenes Design soll auch wirklich ohne jede Verzierung aussehen. Jedes
Fotofeld wird als scharfkantiges Rechteck an die Slot-Koordinaten gesetzt
(`compose_collage()` in main.py, unveraendert) und danach von der Rahmen-PNG
mit einem abgerundeten, ausgeschnittenen Fenster ueberdeckt
(`punch_window()`) - die Rundung entsteht also rein durch den Rahmen,
main.py muss nichts davon wissen. Aendert sich ein Preset-Design, bekommt
die Datei ein neues Versions-Suffix statt den Namen wiederzuverwenden -
sonst wuerde eine bereits synchronisierte Box die neue Grafik nie
herunterladen, weil `cloudsync.py` eine lokal bereits vorhandene Datei
desselben Namens als aktuell ansieht, unabhaengig vom tatsaechlichen
Inhalt. Der Suffix ist dafuer kein globaler Codewert, sondern ein optionaler
`"suffix"`-Schluessel je Eintrag in `DESIGNS` (Default `_v2` in
`generate_all()`) - so lassen sich einzelne Designs (wie die drei
Format-Layouts, aktuell `_v3`) unabhaengig von den anderen 19 neu
versionieren, ohne deren unveraenderte `_v2`-Dateien unnoetig erneut zu
erzeugen/umzubenennen.

Schritt 5 (Zusammenfassung): zweispaltiges Layout, links strukturierte
Rechnungsadresse (Strasse/PLZ/Ort, optional Firma + USt-IdNr., Migration
0034) - waehrend der Eingabe schlaegt eine Autocomplete gegen den
oeffentlichen Adresssuchdienst Photon (komoot, OpenStreetMap-Daten, siehe
`datenschutz.php`) passende Adressen vor und fuellt PLZ/Ort automatisch
korrekt aus; rein optional, ohne Vorschlagsauswahl bleiben die drei Felder
normal von Hand ausfuellbar. Darunter eine **separate Lieferanschrift**
(`ship_to_different_address`/`shipping_street`/`shipping_zip`/
`shipping_city`) - ueblicher Checkout-Standard ("Lieferung an andere
Adresse"), relevant z.B. wenn die Box an den Veranstaltungsort statt an die
Rechnungsadresse der buchenden Firma gehen soll. Checkbox-Default ist
**nicht angehakt** (Lieferung = Rechnungsadresse, der weit ueberwiegende
Regelfall), erst beim Anhaken erscheint das zweite Adressfeld (mit
eigener, aus der ersten herausgeloester Photon-Autocomplete-Instanz -
`attachAddressAutocomplete()` statt verdoppeltem Code). `booking_address_lines()`/
`booking_shipping_address_lines()` (`includes/functions.php`) liefern
die jeweils zutreffenden Zeilen, auch fuer die Anzeige in
`admin/booking_detail.php` (zwei getrennte Zeilen "Rechnungsadresse"/
"Lieferanschrift", letztere zeigt "entspricht der Rechnungsadresse" ohne
Dopplung, wenn nicht abweichend gesetzt). Die eingegebene Firma/Adresse/
USt-IdNr. wird jetzt auch tatsaechlich an Stripe weitergereicht
(`create_or_update_stripe_customer()` in `includes/stripe.php` legt vor
der Checkout-Session einen Stripe-Customer mit Name/Adresse/Telefon an,
`customer` statt nur `customer_email` in der Session - die USt-IdNr. landet
als sichtbares `custom_field` auf der Rechnung, bewusst **kein** formales
Stripe-Tax-ID-Objekt, da das einen laenderspezifischen Typ-Code braucht und
bei falschem Format sonst die ganze Checkout-Session scheitern liesse).
Schlaegt die Customer-Anlage fehl, faellt die Funktion auf das bisherige
`customer_email` zurueck - eine Buchung darf nie an einem Stripe-Problem
bei dieser Zusatzinfo scheitern. Rechts eine sticky Buchungsuebersicht mit Vorschaubild je gewaehltem
Layout (holt die Zeilen bewusst per `fetch_layout_with_slots()` statt aus
der schon geladenen Layout-Liste, da diese eigene Designs ausschliesst -
sonst waere ein per Online-Designer/Upload erstelltes Design in der
Uebersicht unsichtbar gewesen) und Gutscheincode-Einloesung. Die
rechte Spalte (`.summary-sidebar`) hat einen farbigen oberen Rahmen plus
staerkeren Schatten, das Eventdatum steht in einer eigenen Pille
(`.summary-date-banner`), die `.summary-card`-Kacheln (Design/Extras/
Versand-Zeitplan) haben einen schmalen linken Akzentrahmen, der Versand-
Zeitplan hebt den Event-Tag selbst farblich hervor (`.timeline-event`,
groesserer Punkt) und die Gesamtpreis-Zeile in der Preisuebersicht hat einen
eigenen hervorgehobenen Hintergrund statt nur fetter Schrift - alles in
`assets/site.css` unter "Zusammenfassung (Schritt 5)". Gutscheine (Prozent oder
Festbetrag, optional Ablaufdatum/Kontingent) werden im Panel unter
**Gutscheine** angelegt; `redemption_count` zaehlt erst hoch, wenn die
Buchung wirklich bestaetigt wird (bezahlt oder Admin bestaetigt eine
Angebots-Buchung), nicht schon beim Einloesen. Kunde zahlt direkt per
Stripe Checkout (Kreditkarte, Klarna etc. - keine Kartendaten beruehren
den eigenen Server) statt nur eine Anfrage abzuschicken. Erst der
Stripe-**Webhook**
(`stripe_webhook.php`, signaturgeprueft) bestaetigt die Buchung endgueltig
und loest Rechnung + Bestaetigungsmail aus - der Redirect zurueck zur Seite
ist nur fuers UI, niemals die Quelle der Wahrheit fuer "bezahlt". Wer noch
unsicher ist, kann stattdessen die Checkbox "nur ein schriftliches
Angebot" waehlen (dann wie bisher `status = angefragt`, keine Zahlung).
Rechnungen: ausschliesslich ueber Stripe, kein eigenes PDF mehr (bis
Migration 0015 gab es zusaetzlich eine eigene fortlaufende Nummer + FPDF-
PDF, das entfaellt fuer neue Buchungen komplett). `invoice_creation` bei
der Stripe-Checkout-Session laesst automatisch eine bei Stripe gehostete
Rechnung entstehen (`payments.php::store_stripe_invoice()` holt PDF-/
Ansichtslink ab und loest den Mailversand direkt durch Stripe aus,
`send_stripe_invoice()`) - die eigene Bestaetigungsmail (PHPMailer/SMTP,
Versand per `includes/mailer.php`) verlinkt sie zusaetzlich. Rechnungsdaten
(Name/Adresse/§19-Hinweis, zusaetzlich Kontakt-E-Mail/Telefon) im Panel
unter **Einstellungen** pflegbar - diese speisen nur noch Impressum und
Datenschutzerklaerung (siehe unten), fuer die Rechnung selbst zaehlt das
Geschaeftsprofil im Stripe-Dashboard. Storniert ein Admin im Panel unter
**Buchungen** eine bereits bezahlte Buchung, erstattet `cancel_booking()`
die Zahlung ueber Stripe zurueck (`stripe_refund_payment()`) - aber bewusst
**nicht mehr automatisch voll**: `booking_cancellation_fee_percent()`
(`includes/functions.php`) berechnet dieselbe nach Vorlaufzeit gestaffelte
Stornogebuehr wie in den AGB Ziffer 8 (10/30/60/80% des Mietpreises je nach
Abstand zum Eventdatum, siehe `agb.php` #s8) - vorher erstattete der Code
immer 100%, unabhaengig von dieser AGB-Klausel, ein Widerspruch zwischen
Vertragstext und tatsaechlichem Verhalten. `stripe_refund_payment()` und
`stripe_create_credit_note()` nehmen dafuer beide einen expliziten
Centbetrag entgegen (Stripe erstattet ohne `amount`-Parameter sonst immer
den vollen Zahlungsbetrag); die Stornorechnung kreditiert als einzelne
Sammelposition nur noch den tatsaechlich erstatteten (um die Gebuehr
reduzierten) Betrag, nicht mehr pauschal alle Rechnungspositionen voll.
Die Stornobestaetigungsmail (`send_booking_cancelled_email()`) nennt den
tatsaechlich erstatteten Betrag sowie, falls eine Gebuehr einbehalten
wurde, deren Hoehe unter Verweis auf die AGB - der Admin-Bestaetigungsdialog
beim Stornieren-Knopf in `bookings.php` zeigt denselben Prozentsatz vorab
an. Eine ohne Zahlung bestaetigte Angebots-Buchung bekommt beim Stornieren
nur die Mail (keine Gebuehr, da nie etwas bezahlt wurde). Schlaegt
Rueckerstattung/Stornorechnung bei Stripe fehl, wird trotzdem storniert
(sonst wuerde die Buchung den Kalender weiter blockieren) und die Warnung
landet im Log sowie als Hinweis in `booking_detail.php` - der Admin muss
es dann von Hand im Stripe-Dashboard nachholen.

**Rechtliche Pflichtseiten** (`impressum.php`, `datenschutz.php`,
`agb.php`, verlinkt im Footer jeder oeffentlichen Seite ueber
`_site_header.php`/`_site_footer.php`) ziehen Name/Anschrift/Kontakt aus
denselben Settings wie die Rechnung; fehlende Angaben werden sichtbar als
"[... bitte ergaenzen]" markiert statt sie stillschweigend wegzulassen.
Bewusst **nuechtern statt verspielt** dargestellt (`.legal-page` in
`site.css`) - anders als der Rest der oeffentlichen Seite: kein Emoji in
den Ueberschriften, linksbuendiger statt zentrierter Titel, dynamische
"Stand: <Monat> <Jahr>"-Zeile (`legal_updated_label()` in
`_site_header.php`, auch von `faq.php` genutzt) direkt darunter statt
eines hartkodierten Datums. Die AGB (15 Abschnitte) haben zusaetzlich ein
Inhaltsverzeichnis (`.legal-toc`, zweispaltig) mit Sprungmarken
(`id="s1"` usw.) zu jedem Abschnitt. Mehrere zusammengehoerige
Unterabschnitte (z.B. "Haftung fuer Inhalte"/"...fuer Links"/
"Urheberrecht" im Impressum unter dem gemeinsamen Oberbegriff
"Haftungsausschluss") bekommen dafuer ein eigenes `.legal-group-label`
statt einer leeren `<h3>` ohne eigenen Textabsatz. Schritt 5 verlangt
zusaetzlich eine Checkbox "AGB und Datenschutzerklaerung akzeptiert",
deren Zeitpunkt in `bookings.agb_accepted_at` als Nachweis gespeichert
wird (im Panel unter Buchungsdetails sichtbar). Das Admin-Panel wird auf
keiner oeffentlichen Seite verlinkt (kein "Admin-Login" mehr auf
Startseite/Buchungsseite) - Zugriff nur ueber die direkte URL `/admin`.

Die **Datenschutzerklaerung** (`datenschutz.php`) nennt neben Server-Logs,
Buchungsdaten, Stripe und Photon auch eigene Absaetze zu **Online-Galerie**
(Gastfotos, Loeschfrist aus `gallery_retention_days`), **Kundenkonto**
(Code-Login ohne Passwort), **Empfehlungsprogramm** sowie den
**automatischen E-Mails** (Erinnerung/Bewertungsanfrage) als jeweils
eigenem Verarbeitungszweck - vorher fehlten diese vier Absaetze, obwohl der
Code die jeweiligen Daten laengst verarbeitet. Die Bewertungsanfrage-Mail
(`send_review_request_email()`) weist zusaetzlich explizit darauf hin, dass
es eine einmalige, buchungsbezogene Nachricht ist und keine wiederkehrende
Werbung - das grenzt sie sauberer von § 7 UWG ab.

Da der Betrieb die **Kleinunternehmerregelung** (§ 19 UStG) nutzt, zeigt die
Preisuebersicht in Schritt 5 (`buchen.php`, unter dem Gesamtpreis)
zusaetzlich den in **Einstellungen** gepflegten `business_tax_note`-Text
(z.B. "Gemäß § 19 UStG wird keine Umsatzsteuer berechnet und ausgewiesen.") -
derselbe Text, den `impressum.php` schon im Abschnitt "Umsatzsteuer" zeigt,
jetzt zusaetzlich direkt am Preis selbst (Preisangabenverordnung), nicht nur
versteckt im Impressum. Bleibt die Einstellung leer, erscheint auch keine
Zeile (kein erfundener Text).

Die **AGB** (`agb.php`) regeln zusaetzlich zu den Standardklauseln: eine nach
Zeitpunkt vor dem Eventdatum gestaffelte Stornogebuehr (10 %/30 %/60 %/80 %
des Mietpreises je nach Frist, mit Recht des Mieters zum Nachweis eines
geringeren Schadens), eine Verspaetungsgebuehr pro Tag bei zu spaeter
Rueckgabe, einen gedeckelten Selbstbehalt bei waehrend der Miete
entstandenen Schaeden (mit Ausnahmen fuer grobe Pflichtverletzungen wie
unbefugtes Oeffnen der Box), Eigentum an nicht verbrauchtem Druckmaterial
(Farbband/Fotopapier bleibt Snapolino-Eigentum, Ruecksendepflicht) sowie
eine Klausel zur optionalen Online-Galerie (nutzt `gallery_retention_days()`
statt eines hardgecodeten Zeitraums, damit der Text automatisch mit der
Einstellung mitzieht; kein Passwort noetig, da der unratbare Link selbst
die Zugriffskontrolle ist). Das Widerrufsrecht bleibt bewusst ausgeschlossen
(Freizeitleistung mit festem Termin, § 312g Abs. 2 Nr. 9 BGB) - ein
eventuell ein USB-Stick waehrend der Nutzung an der Box steckt (z.B. vom
Mieter selbst mitgebracht), kopiert die Box automatisch alle Fotos zusaetzlich
darauf, ein USB-Stick ist aber kein Bestandteil der Buchung.

Eine eigene Seite **`faq.php`** (verlinkt aus der Hauptnavigation sowie aus
der kurzen FAQ-Vorschau auf der Startseite) sammelt alle haeufigen Fragen
mit Kategorie-Filter (Alle/Ablauf & Buchung/Kosten & Bezahlung/Technik &
Aufbau/Fotos & Drucke/Design & Vorlagen, Klick auf einen Tab blendet per
Vanilla-JS alle `<details class="panel-box">`-Elemente anderer Kategorien
aus - nutzt dieselben `.category-tabs`/`.cat-tab`-Klassen wie der
Design-Kategorie-Filter im Buchungsassistenten). Preis- und Fristangaben
darin sind bewusst dynamisch aus denselben Settings/Konstanten wie anderswo
(`base_price_cents()`, `gallery_retention_days()`, Rabatt-Prozentsaetze)
gezogen statt hartkodiert, damit sie nicht veralten; die Fussnote "Stand:
<Monat> <Jahr>" wird ebenfalls automatisch aus dem aktuellen Datum gebildet.

**Kundenkonten** (`konto.php`, `includes/customer_auth.php`): ein Konto
pro E-Mail-Adresse, Login per 6-stelligem Code per Mail statt Passwort
(15 Minuten gueltig, max. 5 Fehlversuche, 60s Sperre zwischen zwei
Codes). Wird automatisch beim Anlegen einer Buchungsanfrage angelegt/
wiederverwendet (`bookings.customer_account_id`). Nach Login zeigt das
Konto alle Buchungen dieser E-Mail-Adresse (auch Alt-Buchungen von vor
Einfuehrung der Kontenfunktion, per Migration ueber die E-Mail-Adresse
verknuepft) mit Bearbeiten-Link (fuehrt zum bestehenden `edit_token`-Link
in `buchen.php`) oder Ansehen-Link. Eine Buchung ist fuer den Kunden
bearbeitbar, solange sie noch `angefragt` ist, oder solange eine bereits
`bestaetigt`e Buchung noch innerhalb der `design_edit_deadline_days()`-Frist
vor dem Eventdatum liegt (siehe Buchungssystem oben), oder wenn ein
Admin sie unabhaengig von dieser Frist ausdruecklich wieder freigeschaltet
hat (`bookings.edit_unlocked_by_admin`, Button in booking_detail.php) -
`buchen.php` selbst blockt Schritt 2-5 serverseitig fuer nicht (mehr)
bearbeitbare Buchungen (`booking_customer_editable()`), zeigt stattdessen
einen Hinweis "Buchung abgeschlossen".

**Admin-Bearbeitung von Buchungen** (`admin/booking_detail.php`): Admin
kann Eventdatum, Layouts und Extras direkt aendern (Checkbox-Liste analog
zum Assistenten). Erhoeht die Aenderung bei einer bereits `bestaetigt`en
Buchung den Gesamtpreis ueber das bisher Gebuchte/Bezahlte hinaus, fragt
eine Zwischenseite nach, ob die Differenz **kostenlos uebernommen** oder
per **neuem Stripe-Zahlungslink** an den Kunden nachgefordert werden soll.
"Kostenlos uebernehmen" wird sofort auf die Buchung angewendet. Bei
"Zahlungslink senden" dagegen wird die gewuenschte Aenderung (Datum/
Layouts/Extras/neuer Gesamtpreis) zunaechst nur in der neuen
`booking_addon_charges`-Zeile als `pending_changes_json` zwischengespeichert
(eigene Checkout-Session, `stripe_webhook.php` unterscheidet per Metadata
`booking_id` vs. `addon_charge_id` zwischen Erst- und Nachzahlung) - die
Buchung selbst (und damit auch, was die Box anzeigt) bleibt unveraendert,
bis Stripe die Zahlung per Webhook bestaetigt und `mark_addon_charge_paid()`
die gespeicherte Aenderung tatsaechlich uebernimmt. So wird ein bezahlpflichtiges
Extra nie schon aktiv, bevor der Kunde wirklich bezahlt hat. Erst dabei
ueberträgt `sync_booking_to_box()` (falls die Buchung bereits einer Box
zugeordnet ist) neue Layouts nach `box_layouts` und erhoeht die
`config_version` (auch bei reinen Extra-/Datumsaenderungen, die `api.php`
sonst nur dynamisch, aber am `?since`-Preflight vorbei mitliefern wuerde).
Fuer eine bezahlte Zusatzzahlung stellt Stripe automatisch eine eigene
Rechnung aus und verschickt sie per Mail (`invoice_creation`, wie bei der
Hauptbuchung - es gibt dafuer keine eigene fortlaufende Rechnungsnummer).
In der Buchungsdetailansicht sieht der Admin alle Zusatzzahlungen dieser
Buchung samt Status (offen/bezahlt) und Link zur jeweiligen Stripe-Rechnung.
Das individuelle Design einer Buchung
(`layouts.is_custom = 1`, unsichtbar im allgemeinen Panel) laesst sich
direkt aus den Buchungsdetails heraus ansehen/anpassen (Link zu
`layout_form.php?id=...`, das ohne weitere Anpassung auch fuer
Custom-Layouts funktioniert).

Im Panel unter **Rechnungen** (`admin/invoices.php`) sieht der Admin alle
bei Stripe entstandenen Rechnungen an einer Stelle statt durch jede
Buchung einzeln klicken zu muessen - fasst `bookings.stripe_invoice_pdf_url`/
`stripe_invoice_hosted_url` (Hauptbuchung), `bookings.stripe_credit_note_pdf_url`
(Stornorechnung) und `booking_addon_charges.stripe_invoice_pdf_url`/
`stripe_invoice_hosted_url` (Zusatzzahlungen) zu einer einzigen, nach Datum
sortierten Liste zusammen (Typ-Badge, Betrag, direkter PDF-/Ansehen-Link zu
Stripe, Link zur jeweiligen Buchung). Erzeugt selbst keine PDFs - Stripe
bleibt die einzige Quelle der Rechnungen, die Seite ist rein lesend. Eine
Stornorechnung fliesst mit negativem Betrag in die Liste ein, wird aber
bei der Umsatzsumme oben bewusst nicht mitgezaehlt.

## Kundenverwaltung
Im Panel unter **Kunden** (`admin/customers.php`) gibt es eine eigene
Kundenliste - analog zur "Kunden"-Funktion in Shopify, aber auf
`customer_accounts` aufgesetzt statt einer eigenen Tabelle, da dort
(siehe "Kundenkonten" oben) ohnehin schon ein Konto pro E-Mail-Adresse
existiert. Migration `0031_customer_profiles.sql` ergaenzt dafuer
`customer_number` (fortlaufende, menschenlesbare Kennung `K-00001` usw.,
aus der Konto-ID abgeleitet und bei der Erstellung eines neuen Kontos in
`find_or_create_customer_account()` gesetzt, siehe `includes/customer_auth.php`),
`name`, `phone` (werden bei der ersten Buchung dieser E-Mail-Adresse
automatisch befuellt, aus `buchen.php` Schritt 2 bzw. `admin/booking_new.php`
- **nur falls noch leer**, damit ein vom Admin bewusst gepflegter Wert nicht
durch eine spaetere, evtl. abweichend getippte Buchung stillschweigend
ueberschrieben wird) sowie `notes` (rein interne Admin-Notiz, nie fuer den
Kunden sichtbar, analog zu `bookings.admin_note`).

Die Liste zeigt je Kunde Kundennummer, Name, Kontakt, Anzahl Buchungen und
bezahlten Gesamtumsatz (`LEFT JOIN` auf `bookings` ueber
`customer_account_id`, summiert nur `paid_at IS NOT NULL`), durchsuchbar
per `?q=` ueber Kundennummer/Name/E-Mail/Telefon (`LIKE`). Ein Knopf
"Als CSV exportieren" (`admin/customers_export.php`, respektiert denselben
Suchfilter) exportiert die aktuelle Liste als UTF-8-BOM-CSV mit
Semikolon-Trennzeichen (deutsches Excel erwartet das, kein Komma) - analog
existiert auch fuer die Buchungsliste ein CSV-Export
(`admin/bookings_export.php`, respektiert den Status-Filter von
`bookings.php`), beides nach dem Vorbild von Shopifys Bestellungs-/
Kunden-Export.

`admin/customer_detail.php` zeigt KPI-Kacheln (Kundennummer, Anzahl
Buchungen, bezahlter Umsatz, Kunde seit) sowie ein Formular zum Bearbeiten
von Name/Telefon/interner Notiz (E-Mail-Adresse ist die eindeutige
Konto-Kennung und daher nicht editierbar) und darunter alle Buchungen
dieses Kontos. Verlinkt von `admin/booking_detail.php` aus einer eigenen
Tabellenzeile "Kunde" (nur falls `bookings.customer_account_id` gesetzt
ist - bei sehr alten, vor Einfuehrung der Kontenfunktion angelegten
Buchungen kann das fehlen, siehe "Kundenkonten" oben zur Migration ueber
die E-Mail-Adresse). Das Dashboard (`admin/dashboard.php`) zeigt
zusaetzlich eine KPI-Kachel "Kunden" (Gesamtzahl `customer_accounts`,
verlinkt zur Kundenliste) in derselben Kachelreihe wie Boxen/Layouts.

## Buchhaltung (EUER)
Im Panel unter **Buchhaltung** (`admin/bookkeeping.php`, eigene Tabelle
`bookkeeping_entries`, Migration 0033) kann der Admin beliebige Belege
(Eingangsrechnungen wie Druckerpapier/Farbband/Technik/Hosting, sowie
seltene Ausgangsrechnungen ausserhalb des Buchungsflusses) hochladen,
speichern und fuer die eigene **Einnahmenueberschussrechnung** (EUER, §4
Abs. 3 EStG) erfassen - unabhaengig von den automatisch per Stripe erzeugten
Ausgangsrechnungen aus Kundenbuchungen (die laufen weiterhin unveraendert
ueber **Rechnungen**, `admin/invoices.php`). Da der Betrieb die
Kleinunternehmerregelung (§19 UStG) nutzt, speichert jeder Eintrag nur
einen einzigen Bruttobetrag - keine USt-Aufschluesselung/Vorsteuerabzug
noetig.

**Bewusst kein vollautomatisches OCR-Buchhaltungssystem**: echte
Texterkennung ist fuer dauerhafte Steuerunterlagen zu unzuverlaessig, um
blind einen Betrag/ein Datum zu uebernehmen. Stattdessen laeuft der Upload
(`admin/bookkeeping_upload.php`) zweistufig wie `admin/booking_new.php`:
- **Schritt 1**: Beleg hochladen (PDF/JPG/PNG, max. 15 MB, Validierung per
  `finfo` wie bei `layout_form.php`, Speicherung unter zufaelligem
  Dateinamen in `bookkeeping_storage_dir()` - Ordner ausserhalb des
  Webroots, analog zu `storage/frames`/`storage/gallery`). Textbasierte
  PDFs werden per `pdftotext` (Paket `poppler-utils`, `includes/bookkeeping.php`
  `bookkeeping_extract_text()`) ausgelesen, Bilder optional per `tesseract`,
  falls auf dem Server installiert - fehlt eines der beiden Werkzeuge
  oder enthaelt der Beleg keine Textebene (z.B. ein gescanntes Bild-PDF),
  bleibt der Text einfach leer, kein Fehler.
- **Schritt 2**: ein vorausgefuelltes Formular, dessen Vorschlaege bewusst
  robust gegen stark unterschiedliche Rechnungslayouts (Amazon, Behoerden-
  schreiben, Lieferanten wie Canon...) gestaltet sind, aber **nie** als
  100% verlaesslich behandelt werden - dafuer zeigt ein aufklappbarer
  Bereich "Erkannten Text anzeigen" immer den vollstaendigen erkannten
  Text zum Abgleichen an, sobald einer vorliegt:
  - **Betrag**: Keyword-Suche nach "Endbetrag"/"Rechnungsendbetrag"/
    "Gesamtbetrag"/"Rechnungsbetrag"/"zu zahlen"/"amount due" usw., in
    dieser Prioritaet ueber den **gesamten** Text gesucht statt zeilenweise
    (sonst wuerde z.B. eine frueher stehende "Zwischensumme"-Zeile
    faelschlich vor dem eigentlichen Gesamtbetrag treffen) - steht das
    Schluesselwort mehrfach im Text, gewinnt das **letzte** Vorkommen (der
    tatsaechliche Endbetrag steht fast immer nach der Netto-/Steuer-
    Aufschluesselung, also weiter unten). Deutsches Zahlenformat
    (1.234,56) wird bevorzugt erkannt, englisches Format (1.234,56 vs.
    1,234.56) nur zusammen mit einem danebenstehenden Waehrungszeichen
    akzeptiert - sonst wuerde z.B. ein Datum wie "20.11.2026" faelschlich
    als Betrag "20,11" gelesen (ein Punkt als Dezimaltrennzeichen ist
    sonst nicht von einem Datum zu unterscheiden). Ohne Keyword-Treffer
    wird der groesste im Text gefundene Betrag verwendet.
  - **Datum**: zuerst die deutsche Briefkopf-Konvention "Ort, den <Datum>"
    (z.B. Gemeinde-/Behoerdenschreiben), dann eine Zeile mit "Rechnungsdatum"/
    "Datum" (ausdruecklich **nicht** Liefer- oder Faelligkeitsdatum, auch
    nicht dessen ae-Transliteration "Faelligkeitsdatum" - PDF-Schriften
    liefern Umlaute beim Auslesen nicht immer zuverlaessig), sonst das im
    Text am frueheste vorkommende Datum - vergleicht dafuer die Fundstelle
    von TT.MM.JJJJ- und "5. November 2026"-Format statt ein Format
    pauschal zu bevorzugen (sonst wuerde z.B. ein spaeter stehendes
    Faelligkeitsdatum in Zahlenform vor einem frueher stehenden Datum im
    Textformat gewinnen).
  - **Firma/Absender**: durchsucht die ersten 20 Zeilen nach einer
    Rechtsform (GmbH/AG/KG/Ltd/LLC/S.a.r.l./SARL/...) statt stur die erste
    Zeile zu nehmen - Rechnungen (besonders von Amazon) beginnen oft mit
    Bestell-/Rechnungsnummer oder Adresszeilen, bevor der eigentliche Name
    auftaucht. Ohne Treffer faellt es auf die erste nicht-leere Zeile
    zurueck, die weder rein numerisch noch eine erkennbare Metadaten-Zeile
    (Bestell-/Rechnungs-/Kundennummer, Datum) ist.

  Der Admin **prueft und korrigiert jedes Feld von Hand**, bevor
  "Speichern" den Eintrag tatsaechlich anlegt. Ohne Texterkennung bleibt
  das Formular leer, die Buchhaltung funktioniert aber genauso weiter
  (reine manuelle Eingabe). Ein "Abbrechen"-Knopf entfernt den in Schritt 1
  schon gespeicherten Beleg wieder, statt ihn verwaist liegen zu lassen.
- **Richtung** (Einnahme/Ausgabe) wird bewusst **nicht** per Text-Heuristik
  zu erraten versucht (zu unzuverlaessig) - die Auswahl startet stattdessen
  immer bei "Ausgabe" vorbelegt (der weit ueberwiegende Regelfall fuer
  manuell hochgeladene Belege, da Ausgangsrechnungen aus Buchungen ja schon
  automatisch unter Rechnungen laufen) und laesst sich mit einem Klick auf
  "Einnahme" umstellen.

Die Listenansicht (`admin/bookkeeping.php`) zeigt pro Jahr (Dropdown, nur
Jahre mit tatsaechlichen Eintraegen) drei Kacheln - Betriebseinnahmen,
Betriebsausgaben und das EUER-Ergebnis (Einnahmen minus Ausgaben, rot bei
Verlust) - sowie darunter die Tabelle aller Eintraege dieses Jahres,
zusaetzlich nach Richtung filterbar (die Filterung betrifft nur die
Tabelle, nicht die Summenkacheln - die zeigen immer das volle Jahresbild).
Jede Zeile verlinkt auf den gespeicherten Beleg (`admin/bookkeeping_file.php`,
login-geschuetzt wie jede andere Admin-Seite, liefert die Originaldatei mit
ihrem echten MIME-Type aus) und laesst sich einzeln loeschen
(`admin/bookkeeping_delete.php`, entfernt dabei auch die zugehoerige Datei).
Ein Knopf "Als CSV exportieren" (`admin/bookkeeping_export.php`, respektiert
Jahr/Richtungs-Filter) liefert dieselbe UTF-8-BOM-Semikolon-CSV wie die
Buchungs-/Kundenexporte - fuer den Steuerberater oder die eigene
EUER-Vorbereitung.

## Wartungs-Checkliste
Jede Box zeigt im Panel unter **Boxen** einen aufklappbaren "Wartung"-
Bereich mit einer gemeinsamen, ebenfalls dort verwaltbaren Liste von
Wartungspunkten (`maintenance_checklist_items`, z.B. "Druckerpapier und
Farbband kontrolliert") - der Haekchen-Status wird pro Box einzeln
getrackt (`box_maintenance_checks`, per AJAX in `toggle_maintenance_check.php`
umgeschaltet, Badge zeigt "3/6 erledigt"). Hebt ein Admin die
Buchungs-Zuordnung einer Box auf ("Zuordnung aufheben" - haeufig der
Moment, in dem die Box vom Kunden zurueckkommt), setzt
`reset_box_maintenance_checks()` automatisch alle Haekchen dieser Box
zurueck, damit vor der naechsten Vermietung erneut geprueft wird. Rein
informativ/organisatorisch - blockiert keine Zuordnung einer neuen Buchung,
auch wenn die Liste noch unvollstaendig ist.

## Stammkundenrabatt
`calc_booking_pricing()` (`includes/functions.php`) erkennt zusaetzlich per
`is_returning_customer()`, ob die buchende E-Mail-Adresse bereits eine
andere, tatsaechlich bestaetigte Buchung hat (Status `bestaetigt` - eine
bloss angefragte, abgelehnte oder stornierte zaehlt nicht) - z.B. eine
jaehrlich wiederkehrende Firmenfeier. Trifft das zu, wird automatisch der
Rabatt aus der Einstellung `returning_customer_discount_percent` (Standard
10 %) angewendet, zusaetzlich zu einem eventuell eingeloesten Gutschein und
auf den bereits um den Gutschein reduzierten Betrag berechnet
(`bookings.returning_discount_cents`, eigene Spalte neben `discount_cents`).
Wird konsistent an allen Stellen angewendet, die den Preis berechnen
(Buchungsassistent Schritt 5, nachtraegliche Admin-Bearbeitung in
`booking_detail.php`, sowie die daraus resultierende Zusatzzahlung) - beim
nachtraeglichen Bearbeiten einer bereits bestaetigten Buchung schliesst
`is_returning_customer()` die Buchung selbst von der Pruefung aus, sonst
wuerde sie sich selbst als "vorherige" Buchung zaehlen. Erscheint als eigene
Zeile "Stammkundenrabatt" in Preisuebersicht, Rechnung/Stripe-Checkout
(`booking_invoice_items()`) und im Admin-Dashboard (Summe insgesamt
gewaehrter Stammkundenrabatte).

## Empfehlungsprogramm
Sobald eine Buchung zum ersten Mal bestaetigt wird (`assign_box_and_confirm()`
in `includes/functions.php`, egal ob per Stripe-Zahlung oder Admin-
Bestaetigung einer Angebots-Buchung), legt `ensure_referral_coupon_for_booking()`
automatisch einen persoenlichen, unbegrenzt oft einloesbaren Rabattcode
(`EMPFEHLUNG-XXXXX`, `coupons.referral_owner_booking_id`) fuer diese Buchung
an - Rabatt in Prozent ueber Einstellung `referral_discount_percent`
(Standard 10 %). Der Code ist ein ganz normaler Gutschein (`coupons`-Tabelle,
funktioniert unveraendert im 5-Schritte-Assistenten) und wird der Buchenden
Person im **Kundenkonto** (`konto.php`) bei jeder bestaetigten Buchung
angezeigt. Loest eine neue Buchung so einen fremden Empfehlungscode ein und
wird ihrerseits zum ersten Mal bestaetigt, prueft
`reward_referral_owner_if_applicable()` (gleicher Aufrufzeitpunkt) dies und
verschickt der werbenden Person automatisch einen neuen, einmaligen
Belohnungsgutschein (`DANKE-XXXXX`, fester Betrag ueber Einstellung
`referral_reward_cents`, Standard 15 EUR) per Mail
(`send_referral_reward_email()`) - `bookings.referral_reward_sent_at` auf der
geworbenen Buchung verhindert eine doppelte Praemie, ein Einloesen der
eigenen E-Mail-Adresse wird nicht belohnt. Im Panel unter **Gutscheine**
sind die automatisch generierten Codes standardmaessig ausgeblendet (koennen
schnell zahlreich werden), ueber "Alle anzeigen" trotzdem einsehbar, mit
Link zur jeweiligen Buchung.

## Rabattaktionen
Anders als Gutscheine (eigener Code, muss aktiv vom Kunden eingegeben
werden) sind Rabattaktionen **automatisch** angewendet, solange sie aktiv
und innerhalb ihres Gueltigkeitszeitraums sind (`valid_from`/`valid_until`,
beide optional - leer = sofort/unbegrenzt) - kein Code noetig. Im Panel
unter **Rabattaktionen** (`admin/promotions.php`/`promotion_form.php`,
eigener Sidebar-Punkt neben Gutscheine) legt der Admin sie an: Name
(erscheint auch als Rechnungszeile), Rabatt-Typ (Prozent oder Festbetrag,
analog zu Gutscheinen) und **Geltungsbereich** - entweder **"Alles"**
(Basispreis + alle Extras zusammen) oder **"Nur bestimmte Extras"** (eine
Checkliste aller Extras, `promotion_extras`-Zuordnungstabelle; mehrere
Extras gleichzeitig moeglich, auch mehrere unabhaengige Aktionen koennen
gleichzeitig aktiv sein und kombinieren sich). `fetch_active_promotions()`/
`promotion_discount_for_selection()`/`applicable_promotions_for_selection()`
in `includes/functions.php` ermitteln pro Buchung, welche Aktionen gerade
greifen und wieviel Rabatt sie bringen; `calc_booking_pricing()` bindet das
Ergebnis zusaetzlich zu Gutschein/Stammkundenrabatt ein (jede Rabattart auf
ihrer eigenen Bemessungsgrundlage, nicht sequenziell voneinander abgezogen -
eine "Alles"-Aktion sieht also denselben Zwischenbetrag wie eine
extra-spezifische Aktion, nicht den bereits von ihr reduzierten). Der zum
Buchungszeitpunkt tatsaechlich gewaehrte Betrag wird wie bei Gutscheinen
eingefroren (`bookings.promotion_discount_cents`/`applied_promotions_json`,
letzteres eine JSON-Liste aus Name+Betrag je angewendeter Aktion fuer
`booking_invoice_items()` - eine spaeter geaenderte/abgelaufene Aktion
veraendert so nie rueckwirkend eine bereits gestellte Rechnung). Geschrieben
wird das an denselben Stellen wie die anderen Rabattarten: Buchungsassistent
Schritt 5 (Erstsubmit und Gutschein-Einloesen), nachtraegliche
Admin-Bearbeitung in `booking_detail.php` (sowohl der sofortige
"kostenlos uebernehmen"-Pfad als auch, via `applied_promotions_json()`
eingefroren in `pending_changes_json`, die daraus resultierende
Zusatzzahlung, die `mark_addon_charge_paid()` in `includes/payments.php`
erst nach Zahlungseingang tatsaechlich uebernimmt).

Im Buchungsassistenten **auffaellig markiert**, nicht versteckt: ein
farbiges Banner (`.promo-banner` in `site.css`) oben auf jeder Seite zeigt
alle aktuell aktiven "Alles"-Aktionen samt Name und (falls gesetzt)
Ablaufdatum; betroffene Extras bekommen in Schritt 4 und in der
Schritt-5-Uebersicht zusaetzlich ein kleines "Aktion"-Badge (`.promo-tag`)
direkt am Namen; die Preisuebersicht in Schritt 5 listet jede gegriffene
Aktion als eigene gruene Rabattzeile ("Rabattaktion: <Name>"). Im
Admin-Dashboard zaehlt eine KPI-Kachel "Rabattaktionen gewährt" die Summe
aller bei bestaetigten Buchungen gewaehrten Rabattaktionsbetraege zusammen
(analog zur bestehenden "Stammkundenrabatt gewährt"-Kachel).

## Oeffentliche Seite: Visuelle Neuausrichtung (laufend, bereichsweise)
Die oeffentliche Seite wird schrittweise auf eine eigenstaendige, am
tatsaechlichen Produkt orientierte Optik umgestellt statt generischer
SaaS-Defaults - Motiv ist der physische Fotostreifen der Fotobox selbst,
nicht Kundenfotos oder abstrakte Icons. Nach Kundenfeedback zur ersten
Fassung (zu gedeckt/dunkel, zu ungewoehnliche Schriftart) bewusst auf eine
hellere, buntere Party-Palette sowie eine weit verbreitete Web-Schriftart
umgeschwenkt. Zentral in `assets/site.css` unter `:root` (gilt seitenweit,
ein einziges Stylesheet fuer die gesamte oeffentliche Seite):
- **Farben**: drei kraeftige, aber auf Weiss kontrastgepruefte Akzente -
  `--accent` Himbeer-Pink (`#d81b5f`, fuer CTAs/Buttons mit weissem Text
  bewusst dunkel genug fuer AA-Kontrast), `--accent2` Violett (`#6c5ce7`,
  Links/zweiter Akzent) und `--teal`/`--flash` Tuerkis (`#16bdae`, derselbe
  Wert unter beiden Variablennamen - `--teal` behaelt den alten Namen aus
  Kompatibilitaetsgruenden fuer bestehende Inline-Referenzen). `--bg`
  bleibt ein helles, warmes Weiss. Bei jeder weiteren Farbaenderung
  Kontrast erneut pruefen (siehe Konventionen unten).
- **Typografie**: "Poppins" fuer Headlines und Fliesstext (`--font-display`/
  `--font-body`, bewusst dieselbe Familie fuer beides) - eine der im Web
  meistgenutzten Google-Font-Schriften statt einer ausgefalleneren Wahl,
  auf Kundenwunsch. Eingebunden per Google Fonts in `_site_header.php`.
- **`site_icon()`** (`includes/functions.php`) liefert schlichte,
  selbst gezeichnete Strich-Icons (inline `<svg>`) fuer die oeffentliche
  Seite - analog zu `nav_icon()` im Admin-Panel. Ersetzt nach und nach
  Emoji-Icons, die je nach Betriebssystem/Browser unterschiedlich aussehen.
- Bewusst **kein** eingefaerbtes Einzelwort mehr in Ueberschriften
  (`.accent-text` bleibt fuer noch nicht ueberarbeitete Seiten bestehen,
  wird aber nicht mehr neu eingesetzt) und keine Emoji direkt in `<h2>`.
- `index.php` als erster fertig umgestellter Umfang: asymmetrischer Hero
  (linksbuendiger Text, der Fotostreifen selbst als einziges, hochformatiges
  Hero-Bild - bewusst ohne die zusaetzliche Geraete-Illustration kombiniert,
  da deren Seitenverhaeltnis nicht dazu passt und zwei gegeneinander
  ausgespielte Bilder die Aufmerksamkeit zerstreuen; Breite per `clamp()`,
  Hoehe ergibt sich automatisch aus dem echten 340x1216-Seitenverhaeltnis
  der Datei statt eines festen Containers, der sonst auf schmalen
  Bildschirmen ueberlaufen wuerde), vier echte Ablaufschritte als verbundene
  Reihe mit nummerierten Kreisen (`.feature-grid--steps`, nur fuer echte
  Sequenzen - die Design-Optionen darunter sind drei gleichwertige
  Alternativen, kein Ablauf, und nutzen deshalb `site_icon()`-Kreise ohne
  Verbindungslinie). Konfetti laeuft nur noch einmalig beim Laden
  (`animation-iteration-count: 1`) statt endlos im Hintergrund zu rieseln -
  ein einzelner orchestrierter Moment wirkt bewusster als eine Dauerschleife,
  die staendig um Aufmerksamkeit der Betrachtenden konkurriert.
- Noch nicht ueberarbeitet (naechste Schritte): Buchungsassistent
  (`buchen.php`), FAQ/Konto/Galerie/rechtliche Seiten, Admin-Panel.

## Oeffentliche Seite: Bedienbarkeit und professioneller Auftritt
Mehrere konkrete Verbesserungen fuer einen fluessigeren Buchungsablauf und
einen einheitlicheren, professionelleren Gesamtauftritt:

- **Inline-Feldfehler** statt nur einer generischen Fehlerliste oben auf
  der Seite: `buchen.php` Schritt 2 (Name/E-Mail) und `warteliste.php`
  (Termin/Name/E-Mail) markieren das konkret betroffene Feld rot
  (`.input-error`) und zeigen die Fehlermeldung direkt darunter
  (`.field-error`) - zusaetzlich zur bestehenden Liste, nicht als Ersatz.
  `field_error_class()`/`field_error_html()` (`_site_header.php`, ueber
  `$fieldErrors[<Feldname>] = <Meldung>` befuellt) sind dafuer die
  gemeinsame Stelle fuer beide Formulare. Bereits eingegebene Werte bleiben
  nach einem fehlgeschlagenen Submit erhalten (vorher musste man in
  `buchen.php` Schritt 2 nach einem Fehler alle drei Felder neu ausfuellen).
- **Stepper auf kleinen Screens**: Der bereits vorhandene Schritt-Indikator
  (`stepper_html()` in `buchen.php`) brach unter ~600px unschoen in
  mehrere Zeilen um. Unter dieser Breite werden die Schritt-Beschriftungen
  ausgeblendet (nur noch Kreise + Verbindungslinien in einer Zeile) und
  stattdessen ein kompakter Text "Schritt X von 5 - <Label>"
  (`.step-current-label`) darunter angezeigt.
- **Mobiles Navigationsmenue reparatur**: Das eingeklappte Menue
  (`#site-nav` unter ~760px) liess bisher trotz `max-height: 0` einen
  sichtbaren, 24px hohen dunklen Balken stehen - eine Box mit
  `box-sizing: border-box` kann nie kleiner als ihr eigenes Padding
  werden, das Padding gehoerte deshalb nur in den `.open`-Zustand, nicht
  in die Basisregel.
- **Einheitliche Formularfelder**: `input[type=date]`, `input[type=number]`,
  `input[type=tel]`, `input[type=password]` und `<select>` hatten bisher
  gar keine eigene Gestaltung (nur `text`/`email`/`textarea` waren erfasst)
  und sahen dadurch je nach Browser uneinheitlich/nicht zur Seite passend
  aus - jetzt alle in derselben Regel. Dazu ein durchgaengiger, gut
  sichtbarer `:focus-visible`-Rahmen fuer Felder/Buttons/Links, der vorher
  auf der oeffentlichen Seite komplett fehlte (nur der browsereigene,
  je nach Browser unterschiedliche Fokus-Rahmen).
- **`.button`-Klasse global statt nur im Hero-Bereich**: war bisher als
  `.hero .button` an den grossen Startseiten-Knopf gebunden - ausserhalb
  des Hero (z.B. "Zur Startseite" auf `warteliste.php`, "Jetzt buchen" auf
  `konto.php` bei leerer Buchungsliste) erschien der Knopf dadurch komplett
  unformatiert als nackter Link. Die Basis-Optik ist jetzt eine
  eigenstaendige `.button`-Regel, die Puls-Animation des grossen
  Hero-CTAs bleibt bewusst weiterhin nur `.hero .button` vorbehalten.
- **Eigene 404-Seite** (`404.php`, ueber `ErrorDocument 404 /404` in
  `.htaccess`) statt der unmarkierten Apache-Standardfehlerseite - mit
  Links zur Startseite, zur Buchung und zu den FAQ.
- **`<meta name="description">`/Open-Graph-Tags**: `_site_header.php`
  rendert sie aus optionalem `$pageDescription` (mit generischem Fallback,
  falls eine Seite keinen eigenen setzt) - vorher komplett gefehlt.
  Seiten mit persoenlichem/zugangsbeschraenktem Inhalt (`konto.php`,
  `galerie.php`) setzen zusaetzlich `$pageNoindex = true` fuer
  `<meta name="robots" content="noindex, nofollow">`, damit sie nicht in
  Suchmaschinen landen.
- **Vertrauenssignale auf der Startseite**: Die bereits vorhandene, aber
  bis dahin ungenutzte `.trust-bar`-Komponente (abgerundete Pille) zeigt
  jetzt tatsaechlich "Keine Zahlungsdaten fuer die Reservierung noetig /
  Sichere Zahlung ueber Stripe / Made in Deutschland" unter dem
  Haupt-Call-to-Action, statt nur als kleiner grauer Text.

## Warteliste
Fuer bereits ausgebuchte Termine gibt es unter `/warteliste` eine
oeffentliche Warteliste: Interessenten tragen Wunschtermin, Name, E-Mail
(optional Telefon/Nachricht) ein (`waitlist_entries`, Migration 0020) - das
ist noch keine Buchung. Unter dem Formular steht ein kurzer Transparenz-
Hinweis mit Link zur Datenschutzerklaerung (keine Pflicht-Checkbox noetig -
Rechtsgrundlage ist die vom Nutzer selbst angestossene, vorvertragliche
Anfrage nach Art. 6 Abs. 1 lit. b DSGVO, anders als die AGB/Datenschutz-
Checkbox in `buchen.php`, wo tatsaechlich ein Vertrag zustande kommt).
Erreichbar ueber einen Hinweis in `buchen.php`
Schritt 1 sowie per Klick auf einen ausgegrauten, aber noch nicht
vergangenen Tag im Buchungskalender dort (`cal-blocked`-Klasse in der
Kalender-JS, statt den Tag komplett inert zu lassen). Der Wunschtermin muss
dabei mindestens `waitlist_min_lead_days()` Tage in der Zukunft liegen
(Einstellung `waitlist_min_lead_days`, Panel unter Einstellungen, Standard
2) - eine **eigene, von `booking_min_lead_days()` unabhaengige** Frist:
Interessenten fuer sehr kurzfristige Termine koennen auf der Warteliste
trotzdem noch beruecksichtigt werden, waehrend eine echte Buchung mehr
Vorbereitungszeit braucht. Vorher hatte `warteliste.php` serverseitig nur
eine Pruefung gegen die Vergangenheit, keinen Mindestvorlauf - dadurch liess
sich dort z.B. auch der heutige Tag eintragen, waehrend der Buchungsassistent
ihn (bei `booking_min_lead_days > 0`) schon laengst blockierte. Lehnt ein Admin eine
Anfrage ab oder storniert eine Buchung (`admin/bookings.php`,
`payments.php::cancel_booking()`), prueft `notify_waitlist_for_freed_range()`
(`includes/functions.php`) jeden Tag im dadurch vormals blockierten
Zeitraum (inkl. Versand-Puffer) erneut gegen `fetch_blocked_dates()` - ist
ein Tag jetzt wirklich frei (keine andere, weiterhin aktive Buchung
ueberlappt ihn), bekommen alle noch nicht benachrichtigten Wartelisten-
Eintraege dieses Tages automatisch eine Mail mit Buchungslink
(`send_waitlist_slot_free_email()`), `notified_at` verhindert eine doppelte
Benachrichtigung. Panel unter **Warteliste** (Sidebar-Badge fuer noch
wartende Eintraege) zeigt alle Eintraege mit Status und erlaubt manuelles
Loeschen (z.B. nachdem sich jemand telefonisch gemeldet hat).

## Automatische E-Mails
`bin/send_event_reminders.php` (fuer einen taeglichen Cronjob gedacht, siehe
`backend/README.md`) verschickt an alle bestaetigten Buchungen, deren
Eventdatum innerhalb von `reminder_days_before_event` Tagen (Panel unter
**Einstellungen**, Standard 7) liegt und die noch keine Erinnerung bekommen
haben (`bookings.reminder_sent_at`), eine Erinnerungsmail
(`send_event_reminder_email()` in `mailer.php`). Das Zeitfenster (Eventdatum
zwischen heute und dem Stichtag, statt eines einzigen exakten Tages) holt
einen versaeumten Cronjob-Lauf am naechsten Tag automatisch nach,
`reminder_sent_at` verhindert dabei eine doppelte Mail; bereits vergangene
Events werden nicht mehr angeschrieben. Im Panel unter Buchungsdetails
zeigt ein eigener Bereich, ob/wann die Mail schon raus ist, mit einem
Knopf zum manuellen (erneuten) Verschicken.

Analog verschickt `bin/send_review_requests.php` an alle bestaetigten
Buchungen, deren Eventdatum mindestens `review_request_days_after_event`
Tage (Panel unter **Einstellungen**, Standard 3) zurueckliegt und die noch
keine Anfrage bekommen haben, eine Bitte um eine Google-Bewertung
(`bookings.review_requested_at`) - mit Link zur Bewertungsseite
(`google_review_url`), falls hinterlegt, sonst ohne Bewertungs-Knopf nur als
Feedback-Bitte. Zeitfenster mit festem Nachholpuffer
(`REVIEW_REQUEST_CATCHUP_DAYS = 4` in `bin/send_review_requests.php`) statt
eines einzigen Stichtags - holt einen versaeumten Cronjob-Lauf nach, ohne
eine erst Monate spaeter (wieder-)bestaetigte alte Buchung noch anzuschreiben.
Ebenfalls mit Status-Anzeige und manuellem Sende-Knopf in den
Buchungsdetails. Die Mail selbst (`send_review_request_email()`) weist
explizit darauf hin, dass es sich um eine einmalige, buchungsbezogene
Nachricht handelt und keine weiteren folgen - grenzt sie damit klarer von
Werbung im Sinne des § 7 UWG ab, auch wenn sie als transaktionsbezogene
Nachricht ohnehin schon keine gesonderte Einwilligung braucht.

`bin/send_abandoned_reminders.php` (gedacht fuer einen **stuendlichen**
statt taeglichen Cronjob, damit die Erinnerung zeitnah nach Ablauf der
eingestellten Stundenzahl rausgeht, nicht erst am naechsten Tag) erinnert
an **unvollstaendige Buchungsanfragen** - analog zu Shopifys "Abandoned
Checkout"-Erinnerung. Der Buchungsassistent legt schon in Schritt 2
(Name/E-Mail/Termin) eine `bookings`-Zeile mit Status `angefragt` an (siehe
Buchungssystem oben); `total_price_cents` bleibt dabei bewusst `NULL`, bis
der Kunde Schritt 5 (Zusammenfassung/Zahlung) tatsaechlich abschliesst - ein
`NULL`-Wert ist also das zuverlaessige Signal fuer "Assistent begonnen, nie
beendet", unabhaengig davon wie weit Design/Extras schon ausgefuellt
wurden. `abandoned_reminder_hours()` (Einstellung, Panel unter
Einstellungen, Standard 24) legt fest, wie lange seit `created_at`
gewartet wird; `bookings.abandoned_reminder_sent_at` verhindert eine
doppelte Mail (nur eine einzige Erinnerung pro Buchung). Admin-erstellte
Buchungen (`admin/booking_new.php`) sind davon nie betroffen, da dort
`total_price_cents` immer sofort gesetzt wird (0 fuer "kostenlos
bestaetigt", der berechnete Preis fuer "Zahlungslink senden") - fuer diese
gibt es bereits eine eigene Zahlungslink-Mail, eine zusaetzliche
"Abandoned"-Erinnerung waere dort nur verwirrend. Die Mail
(`send_abandoned_booking_email()`) verlinkt per `edit_token` zurueck in
den Assistenten (`/buchen?step=3&token=...`), der bisherige Fortschritt
bleibt erhalten; bereits vergangene Eventdaten werden nicht mehr
angeschrieben. Ebenfalls mit Status-Anzeige und manuellem Sende-Knopf in
den Buchungsdetails (nur sichtbar, solange die Buchung tatsaechlich noch
unvollstaendig ist).

## Online-Galerie

Sobald die Fotobox nach dem Event wieder mit dem Internet verbunden ist
(typischerweise nach der Rueckgabe/dem Rueckversand), laedt sie alle
Einzelbilder und Collagen der Session automatisch in eine oeffentliche
Online-Galerie hoch - komplett unabhaengig vom lokalen Speichern/Drucken,
das immer funktioniert, auch ganz ohne Internet (Offline-First bleibt
dadurch unangetastet).

- **Nur bei gebuchter/im Paket inkludierter Online-Galerie.** Das Extra
  "Online-Galerie" (siehe Pakete oben) entscheidet, ob ueberhaupt
  hochgeladen wird - main.py berechnet dafuer beim Start
  `self.gallery_enabled = has_extra(cloudsync.get_extras(),
  EXTRA_ONLINE_GALLERY)` (derselbe `has_extra()`-Helfer wie fuer
  "Einzelne Bilder drucken", siehe Ablauf oben). `finish_session()`
  uebergibt `GalleryUploadWorker.submit()` dafuer bewusst `None` statt der
  echten Buchungs-ID, wenn `self.gallery_enabled` falsch ist - das nutzt
  den bereits vorhandenen No-op-Schutz in `GalleryUploadWorker.submit()`
  (`if not booking_id: return`) als einfachsten Hebel, statt eine
  zusaetzliche Bedingung tiefer im Upload-Code einzubauen. Vorher lief der
  Upload fuer **jede** Buchung, unabhaengig davon ob/wie das Extra gebucht
  war - ein Bug, der mit der Einfuehrung der Pakete mitbehoben wurde.
- **Box-Seite** (`gallery.py`, `GalleryUploadWorker`): eigener QThread,
  parallel zu `OutputWorker`. `finish_session()` (main.py) uebergibt ihm
  eine Kopie (`.copy()`, da parallel zum Speichern in einem zweiten Thread
  verarbeitet - `PIL.Image.save()` ist fuer gleichzeitige Aufrufe auf
  demselben Objekt nicht als threadsicher dokumentiert) jedes Einzelbilds
  und der Collage, zusammen mit der Buchungs-ID aus dem zuletzt
  synchronisierten Cloud-Stand (`cloudsync.get_booking()["id"]`, siehe
  api.php unten). Ohne bekannte Buchung oder Cloud-Zugangsdaten passiert
  nichts. Der Worker schreibt jedes Foto zunaechst atomar in
  `cache/gallery_queue/<booking_id>__<dateiname>.jpg` und versucht sofort
  den Upload per `requests.post` an `upload_photo.php` - schlaegt das fehl
  (kein Internet, Server nicht erreichbar, 5xx), bleibt die Datei liegen
  und wird periodisch (alle 5 Minuten) sowie bei jedem Programmstart
  automatisch erneut versucht. Eine dauerhaft abgelehnte Anfrage (4xx, z.B.
  weil die Box inzwischen einer anderen Buchung neu zugeordnet wurde) wird
  verworfen statt endlos wiederholt zu werden - das Foto bleibt aber in
  jedem Fall lokal auf der Box (und ggf. USB-Stick) gespeichert, nur der
  Galerie-Upload muesste dann von Hand nachgeholt werden.
- **api.php** liefert dafuer zusaetzlich die numerische `id` der aktuellen
  Buchung mit (`bookingData.id`), damit die Box Fotos auch nach einer
  spaeteren Neuzuordnung der Box eindeutig zuordnen kann.
- **Cloud-Seite**: `upload_photo.php` nimmt ein einzelnes Foto entgegen
  (Header `X-API-Key`, Felder `box`/`booking_id`, Datei `photo`) - wie
  frame.php erst nach Pruefung von box_key+api_key, zusaetzlich muss die
  Buchung *aktuell* dieser Box zugeordnet sein (`bookings.box_id`).
  Erzeugt beim ersten Foto einer Buchung einmalig zwei Tokens
  (`ensure_gallery_token()`, analog zu `edit_token`) und legt die Datei
  unter `backend/storage/gallery/<booking_id>/<dateiname>` ab (ausserhalb
  des Webroots, Ordner per `gallery_storage_dir()`/config.php-Schluessel
  `gallery_storage_dir`, siehe config.php.example). `gallery_photos`
  (Migration 0016, `hidden`-Spalte seit Migration 0018) haelt Dateiname
  und Art (`foto`/`collage`) je Buchung fest, `gallery_photo.php` liefert
  ein einzelnes Foto per Token aus (optional `&download=1` fuer "Datei
  speichern unter") - mit dem Gaeste-Token (siehe unten) nie ein
  ausgeblendetes Foto, selbst bei erratenem Dateinamen.
- **Zwei getrennte Links** (Migration 0018, `bookings.gallery_token`/
  `gallery_guest_token`): `gallery_token` ist der **Verwalter-Link** fuer
  die Buchende Person - sieht alle Fotos inkl. ausgeblendeter, kann Fotos
  aus-/einblenden (`gallery_photos.hidden`) und findet auf der Seite selbst
  den Gaeste-Link zum Kopieren/Weitergeben. `gallery_guest_token` ist der
  separate **Gaeste-Link** - rein lesend, zeigt nur nicht ausgeblendete
  Fotos, kein Hinweis auf den Verwalter-Link. Beide fuehren auf dieselbe
  `galerie.php?token=...`, die Rolle ergibt sich rein daraus, gegen welche
  der beiden Spalten der Token passt (`gallery_find_booking()`). Aus-/
  Einblenden ist ein simples POST auf `galerie.php` selbst (PRG-Redirect,
  keine CSRF-Absicherung noetig - der Token selbst ist die Berechtigung,
  wer ihn kennt braucht kein CSRF).
- **`galerie.php`** ist die oeffentliche Galerie-Seite - bewusst in einem
  eigenen dunklen Design (anders als die uebrige, helle Webseite), kein
  Kundenkonto-Login noetig. Zeigt alle (fuer die jeweilige Rolle sichtbaren)
  Fotos als grosses Grid (Collage mit Badge markiert, ausgeblendete Fotos
  fuer den Verwalter abgedunkelt mit eigenem Badge), Klick oeffnet eine
  Lightbox (reines Vanilla-JS, Pfeiltasten-/Klick-Navigation) fuer die
  Grossansicht, jede Kachel und die Lightbox haben einen eigenen Download-
  Knopf. Ein Banner zeigt das automatische Loeschdatum (siehe unten) an -
  fuer beide Rollen, aus Transparenzgruenden. Wurden die Fotos einer
  Buchung bereits geloescht (`bookings.gallery_deleted_at` gesetzt), zeigt
  die Seite statt des leeren Grids einen entsprechenden Hinweis - der Link
  bleibt also verstaendlich statt einfach "nicht gefunden" zu melden.
- **Admin-Panel** (`booking_detail.php`) zeigt bei einer bestaetigten
  Buchung die Anzahl hochgeladener (und ausgeblendeter) Fotos, das
  automatische Loeschdatum, beide Links getrennt (Verwalter-Link mit
  Erklaerung, Gaeste-Link zum manuellen Weitergeben) und einen Knopf
  "Verwalter-Link per Mail an Kunde senden" (`send_gallery_email()` in
  mailer.php - scheitert der Versand mangels SMTP-Konfiguration, bleibt
  das folgenlos, wie bei den anderen Mailversand-Funktionen auch).
- **Automatische Loeschung (DSGVO)**: Einstellung `gallery_retention_days`
  (Panel unter Einstellungen, Standard 30) legt fest, wie viele Tage NACH
  DEM EVENTDATUM die Fotos einer Buchung aufbewahrt werden.
  `bin/purge_expired_galleries.php` (fuer einen taeglichen Cronjob gedacht,
  siehe backend/README.md) loescht dann die Bilddateien, den Bildordner und
  die `gallery_photos`-Zeilen der betroffenen Buchungen und setzt
  `gallery_deleted_at`. Die Tokens selbst bleiben bestehen (siehe oben).
- Die hochgeladenen Fotos enthalten personenbezogene Daten von Event-
  Gaesten - `backend/storage/gallery/` liegt daher wie `storage/frames`/
  `storage/invoices` ausserhalb des Webroots, ist per `.htaccess`
  zusaetzlich gegen Skriptausfuehrung/Directory-Listing abgesichert und
  nicht im Repo (`.gitignore`). Beide Galerie-Links sind unratbar, aber
  ohne Login oeffentlich abrufbar (bewusst, damit auch Gaeste ohne
  Kundenkonto zugreifen koennen) - wer den Gaeste-Link kennt, sieht alle
  nicht ausgeblendeten Fotos der Veranstaltung, wer den Verwalter-Link
  kennt (nur die Buchende Person, per Mail verschickt), zusaetzlich alle
  ausgeblendeten und kann die Sichtbarkeit aendern.

## Lokale Vor-Ort-Galerie
Ergaenzt die Online-Galerie (siehe oben) um einen zweiten, komplett
unabhaengigen Zugangsweg zu denselben Fotos: direkt waehrend des Events,
ganz ohne Internetverbindung, ueber einen WLAN-Hotspot, den die Box selbst
aufspannt. Die Online-Galerie bleibt dabei unveraendert (Upload erst nach
dem Event, sobald wieder Internet da ist) - beide Wege greifen auf
dieselben lokal gespeicherten Fotos zu, schliessen sich aber nicht
gegenseitig aus.

- **`localgallery.py`, `LocalGalleryServer`**: ein eigener, leichtgewichtiger
  HTTP-Server (reine Python-Standardbibliothek `http.server`, keine neue
  Server-Abhaengigkeit) laeuft als Hintergrund-Thread parallel zu
  `OutputWorker`/`GalleryUploadWorker` (`_start_local_gallery()` in
  main.py, gestartet/gestoppt wie die anderen Worker). Ist
  `config.LOCAL_GALLERY_ENABLED` aus oder der Port belegt, bleibt die Box
  trotzdem voll funktionsfaehig - rein zusaetzliche Funktion, darf den
  Hauptablauf nie blockieren.
- **Pro Durchgang statt pro Buchung.** Da an einem Abend viele
  verschiedene Gruppen dieselbe Box nutzen, braeuchte ein Zugang fuer die
  ganze Buchung jeder Gruppe Einblick in die Fotos aller anderen Gruppen -
  stattdessen bekommt **jeder einzelne abgeschlossene Durchgang** (sobald
  die Collage fertig ist, `_build_collage()` in main.py) einen eigenen,
  zufaelligen Token (`localgallery.register_session()`,
  `secrets.token_urlsafe(8)` - unratbar, aber ohne Login, analog zu den
  Online-Galerie-Links). Die Fotos werden dafuer als JPEG-Bytes direkt im
  Speicher gehalten (nicht als Dateipfade), damit der QR-Code sofort
  funktioniert, unabhaengig vom asynchronen Speichern ueber `OutputWorker`.
  Ein Token zeigt ausschliesslich die Fotos genau dieses einen Durchgangs -
  der HTTP-Handler kennt pro Token nur dessen eigene Dateinamen, ein
  Dateiname aus einem anderen Durchgang liefert unter einem fremden Token
  bewusst 404 (per Playwright/direktem HTTP-Test verifiziert).
- **QR-Code auf der COLLAGE-Seite** (main.py, `_show_local_gallery_qr()`,
  Zeile `self.local_gallery_qr_row`): erscheint automatisch, sobald die
  Collage fertig ist, unterhalb des grossen Collage-Bilds und oberhalb der
  Knoepfe "Neu starten"/"Drucken" - unabhaengig davon, ob gedruckt wird
  oder der Drucker gerade ein Problem hat. Schlaegt die QR-Erzeugung aus
  irgendeinem Grund fehl, bleibt die Zeile einfach ausgeblendet
  (`try`/`except` um die ganze Funktion) statt die Collage-Seite
  unbrauchbar zu machen. Wird in `_reset()` wieder versteckt, damit beim
  naechsten Durchgang nicht kurz der QR-Code der vorherigen Gruppe
  aufblitzt.
- **`config.LOCAL_GALLERY_HOST`** (Standard `192.168.137.1`, box.ini
  `[local_gallery] host`): die feste Gateway-Adresse, die Windows'
  eingebauter "Mobiler Hotspot" (basiert auf ICS) immer vergibt - bei
  einem externen Reiserouter statt des eingebauten Hotspots in box.ini
  auf dessen tatsaechliche Adresse umstellen. `LOCAL_GALLERY_PORT`
  (Standard 8743), `LOCAL_GALLERY_SESSION_TTL_SECONDS` (Standard 6h -
  reines Sicherheitsnetz gegen unbegrenztes Speicherwachstum bei sehr
  langen Veranstaltungen, kein echtes Zugriffslimit) ebenfalls ueber
  box.ini anpassbar.
- **Gaeste muessen sich aktiv mit dem Hotspot-WLAN verbinden**, bevor der
  QR-Code funktioniert - das ist rein optisch nicht erkennbar, ein QR-Code
  sieht immer gleich aus. `config.LOCAL_GALLERY_WIFI_SSID`/
  `_WIFI_PASSWORD` (box.ini `[local_gallery] wifi_ssid`/`wifi_password`,
  beide leer = genereller Hinweistext ohne konkreten Namen) lassen deshalb
  den tatsaechlichen WLAN-Namen/Passwort direkt als Text neben dem QR-Code
  anzeigen (`main.py`, Aufbau des `qr_caption`-Labels).
- **Der Windows-Hotspot selbst wird nicht aus `main.py` heraus gesteuert**
  (kein Platz in der Python-Box-Software dafuer, rein ein Windows-/
  Deployment-Thema). Standardmaessig manuelle Einstellung des Betreibers
  vor dem Versand (siehe `deploy/KIOSK_SETUP.md`); optional per
  `deploy/start-mobile-hotspot.ps1` (Windows-Runtime-API, best-effort) als
  eigene geplante Aufgabe automatisierbar, die den Hotspot bei jeder
  Anmeldung einschaltet, falls er noch aus ist - spart das manuelle
  Einschalten vor jedem Event. Bewusster Zielkonflikt dabei: diese Aufgabe
  wuerde den Hotspot auch waehrend des Vorbereitungsmodus nach der
  Rueckgabe wieder einschalten wollen, wenn die Box eigentlich per echtem
  WLAN fuer den Cloud-Sync online sein soll (Hotspot und normale
  Internetverbindung laufen nicht gleichzeitig auf demselben WLAN-Chip) -
  vor einem Cloud-Sync die Aufgabe kurz deaktivieren oder den Hotspot
  danach manuell wieder ausschalten (siehe `deploy/KIOSK_SETUP.md`).
- **Bekannte Einschraenkung: max. 8 gleichzeitige Geraete** am Windows-
  eigenen Mobilen Hotspot (ICS-bedingt, keine offizielle Einstellung zum
  Erhoehen - siehe deploy/KIOSK_SETUP.md fuer den Ersatz per externem
  Reiserouter bei groesseren Feiern) sowie die ungeklaerte Frage, ob sich
  der Hotspot auf der tatsaechlichen Zielhardware (Surface Go/ThinkPad
  X12) auch ganz ohne echte Internetverbindung einschalten laesst (je
  nach Windows-Version/WLAN-Treiber unterschiedlich, siehe Offene Punkte
  unten - vor dem naechsten Event-Einsatz testen).
- **Keine Thumbnails/Komprimierung extra fuers lokale Netz** - die Fotos
  werden in der ohnehin fuer den Druck vorbereiteten Aufloesung
  ausgeliefert (ueber WLAN-Hotspot-Bandbreite kein Problem bei einer
  Handvoll Bildern). Faellt das bei sehr vielen Zusatzformaten/Bildern je
  Durchgang doch ins Gewicht, waere eine zusaetzliche Vorschaugroesse ein
  moeglicher spaeterer Ausbau.

## Startseite: Kundenbewertungen und Illustrationen
Im Panel unter **Bewertungen** (`testimonials.php`/`testimonial_form.php`)
pflegt der Admin echte Kundenstimmen (Name, optional Anlass, 1-5 Sterne,
Zitat) - bewusst ohne Seed-Daten, da erfundene Bewertungen irrefuehrend
waeren. `index.php` zeigt den Abschnitt "Das sagen unsere Kunden" nur, wenn
mindestens eine aktive Bewertung existiert (`fetch_active_testimonials()`),
sonst bleibt er komplett weg statt eine leere Sektion zu zeigen. Eine gute
Quelle fuer echte Zitate: Antworten auf die automatische Bewertungsanfrage
(siehe "Automatische E-Mails" oben).

Die Startseite zeigt ausserdem zwei per PIL gezeichnete Illustrationen
(`public/assets/hero-illustration.png` - Fotobox-Geraet mit Kamera-Icon,
Konfetti und herausragendem Fotostreifen; `photo-strip-illustration.png` -
ein Fotostreifen-Mockup mit vier bunten Motiven) statt echter Kundenfotos,
solange noch keine ausreichende Auswahl an echten, freigegebenen
Event-Fotos vorliegt (siehe "Offene Punkte" unten) - bewusst abstrakt
gezeichnet statt KI-generierter "Fake-Kundenfotos", die faelschlich echte
Personen/Events suggerieren wuerden. Erzeugt von
`backend/tools/generate_homepage_art.py` (kein Laufzeit-Bestandteil,
einmalig auszufuehren, analog zu `generate_presets.py`), nutzt dieselbe
Markenpalette (`#ff6f59`/`#6c5ce7`/`#fffaf5`) und Formsprache (Herz, Stern,
Konfetti) wie die Preset-Rahmen. Sobald echte Event-Fotos mit
Einwilligung der Gaeste vorliegen, sollten diese die Illustrationen
ersetzen.

## Konventionen
- Kommentare und Oberflächentexte auf Deutsch, Bezeichner auf Englisch
- Keine Umlaute in Code-Kommentaren (Encoding-Probleme bei PyInstaller)
- Alles Konfigurierbare gehört in `config.py` oder die Cloud, nicht in den Code
- **Nie von sich aus die Akzentfarbe `--accent` (Rot-Orange, Wert siehe
  `:root` in `site.css`) fuer neu hinzugefuegte Elemente verwenden**, auch nicht als
  Teil eines Farbverlaufs mit `--accent2` - z.B. fuer einen "aktiv"-Zustand
  eines Buttons/Tabs. Stattdessen neutral bleiben (z.B. `var(--dark)` fuer
  einen dunklen hervorgehobenen Zustand). Betrifft nur unaufgefordert
  selbst gewaehlte Gestaltung - wenn der Kunde selbst eine Farbe waehlt
  (z.B. "Akzentfarbe" im Online-Designer, `#designer-accent`), bleibt das
  natuerlich unberuehrt. Ebenso keine zusaetzlichen Begrenzungslinien/
  Rahmen um Elemente einfuegen, die nicht ausdruecklich gewuenscht wurden -
  der Online-Designer zeichnet deshalb z.B. keinen Rahmen mehr um die
  gesamte Design-Flaeche (frueher ein 3px dicker `accent`-farbener
  `strokeRect()` um das ganze Canvas).
- **Farbkontrast (WCAG AA)**: `--accent`/`--accent-dark` in `site.css`
  wurden bewusst von den urspruenglichen helleren Toenen (`#ff6f59`/
  `#e8563f`) auf `#c0392b`/`#a52f1f` abgedunkelt - weisser Text auf dem
  urspruenglichen Orange-Verlauf (`.button`, `button`, `.btn-gradient`,
  `.promo-banner`, `.cat-tab.active`, Stepper-Kreise u.a.) erreichte am
  Orange-Ende nur ca. 2,7:1 Kontrast statt der geforderten 4,5:1 (normale
  Textgroesse). `--muted` wurde ebenso von `#7d7490` auf `#736a94`
  abgedunkelt (vorher knapp unter 4,5:1 auf dem Seitenhintergrund). Bei
  neuen Farben/Button-Stilen immer den Kontrast von Text gegen seinen
  Hintergrund pruefen (mind. 4,5:1 fuer normalen, 3:1 fuer grossen/fetten
  Text ab 18,66px), nicht nur auf Markenkonsistenz achten.
- **Icon-only-Buttons** (Lightbox-Schliessen/-Pfeile in `galerie.php`,
  Kalender-Vor/Zurueck in `buchen.php`, Mobil-Menue in `_site_header.php`)
  bekommen immer ein `aria-label`, das die Funktion in Worten nennt (z.B.
  "Vorheriges Foto") - ein blosses Pfeil-/Kreuz-Symbol ohne sichtbaren Text
  ist fuer Screenreader sonst bedeutungslos.

## Windows-Setup (Autostart/Kiosk)
`deploy/windows-kiosk-setup.ps1` (siehe `deploy/KIOSK_SETUP.md`) richtet
pro Box einmalig automatischen Login, automatischen App-Start beim
Anmelden (mit Neustart bei Absturz) und ein paar Kiosk-Einstellungen ein,
u.a. die Windows-Taste per Registry-Scancode-Map deaktivieren (Qt selbst
kann sie nicht abfangen).

## Offene Punkte
- Absender-"Profilbild" neben `info@snapolino.de` (z.B. in Gmail) ist keine
  Code-Frage, sondern Konto-/Domain-Einstellung - noch nicht eingerichtet:
  Gravatar (gravatar.com-Konto fuer die Adresse, Logo hochladen - wirkt in
  Outlook/Apple Mail/Thunderbird), Google-Konto-Profilbild (falls das
  Postfach ueber Google Workspace laeuft) oder BIMI (zeigt das Logo bei
  DMARC-Enforcement in Gmail/Yahoo u.a. an, braucht i.d.R. ein teures
  verifiziertes Markenzertifikat - fuer die aktuelle Groesse eher nicht
  lohnend).
- Galerie-Fotos koennen nur einzeln heruntergeladen werden, kein
  "Alle als ZIP herunterladen"
- Lokale Vor-Ort-Galerie (siehe oben): ungeklaert, ob sich Windows' Mobiler
  Hotspot auf der tatsaechlichen Zielhardware auch ganz ohne echte
  Internetverbindung einschalten laesst (je nach Windows-Version/WLAN-
  Treiber unterschiedlich) - vor dem naechsten Event-Einsatz testen
  (Internet trennen, Hotspot versuchsweise einschalten). Ausserdem fest auf
  max. 8 gleichzeitige Geraete begrenzt (Windows-ICS-Limit, keine offizielle
  Einstellung zum Erhoehen) - bei groesseren Feiern ggf. externer
  Reiserouter statt des eingebauten Hotspots noetig (siehe
  deploy/KIOSK_SETUP.md).
- Startseite zeigt aktuell gezeichnete Illustrationen statt echter
  Kundenfotos (siehe "Startseite: Kundenbewertungen und Illustrationen"
  oben) - sollte durch echte, mit Einwilligung freigegebene Event-Fotos
  ersetzt werden, sobald genug davon vorliegen (z.B. aus der Online-Galerie)
- Vollständiger Windows-Kiosk-Modus ohne sichtbaren Desktop/Explorer
  (bräuchte Shell Launcher, also Windows 11 Enterprise/Education) -
  `set_taskbar_visible()` blendet immerhin die Taskleiste waehrend des
  Betriebs aus, bleibt aber bei einem Absturz ohne sauberes `closeEvent()`
  bis zum naechsten Explorer-/Windows-Neustart versteckt
- `printer_status_message()`/`printer_ready()` fragen inzwischen sowohl die
  klassischen Windows-Statusflags als auch WMI (`Win32_Printer.DetectedErrorState`)
  ab, und `output.py` wartet nach jedem Druckauftrag zusaetzlich auf dessen
  Job-Status (`hardware.job_status()`), weil manche Fotodrucker-Treiber
  (u.a. der Selphy CP1500) ein Problem wie eine entnommene Papierkassette
  erst dort und nicht im globalen Druckerstatus zeigen. Trotzdem nicht bei
  jedem Treiber zuverlässig/vollstaendig - `python hardware.py [Druckername]`
  auf dem Geraet mit dem Drucker gibt alle Rohwerte aller drei Quellen aus,
  falls ein Fehlerzustand weiterhin nicht erkannt wird. Das Speichern aller
  Fotos ist davon aber bewusst unabhaengig (siehe "Ablauf" oben) - selbst
  wenn der Drucker gar nicht oder falsch erkannt wird, landen alle
  Einzelbilder und die Collage trotzdem auf der Platte, nur der Ausdruck
  haengt dann am Popup fest.
- Automatische Löschung nach einer Frist gibt es bisher nur für die
  Online-Galerie-Fotos (siehe oben, `gallery_retention_days`) - lokale
  Fotos auf der Box selbst (`ausgabe/`-Ordner, USB-Kopien) sowie ein
  umfassendes AVV/DSGVO-Konzept fürs Gesamtsystem fehlen noch
- Mehrere Boxen im Buchungssystem (aktuell fest auf eine Box ausgelegt)
- Online-Designer: Elemente (Text/Sticker/Bild) lassen sich nicht rotieren,
  nur verschieben/skalieren
- Stripe-Webhook-Verarbeitung ist synchron (Mailversand laeuft direkt in
  der Webhook-Antwort) - bei SMTP-Ausfaellen haengt das die
  Stripe-Antwortzeit hoch, ohne die Bestaetigung selbst zu verhindern
  (die Buchung ist trotzdem bestaetigt, nur die Mail fehlt und muesste
  manuell nachverschickt werden)
- Schlaegt die automatische Rueckerstattung/Stornorechnung beim Stornieren
  einer bezahlten Buchung bei Stripe fehl, gibt es noch keinen
  automatischen Retry - nur eine Warnung im Log/in `booking_detail.php`,
  der Admin muss es von Hand im Stripe-Dashboard nachholen
- Storniert eine bereits bezahlte Buchung mit noch offenen (nicht
  bezahlten) Zusatzzahlungen (`booking_addon_charges`) hebt diese nicht
  automatisch auf - die veraltete Zahlungslink-Mail bliebe gueltig,
  muesste der Admin von Hand im Stripe-Dashboard deaktivieren