from fractions import Fraction
import math

from onair.facts import (
    MixFacts,
    SendContribution,
    TransitionFacts,
    freeze_mix_facts,
    freeze_transition_facts,
)
from onair.inputs import TickInput
from routing.gain import apply_gain
from routing.groups import active_channels
from routing.scenes import RoutingScene


def clamp_sample(value: int) -> int:
    return min(100, max(-100, value))


def round_half_away(value: Fraction) -> int:
    """Round to the nearest integer, moving exact halves away from zero."""
    half = Fraction(1, 2)
    if value >= 0:
        return math.floor(value + half)
    return math.ceil(value - half)


def send_contributions(scene: RoutingScene, input_tick: TickInput) -> tuple[SendContribution, ...]:
    return tuple(
        SendContribution(
            channel.name,
            channel.speaker,
            apply_gain(input_tick.samples[channel.name], channel.gain),
        )
        for channel in active_channels(scene.channels)
    )


def mix_tick(scene: RoutingScene, input_tick: TickInput) -> MixFacts:
    return freeze_mix_facts(send_contributions(scene, input_tick))


def mix_transition(
    from_scene: RoutingScene,
    to_scene: RoutingScene,
    input_tick: TickInput,
    from_weight: Fraction,
    to_weight: Fraction,
) -> TransitionFacts:
    return freeze_transition_facts(
        from_scene.revision,
        to_scene.revision,
        from_weight,
        to_weight,
        send_contributions(from_scene, input_tick),
        send_contributions(to_scene, input_tick),
    )


def transition_public_sample(facts: TransitionFacts) -> int:
    exact = facts.from_weight * facts.from_total + facts.to_weight * facts.to_total
    return clamp_sample(round_half_away(exact))


def transition_monitor_sample(facts: TransitionFacts, speaker: str) -> int:
    from_remaining = sum(send.value for send in facts.from_sends if send.speaker != speaker)
    to_remaining = sum(send.value for send in facts.to_sends if send.speaker != speaker)
    exact = facts.from_weight * from_remaining + facts.to_weight * to_remaining
    return clamp_sample(round_half_away(exact))
