import json
from datetime import datetime, timezone

from .contracts import PublishError, AcousticLogEntry, StalePlan
from .export import canonical, digest
from .storage import AcousticLog, version

HEAD = 'version, document, issued_at, operator, budget, item_count'


def active_district_watchs(acoustic_log: AcousticLog):
    with acoustic_log.connection() as database:
        return version(database)


def acoustic_log_history(acoustic_log: AcousticLog, limit=30, before=None):
    if not 1 <= limit <= 100 or (before is not None and before < 1):
        raise PublishError('invalid_history_window')
    with acoustic_log.connection() as database:
        if before is None:
            rows = database.execute(f'SELECT {HEAD} FROM releases ORDER BY version DESC LIMIT ?', (limit,)).fetchall()
        else:
            rows = database.execute(f'SELECT {HEAD} FROM releases WHERE version < ? ORDER BY version DESC LIMIT ?',
                                    (before, limit)).fetchall()
    return [AcousticLogEntry(**dict(record)).present() for record in rows]


def read_acoustic_log(acoustic_log: AcousticLog, requested):
    with acoustic_log.connection() as database:
        row = database.execute(f'SELECT {HEAD}, body FROM releases WHERE version = ?', (requested,)).fetchone()
    if row is None:
        return None
    metadata = dict(row)
    document = json.loads(metadata.pop('body'))
    if digest(document) != metadata['document']:
        raise PublishError('receipt_checksum_disagreement')
    return {'release': AcousticLogEntry(**metadata).present(), 'plan': document}


def sign_listening_route(acoustic_log: AcousticLog, listening_route, claimed_digest, expected_version, operator):
    operator = operator.strip()
    if not operator or len(operator) > 40 or not operator.isprintable():
        raise PublishError('invalid_operator')
    fingerprint = digest(listening_route)
    if claimed_digest != fingerprint:
        raise StalePlan('plan_changed')
    scheduled = sum(row['status'] == 'scheduled' for row in listening_route['rows'])
    if scheduled == 0:
        raise PublishError('nothing_to_publish')
    body = canonical(listening_route)
    with acoustic_log.transaction() as database:
        existing = database.execute(f'SELECT {HEAD} FROM releases WHERE document = ?', (fingerprint,)).fetchone()
        if existing:
            return AcousticLogEntry(**dict(existing), replay=True).present()
        latest = version(database)
        if latest != expected_version:
            raise StalePlan('register_changed')
        acoustic_log_entry = AcousticLogEntry(latest + 1, fingerprint, datetime.now(timezone.utc).isoformat(), operator, listening_route['budget'], scheduled)
        prior = database.execute('SELECT document FROM releases WHERE version = ?', (latest,)).fetchone()
        previous_hash = prior['document'] if prior else None
        database.execute(f'INSERT INTO releases ({HEAD}, body, previous_document) VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
                         (acoustic_log_entry.version, fingerprint, acoustic_log_entry.issued_at, operator, listening_route['budget'],
                          scheduled, body, previous_hash))
    return acoustic_log_entry.present()


def compare_acoustic_log_entries(acoustic_log, left_version, right_version):
    from .export import compare_plans
    left, right = read_acoustic_log(acoustic_log, left_version), read_acoustic_log(acoustic_log, right_version)
    if left is None or right is None:
        return None
    return {'from': left['release'], 'to': right['release'], 'changed': compare_plans(left['plan'], right['plan'])}


def summarize_acoustic_log(acoustic_log, version_number):
    from .export import acoustic_log_signed_summary
    data = read_acoustic_log(acoustic_log, version_number)
    return None if data is None else acoustic_log_signed_summary(data['release'], data['plan'])
