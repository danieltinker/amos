"""A second person on a client's file (a couple's file): the partner's ID number and name.

Synthetic data only; the partner numbers are generated with a valid check digit."""
import json

from sqlalchemy import select

from app.analysis.types import IdentifierHit, LocalAnalysis, PageText
from app.db import Audit, Client, Correction, Requirement

from test_auth_support import add_user, detail_code, signed_in, staging_app  # noqa: F401
from test_triage_api import MAYA, assign, detail, process
from test_wet_office import env, paper, preview, valid_id  # noqa: F401

PARTNER = valid_id('30303030')
STRANGER = valid_id('40404040')


def labelled(kind='106', year=2025, ids=(MAYA,), issuer='EMPLOYER-A'):
    """A reading whose ID numbers are labelled as personal IDs, check digit as computed."""
    from app.analysis.facts import id_check_digit_valid

    def run(data, mime, filename, settings):
        hits = [IdentifierHit(v, 1, 'person_id', id_check_digit_valid(v)) for v in ids]
        return LocalAnalysis(engine='fake', engine_version='9.9', pages=[PageText(1, 'synthetic', 'pdf_text')],
                             kind=kind, year=year, identifiers=hits, issuer=issuer, declared_pages=1)
    return run


def set_partner(c, client_id='demo-maya', number=PARTNER, name='בן זוג · דוגמה'):
    version = c.get(f'/api/clients/{client_id}').json()['client']['version']
    return c.patch(f'/api/clients/{client_id}', json={'version': version, 'partner_identifier': number,
                                                      'partner_name': name})


def partner_document(app, c, ids=(PARTNER,), kind='106'):
    doc_id = paper(c)
    process(app, c, labelled(kind=kind, ids=ids))
    return doc_id


# ---------------------------------------------------------------- the partner on the client page

def test_staff_enter_edit_and_clear_a_partner_with_an_audit_record(env):  # noqa: F811
    app, c = env
    r = set_partner(c)
    assert r.status_code == 200, r.text
    assert (r.json()['partner_identifier'], r.json()['partner_name']) == (PARTNER, 'בן זוג · דוגמה')
    client = c.get('/api/clients/demo-maya').json()['client']
    assert client['partner_identifier'] == PARTNER
    with app.state.factory() as db:
        entries = list(db.scalars(select(Audit).where(Audit.action == 'client_partner_updated')))
    assert len(entries) == 1 and entries[0].details == {'partner_set': True}
    assert PARTNER not in json.dumps([e.details for e in entries])
    r = set_partner(c, number='', name='')
    assert r.status_code == 200 and r.json()['partner_identifier'] is None and r.json()['partner_name'] is None


def test_a_number_belongs_to_one_person_only(env):  # noqa: F811
    _, c = env
    r = set_partner(c, number='000000002')                      # Noam's own number
    assert r.status_code == 409 and detail_code(r) == 'identity_in_use'
    assert 'נועם' in r.json()['detail']['message']
    r = set_partner(c, number=MAYA)                             # her own number
    assert r.status_code == 409 and detail_code(r) == 'identity_in_use'
    assert set_partner(c).status_code == 200
    r = set_partner(c, client_id='demo-dana')                    # already Maya's partner
    assert r.status_code == 409 and 'כבן/בת זוג' in r.json()['detail']['message']
    r = c.post('/api/clients', json={'name': 'לקוח חדש · דוגמה', 'identifier': PARTNER, 'year': 2025})
    assert r.status_code == 409 and detail_code(r) == 'identity_in_use'
    assert set_partner(c, number='12345').status_code == 422


def test_staging_refuses_a_partner_number_with_a_wrong_check_digit(staging_app):  # noqa: F811
    add_user(staging_app, 'staff.two')
    worker = signed_in(staging_app, 'staff.two')
    with staging_app.state.factory() as db:
        db.add(Client(id='c1', name='לקוחה · דוגמה', identifier=valid_id('50505050')))
        db.commit()
    r = worker.patch('/api/clients/c1', json={'version': 1, 'partner_identifier': '123456789'})
    assert r.status_code == 422 and detail_code(r) == 'invalid_partner_id'
    assert worker.patch('/api/clients/c1', json={'version': 1, 'partner_identifier': PARTNER}).status_code == 200


# ---------------------------------------------------------------- documents of the partner

def test_a_partners_document_resolves_to_the_couples_file_on_the_partners_line(env):  # noqa: F811
    app, c = env
    set_partner(c)
    doc_id = partner_document(app, c)
    d = detail(c, doc_id)
    # No line in the partner's name yet: a suggestion for the couple's file, never the spouse's line.
    assert d['status'] == 'needs_matching' and d['requirement_id'] is None
    assert d['suggestion']['client']['id'] == 'demo-maya'
    assert d['suggestion']['owner_identifier'] == PARTNER and d['suggestion']['action'] == 'add_requirement'
    assert any('בן/בת הזוג' in reason for reason in d['suggestion']['reasons'])
    # One click: a new line in the partner's name, with no "someone else" reason.
    r = assign(c, doc_id, owner_identifier=PARTNER)
    assert r.status_code == 200, r.text
    assert r.json()['requirement']['owner_identifier'] == PARTNER


def test_a_partners_document_files_automatically_into_the_partners_line(env):  # noqa: F811
    app, c = env
    set_partner(c)
    r = c.post('/api/cases/demo-maya-2025/requirements', json={'kind': '106', 'owner_identifier': PARTNER,
                                                                'issuer': 'EMPLOYER-A'})
    assert r.status_code == 200, r.text
    doc_id = partner_document(app, c)
    d = detail(c, doc_id)
    assert (d['status'], d['assigned_by']) == ('review', 'auto')
    with app.state.factory() as db:
        assert db.get(Requirement, d['requirement_id']).owner_identifier == PARTNER


def test_identity_check_keeps_the_two_people_apart(env):  # noqa: F811
    app, c = env
    set_partner(c)
    c.post('/api/cases/demo-maya-2025/requirements', json={'kind': 'provident', 'owner_identifier': PARTNER})
    with app.state.factory() as db:
        partner_line = db.scalar(select(Requirement.id).where(Requirement.owner_identifier == PARTNER))
    # The registered client's document on the partner's line: a reason is required.
    mine = partner_document(app, c, ids=(MAYA,), kind='provident')
    assert detail(c, mine)['requirement_id'] == 'demo-maya-2025-provident'      # her own line
    r = assign(c, mine, kind='provident', requirement_id=partner_line)
    assert r.status_code == 409 and detail_code(r) == 'identity_mismatch'
    r = assign(c, mine, kind='provident', requirement_id=partner_line, override_reason='אישור משותף לשניהם')
    assert r.status_code == 200, r.text
    # The partner's document on the registered client's (now free) line: a reason is required too.
    doc_id = partner_document(app, c, kind='provident')
    assert detail(c, doc_id)['status'] == 'needs_matching'                    # the partner's line is taken
    r = assign(c, doc_id, kind='provident', requirement_id='demo-maya-2025-provident')
    assert r.status_code == 409 and detail_code(r) == 'identity_mismatch'


def test_both_peoples_numbers_in_one_document_never_file_automatically(env):  # noqa: F811
    app, c = env
    set_partner(c)
    c.post('/api/cases/demo-maya-2025/requirements', json={'kind': '867', 'owner_identifier': PARTNER})
    doc_id = partner_document(app, c, ids=(MAYA, PARTNER), kind='867')
    assert detail(c, doc_id)['status'] == 'needs_matching'


def test_without_a_partner_nothing_changes(env):  # noqa: F811
    app, c = env
    doc_id = partner_document(app, c)
    d = detail(c, doc_id)
    assert d['status'] == 'needs_matching' and d['suggestion']['action'] == 'new_client'
    r = assign(c, doc_id, override_reason='בדקתי, זה של בן הזוג')
    assert r.status_code == 200, r.text
    with app.state.factory() as db:
        [row] = db.scalars(select(Correction).where(Correction.document_id == doc_id))
        values = {col.name: getattr(row, col.name) for col in Correction.__table__.columns}
    assert row.partner_suspected is True and PARTNER not in json.dumps(values, default=str)
    s = c.get('/api/analytics/summary').json()
    assert s['corrections']['partner_suspected'] == 1


def test_a_known_number_is_not_a_suspected_partner(env):  # noqa: F811
    app, c = env
    set_partner(c, client_id='demo-noam')                       # the number is Noam's partner
    doc_id = partner_document(app, c)
    r = assign(c, doc_id, override_reason='בדקתי, זה שייך למאיה')
    assert r.status_code == 200, r.text
    with app.state.factory() as db:
        [row] = db.scalars(select(Correction).where(Correction.document_id == doc_id))
    assert row.partner_suspected is False


# ---------------------------------------------------------------- importer

def test_import_reads_optional_partner_columns(env):  # noqa: F811
    app, c = env
    one, two, three = valid_id('60606060'), valid_id('61616161'), valid_id('62626262')
    raw = ('ת.ז,שם,ת.ז בן/בת זוג,שם בן/בת זוג\n'
           f'{one},לקוחה א · דוגמה,{PARTNER},בן זוג א · דוגמה\n'
           f'{two},לקוח ב · דוגמה,,\n'
           f'{three},לקוח ג · דוגמה,{one},\n'            # row 4: partner is row 2's client
           f'{STRANGER},לקוח ד · דוגמה,12345678,\n'     # row 5: short partner number, wrong when padded
           f'000000002,נועם כהן · דוגמה,{two},\n'        # row 6: the partner is row 3's client
           ).encode()
    body = preview(c, raw, name='x.csv').json()
    assert body['rejected'] == [{'row': 4, 'reason_code': 'partner_clash'},
                                {'row': 5, 'reason_code': 'invalid_partner_id'},
                                {'row': 6, 'reason_code': 'partner_clash'}]
    added = {r['identifier']: r for r in body['diff']['added']}
    assert added[one]['partner_identifier'] == PARTNER and added[one]['partner_name'] == 'בן זוג א · דוגמה'
    assert added[two]['partner_identifier'] is None
    assert c.post(f"/api/imports/{body['id']}/apply").status_code == 200
    with app.state.factory() as db:
        client = db.scalar(select(Client).where(Client.identifier == one))
    assert (client.partner_identifier, client.partner_name) == (PARTNER, 'בן זוג א · דוגמה')


def test_import_refuses_a_partner_number_already_in_the_office(env):  # noqa: F811
    _, c = env
    set_partner(c)                                               # Maya's partner
    raw = (f'ת"ז,שם,ת"ז בת זוג\n{valid_id("63636363")},לקוח · דוגמה,{PARTNER}\n'
           f'{valid_id("64646464")},לקוח נוסף · דוגמה,000000003\n'
           f'{PARTNER},מישהו · דוגמה,\n'
           f'{valid_id("65656565")},לקוח תקין · דוגמה,\n').encode()
    body = preview(c, raw, name='x.csv').json()
    assert body['rejected'] == [{'row': 2, 'reason_code': 'partner_clash'}, {'row': 3, 'reason_code': 'partner_clash'},
                                {'row': 4, 'reason_code': 'partner_clash'}]


def test_files_without_partner_columns_are_unchanged_and_keep_partners(env):  # noqa: F811
    app, c = env
    set_partner(c)
    body = preview(c, 'identifier,name\n000000001,מאיה לוי · דוגמה\n'.encode(), name='x.csv').json()
    assert body['diff']['unchanged'] == 1 and body['diff']['changed'] == []
    assert c.post(f"/api/imports/{body['id']}/apply").status_code == 200
    with app.state.factory() as db:
        assert db.get(Client, 'demo-maya').partner_identifier == PARTNER
    added = preview(c, f'ת.ז,שם\n{valid_id("66666666")},חדש · דוגמה\n'.encode(), name='y.csv').json()['diff']['added']
    assert 'partner_identifier' not in added[0]


def test_the_learning_report_counts_suspected_partners_and_leaks_no_number(env, tmp_path):  # noqa: F811
    from app import manage
    app, c = env
    doc_id = partner_document(app, c)
    assert assign(c, doc_id, override_reason='בדקתי, זה של בן הזוג').status_code == 200
    assert manage.main(['learning-report', '--out', str(tmp_path / 'r')], settings=app.state.settings) == 0
    report = json.loads((tmp_path / 'r.json').read_text(encoding='utf-8'))
    assert report['partner_not_entered'] == 1
    text = (tmp_path / 'r.json').read_text(encoding='utf-8') + (tmp_path / 'r.md').read_text(encoding='utf-8')
    assert PARTNER not in text and MAYA not in text
