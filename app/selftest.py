"""`python -m app.manage check-reader [--file PATH] [--channel CHANNEL]`: the owner's live check.

Prints which gate settings are satisfied (never the key), then reads one file through the same
local analyzer, the same gate (`routing.decide_route`) and the same adapter the pipeline uses,
and prints what came back, the model, the time taken, the token counts, and PASS or FAIL.

Exit codes: 0 PASS, 1 FAIL, 2 not configured (or the file could not be read locally).
Without --file it sends the synthetic sample app/samples/reader-check-106.pdf.
"""
from dataclasses import dataclass
from pathlib import Path
import json
import time

from .analysis.types import normalize

SAMPLES = Path(__file__).resolve().parent / 'samples'
SAMPLE_PDF = SAMPLES / 'reader-check-106.pdf'
SAMPLE_EXPECTED = SAMPLES / 'reader-check-106.json'
PASS, FAIL, NOT_CONFIGURED = 0, 1, 2
CHANNEL_PREFERENCE = ('paper', 'email', 'portal', 'whatsapp')

REASONS = {
    'auth': 'the API key was rejected (401). Check ANTHROPIC_API_KEY.',
    'permission': 'the key is not allowed to use this model (403). Check the model id and the account.',
    'billing': 'the account cannot be billed (credit balance or billing problem). Add credit in the Claude Console.',
    'rate_limited': 'rate limited (429) even after retries. Try again in a minute.',
    'overloaded': 'the API is overloaded (529) even after retries. Try again later.',
    'server': 'the API answered with a server error (5xx) even after retries. Try again later.',
    'timeout': 'no answer within TIK_CLAUDE_TIMEOUT_SECONDS.',
    'network': 'could not connect to api.anthropic.com (network, DNS, proxy or firewall).',
    'redirect': 'the API answered with a redirect, which is never followed.',
    'too_large': 'the request was too large (413).',
    'rejected': 'the API rejected the request (4xx). Check TIK_CLAUDE_MODEL; the request id below helps support.',
    'refused': 'the model refused to read the document (stop_reason refusal).',
    'truncated': 'the reply was cut off (stop_reason max_tokens).',
    'invalid_reply': 'the reply did not match the schema, so it was not used.',
    'skipped_size': 'the file is over the size limit for external reading; nothing was sent.',
    'skipped_pages': 'the file has more pages than TIK_CLAUDE_MAX_PAGES; nothing was sent.',
    'skipped_type': 'this file type cannot be sent; nothing was sent.',
    'skipped_encrypted': 'the PDF is password-protected; nothing was sent.',
}


FORMAT_REJECTED = ('the request format was rejected by the API (the reply schema), not a setting. This needs the '
                   'developer: send them the "API said" line above. Nothing in .env.staging can fix it.')
NOT_FOUND = 'the model id was not found; check TIK_CLAUDE_MODEL (HTTP 404).'


@dataclass
class Check:
    label: str
    ok: bool
    note: str


def gate_checks(settings) -> list[Check]:
    """Each gate setting, satisfied or not. The key is reported only as set / not set."""
    channels = sorted(settings.external_channels)
    return [
        Check('TIK_EXTERNAL_EXTRACTOR=claude', settings.external_extractor == 'claude',
              f'is {settings.external_extractor!r}'),
        Check('ANTHROPIC_API_KEY is set', bool(settings.anthropic_api_key),
              'set (not shown)' if settings.anthropic_api_key else 'missing'),
        Check('TIK_CLAUDE_MODEL is set', bool(settings.claude_model), settings.claude_model or 'missing'),
        Check('TIK_PROVIDER_PRIVACY_APPROVED=yes', settings.provider_privacy_approved == 'yes',
              f'is {settings.provider_privacy_approved or "unset"!r}'),
        Check('TIK_EXTERNAL_CHANNELS lists a channel', bool(channels), ','.join(channels) or 'empty'),
    ]


def _channel(settings, requested):
    if requested:
        return requested
    for name in CHANNEL_PREFERENCE:
        if name in settings.external_channels:
            return name
    return 'paper'


def _masked(value):
    return None if not value else '*' * max(0, len(value) - 3) + value[-3:]


def _same_text(a, b) -> bool:
    return bool(a) and bool(b) and normalize(a) == normalize(b)


def _open_state(settings):
    """A database session factory for the usage record and the pause, or None when unreachable."""
    try:
        from .db import database
        _, factory = database(settings, migrate=False)
        with factory() as db:
            from . import reader_state
            reader_state.read_state(db)
        return factory
    except Exception as exc:
        return exc


def run(settings, file=None, channel=None, out=print, external=None, analyzer=None) -> int:
    from . import analysis, reader_state
    from .claude_reader import ReaderError
    from .db import Document
    from .extraction import external_from_settings
    from .routing import decide_route
    from .storage import FileRefused, inspect

    out('Tik external reader self-test')
    out('')
    out('Gate settings:')
    checks = gate_checks(settings)
    for check in checks:
        out(f'  [{"ok" if check.ok else "missing"}] {check.label}: {check.note}')
    out(f'  TIK_EXTERNAL_ALLOW_UNCLASSIFIED: {"yes" if settings.external_allow_unclassified else "no"}')
    out(f'  TIK_CLAUDE_TIMEOUT_SECONDS: {settings.claude_timeout_seconds}   '
        f'TIK_CLAUDE_MAX_PAGES: {settings.claude_max_pages}')
    reader = external if external is not None else external_from_settings(settings)
    if reader is None or not all(c.ok for c in checks):
        out('')
        out('NOT CONFIGURED: set the missing settings above in .env.staging, restart, and run again.')
        return NOT_CONFIGURED

    factory = _open_state(settings)
    if not callable(factory):
        out(f'  database: not reachable ({type(factory).__name__}); usage of this check will not be recorded')
        factory = None
    else:
        with factory() as db:
            pause = reader_state.paused(db, settings)
        if pause:
            out(f'  pause: external reading is paused until {time.strftime("%H:%M", time.localtime(pause["until"]))}'
                f' after a {pause["reason"]} error; this check still runs, and a PASS ends the pause')

    sample = file is None
    path = SAMPLE_PDF if sample else Path(file)
    expected = json.loads(SAMPLE_EXPECTED.read_text(encoding='utf-8')) if sample else None
    out('')
    out(f'File: {"synthetic sample " + path.name if sample else path}')
    try:
        data = path.read_bytes()
        mime, pages = inspect(data, settings)
    except FileRefused as refused:
        out(f'NOT READ: the file is not accepted ({refused.args[0] if refused.args else "refused"}).')
        return NOT_CONFIGURED
    except OSError as exc:
        out(f'NOT READ: cannot open the file ({type(exc).__name__}).')
        return NOT_CONFIGURED
    local = (analyzer or analysis.analyze)(data, mime, path.name, settings)
    out(f'  type {mime}, {pages} page(s); local reading: kind {local.kind or "not recognised"}, '
        f'year {local.year or "-"}')
    doc = Document(channel=_channel(settings, channel), pages=pages, mime=mime)
    route = decide_route(doc, local, settings)
    out(f'  gate for channel {doc.channel!r}: {"allowed" if route.external else "kept local"} ({route.reason})')
    if not route.external:
        out('')
        out(f'FAIL: the gate keeps this file on the server ({route.reason}); nothing was sent.')
        return FAIL

    started = time.monotonic()
    try:
        result = reader.read(data, mime, pages=pages)
    except ReaderError as error:
        took = time.monotonic() - started
        if factory is not None and (error.sent or error.usage.input_tokens):
            reader_state.record_call(_bind(factory), settings,
                                     object_id='check-reader', actor='cli', model=reader.model,
                                     outcome=error.code, request_id=error.request_id, status=error.status,
                                     input_tokens=error.usage.input_tokens, output_tokens=error.usage.output_tokens,
                                     seconds=round(took, 2), pauses=error.pauses, sent=error.sent)
        out(f'  model {reader.model}, {took:.1f} s, HTTP {error.status or "-"}, request id {error.request_id or "-"}, '
            f'tokens in {error.usage.input_tokens} out {error.usage.output_tokens}')
        from .claude_reader import describe_api_error
        detail = describe_api_error(error, settings.anthropic_api_key)
        if detail:
            out(f'  API said: {detail}')
        out('')
        reason = NOT_FOUND if error.status == 404 else REASONS.get(error.code, error.code)
        message = (getattr(error, 'api_error_message', None) or '').lower()
        if error.code in ('rejected', 'too_large') and ('output_config' in message or 'schema' in message):
            reason = FORMAT_REJECTED
        if error.code == 'timeout':
            reason += (' The first call with a new reply format can be slow because the format is prepared'
                       ' on the API\'s side; run it once more.')
        out(f'FAIL: {reason}')
        return FAIL
    if factory is not None:
        reader_state.record_call(_bind(factory), settings, object_id='check-reader', actor='cli',
                                 model=result.model, outcome='ok', request_id=result.request_id,
                                 input_tokens=result.usage.input_tokens, output_tokens=result.usage.output_tokens,
                                 seconds=result.seconds)
    reading = result.reading
    out(f'  model {result.model}, {result.seconds:.1f} s, attempts {result.attempts}, '
        f'request id {result.request_id or "-"}')
    out(f'  tokens: input {result.usage.input_tokens}, output {result.usage.output_tokens}'
        + ('; photo sent as a downscaled copy' if result.image_downscaled else ''))
    out('')
    if sample:
        rows = [('kind', expected['kind'], reading.kind, reading.kind == expected['kind']),
                ('tax year', expected['year'], reading.year, reading.year == expected['year']),
                ('person ID', expected['owner_identifier'], reading.owner_identifier,
                 reading.owner_identifier == expected['owner_identifier']),
                ('issuer', expected['issuer'], reading.issuer, _same_text(reading.issuer, expected['issuer']))]
        out(f'  {"":<10} {"expected":<30} {"came back":<30}')
        for label, want, got, ok in rows:
            out(f'  {label:<10} {str(want):<30} {str(got):<30} {"ok" if ok else "DIFFERENT"}')
        out(f'  also: {len(reading.identifiers)} ID-like numbers, {len(reading.fields)} printed fields, '
            f'pages read {reading.pages_read}, looks complete {reading.complete}, {len(reading.warnings)} warnings')
        wrong = [label for label, _, _, ok in rows if not ok]
        out('')
        if wrong:
            out(f'FAIL: the reply was valid but differs from the sample in: {", ".join(wrong)}.')
            return FAIL
        out('PASS: Claude read the synthetic sample correctly through the gate and the adapter.')
        return PASS
    # An operator's own file: ID numbers are shown masked, field values are not printed.
    out(f'  kind {reading.kind or "-"}, tax year {reading.year or "-"}, person ID {_masked(reading.owner_identifier) or "-"},'
        f' issuer {"found" if reading.issuer else "-"}')
    out(f'  {len(reading.identifiers)} ID-like numbers ({", ".join(_masked(i.value) for i in reading.identifiers) or "-"}),'
        f' {len(reading.fields)} printed fields, pages read {reading.pages_read}, looks complete {reading.complete}')
    out('')
    out('PASS: the reply arrived and passed validation. Compare the values with the document yourself.')
    return PASS


def _bind(factory):
    with factory() as db:
        return db.get_bind()
