from dataclasses import asdict, dataclass
from sqlite3 import Connection, Row

from onair.facts import MixFacts, TransitionFacts, decode_tick_facts


@dataclass(frozen=True)
class PublishedTick:
    show: str
    tick: int
    position: int
    revision: int
    public: int

    def payload(self) -> dict:
        return asdict(self)


def _read_tick(row: Row) -> PublishedTick:
    return PublishedTick(row['show'], int(row['tick']), row['position'], row['revision'], row['public'])


def get_published_tick(db: Connection, show: str, tick: int) -> PublishedTick | None:
    row = db.execute('''
        SELECT show, tick, position, revision, public FROM air_ticks WHERE show = ? AND tick = ?
    ''', (show, str(tick))).fetchone()
    return None if row is None else _read_tick(row)


def get_tick_facts(db: Connection, show: str, tick: int) -> MixFacts | TransitionFacts | None:
    row = db.execute(
        'SELECT facts FROM air_ticks WHERE show = ? AND tick = ?', (show, str(tick))
    ).fetchone()
    return None if row is None else decode_tick_facts(row['facts'])


def get_monitor_facts(db: Connection, show: str, tick: int) -> MixFacts | TransitionFacts | None:
    return get_tick_facts(db, show, tick)


def list_published_ticks(db: Connection, show: str, through: int | None) -> list[PublishedTick]:
    if through is None:
        return []
    rows = db.execute('''
        SELECT show, tick, position, revision, public FROM air_ticks
        WHERE show = ? AND position <= ? ORDER BY position
    ''', (show, through))
    return [_read_tick(row) for row in rows]


def list_published_ticks_with_facts(
    db: Connection, show: str, through: int | None
) -> list[tuple[PublishedTick, MixFacts | TransitionFacts]]:
    if through is None:
        return []
    rows = db.execute('''
        SELECT show, tick, position, revision, public, facts FROM air_ticks
        WHERE show = ? AND position <= ? ORDER BY position
    ''', (show, through))
    return [(_read_tick(row), decode_tick_facts(row['facts'])) for row in rows]


def latest_published_position(db: Connection, show: str) -> int | None:
    row = db.execute('SELECT max(position) FROM air_ticks WHERE show = ?', (show,)).fetchone()
    return row[0]
