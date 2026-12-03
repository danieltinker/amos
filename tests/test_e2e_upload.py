"""Spec §13 items 3 and 4 with the real analysis engine: staff "add documents" (paper, email,
WhatsApp), automatic filing for review, suggestions, one-call filing, and no misfiling.
"""
import pytest

from e2e_support import (DANA, EXPECTED, MAYA, MAYA_EMPLOYER, NOAM, OCR_FILES, UNKNOWN_ID, add_requirement,
                         assert_filed_for_review, assign, detail, make_app, misfiled, needs_tesseract, process,
                         requirement_status, staff_client, upload)

CHANNELS = ['paper', 'email', 'whatsapp']


@pytest.fixture
def office(tmp_path):
    app = make_app(tmp_path)
    client = staff_client(app)
    yield app, client
    client.__exit__(None, None, None)


# ---------------------------------------------------------------- §13.3: a Hebrew 106 is found and filed

@pytest.mark.parametrize('channel', CHANNELS)
def test_hebrew_106_is_found_and_filed_for_review(office, channel):
    app, client = office
    # The demo case expects a 106 from EMPLOYER-A (the English fixtures' employer); the office adds
    # the employer this synthetic Hebrew 106 comes from, as it would for a real client.
    slot = add_requirement(client, 'demo-maya-2025', '106', MAYA, MAYA_EMPLOYER)
    doc_id = upload(client, '106-maya-2025.pdf', channel, sender='maya@example.invalid')
    assert process(client) == 1
    doc = detail(client, doc_id)
    assert_filed_for_review(doc, 'demo-maya', '106', 2025)
    assert doc['channel'] == channel and doc['source'] == 'office' and doc['entry'] == 'manual'
    assert doc['requirement_id'] == slot['id'] and doc['assigned_by'] == 'auto'
    assert requirement_status(app, slot['id']) == 'received'          # never approved by the system
    assert doc['analysis']['engine'] == 'local' and doc['proposal']['provider'] == 'local'
    assert doc['analysis']['route']['external'] is False
    # The reasons: what the engine saw, kept for staff.
    assert 'טופס 106' in doc['analysis']['kind_evidence'][0]
    assert '2025' in doc['analysis']['year_evidence']
    assert MAYA in {hit['value'] for hit in doc['analysis']['identifiers']}
    assert doc['analysis']['owner_basis'] == 'identifier_in_document'
    history = [entry['action'] for entry in doc['history']]
    assert history == ['document_stored', 'document_processed']
    assert misfiled(app) == []


def test_hebrew_106_stored_in_visual_order_is_filed(office):
    app, client = office
    slot = add_requirement(client, 'demo-noam-2025', '106', NOAM)          # no issuer expected
    doc = detail(client, (upload(client, '106-noam-2025-visual.pdf', 'paper'), process(client))[0])
    assert_filed_for_review(doc, 'demo-noam', '106', 2025)
    assert doc['requirement_id'] == slot['id']
    assert requirement_status(app, slot['id']) == 'received'


def test_a_reversed_scanner_text_layer_is_read_but_not_filed_when_pages_are_missing(office):
    _, client = office
    add_requirement(client, 'demo-maya-2025', '106', MAYA, MAYA_EMPLOYER)
    doc = detail(client, (upload(client, '106-maya-2025-reversed-layer.pdf'), process(client))[0])
    assert doc['kind'] == '106' and doc['year'] == 2025
    # The file says "page 1 of 2" but holds one page: incomplete documents wait for staff.
    assert doc['status'] == 'needs_matching'
    assert doc['suggestion']['action'] == 'assign' and doc['suggestion']['client']['id'] == 'demo-maya'
    assert any('2' in note for note in doc['notes'])                     # Hebrew note about the pages


def test_staff_never_see_raw_engine_codes_in_notes(office):
    _, client = office
    doc = detail(client, (upload(client, '106-maya-2025-reversed-layer.pdf'), process(client))[0])
    assert doc['analysis']['warnings']                                   # codes are kept ...
    assert doc['notes'] and all(any('֐' <= ch <= '׿' for ch in note) for note in doc['notes'])


# ---------------------------------------------------------------- §13.4: unresolved documents

def test_unknown_id_number_suggests_a_new_client_then_one_assign_files_it(office):
    app, client = office
    doc = detail(client, (upload(client, '106-unknown-person-2025.pdf'), process(client))[0])
    assert doc['status'] == 'needs_matching' and doc['client'] is None
    s = doc['suggestion']
    assert s['action'] == 'new_client' and s['owner_identifier'] == UNKNOWN_ID
    assert any(UNKNOWN_ID in reason for reason in s['reasons'])
    created = client.post('/api/clients', json={'name': 'לקוח חדש לדוגמה', 'identifier': UNKNOWN_ID,
                                                'year': 2025, 'requirements': ['106']})
    assert created.status_code == 200
    r = assign(client, doc, client_id=created.json()['client_id'])
    assert r.status_code == 200, r.text
    assert r.json()['document']['status'] == 'review'
    assert r.json()['requirement']['status'] == 'received'


def test_two_known_id_numbers_ask_staff_to_choose_then_one_assign_files_it(office):
    app, client = office
    doc = detail(client, (upload(client, '867-joint-maya-noam-2025.pdf'), process(client))[0])
    assert doc['status'] == 'needs_matching' and doc['client'] is None
    s = doc['suggestion']
    assert s['action'] == 'choose_client' and s['client'] is None and s['kind'] == '867'
    r = assign(client, doc, client_id='demo-noam', owner_identifier=NOAM)
    assert r.status_code == 200, r.text
    assert r.json()['requirement']['id'] == 'demo-noam-2025-867'
    assert r.json()['requirement']['status'] == 'received'
    assert r.json()['created'] == {'case': False, 'requirement': False}


def test_an_unrecognised_document_asks_for_a_client_and_one_assign_files_it(office):
    _, client = office
    doc = detail(client, (upload(client, 'irrelevant-flyer.pdf'), process(client))[0])
    assert doc['status'] == 'needs_matching' and doc['kind'] is None
    assert doc['suggestion'] is None
    assert doc['explanation']                                             # a clear Hebrew ask
    r = assign(client, doc, client_id='demo-dana', year=2025, kind='other', owner_identifier=DANA)
    assert r.status_code == 200, r.text
    assert r.json()['document']['status'] == 'review'
    assert r.json()['created']['requirement'] is True


def test_known_client_without_that_requirement_suggests_adding_it(office):
    _, client = office
    doc = detail(client, (upload(client, '106-noam-2025-visual.pdf'), process(client))[0])
    s = doc['suggestion']
    assert doc['status'] == 'needs_matching'
    assert s['action'] == 'add_requirement' and s['client']['id'] == 'demo-noam'
    assert s['case_id'] == 'demo-noam-2025' and s['confidence'] == 'high'
    r = assign(client, doc)
    assert r.status_code == 200, r.text
    assert r.json()['created'] == {'case': False, 'requirement': True}
    assert r.json()['requirement']['status'] == 'received'


def test_same_kind_from_another_issuer_says_so(office):
    _, client = office
    doc = detail(client, (upload(client, '106-maya-2025.pdf'), process(client))[0])
    s = doc['suggestion']
    assert s['action'] == 'add_requirement' and s['client']['id'] == 'demo-maya'
    assert any('EMPLOYER-A' in reason for reason in s['reasons'])
    assert not any('אינו ברשימת החומרים' in reason for reason in s['reasons'])


def test_known_client_without_a_case_for_that_year_suggests_opening_it(office):
    _, client = office
    created = client.post('/api/clients', json={'name': 'לקוח 2024 לדוגמה', 'identifier': UNKNOWN_ID,
                                                'year': 2024, 'requirements': ['106']})
    assert created.status_code == 200
    doc = detail(client, (upload(client, '106-unknown-person-2025.pdf'), process(client))[0])
    s = doc['suggestion']
    assert s['action'] == 'open_case' and s['year'] == 2025 and s['case_id'] is None
    r = assign(client, doc)
    assert r.status_code == 200, r.text
    assert r.json()['created'] == {'case': True, 'requirement': True}
    assert r.json()['case']['year'] == 2025


def test_a_valid_number_without_an_id_label_never_suggests_a_new_client(office, monkeypatch):
    from app import analysis
    from app.analysis.types import IdentifierHit
    real = analysis.analyze

    def unlabelled(data, mime, filename='', settings=None):
        result = real(data, mime, filename, settings)
        result.identifiers = [IdentifierHit(UNKNOWN_ID, 1, 'unknown', True)]
        return result

    app, client = office
    app.state.runtime.analyzer = unlabelled
    doc = detail(client, (upload(client, '106-unknown-person-2025.pdf'), process(client))[0])
    assert (doc['suggestion'] or {}).get('action') != 'new_client'


# ---------------------------------------------------------------- nothing is filed to a client the document does not name

@pytest.mark.parametrize('channel', CHANNELS)
def test_no_sample_is_ever_filed_to_a_client_it_does_not_name(tmp_path, channel):
    app = make_app(tmp_path)
    client = staff_client(app)
    add_requirement(client, 'demo-maya-2025', '106', MAYA, MAYA_EMPLOYER)
    add_requirement(client, 'demo-noam-2025', '106', NOAM)
    # A staff hint that names the wrong client must not override the document's own identity.
    ids = {name: upload(client, name, channel, sender='050-0000001', client_id='demo-maya')
           for name in EXPECTED if not EXPECTED[name].get('ocr')}
    process(client)
    assert misfiled(app) == []
    for name, doc_id in ids.items():
        doc = detail(client, doc_id)
        if doc['assigned_by'] == 'auto':
            assert EXPECTED[name]['kind'] == doc['kind']
            assert doc['client']['identifier'] in EXPECTED[name]['identifiers']
        assert doc['status'] != 'approved'
    filed = {name for name, doc_id in ids.items() if detail(client, doc_id)['assigned_by'] == 'auto'}
    assert {'106-maya-2025.pdf', '106-noam-2025-visual.pdf', 'provident-dana-2025.pdf'} <= filed
    assert '867-joint-maya-noam-2025.pdf' not in filed and 'irrelevant-flyer.pdf' not in filed
    client.__exit__(None, None, None)


# ---------------------------------------------------------------- scanned variants through OCR

@needs_tesseract
@pytest.mark.parametrize('name', OCR_FILES)
def test_scans_are_read_through_ocr(office, name):
    _, client = office
    doc = detail(client, (upload(client, name, 'paper'), process(client))[0])
    expected = EXPECTED[name]
    assert doc['analysis']['ocr_used'] is True
    assert doc['kind'] == expected['kind'] and doc['year'] == expected['year']
    found = {hit['value'] for hit in doc['analysis']['identifiers']}
    assert set(expected['identifiers']) <= found


@needs_tesseract
def test_a_scanned_provident_certificate_is_filed(office):
    app, client = office
    doc = detail(client, (upload(client, 'provident-dana-2025-scan.pdf', 'paper'), process(client))[0])
    assert_filed_for_review(doc, 'demo-dana', 'provident', 2025)
    assert requirement_status(app, 'demo-dana-2025-provident') == 'received'


@needs_tesseract
def test_a_photo_missing_its_second_page_waits_for_staff(office):
    _, client = office
    add_requirement(client, 'demo-maya-2025', '106', MAYA, MAYA_EMPLOYER)
    doc = detail(client, (upload(client, '106-maya-2025-scan.jpg', 'whatsapp'), process(client))[0])
    assert doc['status'] == 'needs_matching'
    assert doc['suggestion']['client']['id'] == 'demo-maya'


def test_without_tesseract_scans_are_kept_with_a_reason(office, monkeypatch):
    from app.analysis import reading
    monkeypatch.setattr(reading, 'tesseract_path', lambda: None)
    _, client = office
    doc = detail(client, (upload(client, 'provident-dana-2025-scan.pdf', 'paper'), process(client))[0])
    assert doc['status'] == 'needs_matching'
    assert 'OCR unavailable: tesseract is not installed' in doc['analysis']['warnings']
    assert any('סרוקים' in note for note in doc['notes'])
