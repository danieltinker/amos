"""Fix round 3: one issuer rule for filing and approval, honest wording for one line, suggestions
read against the current state of the line. Real analysis engine, synthetic data."""
import pytest

from e2e_support import MAYA, MAYA_EMPLOYER, add_requirement, assign, detail, make_app, process, staff_client, upload


@pytest.fixture
def office(tmp_path):
    app = make_app(tmp_path)
    client = staff_client(app)
    yield app, client
    client.__exit__(None, None, None)


def approve(client, doc_id, requirement_id, **extra):
    doc = detail(client, doc_id)
    return client.post(f'/api/documents/{doc_id}/review', json={
        'version': doc['version'], 'requirement_id': requirement_id, 'decision': 'approve',
        'confirm_complete': True} | extra)


# ---------------------------------------------------------------- 1. one issuer rule

def test_a_document_filed_by_the_issuer_in_text_rule_is_approved_without_override(office):
    _, client = office
    doc_id = upload(client, '106-maya-2025-employer-a.pdf')
    process(client)
    doc = detail(client, doc_id)
    assert doc['status'] == 'review' and doc['requirement_id'] == 'demo-maya-2025-106'
    assert doc['analysis']['issuer_match'] == {'requirement_id': 'demo-maya-2025-106', 'basis': 'in_text'}
    r = approve(client, doc_id, 'demo-maya-2025-106')
    assert r.status_code == 200, r.text


def test_another_employer_against_the_employer_a_line_is_still_refused(office):
    _, client = office
    doc_id = upload(client, '106-maya-2025.pdf')          # employer אור ים דוגמה בע"מ
    process(client)
    doc = detail(client, doc_id)
    assert doc['status'] == 'needs_matching'
    # Attach it to the EMPLOYER-A line by moving the document there directly (no staff correction).
    app = client.app
    with app.state.factory() as db:
        from app.db import Document, Requirement
        row = db.get(Document, doc_id)
        row.case_id, row.requirement_id, row.status = 'demo-maya-2025', 'demo-maya-2025-106', 'review'
        db.get(Requirement, 'demo-maya-2025-106').document_id = doc_id
        db.commit()
    r = approve(client, doc_id, 'demo-maya-2025-106')
    assert r.status_code == 409 and 'סותר' in r.json()['detail']


def test_a_match_established_for_one_line_does_not_carry_to_another(office):
    _, client = office
    doc_id = upload(client, '106-maya-2025-employer-a.pdf')
    process(client)
    other = add_requirement(client, 'demo-maya-2025', '106', MAYA, 'מעסיק אחר דוגמה')
    with client.app.state.factory() as db:
        from app.db import Document, Requirement
        row = db.get(Document, doc_id)
        db.get(Requirement, 'demo-maya-2025-106').document_id = None
        row.requirement_id = other['id']
        db.get(Requirement, other['id']).document_id = doc_id
        db.commit()
    r = approve(client, doc_id, other['id'])
    assert r.status_code == 409


def test_a_line_staff_chose_records_the_basis_and_approves(office):
    _, client = office
    doc_id = upload(client, '106-maya-2025.pdf')
    process(client)
    r = assign(client, detail(client, doc_id), requirement_id='demo-maya-2025-106')
    assert r.status_code == 200, r.text
    assert detail(client, doc_id)['analysis']['issuer_match'] == {'requirement_id': 'demo-maya-2025-106',
                                                                  'basis': 'staff'}
    assert approve(client, doc_id, 'demo-maya-2025-106').status_code == 200


def test_an_exact_issuer_records_exact(office):
    _, client = office
    slot = add_requirement(client, 'demo-maya-2025', '106', MAYA, MAYA_EMPLOYER)
    doc_id = upload(client, '106-maya-2025.pdf')
    process(client)
    assert detail(client, doc_id)['analysis']['issuer_match'] == {'requirement_id': slot['id'], 'basis': 'exact'}


# ---------------------------------------------------------------- 2. one line or several

def test_choose_requirement_wording_for_one_line(office):
    _, client = office
    doc_id = upload(client, '106-maya-2025.pdf')
    process(client)
    r = assign(client, detail(client, doc_id), requirement_id=None)
    body = r.json()['detail']
    assert body['code'] == 'choose_requirement' and len(body['options']) == 1
    assert 'כמה' not in body['message'] and 'ממנפיק אחר' in body['message']


def test_choose_requirement_wording_for_several_lines(office):
    _, client = office
    add_requirement(client, 'demo-maya-2025', '106', MAYA, 'מעסיק שני דוגמה')
    doc_id = upload(client, '106-maya-2025.pdf')
    process(client)
    body = assign(client, detail(client, doc_id), requirement_id=None).json()['detail']
    assert len(body['options']) == 2 and 'כמה' in body['message']


# ---------------------------------------------------------------- 3. suggestions read the current line

def test_a_waiting_suggestion_turns_into_slot_taken_when_the_line_is_filled(office):
    _, client = office
    # A mail connector document from an unknown sender: a suggestion only, never filed.
    from app.pipeline import ingest
    from e2e_support import he_bytes
    app = client.app
    with app.state.factory() as db:
        doc, _ = ingest(db, app.state.settings, data=he_bytes('provident-dana-2025-scan.pdf'),
                        filename='scan.pdf', source='email', key='email:test:1#1', case_id=None,
                        contact_id=None, actor='connector', channel='email', entry='connector',
                        sender='stranger@example.invalid')
        first = doc.id
    process(client)
    waiting = detail(client, first)
    assert waiting['suggestion']['action'] == 'assign'
    assert waiting['suggestion']['requirement_id'] == 'demo-dana-2025-provident'
    filed = upload(client, 'provident-dana-2025.pdf')
    process(client)
    assert detail(client, filed)['status'] == 'review'
    now = detail(client, first)
    assert now['suggestion']['action'] == 'slot_taken'
    assert now['suggestion']['existing']['document_id'] == filed
    assert now['explanation_code'] == 'slot_taken'
    item = next(i for i in client.get('/api/inbox').json()['items'] if i['id'] == first)
    assert item['suggestion']['action'] == 'slot_taken'
    # Freed again: back to "assign" with no stale "already received" reason.
    filed_doc = detail(client, filed)
    assert client.post(f'/api/documents/{filed}/unassign', json={'version': filed_doc['version']}).status_code == 200
    again = detail(client, first)
    assert again['suggestion']['action'] == 'assign' and again['suggestion']['existing'] is None
    assert 'כבר התקבל מסמך לפריט זה ברשימה' not in again['suggestion']['reasons']
    assert assign(client, again).status_code == 200
