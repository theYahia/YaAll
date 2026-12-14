"""Owner launch checklist. YaALL never buys domains, creates counters or pings IndexNow itself."""
from __future__ import annotations

import json
import tomllib
from datetime import date
from pathlib import Path

from .env import safe_local_path
from .project.manifest import RESERVED_COUNTERS

ITEMS = (
    ('domain', 'Домен куплен и указан в манифесте (site.site)'),
    ('hosting', 'Хостинг: сайт отдаёт dist по HTTPS'),
    ('metrika', 'Свой счётчик Метрики создан (не 108771128), цели data-goal заведены'),
    ('webmaster', 'Хост добавлен и подтверждён в Вебмастере, sitemap отправлен'),
    ('access_checked', 'Дата проверки токенов Вебмастера и Метрики (access_checked_at)'),
    ('legal', 'Стадия legal закрыта: политика ПДн, cookie, маркировка'),
    ('indexnow', 'IndexNow — только с отдельного разрешения; 202 не доказывает индексацию'),
)
TOKEN_MAX_AGE_DAYS = 30


def check_access_checked(checked_at: str | None, *, today: date | None = None) -> list[dict]:
    if not checked_at:
        return [dict(check='launch', severity='error', code='access_check_date_missing', location='launch')]
    age = ((today or date.today()) - date.fromisoformat(checked_at)).days
    if age > TOKEN_MAX_AGE_DAYS or age < 0:
        return [dict(check='launch', severity='error', code=f'access_check_stale_{age}d', location='launch')]
    return []


def checklist(manifest: dict, answers_path: Path | None, *, today: date | None = None) -> dict:
    answers = tomllib.loads(safe_local_path(answers_path).read_text(encoding='utf-8')) if answers_path else {}
    site = manifest.get('site', {})
    done = dict(answers.get('done', {}))
    done['domain'] = bool(site.get('site')) and done.get('domain', False)
    counter = site.get('metrika_counter_id')
    if counter in RESERVED_COUNTERS:
        done['metrika'] = False
    done['metrika'] = bool(counter) and done.get('metrika', False)
    access = check_access_checked(answers.get('access_checked_at'), today=today)
    done['access_checked'] = not access
    items = [dict(id=key, text=text, done=bool(done.get(key, False))) for key, text in ITEMS]
    return dict(schema='yaall.launch.v1', project=manifest['id'], checklist=items,
                access_checked_at=answers.get('access_checked_at'), findings=access,
                status='ok' if all(item['done'] for item in items) else 'partial')


def checklist_bytes(value: dict) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + '\n').encode('utf-8')
