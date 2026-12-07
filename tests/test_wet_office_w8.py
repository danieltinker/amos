"""Verification 6, W8: undoing a filing into the line chosen at upload sticks after a re-reading."""
import uuid

from test_triage_api import analyzer, assign, detail, make_pdf, process
from test_wet_office import env  # noqa: F401

NO_IDS = analyzer(kind='106', ids=())        # only the upload choice could file it


def upload_into_line(app, c):
    r = c.post('/api/intake/uploads', data={'upload_id': uuid.uuid4().hex, 'channel': 'paper',
                                            'requirement_id': 'demo-maya-2025-106'},
               files={'file': ('a.pdf', make_pdf(), 'application/pdf')})
    assert r.status_code == 200, r.text
    doc_id = r.json()['receipt_id']
    process(app, c, NO_IDS)
    d = detail(c, doc_id)
    assert (d['status'], d['requirement_id']) == ('review', 'demo-maya-2025-106')
    return doc_id


def reanalyze(app, c, doc_id):
    r = c.post(f'/api/documents/{doc_id}/reanalyze', json={'version': detail(c, doc_id)['version']})
    assert r.status_code == 200, r.text
    process(app, c, NO_IDS)
    return detail(c, doc_id)


def test_unassign_withdraws_the_upload_choice(env):  # noqa: F811
    app, c = env
    doc_id = upload_into_line(app, c)
    r = c.post(f'/api/documents/{doc_id}/unassign', json={'version': detail(c, doc_id)['version']})
    assert r.status_code == 200, r.text
    assert not any(k.startswith('hint_') for k in r.json()['meta'])
    d = reanalyze(app, c, doc_id)
    assert d['status'] == 'needs_matching' and d['requirement_id'] is None


def test_move_withdraws_the_upload_choice(env):  # noqa: F811
    app, c = env
    doc_id = upload_into_line(app, c)
    r = assign(c, doc_id, client_id='demo-dana')
    assert r.status_code == 200, r.text
    assert detail(c, doc_id)['requirement_id'] == 'demo-dana-2025-106'
    assert not any(k.startswith('hint_') for k in detail(c, doc_id)['meta'])
    d = reanalyze(app, c, doc_id)
    assert d['requirement_id'] != 'demo-maya-2025-106' and d['status'] == 'needs_matching'


def test_filing_into_the_chosen_line_keeps_it(env):  # noqa: F811
    app, c = env
    doc_id = upload_into_line(app, c)
    d = reanalyze(app, c, doc_id)                 # nobody undid it: the choice still holds
    assert (d['status'], d['requirement_id']) == ('review', 'demo-maya-2025-106')
