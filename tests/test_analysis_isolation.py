"""The isolated runner's failure contract.

Every way the child can fail gives a LocalAnalysis with no facts and exactly one warning,
'analysis process failed: <reason>', with reason in engine.ISOLATION_REASONS. Stub children force
each path deterministically, so the tests do not depend on how a machine runs out of memory.
"""
from pathlib import Path
import sys

import pytest

from app.analysis import analyze_isolated, engine
from app.warnings_he import FAILED, note_for

ROOT = Path(__file__).resolve().parent.parent
SAMPLE = (ROOT / 'fixtures' / 'he' / '106-maya-2025.pdf').read_bytes()

# reason -> Python source of a stub child that fails that way
STUBS = {
    'memory_limit': 'import os; os._exit(3)',
    'start_failed': 'import os; os._exit(4)',
    'exit_error': 'raise SystemExit(7)',
    'cpu_limit': 'import os, signal; os.kill(os.getpid(), signal.SIGXCPU)',
    # CPython ignores SIGXFSZ (a Python child sees EFBIG as an OSError -> exit_error); the stub
    # restores the default action, as a non-Python child would have it.
    'file_limit': 'import os, signal; signal.signal(signal.SIGXFSZ, signal.SIG_DFL); os.kill(os.getpid(), signal.SIGXFSZ)',
    'killed': 'import os, signal; os.kill(os.getpid(), signal.SIGKILL)',
    'crashed': 'import os; os.abort()',
    'bad_output': 'import sys; sys.stdout.write("not json")',
    'output_too_large': 'import sys; sys.stdout.write("{}" + " " * 4096)',
    'timeout': 'import time; time.sleep(30)',
}
EXTRA_BAD_OUTPUTS = {
    'json list': 'print("[]")',
    'unknown field': 'print(\'{"surprise": 1}\')',
    'wrong page shape': 'print(\'{"pages": [{"number": 1}]}\')',
    'child raised': 'raise RuntimeError("boom")',
    'segfault': 'import os, signal; os.kill(os.getpid(), signal.SIGSEGV)',
}


def use_stub(monkeypatch, source: str, **limits):
    monkeypatch.setattr(engine, '_child_command', lambda request: [sys.executable, '-I', '-c', source])
    monkeypatch.setattr(engine, 'LIMITS', engine.IsolationLimits(**{'wall_seconds': 10.0, **limits}))


def assert_contract(result, reason: str | None = None):
    assert result.kind is None
    assert result.year is None
    assert result.pages == []
    assert result.identifiers == []
    assert result.fields == []
    assert result.issuer is None
    assert len(result.warnings) == 1
    prefix, _, found = result.warnings[0].partition(': ')
    assert prefix == engine.ISOLATION_FAILURE
    assert found in engine.ISOLATION_REASONS
    if reason:
        assert found == reason
    assert note_for(result.warnings[0]) == FAILED
    summary = result.summary()
    assert summary['readable_pages'] == []
    assert summary['identifiers'] == []


def test_every_reason_has_a_stub():
    assert set(STUBS) | {'start_failed'} == set(engine.ISOLATION_REASONS)


@pytest.mark.parametrize('reason', sorted(STUBS))
def test_each_failure_path_gives_its_reason(monkeypatch, reason):
    limits = {'output_bytes': 100} if reason == 'output_too_large' else {}
    if reason == 'timeout':
        limits = {'wall_seconds': 0.5}
    use_stub(monkeypatch, STUBS[reason], **limits)
    assert_contract(analyze_isolated(SAMPLE, 'application/pdf', 'x.pdf'), reason)


@pytest.mark.parametrize('name', sorted(EXTRA_BAD_OUTPUTS))
def test_other_broken_children(monkeypatch, name):
    use_stub(monkeypatch, EXTRA_BAD_OUTPUTS[name])
    assert_contract(analyze_isolated(SAMPLE, 'application/pdf', 'x.pdf'))


def test_child_that_cannot_be_started(monkeypatch):
    monkeypatch.setattr(engine, '_child_command', lambda request: ['/nonexistent/python-for-tik'])
    assert_contract(analyze_isolated(SAMPLE, 'application/pdf', 'x.pdf'), 'start_failed')


def test_unknown_reason_is_folded_into_exit_error():
    assert engine.isolation_failure('something new').warnings == ['analysis process failed: exit_error']


def test_preview_uses_the_same_reasons(monkeypatch):
    use_stub(monkeypatch, STUBS['memory_limit'])
    with pytest.raises(engine.PreviewFailed) as failed:
        engine.render_page_isolated(SAMPLE, 'application/pdf', 1, 200)
    assert str(failed.value) == 'memory_limit'
    assert failed.value.timed_out is False
    use_stub(monkeypatch, STUBS['timeout'])
    with pytest.raises(engine.PreviewFailed) as failed:
        engine.render_page_isolated(SAMPLE, 'application/pdf', 1, 200, wall_seconds=0.5)
    assert failed.value.timed_out is True
    use_stub(monkeypatch, 'import sys; sys.stdout.write("GIF89a")')
    with pytest.raises(engine.PreviewFailed) as failed:
        engine.render_page_isolated(SAMPLE, 'application/pdf', 1, 200)
    assert str(failed.value) == 'bad_output'


# ---------------------------------------------------------------- the real child under real limits

def test_real_time_limit(monkeypatch):
    monkeypatch.setattr(engine, 'LIMITS', engine.IsolationLimits(wall_seconds=0.05))
    assert_contract(analyze_isolated(SAMPLE, 'application/pdf', 'slow.pdf'), 'timeout')


def test_real_memory_limit_follows_the_contract(monkeypatch):
    """Which reason a too-small limit produces depends on the interpreter and allocator (on one
    machine the libraries fail to load, on another a MemoryError is raised later). Only the
    contract is asserted."""
    monkeypatch.setattr(engine, 'LIMITS', engine.IsolationLimits(memory_bytes=16 * 1024 ** 2))
    result = analyze_isolated(SAMPLE, 'application/pdf', 'big.pdf')
    assert_contract(result)
    assert result.warnings[0].split(': ')[1] in ('memory_limit', 'start_failed', 'crashed', 'exit_error')


def test_real_cpu_limit_follows_the_contract(monkeypatch):
    monkeypatch.setattr(engine, 'LIMITS', engine.IsolationLimits(cpu_seconds=0))
    assert_contract(analyze_isolated(SAMPLE, 'application/pdf', 'x.pdf'))


def test_memory_error_inside_the_child_is_not_reported_as_a_damaged_file(monkeypatch):
    """Inline, a MemoryError is one more analysis warning; in the child it must surface as the
    memory_limit exit code, never as 'pdf could not be opened' or a page warning."""
    from app.analysis import reading

    def exhausted(*args, **kwargs):
        raise MemoryError
    monkeypatch.setattr(reading, 'pdf_page_text', exhausted)
    inline = engine.run_analysis(SAMPLE, 'application/pdf', 'x.pdf', None, propagate_memory_errors=False)
    assert inline.warnings == ['analysis failed: MemoryError']
    assert inline.pages == []
    with pytest.raises(MemoryError):
        engine.run_analysis(SAMPLE, 'application/pdf', 'x.pdf', None, propagate_memory_errors=True)


def test_default_limits_leave_room_for_ocr():
    """Measured on 2026-11-30: the largest image the pixel cap admits (30 MP) needs about 271 MiB of
    address space for the child plus tesseract; the default must stay far above that."""
    assert engine.LIMITS.memory_bytes >= 1024 ** 3
    assert engine.LIMITS.wall_seconds > 100
    assert engine.LIMITS.cpu_seconds >= 100
