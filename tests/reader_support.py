"""Stand-ins for the external reader in tests: build the result `ClaudeExtractor.read` returns."""
from app.claude_reader import ExternalReading, ExternalResult, IdNumber, Usage


def reading_result(kind=None, year=None, owner_identifier=None, issuer=None, identifiers=(), fields=(),
                   pages_read=(1,), complete=True, warnings=(), model='synthetic-model', tokens=(100, 20)):
    """An ExternalResult as the adapter would return it after validation."""
    ids = [i if isinstance(i, IdNumber) else IdNumber(**i) for i in identifiers]
    if owner_identifier and owner_identifier not in [i.value for i in ids]:
        ids.append(IdNumber(value=owner_identifier, label='person_id_number', category='person_id',
                            checksum_valid=False))
    reading = ExternalReading(kind=kind, year=year, owner_identifier=owner_identifier, issuer=issuer,
                              identifiers=ids, pages_read=list(pages_read), complete=complete,
                              fields=list(fields), warnings=list(warnings))
    return ExternalResult(reading=reading, model=model, request_id='req_synthetic',
                          usage=Usage(*tokens), seconds=0.1)


class FixedReader:
    """Answers every read with one result (or raises), and records the calls."""
    model = 'synthetic-model'

    def __init__(self, result=None, error=None, calls=None):
        self.result = result
        self.error = error
        self.calls = calls if calls is not None else []

    def read(self, data, mime, pages=None):
        self.calls.append('external')
        if self.error:
            raise self.error
        return self.result
