"""Partner re-check on 2349d87: W22 (an upload choice), W23 (a re-import), W17 (an unlabelled
number with no reading). Synthetic data only."""
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.config import Settings
from app.db import Client, PipelineRun, Requirement
from app.main import create_app

from e2e_support import make_app, staff_client
from test_claude_reader import GATE
from test_couple_file import PARTNER, set_partner
from test_couple_file_w19 import THIRD, couple, reading
from test_triage_api import MAYA, detail, make_pdf, process, staff
from test_wet_office import env, preview, valid_id  # noqa: F401


def app_with(tmp_path, **settings):
    app = create_app(Settings(data_dir=tmp_path, workers=False, **settings))
    client = TestClient(app)
    client.__enter__()
    staff(client)
    return app, client


def upload_into(app, c, requirement_id, hits):
    r = c.post('/api/intake/uploads', data={'upload_id': uuid.uuid4().hex, 'channel': 'paper',
                                            'requirement_id': requirement_id},
               files={'file': ('a.pdf', make_pdf(), 'application/pdf')})
    assert r.status_code == 200, r.text
    doc_id = r.json()['receipt_id']
    process(app, c, reading(hits))
    return doc_id


def partner_line(app):
    with app.state.factory() as db:
        return db.scalar(select(Requirement.id).where(Requirement.owner_identifier == PARTNER))


# ---------------------------------------------------------------- W22

@pytest.mark.parametrize('enforce', [False, True])
def test_w22_an_upload_choice_never_files_a_document_naming_both_people(tmp_path, enforce):
    app, c = app_with(tmp_path, judge_enforce=enforce)
    couple(c)
    for context in ('person_id', 'unknown'):
        doc_id = upload_into(app, c, 'demo-maya-2025-106', [(PARTNER, 'person_id'), (MAYA, context)])
        d = detail(c, doc_id)
        assert d['status'] == 'needs_matching' and d['requirement_id'] is None, (enforce, context, d['status'])
        if not enforce:
            assert d['explanation_code'] == 'identity_conflict'
            assert d['suggestion']['both_people'] is True and d['suggestion']['requirement_id'] is None


@pytest.mark.parametrize('enforce', [False, True])
def test_w22_an_upload_choice_never_files_a_third_persons_form_naming_the_partner(tmp_path, enforce):
    app, c = app_with(tmp_path, judge_enforce=enforce)
    couple(c)
    doc_id = upload_into(app, c, partner_line(app), [(THIRD, 'person_id'), (PARTNER, 'person_id')])
    d = detail(c, doc_id)
    assert d['status'] == 'needs_matching' and d['requirement_id'] is None


def test_w22_the_upload_choice_still_files_the_persons_own_document(tmp_path):
    app, c = app_with(tmp_path)
    couple(c)
    doc_id = upload_into(app, c, partner_line(app), [(PARTNER, 'person_id')])
    assert detail(c, doc_id)['status'] == 'review'


# ---------------------------------------------------------------- W23

def test_w23_a_reimport_never_replaces_or_clears_a_partner_with_lines(env):  # noqa: F811
    app, c = env
    couple(c)
    other = valid_id('80808080')
    raw = ('ת.ז,שם,ת.ז בן/בת זוג,שם בן/בת זוג\n'
           f'000000001,מאיה לוי חדש · דוגמה,{THIRD},בן זוג אחר · דוגמה\n'
           f'{other},לקוחה חדשה · דוגמה,,\n').encode()
    body = preview(c, raw, name='x.csv').json()
    assert body['rejected'] == [{'row': 2, 'reason_code': 'partner_has_lines'}]
    assert [r['identifier'] for r in body['diff']['added']] == [other]
    assert body['diff']['changed'] == []
    assert c.post(f"/api/imports/{body['id']}/apply").status_code == 200
    with app.state.factory() as db:
        maya = db.get(Client, 'demo-maya')
    assert (maya.name, maya.partner_identifier, maya.partner_name) == ('מאיה לוי · דוגמה', PARTNER, 'בן זוג · דוגמה')


def test_w23_the_same_partner_or_no_lines_imports_as_before(env):  # noqa: F811
    app, c = env
    couple(c)
    assert set_partner(c, client_id='demo-noam', number=valid_id('81818181')).status_code == 200   # no lines
    raw = ('ת.ז,שם,ת.ז בן/בת זוג\n'
           f'000000001,מאיה לוי · דוגמה,{PARTNER}\n'
           f'000000002,נועם כהן · דוגמה,{THIRD}\n').encode()
    body = preview(c, raw, name='x.csv').json()
    assert body['rejected'] == []
    assert [r['identifier'] for r in body['diff']['changed']] == ['000000002']
    assert c.post(f"/api/imports/{body['id']}/apply").status_code == 200
    with app.state.factory() as db:
        assert db.get(Client, 'demo-noam').partner_identifier == THIRD


def test_w23_rejection_code_has_hebrew_on_the_screen():
    from test_v03_integration import ts_table
    from app import importer
    assert 'partner_has_lines' in importer.REJECT_CODES and 'partner_has_lines' in ts_table('IMPORT_REJECT')


# ---------------------------------------------------------------- W17

def test_w17_an_unlabelled_number_is_not_pre_filled_when_no_reading_arrived(tmp_path):
    app = make_app(tmp_path, **(GATE | {'external_mode': 'verify', 'judge_enforce': True}))
    app.state.runtime.external = None                       # the reader is not running
    c = staff_client(app)
    couple(c)
    r = c.post('/api/intake/uploads', data={'upload_id': uuid.uuid4().hex, 'channel': 'paper'},
               files={'file': ('a.pdf', make_pdf(), 'application/pdf')})
    doc_id = r.json()['receipt_id']
    process(app, c, reading([(PARTNER, 'unknown')]))
    d = detail(c, doc_id)
    assert d['status'] == 'needs_matching' and d['explanation_code'] == 'reader_unavailable'
    assert d['suggestion']['requirement_id'] is None and d['suggestion']['owner_identifier'] is None
    assert d['suggestion']['action'] != 'assign'
    # A labelled number is still pre-filled (control).
    r = c.post('/api/intake/uploads', data={'upload_id': uuid.uuid4().hex, 'channel': 'paper'},
               files={'file': ('b.pdf', make_pdf(), 'application/pdf')})
    labelled = r.json()['receipt_id']
    process(app, c, reading([(PARTNER, 'person_id')]))
    assert detail(c, labelled)['suggestion']['requirement_id'] == partner_line(app)


def test_w17_an_unlabelled_owner_is_not_sufficient_in_fallback(tmp_path):
    app = make_app(tmp_path, **(GATE | {'external_mode': 'fallback'}))
    app.state.runtime.external = None
    c = staff_client(app)
    couple(c)
    r = c.post('/api/intake/uploads', data={'upload_id': uuid.uuid4().hex, 'channel': 'paper'},
               files={'file': ('a.pdf', make_pdf(), 'application/pdf')})
    doc_id = r.json()['receipt_id']
    process(app, c, reading([(PARTNER, 'unknown')]))
    with app.state.factory() as db:
        run = db.scalar(select(PipelineRun).where(PipelineRun.document_id == doc_id))
    assert run.local['sufficient'] is False and run.route_reason != 'local_sufficient'
