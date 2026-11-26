from fractions import Fraction
from sqlite3 import Connection

from onair.facts import encode_mix_facts, encode_transition_facts
from onair.inputs import validate_tick_input, validate_transition_input
from onair.mix import (
    clamp_sample,
    mix_tick,
    mix_transition,
    transition_public_sample,
)
from onair.reads import (
    PublishedTick,
    get_published_tick,
    latest_published_position,
)
from routing.scenes import (
    discard_pending_transition,
    get_active_scene,
    get_pending_transition,
    get_scene_revision,
    set_active_revision,
)
from show.errors import BusinessError
from show.lifecycle import require_open_session
from show.requests import require_fields, validate_tick_number
from show.roster import validate_identifier


def create_air_tables(db: Connection) -> None:
    db.execute('''
        CREATE TABLE IF NOT EXISTS air_ticks (
            show TEXT NOT NULL,
            tick TEXT NOT NULL,
            position INTEGER NOT NULL CHECK (position > 0),
            revision INTEGER NOT NULL,
            public INTEGER NOT NULL CHECK (public BETWEEN -100 AND 100),
            facts TEXT NOT NULL,
            PRIMARY KEY (show, tick),
            UNIQUE (show, position),
            FOREIGN KEY (show, revision) REFERENCES routing_revisions(show, revision)
        )
    ''')


def _transition_payload(facts, from_revision: int) -> dict:
    return {
        'from_revision': from_revision,
        'to_revision': facts.to_revision,
        'from_weight': float(facts.from_weight),
        'to_weight': float(facts.to_weight),
    }


def publish_tick(db: Connection, payload: dict) -> dict:
    require_fields(payload, 'show', 'tick', 'samples')
    show = validate_identifier(payload['show'], 'show')
    tick = validate_tick_number(payload['tick'])
    require_open_session(db, show)
    if get_published_tick(db, show, tick) is not None:
        raise BusinessError(409, 'tick_exists', 'This tick is already on air')
    position = (latest_published_position(db, show) or 0) + 1

    pending = get_pending_transition(db, show)
    if pending is not None:
        return _publish_transition(db, show, tick, position, payload['samples'], pending)

    scene = get_active_scene(db, show)
    if scene is None:
        raise BusinessError(409, 'no_routing', 'Activate a routing configuration before publishing')
    input_tick = validate_tick_input(payload['samples'], scene)
    facts = mix_tick(scene, input_tick)
    published = PublishedTick(show, tick, position, scene.revision, clamp_sample(facts.total))
    db.execute('''
        INSERT INTO air_ticks (show, tick, position, revision, public, facts)
        VALUES (?, ?, ?, ?, ?, ?)
    ''', (show, str(tick), position, scene.revision, published.public, encode_mix_facts(facts)))
    return published.payload()


def _publish_transition(db: Connection, show: str, tick: int, position: int, samples, pending) -> dict:
    from_scene = get_scene_revision(db, show, pending.from_revision)
    to_scene = get_scene_revision(db, show, pending.to_revision)
    input_tick = validate_transition_input(samples, from_scene, to_scene)
    from_weight = Fraction(1, 2)
    to_weight = Fraction(1, 2)
    facts = mix_transition(from_scene, to_scene, input_tick, from_weight, to_weight)
    public = transition_public_sample(facts)
    published = PublishedTick(show, tick, position, to_scene.revision, public)
    db.execute('''
        INSERT INTO air_ticks (show, tick, position, revision, public, facts)
        VALUES (?, ?, ?, ?, ?, ?)
    ''', (show, str(tick), position, to_scene.revision, public, encode_transition_facts(facts)))
    set_active_revision(db, show, to_scene.revision)
    discard_pending_transition(db, show)
    return {
        **published.payload(),
        'transition': _transition_payload(facts, pending.from_revision),
    }
