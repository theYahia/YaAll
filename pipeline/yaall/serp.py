"""SERP review card: a manual Markdown draft seeded with the top demand clusters.

No search requests are made here; the owner (optionally with gstack browse screenshots)
fills in who ranks, which wizards appear and whether we can do better.
"""
from __future__ import annotations

from pathlib import Path

from .env import safe_local_path

HEADINGS = ('## Кластеры', '## Кто в топе', '## Вывод')


def draft(card: dict, *, top: int = 20) -> str:
    clusters = sorted(card.get('clusters', []), key=lambda c: -(c.get('max_frequency') or 0))[:top]
    lines = [f"# SERP: {card.get('project')}", '',
             'Черновик. Заполняет владелец по ручному разбору выдачи Яндекса. Числа частот — широкие, не точный спрос.',
             '', HEADINGS[0], '', '| кластер | топ-фраза | max частота | интент |', '|---|---|---|---|']
    for cluster in clusters:
        frequency = cluster.get('max_frequency')
        lines.append(f"| {cluster['cluster_id']} | {cluster.get('top_phrase', '')} | "
                     f"{'no data' if frequency is None else frequency} | {cluster.get('intent', '')} |")
    lines += ['', HEADINGS[1], '']
    for cluster in clusters:
        lines += [f"### {cluster.get('top_phrase', cluster['cluster_id'])}",
                  '- Топ-10 (типы: портал / маркетплейс / сервис / малый сайт): TODO',
                  '- Колдунщики и быстрые ответы: TODO',
                  '- Можем ли лучше и чем: TODO', '']
    lines += [HEADINGS[2], '', '- Достижимые кластеры: TODO', '- Недостижимые и почему: TODO', '']
    return '\n'.join(lines)


def write_draft(path: Path, card: dict, *, top: int = 20) -> dict:
    path = safe_local_path(path)
    if path.exists():
        return dict(status='blocked', reason='Draft exists; edit it instead of regenerating', path=str(path))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(draft(card, top=top), encoding='utf-8')
    return dict(status='ok', path=str(path), clusters=min(top, len(card.get('clusters', []))),
                next='Fill TODO items, then: yaall project advance <id> serp --evidence <path>')


def unfinished(text: str) -> int:
    return text.count('TODO')
