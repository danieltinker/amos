"""Administration commands.

    python -m app.manage migrate          # bring the schema to the latest revision (and bootstrap)
    python -m app.manage seed-demo        # add the three synthetic demo clients (empty database only)
    python -m app.manage create-admin --username NAME [--display-name "..."]
    python -m app.manage reset-password --username NAME [--reset-mfa]
    python -m app.manage list-users
    python -m app.manage explain-document <id or prefix> | --last N   # codes only, safe to paste
    python -m app.manage check-reader [--file PATH] [--channel CHANNEL]   # live check of reading with Claude
    python -m app.manage learning-report --out PATH   # anonymised wet-test report (PATH.json, PATH.md)

Passwords are never taken from the command line. They are prompted without echo, or read from
the first line of standard input when it is not a terminal (for scripted setups).
"""
import argparse
import getpass
import sys
import time

from sqlalchemy import select

from . import security
from .config import Settings
from .db import StaffUser, audit, current_revision, database, head_revision, make_engine, run_migrations
from .seed import seed


def cmd_migrate(args, settings) -> int:
    engine = make_engine(settings)
    run_migrations(engine)
    with engine.connect() as connection:
        revision = current_revision(connection)
    print(f'Database schema at revision {revision} (head {head_revision()}).')
    _, factory = database(settings, migrate=False)
    with factory() as db:
        user = security.bootstrap_admin(db, settings)
    if user:
        print(f'Bootstrap admin "{user.username}" created; it must change its password at first sign-in.')
    return 0


def cmd_seed_demo(args, settings) -> int:
    _, factory = database(settings)
    with factory() as db:
        seed(db)
    print('Synthetic demo clients are present (seeding is skipped when clients already exist).')
    return 0


def read_password(stdin=None, prompt='Password: ') -> str:
    """Prompt twice without echo on a terminal; otherwise read one line from standard input."""
    stream = stdin or sys.stdin
    if stream.isatty():
        first = getpass.getpass(prompt)
        second = getpass.getpass('Repeat the password: ')
        if first != second:
            raise ValueError('The two passwords differ.')
        return first
    return stream.readline().rstrip('\r\n')


def _password_or_error(username):
    try:
        password = read_password()
    except ValueError as problem:
        print(problem, file=sys.stderr)
        return None
    problem = security.password_problem(password, username)
    if problem:
        print(f'Password refused: {problem}', file=sys.stderr)
        return None
    return password


def configure_create_admin(parser):
    parser.add_argument('--username', required=True)
    parser.add_argument('--display-name', default='')


def cmd_create_admin(args, settings) -> int:
    username = security.normalize_username(args.username)
    problem = security.username_problem(username)
    if problem:
        print(f'User name refused: {problem}', file=sys.stderr)
        return 2
    password = _password_or_error(username)
    if password is None:
        return 2
    _, factory = database(settings)
    with factory() as db:
        try:
            user = security.new_staff_user(db, username, password, display_name=args.display_name,
                                           role='admin', must_change_password=False)
        except LookupError:
            print(f'A user named "{username}" already exists.', file=sys.stderr)
            return 1
        except ValueError as problem:
            print(f'Refused: {problem}', file=sys.stderr)
            return 2
        audit(db, 'cli', 'staff_user.created', user.id, username=user.username, role='admin')
        db.commit()
    print(f'Admin "{username}" created.')
    return 0


def configure_reset_password(parser):
    parser.add_argument('--username', required=True)
    parser.add_argument('--reset-mfa', action='store_true', help='also remove the authenticator app')


def cmd_reset_password(args, settings) -> int:
    username = security.normalize_username(args.username)
    _, factory = database(settings)
    with factory() as db:
        user = security.find_user(db, username)
        if user is None:
            print(f'No user named "{username}".', file=sys.stderr)
            return 1
        password = _password_or_error(username)
        if password is None:
            return 2
        security.set_password(user, password, must_change=True)
        security.revoke_sessions(db, user.id)
        details = {'password_reset': True}
        if args.reset_mfa:
            user.totp_enabled = False
            user.totp_secret = None
            user.totp_last_step = None
            details['mfa_reset'] = True
        audit(db, 'cli', 'staff_user.updated', user.id, **details)
        db.commit()
    print(f'Password for "{username}" reset; it must be changed at the next sign-in. Existing sessions ended.')
    return 0


def _when(timestamp):
    if not timestamp:
        return '-'
    return time.strftime('%Y-%m-%d %H:%M', time.localtime(timestamp))


def cmd_list_users(args, settings) -> int:
    _, factory = database(settings)
    with factory() as db:
        users = db.scalars(select(StaffUser).order_by(StaffUser.username)).all()
    if not users:
        print('No staff users.')
        return 0
    print(f'{"username":<24} {"role":<6} {"active":<6} {"mfa":<4} {"must_change":<11} last_login')
    for user in users:
        print(f'{user.username:<24} {user.role:<6} {"yes" if user.active else "no":<6} '
              f'{"yes" if user.totp_enabled else "no":<4} {"yes" if user.must_change_password else "no":<11} '
              f'{_when(user.last_login_at)}')
    return 0


def configure_check_reader(parser):
    parser.add_argument('--file', help='read this file instead of the built-in synthetic sample')
    parser.add_argument('--channel', choices=['paper', 'email', 'portal', 'whatsapp'],
                        help='the channel the gate should assume (default: the first allowed of paper, email, portal)')


def cmd_check_reader(args, settings) -> int:
    from .selftest import run
    return run(settings, file=args.file, channel=args.channel)


def configure_learning_report(parser):
    parser.add_argument('--out', required=True,
                        help='where to write: PATH.json and PATH.md, or learning-report.* inside a directory')


def cmd_learning_report(args, settings) -> int:
    from .analytics import write_report
    _, factory = database(settings, migrate=False)
    with factory() as db:
        json_path, md_path = write_report(db, args.out)
    print(f'Learning report written: {json_path} and {md_path} (anonymised: counts and rates only).')
    return 0


def configure_explain_document(parser):
    parser.add_argument('document', nargs='?', help='the document id, or its first characters')
    parser.add_argument('--last', type=int, help='explain the N most recent documents instead')


def cmd_explain_document(args, settings) -> int:
    from .explain import run
    return run(settings, document=args.document, last=args.last)


# name -> (handler(args, settings) -> int, help, configure(parser) or None)
COMMANDS = {
    'migrate': (cmd_migrate, 'Apply database migrations (and create the bootstrap admin when configured).', None),
    'seed-demo': (cmd_seed_demo, 'Add synthetic demo clients to an empty database.', None),
    'create-admin': (cmd_create_admin, 'Create an admin user; the password is prompted or read from stdin.',
                     configure_create_admin),
    'reset-password': (cmd_reset_password, 'Set a new password for a user, who must change it at sign-in.',
                       configure_reset_password),
    'list-users': (cmd_list_users, 'List staff users.', None),
    'explain-document': (cmd_explain_document, 'Print what the system did with a document, as codes only '
                         '(safe to paste to the developer).', configure_explain_document),
    'check-reader': (cmd_check_reader, 'Send one synthetic sample (or --file) to the external reader and report '
                     'PASS or FAIL. Never prints the key.', configure_check_reader),
    'learning-report': (cmd_learning_report, 'Write the anonymised wet-test learning report (JSON and Markdown).',
                        configure_learning_report),
}


def build_parser():
    parser = argparse.ArgumentParser(prog='python -m app.manage', description='Tik administration')
    sub = parser.add_subparsers(dest='command', required=True)
    for name, entry in COMMANDS.items():
        handler, help_text = entry[0], entry[1]
        configure = entry[2] if len(entry) > 2 else None
        command_parser = sub.add_parser(name, help=help_text)
        if configure:
            configure(command_parser)
    return parser


def main(argv=None, settings=None) -> int:
    args = build_parser().parse_args(argv)
    cfg = (settings or Settings()).prepare()
    handler = COMMANDS[args.command][0]
    return handler(args, cfg)


if __name__ == '__main__':
    sys.exit(main())
