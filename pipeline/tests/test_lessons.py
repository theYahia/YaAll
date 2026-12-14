"""Lessons registry: every rule has evidence, a known stage and a registered check."""
import json

import pytest

from yaall import lessons, project
from yaall.project.store import ProjectStore


def test_registry_complete_and_evidenced():
    rules, digest = lessons.load_registry()
    assert len(digest) == 64
    ids = {rule.id for rule in rules}
    assert {'do-article-structure', 'avoid-programmatic-pages', 'avoid-llm-gates', 'avoid-risk-zones'} <= ids
    assert all(rule.evidence and rule.stage for rule in rules)
    assert {rule.kind for rule in rules} == {'do', 'avoid'}


@pytest.mark.parametrize('change', [{'evidence': ''}, {'check': 'llm.score'}, {'stage': 'nowhere'},
                                    {'kind': 'maybe'}])
def test_invalid_lessons_rejected(change):
    item = dict(id='x', kind='do', title='t', evidence='e', stage='plan', check='manual')
    item.update(change)
    with pytest.raises(ValueError):
        lessons.parse_registry({'schema': 'yaall.lessons.v1', 'lesson': [item]})


def test_duplicate_lesson_rejected():
    item = dict(id='x', kind='do', title='t', evidence='e', stage='plan', check='manual')
    with pytest.raises(ValueError, match='Duplicate'):
        lessons.parse_registry({'schema': 'yaall.lessons.v1', 'lesson': [item, item]})


def test_apply_closes_stage_zero_and_records_manifest(tmp_path):
    project.new_project('dogs', niche='собаки', title='Dogs', root=tmp_path)
    result = lessons.apply('dogs', root=tmp_path)
    assert result['status'] == 'ok' and result['stage_status'] == 'done'
    store = ProjectStore('dogs', tmp_path)
    assert len(store.manifest()['lessons_applied']) == result['lessons_applied']
    evidence = store.read_evidence('lessons')
    assert evidence['registry_sha256'] == lessons.load_registry()[1]
    assert lessons.apply('dogs', root=tmp_path)['status'] == 'blocked'
    assert json.loads(json.dumps(evidence))['automated']
