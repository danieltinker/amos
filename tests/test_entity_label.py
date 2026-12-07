"""The "מספר ישות / זהות" label (live feedback, 7 Dec 2026), on synthetic samples only."""
from pathlib import Path

import pytest

from app.analysis import analyze
from app.analysis.facts import find_identifiers

SAMPLES = Path(__file__).resolve().parent / 'samples'


def contexts(line):
    return [(h.value, h.context) for h in find_identifiers([line])]


@pytest.mark.parametrize('label', ['מספר ישות / זהות', 'מספר ישות/זהות', 'מספר ישות', "מס' ישות/זהות",
                                   'מס. זהות/ישות', 'מספר זהות / ישות', 'מס ישות'])
def test_an_entity_label_with_a_valid_id_is_a_persons_id(label):
    assert contexts(f'{label}: 314159260') == [('314159260', 'person_id')]


def test_an_entity_label_takes_an_eight_digit_id_without_its_leading_zero():
    assert contexts("מס' ישות/זהות: 27182815") == [('027182815', 'person_id')]


def test_an_entity_number_that_fails_the_check_digit_is_not_a_persons_id():
    assert contexts('מספר ישות / זהות: 123456789') == [('123456789', 'unknown')]


@pytest.mark.parametrize('line', ['שם המעסיק: מעסיק דוגמה בע"מ   מספר ישות: 512345679',
                                  'מספר ישות מעסיק: 512345679', 'מספר ישות של המעסיק: 512345679',
                                  'תיק ניכויים 945000079   מספר ישות: 512345679'])
def test_an_entity_number_beside_an_employer_label_is_the_employers(line):
    assert ('512345679', 'employer') in contexts(line)


def test_the_synthetic_106_with_this_label():
    result = analyze((SAMPLES / '106-entity-label.pdf').read_bytes(), 'application/pdf', 'x.pdf', None)
    assert (result.kind, result.year) == ('106', 2025)
    assert [(h.value, h.context) for h in result.identifiers] == [('512345679', 'employer'), ('314159260', 'person_id')]


def test_the_synthetic_106_files_for_the_client_under_enforcement(tmp_path):
    from e2e_support import detail, make_app, process, staff_client
    app = make_app(tmp_path, judge_enforce=True)
    client = staff_client(app)
    r = client.post('/api/clients', json={'name': 'לקוח בדיקה', 'identifier': '314159260', 'year': 2025,
                                          'requirements': ['106']})
    assert r.status_code == 200, r.text
    r = client.post('/api/intake/uploads', data={'upload_id': 'entity-label', 'channel': 'paper'},
                    files={'file': ('a.pdf', (SAMPLES / '106-entity-label.pdf').read_bytes(), 'application/pdf')})
    doc_id = r.json()['receipt_id']
    process(client)
    doc = detail(client, doc_id)
    assert doc['status'] == 'review' and doc['identity_note'] is None


# ---------------------------------------------------------------- explain-document

def _seeded_session(tmp_path):
    from e2e_support import HE, detail, make_app, process, staff_client, upload
    app = make_app(tmp_path)
    client = staff_client(app)
    names = sorted(p.name for p in HE.iterdir() if p.suffix.lower() in ('.pdf', '.jpg', '.png'))
    ids = [upload(client, name, 'paper') for name in names]
    process(client)
    doc = detail(client, ids[names.index('106-maya-2025.pdf')])
    client.post(f"/api/documents/{doc['id']}/dismiss", json={'version': doc['version'], 'reason': 'בדיקה של סיבה'})
    return app, names, ids


def test_explain_document_prints_codes_and_nothing_from_a_document(tmp_path, capsys):
    import json as _json
    from sqlalchemy import select
    from app import manage
    from app.db import Client, Requirement
    app, names, ids = _seeded_session(tmp_path)
    assert manage.main(['explain-document', '--last', '100'], settings=app.state.settings) == 0
    text = capsys.readouterr().out
    with app.state.factory() as db:
        secrets = {c.name for c in db.scalars(select(Client))} | {c.identifier for c in db.scalars(select(Client))}
        secrets |= {r.issuer for r in db.scalars(select(Requirement)) if r.issuer}
    expected = _json.loads((Path(__file__).resolve().parent.parent / 'fixtures/he/expected.json').read_text('utf-8'))
    for item in expected.values():
        secrets |= set(item.get('identifiers') or [])
        if item.get('issuer'):
            secrets.add(item['issuer'])
    secrets |= set(names) | {Path(n).stem for n in names} | {'בדיקה של סיבה', 'מאיה', 'נועם', 'דנה', 'EMPLOYER-A'}
    leaked = sorted(s for s in secrets if s and s in text)
    assert leaked == []
    assert '"decision_code": "filed"' in text and '"route_reason"' in text and '"category"' in text
    assert '"person_id_found": true' in text


def test_explain_document_by_prefix_and_its_refusals(tmp_path, capsys):
    from app import manage
    app, _, ids = _seeded_session(tmp_path)
    settings = app.state.settings
    assert manage.main(['explain-document', ids[0][:8]], settings=settings) == 0
    assert f'"document": "{ids[0]}"' in capsys.readouterr().out
    assert manage.main(['explain-document', 'zz'], settings=settings) == 2
    assert manage.main(['explain-document', 'ffffffff-none'], settings=settings) == 1


# ---------------------------------------------------------------- the missing ID is loud on screen

def test_the_missing_id_is_a_red_warning_on_the_panel_and_in_the_lists():
    root = Path(__file__).resolve().parent.parent / 'frontend' / 'src'
    copy = (root / 'lib' / 'copy.ts').read_text('utf-8')
    panel = (root / 'pages' / 'DocumentPanel.tsx').read_text('utf-8')
    inbox = (root / 'pages' / 'Inbox.tsx').read_text('utf-8')
    assert 'לא נמצאה ת״ז במסמך' in copy
    assert "detail.identity_note === 'no_id_found' && (\n              <Notice kind=\"error\">{NO_ID_FOUND}</Notice>" in panel
    assert 'quiet-note' not in panel
    assert "item.identity_note === 'no_id_found'" in inbox and 'identity-warning' in inbox
