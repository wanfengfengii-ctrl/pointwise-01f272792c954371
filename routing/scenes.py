from dataclasses import asdict, dataclass
import json
from sqlite3 import Connection, Row

from routing.channels import Channel, validate_channels
from routing.gain import validate_gain
from routing.groups import validate_main_group
from show.errors import BusinessError
from show.lifecycle import require_session
from show.roster import validate_identifier


@dataclass(frozen=True)
class RoutingScene:
    show: str
    revision: int
    channels: tuple[Channel, ...]

    def payload(self) -> dict:
        return {
            'show': self.show,
            'revision': self.revision,
            'channels': [asdict(channel) for channel in self.channels],
        }


@dataclass(frozen=True)
class PendingTransition:
    show: str
    from_revision: int
    to_revision: int


def create_routing_tables(db: Connection) -> None:
    db.execute('''
        CREATE TABLE IF NOT EXISTS routing_revisions (
            show TEXT NOT NULL REFERENCES shows(show),
            revision INTEGER NOT NULL CHECK (revision > 0),
            channels TEXT NOT NULL,
            PRIMARY KEY (show, revision)
        )
    ''')
    db.execute('''
        CREATE TABLE IF NOT EXISTS active_routing (
            show TEXT PRIMARY KEY,
            revision INTEGER NOT NULL,
            FOREIGN KEY (show, revision) REFERENCES routing_revisions(show, revision)
        )
    ''')
    db.execute('''
        CREATE TABLE IF NOT EXISTS pending_transitions (
            show TEXT PRIMARY KEY REFERENCES shows(show),
            from_revision INTEGER NOT NULL,
            to_revision INTEGER NOT NULL,
            FOREIGN KEY (show, from_revision) REFERENCES routing_revisions(show, revision),
            FOREIGN KEY (show, to_revision) REFERENCES routing_revisions(show, revision),
            CHECK (from_revision <> to_revision)
        )
    ''')


def _decode_scene(row: Row) -> RoutingScene:
    channels = tuple(Channel(**definition) for definition in json.loads(row['channels']))
    return RoutingScene(row['show'], row['revision'], channels)


def get_active_scene(db: Connection, show: str) -> RoutingScene | None:
    row = db.execute('''
        SELECT revisions.show, revisions.revision, revisions.channels
        FROM active_routing AS active
        JOIN routing_revisions AS revisions USING (show, revision)
        WHERE active.show = ?
    ''', (show,)).fetchone()
    return None if row is None else _decode_scene(row)


def get_scene_revision(db: Connection, show: str, revision: int) -> RoutingScene:
    row = db.execute('''
        SELECT show, revision, channels FROM routing_revisions
        WHERE show = ? AND revision = ?
    ''', (show, revision)).fetchone()
    if row is None:
        raise LookupError(f'Missing routing revision {revision} for show {show!r}')
    return _decode_scene(row)


def get_pending_transition(db: Connection, show: str) -> PendingTransition | None:
    row = db.execute('''
        SELECT show, from_revision, to_revision FROM pending_transitions WHERE show = ?
    ''', (show,)).fetchone()
    if row is None:
        return None
    return PendingTransition(row['show'], row['from_revision'], row['to_revision'])


def save_pending_transition(db: Connection, pending: PendingTransition) -> None:
    db.execute('''
        INSERT INTO pending_transitions (show, from_revision, to_revision) VALUES (?, ?, ?)
    ''', (pending.show, pending.from_revision, pending.to_revision))


def discard_pending_transition(db: Connection, show: str) -> None:
    db.execute('DELETE FROM pending_transitions WHERE show = ?', (show,))


def set_active_revision(db: Connection, show: str, revision: int) -> None:
    db.execute('''
        INSERT INTO active_routing (show, revision) VALUES (?, ?)
        ON CONFLICT(show) DO UPDATE SET revision = excluded.revision
    ''', (show, revision))


def _parse_routing_fields(payload: object) -> tuple[str, list, bool]:
    if not isinstance(payload, dict):
        raise BusinessError(400, 'invalid_fields', 'Expected fields: show, channels')
    requested = 'transition' in payload
    expected = ['show', 'channels'] + (['transition'] if requested else [])
    if payload.keys() != set(expected):
        raise BusinessError(400, 'invalid_fields', 'Expected fields: ' + ', '.join(expected))
    if requested and payload['transition'] is not True:
        raise BusinessError(400, 'invalid_fields', 'transition only accepts true')
    return payload['show'], payload['channels'], requested


def _build_scene(show: str, revision: int, definitions: list, session) -> RoutingScene:
    owners = validate_channels(definitions, session.roster)
    main = validate_main_group(definitions)
    channels = tuple(
        Channel(row['name'], owners[row['name']], row['name'] in main, validate_gain(row['gain']))
        for row in definitions
    )
    return RoutingScene(show, revision, channels)


def _store_scene(db: Connection, scene: RoutingScene) -> dict:
    result = scene.payload()
    db.execute('''
        INSERT INTO routing_revisions (show, revision, channels) VALUES (?, ?, ?)
    ''', (scene.show, scene.revision, json.dumps(result['channels'])))
    return result


def activate_scene(db: Connection, payload: dict) -> dict:
    show_value, definitions, transition = _parse_routing_fields(payload)
    show = validate_identifier(show_value, 'show')
    session = require_session(db, show)
    if transition and session.closed:
        raise BusinessError(409, 'show_closed', 'The show is closed to new transitions')

    pending = get_pending_transition(db, show)
    if pending is not None:
        raise BusinessError(
            409, 'transition_pending', 'A transition is waiting for the next successful tick'
        )

    previous = db.execute(
        'SELECT revision FROM active_routing WHERE show = ?', (show,)
    ).fetchone()
    if transition and previous is None:
        raise BusinessError(409, 'no_routing', 'Activate a routing configuration before a transition')

    from_revision = None if previous is None else previous['revision']
    highest = db.execute(
        'SELECT max(revision) FROM routing_revisions WHERE show = ?', (show,)
    ).fetchone()[0]
    revision = 1 if highest is None else highest + 1
    scene = _build_scene(show, revision, definitions, session)
    result = _store_scene(db, scene)

    if transition:
        save_pending_transition(db, PendingTransition(show, from_revision, revision))
    else:
        set_active_revision(db, show, revision)
    if transition:
        result = {**result, 'from_revision': from_revision}
    return result
