"""Stage graph of the niche-to-site pipeline and who may close each stage."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Stage:
    name: str
    depends: tuple[str, ...]
    owner_gate: bool
    # Structured stages must carry a machine-checkable evidence schema; others accept Markdown.
    schema: str | None
    blocks_improve: bool = True


STAGES: tuple[Stage, ...] = (
    Stage('lessons', (), False, 'yaall.lessons-applied.v1'),
    Stage('idea', ('lessons',), True, None),
    Stage('demand', ('idea',), False, 'yaall.demand-card.v1'),
    Stage('serp', ('demand',), True, None),
    Stage('economics', ('serp',), True, 'yaall.economics.v1'),
    Stage('plan', ('economics',), True, 'yaall.plan.v1'),
    Stage('legal', ('plan',), True, 'yaall.legal.v1'),
    Stage('scaffold', ('plan',), False, 'yaall.scaffold.v1'),
    Stage('content', ('legal', 'scaffold'), True, 'yaall.content.v1'),
    Stage('prelaunch', ('content',), False, 'yaall.prelaunch.v1'),
    Stage('launch', ('prelaunch',), True, 'yaall.launch.v1'),
    Stage('measure', ('launch',), False, 'yaall.measure.v1'),
    Stage('monetize_m2', ('measure',), True, None, blocks_improve=False),
    Stage('upsell_m3', ('measure',), True, None, blocks_improve=False),
    Stage('improve', ('measure',), True, 'yaall.round.v1'),
    Stage('harvest', ('improve',), True, 'yaall.harvest.v1'),
)
BY_NAME: dict[str, Stage] = {stage.name: stage for stage in STAGES}
NAMES: tuple[str, ...] = tuple(stage.name for stage in STAGES)
# A NO-GO at these stages ends the project as a valid, evidence-backed outcome.
# `improve` with decision=stop ends it too; harvest stays open so lessons are not lost.
NO_GO_STAGES = frozenset({'demand', 'economics', 'improve'})
OPEN_AFTER_STOP = frozenset({'harvest'})
STAGE_STATUSES = frozenset({'pending', 'awaiting_approval', 'done', 'failed'})


def stage(name: str) -> Stage:
    try:
        return BY_NAME[name]
    except KeyError:
        raise ValueError('Unknown stage') from None


def blocking_dependencies(name: str, statuses: dict[str, str]) -> list[str]:
    return [dep for dep in stage(name).depends if statuses.get(dep) != 'done']


def next_stages(statuses: dict[str, str]) -> list[str]:
    return [item.name for item in STAGES
            if statuses.get(item.name) in (None, 'pending', 'failed')
            and not blocking_dependencies(item.name, statuses)]
