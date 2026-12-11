"""
Share Committee - Admin sign-in diagnostic & safe repair (run locally, server STOPPED).

Usage (PowerShell, inside your project folder):
    python fix_admin_login.py

What it does:
1. Shows the EXACT app.py and instruments.db being used, plus payment-related environment settings.
2. Shows the admin row(s) stored in instruments.db BEFORE repair, then runs the same lossless
   ensure_single_admin() startup repair (never deletes users, equipment, or borrow records).
3. Checks the admin row and tests the real /admin/login route without opening a browser.

Keep the printed output private: it shows your local Admin email and password exactly as Python sees them.
"""
import os
import sqlite3
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)


def show_stored_admins(db_path):
    print('\n[1] What is stored in instruments.db BEFORE this script repairs it')
    if not os.path.exists(db_path):
        print('  No instruments.db found yet at:', db_path)
        return
    try:
        raw = sqlite3.connect(f'file:{db_path}?mode=ro', uri=True)
        raw.row_factory = sqlite3.Row
        total = raw.execute('SELECT COUNT(*) FROM users').fetchone()[0]
        admins = raw.execute("SELECT id, name, email, role FROM users WHERE role='admin' ORDER BY id").fetchall()
        print('  Total user rows:', total, '| Admin rows:', len(admins))
        for r in admins:
            print(f"  stored admin: id={r['id']} name={r['name']!r} email={r['email']!r}")
        raw.close()
    except sqlite3.Error as exc:
        print('  Could not read users table:', exc)


def main():
    db_file = os.path.join(HERE, 'instruments.db')
    print('=' * 72)
    print('SHARE COMMITTEE - ADMIN SIGN-IN CHECK')
    print('=' * 72)
    print('Python exe :', sys.executable)
    print('Folder     :', HERE)
    show_stored_admins(db_file)

    import app as share_app  # runs normal init_db + ensure_single_admin on import
    from werkzeug.security import check_password_hash

    print('\nApp file   :', os.path.abspath(share_app.__file__))
    print('Database   :', os.path.abspath(share_app.DB_PATH))
    print('DB exists  :', os.path.exists(share_app.DB_PATH))

    print('\n[2] Payment environment settings (admin identity is set in app.py)')
    overridden = False
    for key in ('ADMIN_UPI_ID', 'ADMIN_PHONE',
                'ADMIN_BANK_HOLDER', 'ADMIN_BANK_NAME', 'ADMIN_BANK_BRANCH',
                'ADMIN_BANK_ACCOUNT', 'ADMIN_BANK_IFSC', 'SECRET_KEY'):
        if key in os.environ:
            overridden = True
            print(f'  WARNING: {key} is set in the environment -> check payment configuration in share_core.py.')
    if not overridden:
        print('  OK: no payment environment overrides detected.')

    email = share_app.ADMIN_EMAIL
    password = share_app.ADMIN_PASSWORD
    print('\n[3] Effective Admin settings Python is using')
    print('  ADMIN_NAME    :', repr(share_app.ADMIN_NAME))
    print('  ADMIN_EMAIL   :', repr(email))
    print('  ADMIN_PASSWORD:', repr(password), f'(length={len(password)})')

    problems = []
    if '@' not in email or '.' not in email.rsplit('@', 1)[-1]:
        problems.append('ADMIN_EMAIL does not look like a complete email address.')
    if '.com.com' in email or '.in.in' in email:
        problems.append('ADMIN_EMAIL looks like it has a repeated domain ending (e.g. .com.com).')
    if any(ch.isspace() for ch in email):
        problems.append('ADMIN_EMAIL contains a space inside it.')
    if not password:
        problems.append('ADMIN_PASSWORD is empty.')
    if password != password.strip():
        problems.append('ADMIN_PASSWORD has leading/trailing spaces (quotes show them above).')
    if problems:
        print('  CHECK app.py at the SINGLE ADMIN block:')
        for p in problems:
            print('   -', p)
    else:
        print('  Format check: OK')

    with share_app.app.app_context():
        db = share_app.get_db()
        # Same lossless repair app.py runs at startup: ONE admin, extras demoted, nothing deleted.
        share_app.ensure_single_admin(db)

        print('\n[4] Database check AFTER ensure_single_admin()')
        admins = db.execute("SELECT id, name, email, role FROM users WHERE role='admin'").fetchall()
        print('  Number of admin rows:', len(admins))
        login_email = email.strip().lower()
        matched = db.execute('SELECT * FROM users WHERE email = ?', (login_email,)).fetchone()
        if len(admins) != 1:
            print('  FAIL: expected exactly 1 admin row.')
            return 1
        if matched is None:
            print('  FAIL: /admin/login lookup found NO user with email', repr(login_email))
            return 1
        if matched['role'] != 'admin':
            print('  FAIL: matched user role is', matched['role'])
            return 1
        if not check_password_hash(matched['password_hash'], password):
            print('  FAIL: stored password hash does not match ADMIN_PASSWORD.')
            return 1
        print(f"  OK: id={matched['id']} role={matched['role']} email={matched['email']!r} password hash MATCHES.")

    print('\n[5] Real Flask /admin/login route test (no browser needed)')
    share_app.app.config.update(TESTING=True)
    client = share_app.app.test_client()
    resp = client.post('/admin/login', data={'email': email, 'password': password}, follow_redirects=False)
    dest = resp.headers.get('Location', '')
    print('  POST /admin/login status:', resp.status_code, '->', dest)
    if resp.status_code not in (301, 302) or '/admin' not in dest:
        print('  FAIL: /admin/login did not redirect to /admin.')
        return 1

    print('\n' + '=' * 72)
    print('RESULT: PASS - this app.py + this instruments.db accept these credentials:')
    print('  Email   :', email)
    print('  Password:', password)
    print('\nIf the browser STILL says "Invalid email or password", an OLD / DIFFERENT server')
    print('process is answering on port 5050, or browser autofill is typing different values.')
    print('Stop ALL python processes, start ONE server from THIS folder:')
    print('  ', HERE)
    print('then sign in in an Incognito / InPrivate window at http://127.0.0.1:5050/admin/login')
    print('=' * 72)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
