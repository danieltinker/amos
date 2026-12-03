"""scripts/make_env.py: a fresh .env.staging from the example, without leaking or overwriting."""
import io
import os
import re
import stat

import pytest

from app.config import ROOT
from scripts import make_env

ARGS = ['--domain', 'tik-staging.example.invalid', '--acme-email', 'it@example.invalid', '--non-interactive']


def settings_of(path):
    """Active NAME=value lines, as Docker Compose reads them (the last one wins)."""
    values = {}
    for line in path.read_text(encoding='utf-8').splitlines():
        match = re.match(r'^([A-Z][A-Z0-9_]+)=(.*)$', line)
        if match:
            values[match[1]] = match[2]
    return values


def run(tmp_path, *extra, example=None):
    output = tmp_path / '.env.staging'
    argv = ['--output', str(output)] + (['--example', str(example)] if example else []) + ARGS + list(extra)
    return make_env.main(argv), output


def test_writes_fresh_secrets_and_the_answers_with_mode_600(tmp_path, capsys):
    code, output = run(tmp_path)
    assert code == 0
    assert stat.S_IMODE(os.stat(output).st_mode) == 0o600
    values = settings_of(output)
    assert values['TIK_DOMAIN'] == 'tik-staging.example.invalid'
    assert values['TIK_PUBLIC_URL'] == 'https://tik-staging.example.invalid'
    assert values['TIK_ACME_EMAIL'] == 'it@example.invalid'
    assert re.fullmatch(r'[0-9a-f]{64}', values['TIK_SECRET_KEY'])
    assert re.fullmatch(r'[0-9a-f]{48}', values['POSTGRES_PASSWORD'])
    assert re.fullmatch(r'[0-9a-f]{32}', values['WHATSAPP_VERIFY_TOKEN'])
    assert not any('CHANGE-ME' in value for value in values.values())
    printed = capsys.readouterr().out
    for name in ['TIK_SECRET_KEY', 'POSTGRES_PASSWORD', 'WHATSAPP_VERIFY_TOKEN']:
        assert values[name] not in printed


def test_every_run_gets_different_secrets(tmp_path):
    (tmp_path / 'a').mkdir()
    (tmp_path / 'b').mkdir()
    first = settings_of(run(tmp_path / 'a')[1])
    second = settings_of(run(tmp_path / 'b')[1])
    for name in ['TIK_SECRET_KEY', 'POSTGRES_PASSWORD', 'WHATSAPP_VERIFY_TOKEN']:
        assert first[name] != second[name]


def test_refuses_to_overwrite(tmp_path):
    output = tmp_path / '.env.staging'
    output.write_text('KEEP=me\n')
    code, _ = run(tmp_path)
    assert code == 1
    assert output.read_text() == 'KEEP=me\n'


def test_keeps_every_explanation_of_the_example(tmp_path):
    _, output = run(tmp_path)
    example_comments = [line for line in (ROOT / '.env.staging.example').read_text(encoding='utf-8').splitlines()
                        if line.startswith('#') and not make_env.SETTING.match(line)]
    written = output.read_text(encoding='utf-8').splitlines()
    assert all(line in written for line in example_comments)


def test_reader_trial_values_come_from_the_example_markers(tmp_path):
    example = tmp_path / 'example'
    example.write_text('TIK_DOMAIN=x\nTIK_PUBLIC_URL=x\nTIK_ACME_EMAIL=x\nTIK_SECRET_KEY=CHANGE-ME\n'
                       'POSTGRES_PASSWORD=CHANGE-ME\n# WHATSAPP_VERIFY_TOKEN=CHANGE-ME\n'
                       '# TIK_EXTERNAL_EXTRACTOR=none\n#trial TIK_EXTERNAL_EXTRACTOR=claude\n'
                       '# TIK_CLAUDE_MODEL=\n#trial TIK_CLAUDE_MODEL=model-from-example\n'
                       '#trial TIK_PROVIDER_PRIVACY_APPROVED=yes\n#trial ANTHROPIC_API_KEY=not-taken\n'
                       '# TIK_PROVIDER_PRIVACY_APPROVED=no\n# ANTHROPIC_API_KEY=CHANGE-ME\n', encoding='utf-8')
    code, output = run(tmp_path, example=example)
    assert code == 0
    values = settings_of(output)
    assert values['TIK_EXTERNAL_EXTRACTOR'] == 'claude'
    assert values['TIK_CLAUDE_MODEL'] == 'model-from-example'
    # A marker can never approve the provider or supply a key.
    assert values['TIK_PROVIDER_PRIVACY_APPROVED'] == 'no'
    assert values['ANTHROPIC_API_KEY'] == ''
    assert 'paste the key' in output.read_text()


def test_fallback_trial_values_without_markers(tmp_path):
    _, output = run(tmp_path, example=None)
    example_text = (ROOT / '.env.staging.example').read_text(encoding='utf-8')
    values = settings_of(output)
    for name, value in make_env.trial_values(example_text).items():
        assert values[name] == value
    assert values['TIK_PROVIDER_PRIVACY_APPROVED'] == 'no'


def test_privacy_approval_only_when_explicit(tmp_path):
    _, output = run(tmp_path, '--privacy-approved', 'yes')
    assert settings_of(output)['TIK_PROVIDER_PRIVACY_APPROVED'] == 'yes'


def test_reader_off(tmp_path):
    _, output = run(tmp_path, '--reader', 'off')
    values = settings_of(output)
    assert values['TIK_EXTERNAL_EXTRACTOR'] == 'none'
    assert 'ANTHROPIC_API_KEY' not in values


def test_set_other_values_but_never_secrets(tmp_path):
    _, output = run(tmp_path, '--set', 'TIK_SEED=1')
    assert settings_of(output)['TIK_SEED'] == '1'
    (tmp_path / 'x').mkdir()
    code, refused = run(tmp_path / 'x', '--set', 'TIK_SECRET_KEY=abc')
    assert code == 1 and not refused.exists()


@pytest.mark.parametrize('domain', ['', 'not a host', 'http://tik.example.invalid', 'localhost'])
def test_bad_domains_are_refused(tmp_path, domain):
    code = make_env.main(['--output', str(tmp_path / 'e'), '--domain', domain,
                          '--acme-email', 'it@example.invalid', '--non-interactive'])
    assert code == 1
    assert not (tmp_path / 'e').exists()


def test_public_url_must_be_https(tmp_path):
    code, output = run(tmp_path, '--public-url', 'http://tik-staging.example.invalid')
    assert code == 1 and not output.exists()


def test_interactive_answers_and_hidden_api_key(tmp_path, monkeypatch, capsys):
    answers = iter(['tik.example.invalid', '', 'it@example.invalid', 'yes', 'yes', 'yes'])
    monkeypatch.setattr('builtins.input', lambda prompt='': next(answers))
    monkeypatch.setattr(make_env.getpass, 'getpass', lambda prompt='': 'sk-test-' + 'x' * 40)
    monkeypatch.setattr('sys.stdin', io.StringIO())
    monkeypatch.setattr(make_env.sys.stdin, 'isatty', lambda: True)
    output = tmp_path / '.env.staging'
    assert make_env.main(['--output', str(output)]) == 0
    values = settings_of(output)
    assert values['TIK_PUBLIC_URL'] == 'https://tik.example.invalid'
    assert values['TIK_PROVIDER_PRIVACY_APPROVED'] == 'yes'
    assert values['ANTHROPIC_API_KEY'] == 'sk-test-' + 'x' * 40
    assert 'sk-test-' not in capsys.readouterr().out


def test_generated_file_is_accepted_by_the_application(tmp_path, monkeypatch):
    """The written file, loaded as the containers would get it, passes staging validation."""
    from app.config import Settings
    _, output = run(tmp_path)
    for name, value in settings_of(output).items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv('TIK_ENV', 'staging')
    monkeypatch.setenv('DATABASE_URL', 'postgresql+psycopg://tik:pw@db:5432/tik')
    settings = Settings(data_dir=tmp_path / 'data').prepare()
    assert settings.environment == 'staging'
