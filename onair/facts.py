from collections.abc import Iterable
from dataclasses import dataclass
from fractions import Fraction
import json


@dataclass(frozen=True)
class SendContribution:
    name: str
    speaker: str | None
    value: int


@dataclass(frozen=True)
class MixFacts:
    contributions: tuple[SendContribution, ...]
    total: int


@dataclass(frozen=True)
class TransitionFacts:
    from_revision: int
    to_revision: int
    from_weight: Fraction
    to_weight: Fraction
    from_sends: tuple[SendContribution, ...]
    to_sends: tuple[SendContribution, ...]

    @property
    def from_total(self) -> int:
        return sum(send.value for send in self.from_sends)

    @property
    def to_total(self) -> int:
        return sum(send.value for send in self.to_sends)


def freeze_mix_facts(contributions: Iterable[SendContribution]) -> MixFacts:
    sends = tuple(contributions)
    return MixFacts(sends, sum(send.value for send in sends))


def freeze_transition_facts(
    from_revision: int,
    to_revision: int,
    from_weight: Fraction,
    to_weight: Fraction,
    from_sends: Iterable[SendContribution],
    to_sends: Iterable[SendContribution],
) -> TransitionFacts:
    return TransitionFacts(
        from_revision,
        to_revision,
        from_weight,
        to_weight,
        tuple(from_sends),
        tuple(to_sends),
    )


def _encode_sends(sends: tuple[SendContribution, ...]) -> list[list]:
    return [[send.name, send.speaker, hex(send.value)] for send in sends]


def encode_mix_facts(facts: MixFacts) -> str:
    # A product can exceed both SQLite's integer range and the decimal JSON digit limit.
    return json.dumps({
        'total': hex(facts.total),
        'sends': _encode_sends(facts.contributions),
    }, separators=(',', ':'))


def encode_transition_facts(facts: TransitionFacts) -> str:
    return json.dumps({
        'kind': 'transition',
        'from_revision': facts.from_revision,
        'to_revision': facts.to_revision,
        'from_weight': f'{facts.from_weight.numerator}/{facts.from_weight.denominator}',
        'to_weight': f'{facts.to_weight.numerator}/{facts.to_weight.denominator}',
        'from_sends': _encode_sends(facts.from_sends),
        'to_sends': _encode_sends(facts.to_sends),
    }, separators=(',', ':'))


def _decode_sends(raw: list[list]) -> tuple[SendContribution, ...]:
    return tuple(
        SendContribution(name, speaker, int(value, 16)) for name, speaker, value in raw
    )


def _decode_mix(raw: dict) -> MixFacts:
    return MixFacts(_decode_sends(raw['sends']), int(raw['total'], 16))


def decode_mix_facts(encoded: str) -> MixFacts:
    return _decode_mix(json.loads(encoded))


def decode_tick_facts(encoded: str) -> MixFacts | TransitionFacts:
    raw = json.loads(encoded)
    if raw.get('kind') == 'transition':
        return TransitionFacts(
            raw['from_revision'],
            raw['to_revision'],
            Fraction(raw['from_weight']),
            Fraction(raw['to_weight']),
            _decode_sends(raw['from_sends']),
            _decode_sends(raw['to_sends']),
        )
    return _decode_mix(raw)
