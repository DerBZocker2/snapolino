<?php
declare(strict_types=1);

require_once __DIR__ . '/db.php';
// Fuer send_referral_reward_email() in reward_referral_owner_if_applicable()
// unten - assign_box_and_confirm() (und damit dieser Pfad) wird auch vom
// Admin-Panel (assign_box.php) aufgerufen, das mailer.php sonst nicht laedt.
require_once __DIR__ . '/mailer.php';

function random_key(int $bytes = 20): string
{
    return bin2hex(random_bytes($bytes));
}

// Haengt einen Versions-Query-Parameter an eine Asset-URL (CSS/JS), der sich
// bei jeder Aenderung der Datei automatisch mitaendert. Ohne das liefern
// CDNs/Browser (z.B. Cloudflares Standard-Edge-Cache fuer .css/.js) nach
// einem Deploy oft tagelang die alte Version aus, waehrend .php-Seiten
// laengst aktuell sind - sichtbar an einem kaputt wirkenden Layout mit
// neuer HTML-Struktur, aber altem Stylesheet.
function asset_url(string $urlPath, string $fsPath): string
{
    $version = is_file($fsPath) ? (string) filemtime($fsPath) : '0';

    return $urlPath . '?v=' . $version;
}

// Schlichte, selbst gezeichnete Strich-Icons fuer die oeffentliche Seite -
// analog zu nav_icon() im Admin-Panel (admin/_header.php): inline <svg>
// statt externer Icon-Bibliothek/Icon-Font (kein Asset-/Lizenzthema) statt
// Emoji, die je nach Betriebssystem/Browser unterschiedlich aussehen und
// nicht zur eigenen Formensprache passen.
function site_icon(string $name): string
{
    $paths = [
        'layout' => '<rect x="3" y="3" width="8" height="8" rx="1"/><rect x="13" y="3" width="8" height="8" rx="1"/><rect x="3" y="13" width="8" height="8" rx="1"/><rect x="13" y="13" width="8" height="8" rx="1"/>',
        'brush' => '<path d="M14.5 4.5 19.5 9.5"/><path d="M4 20l3-6 9-9 3 3-9 9-6 3z"/>',
        'upload' => '<path d="M12 16V4"/><path d="M7 9l5-5 5 5"/><path d="M4 16v3a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-3"/>',
        'quote' => '<path d="M7 7a4 4 0 0 0-4 4v2a2 2 0 0 0 2 2h2v2a2 2 0 0 1-2 2"/><path d="M17 7a4 4 0 0 0-4 4v2a2 2 0 0 0 2 2h2v2a2 2 0 0 1-2 2"/>',
    ];
    return '<svg viewBox="0 0 24 24" aria-hidden="true">' . ($paths[$name] ?? '') . '</svg>';
}

// Bestaetigt eine Buchung und weist ihr eine Box zu (bei genau einer Box
// automatisch, sonst muss $boxId uebergeben werden). Ueberfuehrt die
// gewuenschten Layouts nach box_layouts und erhoeht die config_version -
// gemeinsam genutzt vom Admin-Panel (manuelles Bestaetigen) und dem
// Stripe-Webhook (automatisches Bestaetigen nach Zahlung). Gibt false
// zurueck, wenn keine eindeutige Box bestimmt werden konnte.
function assign_box_and_confirm(int $bookingId, int $boxId = 0): bool
{
    if ($boxId <= 0) {
        $boxes = db()->query('SELECT id FROM boxes ORDER BY name')->fetchAll();
        if (count($boxes) !== 1) {
            return false;
        }
        $boxId = (int) $boxes[0]['id'];
    }

    $stmt = db()->prepare('SELECT status, coupon_code FROM bookings WHERE id = ?');
    $stmt->execute([$bookingId]);
    $before = $stmt->fetch();

    db()->beginTransaction();

    // Eine Box darf immer nur genau einer Buchung zugeordnet sein - sonst
    // liefert api.php (box_id = ? AND status = 'bestaetigt', sortiert nach
    // Eventdatum) ggf. weiterhin eine alte Buchung an die Box aus, obwohl
    // sie laengst einer neuen zugeordnet wurde: wird eine Box per Drag &
    // Drop direkt einer anderen Buchung zugewiesen, ohne vorher "Zuordnung
    // aufheben" auf der alten zu klicken, blieb deren box_id bisher
    // faelschlich bestehen - zwei "bestaetigt"-Buchungen zeigten dann
    // gleichzeitig auf dieselbe Box, und je nach Eventdatum-Reihenfolge
    // gewann die alte statt der neuen.
    db()->prepare('UPDATE bookings SET box_id = NULL WHERE box_id = ? AND id != ?')
        ->execute([$boxId, $bookingId]);

    db()->prepare("UPDATE bookings SET status = 'bestaetigt', box_id = ? WHERE id = ?")
        ->execute([$boxId, $bookingId]);

    $stmt = db()->prepare('SELECT layout_id FROM booking_layouts WHERE booking_id = ?');
    $stmt->execute([$bookingId]);
    $layoutIds = $stmt->fetchAll(PDO::FETCH_COLUMN);

    // Erst loeschen, dann neu einfuegen (nicht additiv) - sonst blieben
    // Layouts einer vorherigen Buchung, die dieser Box zugeordnet war,
    // dauerhaft auf der Box sichtbar, auch wenn die neue Buchung sie gar
    // nicht gewaehlt hat. Eine Box gehoert immer nur der aktuell
    // zugeordneten Buchung.
    db()->prepare('DELETE FROM box_layouts WHERE box_id = ?')->execute([$boxId]);
    $ins = db()->prepare('INSERT INTO box_layouts (box_id, layout_id, sort_order) VALUES (?, ?, 0)');
    foreach ($layoutIds as $layoutId) {
        $ins->execute([$boxId, (int) $layoutId]);
    }

    // Gutschein-Einloesung erst zaehlen, wenn die Buchung wirklich bestaetigt
    // wird (bezahlt oder Admin bestaetigt eine Angebots-Buchung) - nicht
    // schon beim blossen Eintippen im Assistenten, und nur einmal pro Buchung.
    $firstConfirmation = $before && $before['status'] !== 'bestaetigt';
    if ($firstConfirmation && !empty($before['coupon_code'])) {
        db()->prepare('UPDATE coupons SET redemption_count = redemption_count + 1 WHERE code = ?')
            ->execute([$before['coupon_code']]);
    }

    bump_box_version($boxId);
    db()->commit();

    // Empfehlungsprogramm: eigenen Empfehlungscode anlegen und, falls diese
    // Buchung selbst mit einem fremden Empfehlungscode bezahlt hat, die
    // werbende Person belohnen. Erst nach dem Commit (Mailversand ist ein
    // Netzwerkaufruf, soll keine offene Transaktion blockieren), und nur bei
    // der allerersten Bestaetigung dieser Buchung.
    if ($firstConfirmation) {
        ensure_referral_coupon_for_booking($bookingId);
        if (!empty($before['coupon_code'])) {
            reward_referral_owner_if_applicable($bookingId, (string) $before['coupon_code']);
        }
    }

    return true;
}

// Erhoeht die config_version einer einzelnen Box, z.B. nach Aenderung
// der zugeordneten Layouts.
function bump_box_version(int $boxId): void
{
    $stmt = db()->prepare('UPDATE boxes SET config_version = config_version + 1 WHERE id = ?');
    $stmt->execute([$boxId]);
}

// Erhoeht die config_version aller Boxen, denen dieses Layout zugeordnet
// ist, z.B. nach Bearbeitung von Rahmen oder Slot-Koordinaten.
function bump_boxes_for_layout(int $layoutId): void
{
    $stmt = db()->prepare(
        'UPDATE boxes SET config_version = config_version + 1
         WHERE id IN (SELECT box_id FROM box_layouts WHERE layout_id = ?)'
    );
    $stmt->execute([$layoutId]);
}

// Nach einer nachtraeglichen Admin-Aenderung an einer bereits einer Box
// zugeordneten Buchung (siehe admin/booking_detail.php): neu gewuenschte
// Layouts nach box_layouts uebertragen (wie beim urspruenglichen
// Bestaetigen, siehe assign_box_and_confirm()) und die config_version in
// jedem Fall erhoehen, damit auch reine Extra-/Datumsaenderungen (die
// api.php dynamisch mitliefert, aber am ?since-Preflight vorbei stumpf
// gecacht bleiben wuerden) beim naechsten Sync tatsaechlich ankommen.
function sync_booking_to_box(int $bookingId): void
{
    $stmt = db()->prepare('SELECT box_id FROM bookings WHERE id = ?');
    $stmt->execute([$bookingId]);
    $boxId = (int) $stmt->fetchColumn();
    if ($boxId <= 0) {
        return;
    }

    $stmt = db()->prepare('SELECT layout_id FROM booking_layouts WHERE booking_id = ?');
    $stmt->execute([$bookingId]);
    $layoutIds = $stmt->fetchAll(PDO::FETCH_COLUMN);

    // Wie in assign_box_and_confirm(): erst loeschen, dann neu einfuegen,
    // damit ein bei der Admin-Bearbeitung entferntes Zusatzformat auch
    // wirklich von der Box verschwindet statt nur ergaenzt zu werden.
    db()->prepare('DELETE FROM box_layouts WHERE box_id = ?')->execute([$boxId]);
    $ins = db()->prepare('INSERT INTO box_layouts (box_id, layout_id, sort_order) VALUES (?, ?, 0)');
    foreach ($layoutIds as $layoutId) {
        $ins->execute([$boxId, (int) $layoutId]);
    }

    bump_box_version($boxId);
}

function money_from_cents(int $cents): string
{
    return number_format($cents / 100, 2, ',', '.') . ' EUR';
}

// DateTime::format('l') liefert immer englische Wochentagsnamen, unabhaengig
// von setlocale() - deshalb hier per Hand uebersetzt statt ueber Locale.
function german_weekday(DateTimeInterface $date): string
{
    $names = [
        'Monday' => 'Montag', 'Tuesday' => 'Dienstag', 'Wednesday' => 'Mittwoch',
        'Thursday' => 'Donnerstag', 'Friday' => 'Freitag', 'Saturday' => 'Samstag',
        'Sunday' => 'Sonntag',
    ];

    return $names[$date->format('l')] ?? $date->format('l');
}

// Laedt ein Layout inkl. seiner Slot-Koordinaten (sortiert nach slot_index).
function fetch_layout_with_slots(int $layoutId): ?array
{
    $stmt = db()->prepare('SELECT * FROM layouts WHERE id = ?');
    $stmt->execute([$layoutId]);
    $layout = $stmt->fetch();
    if (!$layout) {
        return null;
    }

    $stmt = db()->prepare('SELECT * FROM layout_slots WHERE layout_id = ? ORDER BY slot_index');
    $stmt->execute([$layoutId]);
    $layout['slots'] = $stmt->fetchAll();
    return $layout;
}

// Kundendesigns (Upload/Online-Designer, is_custom=1) sind nur der jeweiligen
// Buchung zugeordnet und sollen nicht in der oeffentlichen Galerie oder im
// allgemeinen Panel bei anderen Kunden auftauchen.
function fetch_all_layouts(bool $includeCustom = false): array
{
    $sql = 'SELECT * FROM layouts';
    if (!$includeCustom) {
        $sql .= ' WHERE is_custom = 0';
    }
    $sql .= ' ORDER BY is_default DESC, name';

    return db()->query($sql)->fetchAll();
}

// ---------- Eigene Kundendesigns (Upload/Online-Designer) ----------

// Prueft eine hochgeladene Datei aus $_FILES auf Groesse/Format. Liefert
// null wenn alles passt, sonst eine deutsche Fehlermeldung fuers Formular.
function validate_custom_design_upload(?array $file): ?string
{
    if (!$file || ($file['error'] ?? UPLOAD_ERR_NO_FILE) === UPLOAD_ERR_NO_FILE) {
        return 'Bitte eine Datei auswählen.';
    }
    if ($file['error'] === UPLOAD_ERR_INI_SIZE || $file['error'] === UPLOAD_ERR_FORM_SIZE) {
        return 'Die Datei ist zu groß für den Server (siehe upload_max_filesize in php.ini).';
    }
    if ($file['error'] !== UPLOAD_ERR_OK) {
        return 'Der Upload ist fehlgeschlagen. Bitte die Datei erneut auswählen.';
    }
    if ($file['size'] > 10 * 1024 * 1024) {
        return 'Die Datei ist zu groß (maximal 10 MB).';
    }
    $info = @getimagesize($file['tmp_name']);
    if (!$info || $info[2] !== IMAGETYPE_PNG) {
        return 'Bitte eine PNG-Datei hochladen.';
    }
    $ratio = $info[0] / $info[1];
    if ($ratio < 1.35 || $ratio > 1.7) {
        return 'Das Bild sollte im Querformat mit Seitenverhältnis 3:2 sein (wie ' . $info[0] . '×' . $info[1] . ' passt nicht), damit es zum 10x15cm-Ausdruck passt.';
    }
    return null;
}

// Sucht in einer PNG-Datei zusammenhaengende transparente Bereiche - das
// sind die Fotoflaechen, die der Kunde beim Gestalten seines Rahmens frei
// gelassen hat. Arbeitet auf einem verkleinerten Raster (Performance) und
// skaliert die gefundenen Rechtecke danach wieder auf die echte Aufloesung
// hoch. Liefert null, wenn keine brauchbaren Bereiche gefunden wurden.
function detect_transparent_slots(string $path, int $maxSlots = 12): ?array
{
    $info = @getimagesize($path);
    if (!$info || $info[2] !== IMAGETYPE_PNG) {
        return null;
    }
    [$width, $height] = $info;

    $img = @imagecreatefrompng($path);
    if (!$img) {
        return null;
    }
    imagepalettetotruecolor($img);
    imagealphablending($img, false);
    imagesavealpha($img, true);

    $stride = max(1, (int) ceil(max($width, $height) / 400));
    $gw = (int) ceil($width / $stride);
    $gh = (int) ceil($height / $stride);

    $transparent = array_fill(0, $gw * $gh, false);
    for ($gy = 0; $gy < $gh; $gy++) {
        $py = min($gy * $stride, $height - 1);
        for ($gx = 0; $gx < $gw; $gx++) {
            $px = min($gx * $stride, $width - 1);
            $rgba = imagecolorat($img, $px, $py);
            $alpha = ($rgba >> 24) & 0x7F; // GD: 0 = deckend, 127 = komplett transparent
            $transparent[$gy * $gw + $gx] = $alpha >= 100;
        }
    }
    imagedestroy($img);

    $visited = array_fill(0, $gw * $gh, false);
    $components = [];
    for ($sy = 0; $sy < $gh; $sy++) {
        for ($sx = 0; $sx < $gw; $sx++) {
            $startIdx = $sy * $gw + $sx;
            if (!$transparent[$startIdx] || $visited[$startIdx]) {
                continue;
            }

            $stack = [[$sx, $sy]];
            $visited[$startIdx] = true;
            $minX = $maxX = $sx;
            $minY = $maxY = $sy;
            $area = 0;

            while ($stack) {
                [$cx, $cy] = array_pop($stack);
                $area++;
                $minX = min($minX, $cx);
                $maxX = max($maxX, $cx);
                $minY = min($minY, $cy);
                $maxY = max($maxY, $cy);

                foreach ([[1, 0], [-1, 0], [0, 1], [0, -1]] as [$dx, $dy]) {
                    $nx = $cx + $dx;
                    $ny = $cy + $dy;
                    if ($nx < 0 || $nx >= $gw || $ny < 0 || $ny >= $gh) {
                        continue;
                    }
                    $nidx = $ny * $gw + $nx;
                    if ($transparent[$nidx] && !$visited[$nidx]) {
                        $visited[$nidx] = true;
                        $stack[] = [$nx, $ny];
                    }
                }
            }

            if ($area < 12) {
                continue; // Rauschen/Anti-Aliasing-Reste ignorieren
            }
            $components[] = [
                'x' => (int) round($minX * $stride),
                'y' => (int) round($minY * $stride),
                'width' => (int) round(($maxX - $minX + 1) * $stride),
                'height' => (int) round(($maxY - $minY + 1) * $stride),
                'area' => $area,
            ];
        }
    }

    if (!$components) {
        return null;
    }

    usort($components, static fn (array $a, array $b) => $b['area'] <=> $a['area']);
    $components = array_slice($components, 0, $maxSlots);

    $bucket = max(1, (int) round($height * 0.04));
    usort($components, static function (array $a, array $b) use ($bucket) {
        return intdiv((int) $a['y'], $bucket) <=> intdiv((int) $b['y'], $bucket) ?: $a['x'] <=> $b['x'];
    });

    return ['width' => $width, 'height' => $height, 'slots' => array_values($components)];
}

// Loescht alle eigenen Kundendesigns (Upload/Online-Designer) einer Buchung
// samt Rahmen-Datei - genutzt sowohl beim Ersetzen durch ein neues eigenes
// Design als auch beim Wechsel zurueck auf die Fertige-Vorlage-Galerie,
// damit keine Karteileichen in storage/frames uebrig bleiben.
function delete_custom_layouts_for_booking(int $bookingId): void
{
    $cfg = backend_config();
    $storageDir = rtrim($cfg['storage_dir'], '/');

    $stmt = db()->prepare(
        "SELECT l.id, l.frame_file FROM booking_layouts bl
         INNER JOIN layouts l ON l.id = bl.layout_id
         WHERE bl.booking_id = ? AND l.is_custom = 1"
    );
    $stmt->execute([$bookingId]);
    foreach ($stmt->fetchAll() as $row) {
        db()->prepare('DELETE FROM layouts WHERE id = ?')->execute([(int) $row['id']]);
        $file = $storageDir . '/' . basename((string) $row['frame_file']);
        if (is_file($file)) {
            @unlink($file);
        }
    }
}

// Prueft vom Online-Designer eingesandte Slot-Positionen (nachdem der
// Kunde die Fotoflaechen im Editor verschoben hat). Liefert normalisierte
// Slots oder null, wenn die Daten nicht plausibel sind (z.B. manipuliert) -
// der Aufrufer faellt dann auf die Basis-Layout-Slots zurueck.
function validate_custom_slots(mixed $raw, int $canvasWidth, int $canvasHeight): ?array
{
    if (!is_string($raw) || $raw === '') {
        return null;
    }
    $slots = json_decode($raw, true);
    if (!is_array($slots) || !$slots) {
        return null;
    }

    $result = [];
    foreach ($slots as $slot) {
        if (!is_array($slot)) {
            return null;
        }
        foreach (['x', 'y', 'width', 'height'] as $field) {
            if (!isset($slot[$field]) || !is_numeric($slot[$field])) {
                return null;
            }
        }
        $x = (int) round((float) $slot['x']);
        $y = (int) round((float) $slot['y']);
        $width = (int) round((float) $slot['width']);
        $height = (int) round((float) $slot['height']);

        if ($width <= 0 || $height <= 0 || $x < 0 || $y < 0 || $x + $width > $canvasWidth || $y + $height > $canvasHeight) {
            return null;
        }

        $result[] = ['x' => $x, 'y' => $y, 'width' => $width, 'height' => $height];
    }

    return $result;
}

// Legt aus einer fertigen PNG-Datei (Upload oder vom Online-Designer
// exportiert) ein neues Layout an, direkt einer Buchung zugeordnet. Ein
// vorheriges eigenes Design derselben Buchung wird ersetzt statt
// angehaeuft (samt Datei), damit beim mehrfachen Ausprobieren keine
// Karteileichen in storage/frames uebrig bleiben.
function save_custom_layout_for_booking(int $bookingId, string $sourcePath, array $slots, int $canvasWidth, int $canvasHeight, string $name): int
{
    $cfg = backend_config();
    $storageDir = rtrim($cfg['storage_dir'], '/');
    $frameFile = 'custom_' . random_key(16) . '.png';

    if (!copy($sourcePath, $storageDir . '/' . $frameFile)) {
        throw new RuntimeException('Konnte Design nicht speichern.');
    }

    db()->beginTransaction();

    delete_custom_layouts_for_booking($bookingId);

    $stmt = db()->prepare(
        'INSERT INTO layouts (name, slot_count, canvas_width, canvas_height, frame_file, is_default, is_custom, surcharge_cents)
         VALUES (?, ?, ?, ?, ?, 0, 1, 0)'
    );
    $stmt->execute([$name, count($slots), $canvasWidth, $canvasHeight, $frameFile]);
    $layoutId = (int) db()->lastInsertId();

    $slotStmt = db()->prepare('INSERT INTO layout_slots (layout_id, slot_index, x, y, width, height) VALUES (?, ?, ?, ?, ?, ?)');
    foreach (array_values($slots) as $i => $slot) {
        $slotStmt->execute([$layoutId, $i, (int) $slot['x'], (int) $slot['y'], (int) $slot['width'], (int) $slot['height']]);
    }

    db()->prepare('INSERT INTO booking_layouts (booking_id, layout_id) VALUES (?, ?)')->execute([$bookingId, $layoutId]);

    db()->commit();

    return $layoutId;
}

// ---------- Online-Galerie ----------

// Ordner fuer hochgeladene Event-Fotos (siehe upload_photo.php/gallery_photo.php).
// Eigener Konfigurationsschluessel, mit Fallback auf einen Ordner neben
// storage_dir - so funktioniert es auch, solange config.php auf dem Server
// noch nicht um gallery_storage_dir ergaenzt wurde.
function gallery_storage_dir(): string
{
    $cfg = backend_config();
    if (!empty($cfg['gallery_storage_dir'])) {
        return rtrim($cfg['gallery_storage_dir'], '/');
    }
    return rtrim(dirname(rtrim($cfg['storage_dir'], '/')), '/') . '/gallery';
}

// Erzeugt beim ersten Foto-Upload einer Buchung einmalig zwei unratbare
// Tokens fuer die oeffentliche Galerie (siehe galerie.php) - analog zu
// edit_token bei buchen.php. gallery_token ist der Verwalter-Link (Fotos
// ausblenden, sieht auch ausgeblendete Fotos und den Gaeste-Link),
// gallery_guest_token der separate, read-only Link zum Weitergeben an
// Gaeste. Bereits vorhandene Tokens bleiben unveraendert, damit einmal
// verschickte Links (Mail an den Kunden, ggf. von ihm weitergeleitet)
// weiter gelten. Gibt den Verwalter-Token zurueck.
function ensure_gallery_token(int $bookingId): string
{
    $stmt = db()->prepare('SELECT gallery_token, gallery_guest_token FROM bookings WHERE id = ?');
    $stmt->execute([$bookingId]);
    $row = $stmt->fetch();
    $token = (string) ($row['gallery_token'] ?? '');
    $guestToken = (string) ($row['gallery_guest_token'] ?? '');
    if ($token !== '' && $guestToken !== '') {
        return $token;
    }

    $token = $token !== '' ? $token : random_key(24);
    $guestToken = $guestToken !== '' ? $guestToken : random_key(24);
    db()->prepare('UPDATE bookings SET gallery_token = ?, gallery_guest_token = ? WHERE id = ?')
        ->execute([$token, $guestToken, $bookingId]);
    return $token;
}

// Absicherung fuer den (in der Praxis seltenen) Fall, dass eine Buchung
// noch einen Verwalter- aber keinen Gaeste-Token hat (z.B. vor Migration
// 0018 bereits erste Fotos hochgeladen). Ruft dafuer ensure_gallery_token()
// auf, statt die Erzeugungslogik zu duplizieren.
function ensure_gallery_guest_token(int $bookingId): string
{
    $stmt = db()->prepare('SELECT gallery_guest_token FROM bookings WHERE id = ?');
    $stmt->execute([$bookingId]);
    $token = (string) $stmt->fetchColumn();
    if ($token !== '') {
        return $token;
    }

    ensure_gallery_token($bookingId);
    $stmt->execute([$bookingId]);
    return (string) $stmt->fetchColumn();
}

function gallery_url(string $galleryToken): string
{
    $cfg = backend_config();
    return rtrim($cfg['base_url'], '/') . '/galerie?token=' . rawurlencode($galleryToken);
}

function gallery_guest_url(string $guestToken): string
{
    $cfg = backend_config();
    return rtrim($cfg['base_url'], '/') . '/galerie?token=' . rawurlencode($guestToken);
}

// Tage NACH DEM EVENTDATUM, nach denen bin/purge_expired_galleries.php die
// Galerie-Fotos einer Buchung endgueltig loescht (DSGVO), im Panel unter
// Einstellungen editierbar.
function gallery_retention_days(): int
{
    return max(1, (int) get_setting('gallery_retention_days', '30'));
}

function gallery_deletion_date(string $eventDate): DateTimeImmutable
{
    return (new DateTimeImmutable($eventDate))->modify('+' . gallery_retention_days() . ' days');
}

// Tage VOR DEM EVENTDATUM, ab denen bin/send_event_reminders.php die
// automatische Erinnerungsmail verschickt, im Panel unter Einstellungen
// editierbar.
function reminder_days_before_event(): int
{
    return max(0, (int) get_setting('reminder_days_before_event', '7'));
}

// Bis zu wie vielen Tagen vor dem Eventdatum eine bereits bestaetigte
// Buchung fuer den Kunden noch aenderbar bleibt, siehe
// booking_customer_editable() in includes/customer_auth.php.
function design_edit_deadline_days(): int
{
    return max(0, (int) get_setting('design_edit_deadline_days', '7'));
}

// 4-stellige, ueber den Ziffernblock der Box leicht eintippbare PIN je
// Buchung (nicht je Box) - schuetzt dort den Bereich zum nachtraeglichen
// Aktivieren/Deaktivieren der eigenen Design-Layouts. Keine
// Login-Zugangsdaten, daher genuegt eine kurze numerische PIN ohne
// Eindeutigkeitspruefung ueber alle Buchungen hinweg.
function generate_customer_pin(): string
{
    return str_pad((string) random_int(0, 9999), 4, '0', STR_PAD_LEFT);
}

// Tage NACH DEM EVENTDATUM, ab denen bin/send_review_requests.php die
// automatische Bewertungsanfrage verschickt, im Panel unter Einstellungen
// editierbar.
function review_request_days_after_event(): int
{
    return max(0, (int) get_setting('review_request_days_after_event', '3'));
}

// Stunden NACH DEM ANLEGEN einer Buchungsanfrage, ab denen
// bin/send_abandoned_reminders.php eine Erinnerungsmail verschickt, falls
// der Buchungsassistent nie bis Schritt 5 (Zusammenfassung/Zahlung)
// abgeschlossen wurde - erkennbar an total_price_cents IS NULL, das wird
// erst dort gesetzt (siehe buchen.php). Analog zu Shopifys "Abandoned
// Checkout"-Erinnerung, im Panel unter Einstellungen editierbar.
function abandoned_reminder_hours(): int
{
    return max(1, (int) get_setting('abandoned_reminder_hours', '24'));
}

// Link zur Google-Bewertungsseite fuer die Bewertungsanfrage-Mail, im Panel
// unter Einstellungen editierbar - leer = Mail ohne Bewertungslink-Knopf.
function google_review_url(): string
{
    return (string) get_setting('google_review_url', '');
}

// ---------- Buchungen ----------

// Eine Box ist ab Versand bis Rueckversand blockiert, nicht nur am
// Eventtag selbst. Fester Puffer vor und nach dem Eventdatum.
const BOOKING_BUFFER_DAYS = 3;

const BOOKING_STATUSES = ['angefragt', 'bestaetigt', 'abgelehnt', 'storniert'];

const BOOKING_STATUS_LABELS = [
    'angefragt'  => 'Angefragt',
    'bestaetigt' => 'Bestätigt',
    'abgelehnt'  => 'Abgelehnt',
    'storniert'  => 'Storniert',
];

function booking_status_label(string $status): string
{
    return BOOKING_STATUS_LABELS[$status] ?? $status;
}

// Blockierter Zeitraum (inkl. Versand-Puffer) fuer ein Eventdatum.
function booking_block_range(string $eventDate): array
{
    $event = new DateTimeImmutable($eventDate);
    return [
        $event->modify('-' . BOOKING_BUFFER_DAYS . ' days')->format('Y-m-d'),
        $event->modify('+' . BOOKING_BUFFER_DAYS . ' days')->format('Y-m-d'),
    ];
}

// Spaetester Termin, um die Box rechtzeitig vor dem Event loszuschicken -
// rein informativ fuers Admin-Panel, keine eigene DB-Spalte noetig.
function booking_ship_date(string $eventDate): DateTimeImmutable
{
    return (new DateTimeImmutable($eventDate))->modify('-' . BOOKING_BUFFER_DAYS . ' days');
}

// Pauschalierte Stornogebuehr nach AGB Ziffer 8, gestaffelt nach Vorlaufzeit
// vor dem Eventdatum - haelt den Code deckungsgleich mit dem AGB-Text
// (agb.php #s8). Liefert den Prozentsatz des Mietpreises, den Snapolino bei
// einer Stornierung durch den Mieter als Entschaedigung einbehaelt; der Rest
// wird erstattet (siehe cancel_booking() in payments.php). Bereits
// vergangene Eventdaten zaehlen wie "unter 14 Tage" (hoechste Stufe).
function booking_cancellation_fee_percent(string $eventDate): int
{
    $today = new DateTimeImmutable('today');
    $event = new DateTimeImmutable($eventDate);
    $daysUntil = (int) floor(($event->getTimestamp() - $today->getTimestamp()) / 86400);

    if ($daysUntil >= 42) {
        return 10;
    }
    if ($daysUntil >= 28) {
        return 30;
    }
    if ($daysUntil >= 14) {
        return 60;
    }
    return 80;
}

// Alle Tage, die aktuell blockiert sind (inkl. Puffer): jede echte
// Buchungsanfrage haelt den Termin dauerhaft, bis ein Admin sie ablehnt
// oder storniert - es gibt keine unverbindliche, automatisch verfallende
// Zwischenstufe mehr (nur eine Box, da lohnt sich Cronjob-freies Verfallen
// nicht - der Admin sichtet Anfragen ohnehin von Hand).
function fetch_blocked_dates(): array
{
    $stmt = db()->query("SELECT event_date FROM bookings WHERE status IN ('angefragt', 'bestaetigt')");

    $blocked = [];
    foreach ($stmt->fetchAll(PDO::FETCH_COLUMN) as $eventDate) {
        [$start, $end] = booking_block_range($eventDate);
        $cursor = new DateTimeImmutable($start);
        $endDate = new DateTimeImmutable($end);
        while ($cursor <= $endDate) {
            $blocked[$cursor->format('Y-m-d')] = true;
            $cursor = $cursor->modify('+1 day');
        }
    }
    return array_keys($blocked);
}

function is_date_blocked(string $eventDate): bool
{
    return in_array($eventDate, fetch_blocked_dates(), true);
}

// Wie viele Tage im Voraus ein Wunschtermin mindestens gebucht werden muss
// (Panel unter Einstellungen, Standard 3) - unabhaengig davon, ob der Tag
// selbst noch frei waere. Verhindert zu kurzfristige Anfragen, auf die sich
// Versand/Vorbereitung nicht mehr einrichten liessen.
function booking_min_lead_days(): int
{
    return max(0, (int) get_setting('booking_min_lead_days', '3'));
}

function booking_min_lead_date(): DateTimeImmutable
{
    return (new DateTimeImmutable('today'))->modify('+' . booking_min_lead_days() . ' days');
}

// ---------- Warteliste ----------

// Wie viele Tage im Voraus ein Wartelisten-Wunschtermin mindestens liegen
// muss (Panel unter Einstellungen, Standard 2) - eigene, kuerzere Frist als
// booking_min_lead_days() fuer die eigentliche Buchung: Interessenten fuer
// sehr kurzfristige Termine koennen laut Kunde trotzdem noch beruecksichtigt
// werden, waehrend eine echte Buchung mehr Vorbereitungszeit braucht.
function waitlist_min_lead_days(): int
{
    return max(0, (int) get_setting('waitlist_min_lead_days', '2'));
}

function waitlist_min_lead_date(): DateTimeImmutable
{
    return (new DateTimeImmutable('today'))->modify('+' . waitlist_min_lead_days() . ' days');
}

// Wird aufgerufen, nachdem eine Buchung eine bestimmte Belegung nicht mehr
// blockiert (Admin lehnt eine Anfrage ab oder storniert, siehe
// admin/bookings.php und payments.php::cancel_booking()). Prueft jeden Tag
// im zuvor durch diese Buchung blockierten Zeitraum (inkl. Versand-Puffer,
// siehe booking_block_range()) und benachrichtigt die Warteliste fuer jeden
// Tag, der nach der Freigabe tatsaechlich wieder frei ist (eine andere,
// weiterhin aktive Buchung koennte denselben Tag ueberlappend blockieren).
function notify_waitlist_for_freed_range(string $eventDate): void
{
    [$start, $end] = booking_block_range($eventDate);
    $cursor = new DateTimeImmutable($start);
    $endDate = new DateTimeImmutable($end);
    while ($cursor <= $endDate) {
        $day = $cursor->format('Y-m-d');
        if (!is_date_blocked($day)) {
            notify_waitlist_for_date($day);
        }
        $cursor = $cursor->modify('+1 day');
    }
}

function notify_waitlist_for_date(string $day): void
{
    $stmt = db()->prepare('SELECT * FROM waitlist_entries WHERE event_date = ? AND notified_at IS NULL');
    $stmt->execute([$day]);
    foreach ($stmt->fetchAll() as $entry) {
        if (send_waitlist_slot_free_email($entry)) {
            db()->prepare('UPDATE waitlist_entries SET notified_at = NOW() WHERE id = ?')->execute([$entry['id']]);
        }
    }
}

// ---------- Wartungs-Checkliste ----------

function fetch_maintenance_items(): array
{
    return db()->query('SELECT * FROM maintenance_checklist_items ORDER BY sort_order, id')->fetchAll();
}

// Alle Wartungspunkte fuer eine Box mit ihrem aktuellen Haekchen-Status
// (checked_at ist NULL, solange fuer diese Box noch keine Zeile existiert
// oder sie zurueckgesetzt wurde).
function box_maintenance_status(int $boxId): array
{
    $stmt = db()->prepare(
        'SELECT mci.id, mci.name, bmc.checked_at
         FROM maintenance_checklist_items mci
         LEFT JOIN box_maintenance_checks bmc ON bmc.item_id = mci.id AND bmc.box_id = ?
         ORDER BY mci.sort_order, mci.id'
    );
    $stmt->execute([$boxId]);
    return $stmt->fetchAll();
}

// Setzt alle Haekchen einer Box zurueck - aufgerufen, wenn die
// Buchungs-Zuordnung aufgehoben wird (boxes.php), da das haeufig der
// Moment ist, in dem die Box vom Kunden zurueckkommt und vor der naechsten
// Vermietung erneut geprueft werden muss.
function reset_box_maintenance_checks(int $boxId): void
{
    db()->prepare('DELETE FROM box_maintenance_checks WHERE box_id = ?')->execute([$boxId]);
}

// ---------- Einstellungen ----------

function get_setting(string $name, ?string $default = null): ?string
{
    $stmt = db()->prepare('SELECT value FROM settings WHERE name = ?');
    $stmt->execute([$name]);
    $value = $stmt->fetchColumn();
    return $value !== false ? $value : $default;
}

function set_setting(string $name, string $value): void
{
    $stmt = db()->prepare(
        'INSERT INTO settings (name, value) VALUES (?, ?)
         ON DUPLICATE KEY UPDATE value = VALUES(value)'
    );
    $stmt->execute([$name, $value]);
}

function base_price_cents(): int
{
    return (int) get_setting('base_price_cents', '0');
}

function base_price_label(): string
{
    return (string) get_setting('base_price_label', '');
}

// ---------- Extras ----------

function fetch_active_extras(): array
{
    return db()->query('SELECT * FROM extras WHERE is_active = 1 ORDER BY sort_order, name')->fetchAll();
}

function fetch_all_extras(): array
{
    return db()->query('SELECT * FROM extras ORDER BY sort_order, name')->fetchAll();
}

// ---------- Pakete ----------

// Preis-Pakete (Migration 0035) ersetzen den frueheren einzelnen
// Basispreis - der Kunde waehlt im Buchungsassistenten genau eines.
function fetch_active_packages(): array
{
    return db()->query('SELECT * FROM packages WHERE is_active = 1 ORDER BY sort_order, price_cents')->fetchAll();
}

function fetch_all_packages(): array
{
    return db()->query('SELECT * FROM packages ORDER BY sort_order, price_cents')->fetchAll();
}

function fetch_package(?int $id): ?array
{
    if (!$id) {
        return null;
    }
    $stmt = db()->prepare('SELECT * FROM packages WHERE id = ?');
    $stmt->execute([$id]);
    $row = $stmt->fetch();
    return $row ?: null;
}

// Guenstigstes aktives Paket - fuer den "ab X EUR"-Preisteaser auf
// Startseite/FAQ, seit es nicht mehr nur einen einzelnen Basispreis gibt.
function cheapest_active_package(): ?array
{
    $row = db()->query('SELECT * FROM packages WHERE is_active = 1 ORDER BY price_cents ASC, sort_order ASC LIMIT 1')->fetch();
    return $row ?: null;
}

// Extra-IDs, die in diesem Paket kostenlos inklusive sind (z.B. die
// Online-Galerie im Premium-Paket) - ueberall, wo der Preis berechnet
// wird, wird ihr Betrag auf 0 gesetzt, statt sie unbuchbar zu machen
// (der Kunde sieht sie weiterhin als Position, nur ohne Aufpreis).
function package_included_extra_ids(?int $packageId): array
{
    if (!$packageId) {
        return [];
    }
    $stmt = db()->prepare('SELECT extra_id FROM package_extras WHERE package_id = ?');
    $stmt->execute([$packageId]);
    return array_map('intval', $stmt->fetchAll(PDO::FETCH_COLUMN));
}

// ---------- Kundenbewertungen ----------

// Fuer die Startseite - nur echte, vom Admin freigeschaltete Bewertungen.
function fetch_active_testimonials(): array
{
    return db()->query('SELECT * FROM testimonials WHERE is_active = 1 ORDER BY sort_order, id')->fetchAll();
}

function fetch_all_testimonials(): array
{
    return db()->query('SELECT * FROM testimonials ORDER BY sort_order, id')->fetchAll();
}

function booking_layout_ids(int $bookingId): array
{
    $stmt = db()->prepare('SELECT layout_id FROM booking_layouts WHERE booking_id = ?');
    $stmt->execute([$bookingId]);
    return array_map('intval', $stmt->fetchAll(PDO::FETCH_COLUMN));
}

// [extra_id => quantity]
function booking_extra_selections(int $bookingId): array
{
    $stmt = db()->prepare('SELECT extra_id, quantity FROM booking_extras WHERE booking_id = ?');
    $stmt->execute([$bookingId]);
    $result = [];
    foreach ($stmt->fetchAll() as $row) {
        $result[(int) $row['extra_id']] = (int) $row['quantity'];
    }
    return $result;
}

// Alle fuer eine Buchung tatsaechlich wirksamen Extras - gekaufte
// (booking_extras) zusammengefuehrt mit den im gewaehlten Paket kostenlos
// inkludierten (package_extras), die der Kunde nicht separat ankreuzen
// musste. [extra_id => ['quantity' => int, 'included_free' => bool]].
// Grundlage fuer die Anzeige im Buchungsassistenten/Admin-Panel sowie fuer
// die an die Box gelieferte Extra-Liste (api.php) - z.B. erkennt main.py
// so auch eine nur ueber das Paket enthaltene Online-Galerie, ohne dass
// sie als eigener booking_extras-Datensatz existiert.
function effective_booking_extras(int $bookingId): array
{
    $stmt = db()->prepare('SELECT package_id FROM bookings WHERE id = ?');
    $stmt->execute([$bookingId]);
    $packageId = (int) $stmt->fetchColumn() ?: null;

    $result = [];
    foreach (booking_extra_selections($bookingId) as $extraId => $quantity) {
        $result[$extraId] = ['quantity' => $quantity, 'included_free' => false];
    }
    foreach (package_included_extra_ids($packageId) as $extraId) {
        if (isset($result[$extraId])) {
            $result[$extraId]['included_free'] = true;
        } else {
            $result[$extraId] = ['quantity' => 1, 'included_free' => true];
        }
    }
    return $result;
}

// [extra_id => Gesamtbetrag in Cent] fuer eine Auswahl (Menge * Preis) -
// Basis sowohl fuer calc_booking_total() als auch fuer Rabattaktionen, die
// nur einzelne Extras betreffen (siehe promotion_discount_for_selection()).
// $freeExtraIds (package_included_extra_ids()): diese Extras sind im
// gewaehlten Paket kostenlos inklusive, tragen also 0 zur Summe bei, auch
// wenn sie ausgewaehlt sind.
function extra_selection_amounts(array $extraSelections, array $freeExtraIds = []): array
{
    $amounts = [];
    foreach ($extraSelections as $extraId => $quantity) {
        if (in_array((int) $extraId, $freeExtraIds, true)) {
            $amounts[(int) $extraId] = 0;
            continue;
        }
        $stmt = db()->prepare('SELECT price_cents FROM extras WHERE id = ? AND is_active = 1');
        $stmt->execute([(int) $extraId]);
        $price = $stmt->fetchColumn();
        if ($price !== false) {
            $amounts[(int) $extraId] = (int) $price * max(1, (int) $quantity);
        }
    }
    return $amounts;
}

// Gesamtpreis: Paketpreis + Aufpreis der gewuenschten Layouts + gewaehlte
// Extras (Menge * Preis, Extra-Preise duerfen negativ sein, im Paket
// inkludierte Extras zaehlen mit 0). Wird beim finalen Absenden
// serverseitig neu berechnet, nie der Client-Wert uebernommen.
// $extraSelections: [extra_id => quantity]. $packageId null/unbekannt
// (z.B. Buchungen von vor Migration 0035) faellt auf den alten globalen
// Basispreis zurueck.
function calc_booking_total(array $layoutIds, array $extraSelections, ?int $packageId = null): int
{
    $package = fetch_package($packageId);
    $total = $package ? (int) $package['price_cents'] : base_price_cents();

    if ($layoutIds) {
        $placeholders = implode(',', array_fill(0, count($layoutIds), '?'));
        $stmt = db()->prepare("SELECT COALESCE(SUM(surcharge_cents), 0) FROM layouts WHERE id IN ($placeholders)");
        $stmt->execute(array_map('intval', $layoutIds));
        $total += (int) $stmt->fetchColumn();
    }

    $total += array_sum(extra_selection_amounts($extraSelections, package_included_extra_ids($packageId)));

    return max(0, $total);
}

// Itemisierte Positionen einer Buchung (Paketpreis, Layout-Aufpreise,
// Extras) - Grundlage sowohl fuer die Rechnung als auch fuer die
// Stripe-Checkout-Zeilen. Preise koennen negativ sein (Rabatt-Extras).
function booking_invoice_items(int $bookingId): array
{
    $stmt = db()->prepare('SELECT package_id FROM bookings WHERE id = ?');
    $stmt->execute([$bookingId]);
    $packageId = (int) $stmt->fetchColumn() ?: null;
    $package = fetch_package($packageId);

    $items = [[
        'name' => $package ? (string) $package['name'] : (base_price_label() ?: 'Fotobox-Miete'),
        'unit_amount_cents' => $package ? (int) $package['price_cents'] : base_price_cents(),
        'quantity' => 1,
    ]];

    $layoutIds = booking_layout_ids($bookingId);
    if ($layoutIds) {
        $placeholders = implode(',', array_fill(0, count($layoutIds), '?'));
        $stmt = db()->prepare("SELECT name, surcharge_cents FROM layouts WHERE id IN ($placeholders) AND surcharge_cents <> 0");
        $stmt->execute(array_map('intval', $layoutIds));
        foreach ($stmt->fetchAll() as $row) {
            $items[] = [
                'name' => 'Zusatzformat: ' . $row['name'],
                'unit_amount_cents' => (int) $row['surcharge_cents'],
                'quantity' => 1,
            ];
        }
    }

    $freeExtraIds = package_included_extra_ids($packageId);
    $extraSelections = booking_extra_selections($bookingId);
    if ($extraSelections) {
        $placeholders = implode(',', array_fill(0, count($extraSelections), '?'));
        $stmt = db()->prepare("SELECT id, name, price_cents FROM extras WHERE id IN ($placeholders)");
        $stmt->execute(array_map('intval', array_keys($extraSelections)));
        foreach ($stmt->fetchAll() as $row) {
            $extraId = (int) $row['id'];
            $isFree = in_array($extraId, $freeExtraIds, true);
            $items[] = [
                'name' => $row['name'] . ($isFree ? ' (im Paket inklusive)' : ''),
                'unit_amount_cents' => $isFree ? 0 : (int) $row['price_cents'],
                'quantity' => max(1, $extraSelections[$extraId]),
            ];
        }
    }

    $stmt = db()->prepare(
        'SELECT coupon_code, discount_cents, returning_discount_cents, applied_promotions_json FROM bookings WHERE id = ?'
    );
    $stmt->execute([$bookingId]);
    $couponRow = $stmt->fetch();

    $appliedPromotions = $couponRow && $couponRow['applied_promotions_json']
        ? json_decode((string) $couponRow['applied_promotions_json'], true)
        : [];
    foreach ((array) $appliedPromotions as $applied) {
        $amount = (int) ($applied['discount_cents'] ?? 0);
        if ($amount > 0) {
            $items[] = [
                'name' => 'Rabattaktion: ' . (string) ($applied['name'] ?? ''),
                'unit_amount_cents' => -$amount,
                'quantity' => 1,
            ];
        }
    }

    if ($couponRow && (int) $couponRow['discount_cents'] > 0) {
        $items[] = [
            'name' => 'Rabatt' . ($couponRow['coupon_code'] ? ' (' . $couponRow['coupon_code'] . ')' : ''),
            'unit_amount_cents' => -(int) $couponRow['discount_cents'],
            'quantity' => 1,
        ];
    }
    if ($couponRow && (int) $couponRow['returning_discount_cents'] > 0) {
        $items[] = [
            'name' => 'Stammkundenrabatt',
            'unit_amount_cents' => -(int) $couponRow['returning_discount_cents'],
            'quantity' => 1,
        ];
    }

    return $items;
}

// Stripe erlaubt keine negativen Line-Item-Betraege (z.B. beim
// Rabatt-Extra "Ohne Druck"). Positive Posten bleiben erhalten, ein
// eventueller Rabatt wird vom groessten Posten abgezogen (der dabei auf
// Menge 1 kollabiert, um Rundung zu vermeiden) - die Summe entspricht
// danach exakt calc_booking_total().
function booking_stripe_line_items(int $bookingId): array
{
    $items = booking_invoice_items($bookingId);
    $positive = [];
    $discount = 0;
    foreach ($items as $item) {
        $lineTotal = $item['unit_amount_cents'] * $item['quantity'];
        if ($lineTotal >= 0) {
            $positive[] = $item;
        } else {
            $discount += -$lineTotal;
        }
    }

    if ($discount > 0 && $positive) {
        usort($positive, static fn (array $a, array $b) =>
            ($b['unit_amount_cents'] * $b['quantity']) <=> ($a['unit_amount_cents'] * $a['quantity']));
        foreach ($positive as &$item) {
            if ($discount <= 0) {
                break;
            }
            $lineTotal = $item['unit_amount_cents'] * $item['quantity'];
            $reduceBy = min($discount, $lineTotal);
            $item['unit_amount_cents'] = $lineTotal - $reduceBy;
            $item['quantity'] = 1;
            $discount -= $reduceBy;
        }
        unset($item);
    }

    return array_values(array_map(static fn (array $i) => [
        'name' => $i['name'],
        'amount_cents' => max(0, $i['unit_amount_cents']),
        'quantity' => $i['quantity'],
    ], array_filter($positive, static fn (array $i) => $i['unit_amount_cents'] > 0)));
}

// Adresszeilen fuer Rechnung/Admin-Ansicht, leere Felder werden ausgelassen.
function booking_address_lines(array $booking): array
{
    $lines = [];
    if (!empty($booking['customer_street'])) {
        $lines[] = (string) $booking['customer_street'];
    }
    $zipCity = trim((string) ($booking['customer_zip'] ?? '') . ' ' . (string) ($booking['customer_city'] ?? ''));
    if ($zipCity !== '') {
        $lines[] = $zipCity;
    }
    return $lines;
}

// Liefert die tatsaechliche Lieferanschrift (wohin die Box geschickt
// wird) - die eigenen shipping_*-Felder, falls ship_to_different_address
// gesetzt ist (Migration 0034), sonst identisch zur Rechnungsanschrift
// (booking_address_lines()) wie bisher immer.
function booking_shipping_address_lines(array $booking): array
{
    if (empty($booking['ship_to_different_address'])) {
        return booking_address_lines($booking);
    }

    $lines = [];
    if (!empty($booking['shipping_street'])) {
        $lines[] = (string) $booking['shipping_street'];
    }
    $zipCity = trim((string) ($booking['shipping_zip'] ?? '') . ' ' . (string) ($booking['shipping_city'] ?? ''));
    if ($zipCity !== '') {
        $lines[] = $zipCity;
    }
    return $lines;
}

// ---------- Gutscheine ----------

// Liefert den Gutschein nur, wenn er aktuell einloesbar ist (aktiv, nicht
// abgelaufen, Kontingent nicht ausgeschoepft) - sonst null, unabhaengig
// davon, ob der Code ueberhaupt existiert (kein Unterschied fuer den Kunden
// zwischen "falscher Code" und "abgelaufener Code" noetig).
function find_active_coupon(string $code): ?array
{
    if ($code === '') {
        return null;
    }
    $stmt = db()->prepare(
        "SELECT * FROM coupons WHERE code = ? AND is_active = 1
         AND (valid_until IS NULL OR valid_until >= CURDATE())
         AND (max_redemptions IS NULL OR redemption_count < max_redemptions)"
    );
    $stmt->execute([strtoupper($code)]);
    return $stmt->fetch() ?: null;
}

function coupon_discount_cents(array $coupon, int $subtotalCents): int
{
    if ($coupon['discount_type'] === 'percent') {
        $discount = (int) round($subtotalCents * ((int) $coupon['discount_value'] / 100));
    } else {
        $discount = (int) $coupon['discount_value'];
    }
    return max(0, min($discount, $subtotalCents));
}

// ---------- Rabattaktionen (automatisch, ohne Code) ----------

// Aktuell gueltige Rabattaktionen (aktiv, innerhalb valid_from/valid_until) -
// im Gegensatz zu Gutscheinen immer automatisch angewendet, nie per Code.
function fetch_active_promotions(): array
{
    return db()->query(
        "SELECT * FROM promotions WHERE is_active = 1
         AND (valid_from IS NULL OR valid_from <= CURDATE())
         AND (valid_until IS NULL OR valid_until >= CURDATE())
         ORDER BY created_at DESC"
    )->fetchAll();
}

function fetch_all_promotions(): array
{
    return db()->query('SELECT * FROM promotions ORDER BY created_at DESC')->fetchAll();
}

function fetch_promotion_extra_ids(int $promotionId): array
{
    $stmt = db()->prepare('SELECT extra_id FROM promotion_extras WHERE promotion_id = ?');
    $stmt->execute([$promotionId]);
    return array_map('intval', $stmt->fetchAll(PDO::FETCH_COLUMN));
}

// Rabattbetrag einer einzelnen Aktion fuer eine konkrete Auswahl: bei
// scope "all" auf Basispreis + alle Extras, bei scope "extras" nur auf die
// dieser Aktion zugeordneten Extras (siehe promotion_extras). $extraAmounts:
// [extra_id => Gesamtbetrag in Cent], siehe extra_selection_amounts().
function promotion_discount_for_selection(array $promotion, int $basePriceCents, array $extraAmounts): int
{
    if ($promotion['scope'] === 'all') {
        $eligible = $basePriceCents + array_sum($extraAmounts);
    } else {
        $eligible = 0;
        foreach (fetch_promotion_extra_ids((int) $promotion['id']) as $extraId) {
            $eligible += $extraAmounts[$extraId] ?? 0;
        }
    }
    $eligible = max(0, $eligible);

    if ($promotion['discount_type'] === 'percent') {
        $discount = (int) round($eligible * ((int) $promotion['discount_value'] / 100));
    } else {
        $discount = (int) $promotion['discount_value'];
    }
    return max(0, min($discount, $eligible));
}

// Alle aktuell greifenden Rabattaktionen fuer eine Auswahl, samt Betrag -
// eine Buchung kann z.B. gleichzeitig eine "alles"-Aktion und eine
// extra-spezifische Aktion kombinieren.
function applicable_promotions_for_selection(int $basePriceCents, array $extraAmounts): array
{
    $applied = [];
    foreach (fetch_active_promotions() as $promotion) {
        $amount = promotion_discount_for_selection($promotion, $basePriceCents, $extraAmounts);
        if ($amount > 0) {
            $applied[] = ['promotion' => $promotion, 'discount_cents' => $amount];
        }
    }
    return $applied;
}

// Baut aus dem Rueckgabewert von calc_booking_pricing() die JSON-Zeichenkette
// fuer bookings.applied_promotions_json (null, wenn keine Aktion gegriffen
// hat) - gemeinsame Stelle, damit alle Schreibstellen (buchen.php,
// booking_detail.php, payments.php) dasselbe Format erzeugen.
function applied_promotions_json(array $pricing): ?string
{
    if (empty($pricing['promotions'])) {
        return null;
    }
    $encoded = array_map(static fn (array $applied): array => [
        'name' => $applied['promotion']['name'],
        'discount_cents' => $applied['discount_cents'],
    ], $pricing['promotions']);
    return json_encode($encoded);
}

// Rechnet Zwischensumme, Rabatt und Endsumme fuer eine Buchung aus - Basis
// fuer sowohl das Einloesen im Assistenten als auch das finale Abschicken
// (Schritt 5), damit beide exakt denselben Betrag ermitteln. Rabattaktionen
// werden dabei immer automatisch beruecksichtigt (kein Code noetig), auf dem
// vollen Zwischenbetrag (nicht nacheinander reduziert, da sie je nach Scope
// unterschiedliche Teilbetraege betreffen koennen). $customerEmail (falls
// angegeben) prueft zusaetzlich auf einen automatischen Stammkundenrabatt
// (siehe is_returning_customer()) - kombinierbar mit einem Gutschein, wird
// aber auf den bereits um den Gutschein reduzierten Betrag berechnet, nicht
// auf den vollen Zwischenbetrag.
function calc_booking_pricing(
    array $layoutIds,
    array $extraSelections,
    ?string $couponCode,
    string $customerEmail = '',
    ?int $excludeBookingId = null,
    ?int $packageId = null
): array {
    $subtotal = calc_booking_total($layoutIds, $extraSelections, $packageId);

    $package = fetch_package($packageId);
    $extraAmounts = extra_selection_amounts($extraSelections, package_included_extra_ids($packageId));
    $appliedPromotions = applicable_promotions_for_selection($package ? (int) $package['price_cents'] : base_price_cents(), $extraAmounts);
    $promotionDiscount = array_sum(array_column($appliedPromotions, 'discount_cents'));

    $coupon = $couponCode ? find_active_coupon($couponCode) : null;
    $couponDiscount = $coupon ? coupon_discount_cents($coupon, $subtotal) : 0;

    $returningDiscount = 0;
    if ($customerEmail !== '' && is_returning_customer($customerEmail, $excludeBookingId)) {
        $returningDiscount = (int) round(max(0, $subtotal - $couponDiscount) * (returning_customer_discount_percent() / 100));
    }

    $totalDiscount = min($promotionDiscount + $couponDiscount + $returningDiscount, $subtotal);

    return [
        'subtotal' => $subtotal,
        'coupon' => $coupon,
        'discount_cents' => $couponDiscount,
        'returning_discount_cents' => $returningDiscount,
        'promotions' => $appliedPromotions,
        'promotion_discount_cents' => $promotionDiscount,
        'total' => max(0, $subtotal - $totalDiscount),
    ];
}

// ---------- Stammkunden-Rabatt ----------

function returning_customer_discount_percent(): int
{
    return max(0, (int) get_setting('returning_customer_discount_percent', '10'));
}

// Ob diese E-Mail-Adresse bereits eine andere, tatsaechlich bestaetigte
// Buchung hat (bestaetigt oder bezahlt - eine bloss angefragte oder
// abgelehnte/stornierte Buchung zaehlt nicht). $excludeBookingId schliesst
// die aktuell bearbeitete Buchung selbst aus (wichtig beim nachtraeglichen
// Aendern einer bereits bestaetigten Buchung im Admin-Panel, sonst wuerde
// sie sich selbst als "vorherige" Buchung zaehlen).
function is_returning_customer(string $email, ?int $excludeBookingId = null): bool
{
    if ($email === '') {
        return false;
    }
    $sql = "SELECT 1 FROM bookings WHERE LOWER(customer_email) = LOWER(?) AND status = 'bestaetigt'";
    $params = [$email];
    if ($excludeBookingId !== null) {
        $sql .= ' AND id <> ?';
        $params[] = $excludeBookingId;
    }
    $sql .= ' LIMIT 1';
    $stmt = db()->prepare($sql);
    $stmt->execute($params);
    return $stmt->fetchColumn() !== false;
}

// ---------- Empfehlungsprogramm ----------

// Rabatt (Prozent) fuer die geworbene Person, die einen persoenlichen
// Empfehlungscode einloest.
function referral_discount_percent(): int
{
    return max(0, (int) get_setting('referral_discount_percent', '10'));
}

// Belohnung (Cent, als neuer Einmal-Gutschein) fuer die werbende Person,
// sobald eine mit ihrem Code geworbene Buchung bestaetigt wird.
function referral_reward_cents(): int
{
    return max(0, (int) get_setting('referral_reward_cents', '1500'));
}

// Erzeugt einen im Panel eindeutigen Gutscheincode mit gegebenem Praefix
// (z.B. "EMPFEHLUNG" oder "DANKE") plus 5 zufaelligen Grossbuchstaben/Ziffern.
function generate_unique_coupon_code(string $prefix): string
{
    $stmt = db()->prepare('SELECT 1 FROM coupons WHERE code = ?');
    do {
        $code = strtoupper($prefix) . '-' . strtoupper(substr(bin2hex(random_bytes(4)), 0, 5));
        $stmt->execute([$code]);
    } while ($stmt->fetchColumn() !== false);
    return $code;
}

// Legt bei der ersten Bestaetigung einer Buchung (siehe assign_box_and_confirm())
// deren persoenlichen Empfehlungscode an, falls noch keiner existiert, und
// gibt ihn zurueck - unbegrenzt oft einloesbar (mehrere Freunde koennen
// denselben Code nutzen), verfaellt nicht automatisch.
function ensure_referral_coupon_for_booking(int $bookingId): string
{
    $stmt = db()->prepare('SELECT code FROM coupons WHERE referral_owner_booking_id = ?');
    $stmt->execute([$bookingId]);
    $existing = $stmt->fetchColumn();
    if ($existing !== false) {
        return (string) $existing;
    }

    $code = generate_unique_coupon_code('EMPFEHLUNG');
    db()->prepare(
        'INSERT INTO coupons (code, discount_type, discount_value, is_active, referral_owner_booking_id)
         VALUES (?, ?, ?, 1, ?)'
    )->execute([$code, 'percent', referral_discount_percent(), $bookingId]);

    return $code;
}

function get_referral_coupon_for_booking(int $bookingId): ?array
{
    $stmt = db()->prepare('SELECT * FROM coupons WHERE referral_owner_booking_id = ?');
    $stmt->execute([$bookingId]);
    return $stmt->fetch() ?: null;
}

// Wird aufgerufen, wenn eine Buchung, die selbst einen Gutscheincode
// eingeloest hat, zum ersten Mal bestaetigt wird (siehe assign_box_and_confirm()).
// War dieser Code ein persoenlicher Empfehlungscode einer anderen Buchung
// (referral_owner_booking_id), bekommt die werbende Person automatisch einen
// neuen, einmaligen Belohnungsgutschein per Mail - referral_reward_sent_at
// auf der geworbenen Buchung verhindert eine doppelte Belohnung. Ein
// Selbst-Werben mit der eigenen E-Mail-Adresse wird nicht belohnt.
function reward_referral_owner_if_applicable(int $referredBookingId, string $usedCouponCode): void
{
    $stmt = db()->prepare('SELECT referral_reward_sent_at, customer_email FROM bookings WHERE id = ?');
    $stmt->execute([$referredBookingId]);
    $referredBooking = $stmt->fetch();
    if (!$referredBooking || $referredBooking['referral_reward_sent_at'] !== null) {
        return;
    }

    $stmt = db()->prepare('SELECT * FROM coupons WHERE code = ? AND referral_owner_booking_id IS NOT NULL');
    $stmt->execute([strtoupper($usedCouponCode)]);
    $usedCoupon = $stmt->fetch();
    if (!$usedCoupon) {
        return;
    }

    $stmt = db()->prepare('SELECT * FROM bookings WHERE id = ?');
    $stmt->execute([(int) $usedCoupon['referral_owner_booking_id']]);
    $referrerBooking = $stmt->fetch();
    if (!$referrerBooking) {
        return;
    }

    if (strcasecmp((string) $referrerBooking['customer_email'], (string) $referredBooking['customer_email']) === 0) {
        db()->prepare('UPDATE bookings SET referral_reward_sent_at = NOW() WHERE id = ?')->execute([$referredBookingId]);
        return;
    }

    $rewardCode = generate_unique_coupon_code('DANKE');
    $rewardCents = referral_reward_cents();
    db()->prepare(
        'INSERT INTO coupons (code, discount_type, discount_value, max_redemptions, is_active)
         VALUES (?, ?, ?, 1, 1)'
    )->execute([$rewardCode, 'fixed', $rewardCents]);

    send_referral_reward_email($referrerBooking, $rewardCode, $rewardCents);
    db()->prepare('UPDATE bookings SET referral_reward_sent_at = NOW() WHERE id = ?')->execute([$referredBookingId]);
}
