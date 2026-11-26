from dataclasses import dataclass
from sqlite3 import Connection

from onair.facts import TransitionFacts
from onair.reads import PublishedTick, list_published_ticks_with_facts
from routing.scenes import RoutingScene, get_scene_revision


@dataclass(frozen=True)
class ProgramEntry:
    tick: PublishedTick
    scene: RoutingScene
    transition: TransitionFacts | None = None
    from_scene: RoutingScene | None = None

    def _transition_payload(self) -> dict:
        return {
            'from_revision': self.transition.from_revision,
            'to_revision': self.transition.to_revision,
            'from_weight': float(self.transition.from_weight),
            'to_weight': float(self.transition.to_weight),
        }

    def payload(self) -> dict:
        result = {**self.tick.payload(), 'channels': self.scene.payload()['channels']}
        if self.transition is not None:
            result['transition'] = self._transition_payload()
            result['from_channels'] = self.from_scene.payload()['channels']
        return result


def load_program_timeline(db: Connection, show: str, through: int | None) -> list[ProgramEntry]:
    scenes: dict[int, RoutingScene] = {}
    entries = []
    for tick, facts in list_published_ticks_with_facts(db, show, through):
        if tick.revision not in scenes:
            scenes[tick.revision] = get_scene_revision(db, show, tick.revision)
        if isinstance(facts, TransitionFacts):
            from_revision = facts.from_revision
            if from_revision not in scenes:
                scenes[from_revision] = get_scene_revision(db, show, from_revision)
            entries.append(ProgramEntry(tick, scenes[tick.revision], facts, scenes[from_revision]))
        else:
            entries.append(ProgramEntry(tick, scenes[tick.revision]))
    return entries
