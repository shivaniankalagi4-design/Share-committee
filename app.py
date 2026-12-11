"""Share Committee startup file.

Run:
    python app.py

Keep the preserved backend in share_core.py.
"""

import os
from urllib.parse import urlsplit

from werkzeug.routing import Map


# ONE ADMINISTRATOR — configured in code.
# Keep your current credentials here.
# The password must contain at least 8 characters.
ADMIN_NAME = 'Shivani'
ADMIN_EMAIL = 'shivani22@gmail.com'
ADMIN_PASSWORD = 'Shi@#222'

ADMIN_EMAIL = ADMIN_EMAIL.strip().lower()

if not ADMIN_NAME.strip():
    raise ValueError('Administrator name is empty.')

if '@' not in ADMIN_EMAIL:
    raise ValueError('Administrator email must contain @.')

if len(ADMIN_PASSWORD) < 8:
    raise ValueError(
        'Administrator password needs at least 8 characters.'
    )

os.environ['ADMIN_NAME'] = ADMIN_NAME
os.environ['ADMIN_EMAIL'] = ADMIN_EMAIL
os.environ['ADMIN_PASSWORD'] = ADMIN_PASSWORD


# Keep existing database, payments, borrowing and reporting logic.
from share_core import *  # noqa: E402,F403


# Keep the public home at / and the private catalogue at /equipment.
_rules = []

for _rule in app.url_map.iter_rules():
    _copy = _rule.empty()

    if _rule.endpoint == 'index' and _rule.rule == '/':
        _copy.rule = '/equipment'

    _rules.append(_copy)

app.url_map = Map(
    _rules,
    converters=app.url_map.converters
)


def portal_destination(user):
    if user['role'] == 'admin':
        return url_for('admin_dashboard')

    return url_for('index')


def portal_next(user):
    """Accept only local, role-appropriate redirect destinations."""
    fallback = portal_destination(user)
    target = (request.values.get('next') or '').strip()

    if (
        not target.startswith('/')
        or target.startswith('//')
        or '\\' in target
    ):
        return fallback

    if any(
        ord(char) < 32 or ord(char) == 127
        for char in target
    ):
        return fallback

    parts = urlsplit(target)

    if parts.scheme or parts.netloc:
        return fallback

    if user['role'] == 'admin':
        allowed = ('/admin', '/report', '/equipment')
    else:
        allowed = ('/equipment', '/dashboard')

    if not any(
        parts.path == path
        or parts.path.startswith(path + '/')
        for path in allowed
    ):
        return fallback

    return target


@app.route('/')
def home():
    return render_template('home.html')


def portal_login(role):
    signed_in = current_user()

    if signed_in is not None:
        return redirect(portal_destination(signed_in))

    is_admin = role == 'admin'
    endpoint = 'admin_login' if is_admin else 'login'
    template = 'admin_login.html' if is_admin else 'login.html'

    if request.method == 'POST':
        email = request.form.get('email', '').strip().lower()
        password = request.form.get('password', '')

        user = get_db().execute(
            'SELECT * FROM users WHERE email = ?',
            (email,)
        ).fetchone()

        permitted = (
            user is not None
            and user['role'] == role
        )

        if is_admin:
            permitted = permitted and email == ADMIN_EMAIL

        if permitted and check_password_hash(
            user['password_hash'],
            password
        ):
            session.clear()
            session['user_id'] = user['id']

            flash(
                'Administrator signed in.'
                if is_admin
                else 'Borrower signed in.',
                'success'
            )

            return redirect(portal_next(user))

        flash(
            'Invalid credentials for this portal. '
            'Use the correct account and login page.',
            'danger'
        )

        return redirect(
            url_for(
                endpoint,
                next=request.form.get('next', '')
            )
        )

    return render_template(
        template,
        next_url=request.args.get('next', '')
    )


def borrower_login():
    return portal_login('borrower')


app.view_functions['login'] = borrower_login

app.add_url_rule(
    '/borrower/login',
    endpoint='borrower_login',
    view_func=borrower_login,
    methods=['GET', 'POST']
)


@app.route('/admin/login', methods=['GET', 'POST'])
def admin_login():
    return portal_login('admin')


def public_logout():
    session.clear()
    flash('You have been signed out.', 'info')

    return redirect(url_for('home'))


app.view_functions['logout'] = public_logout


@app.before_request
def choose_admin_portal():
    if (
        current_user() is None
        and request.endpoint != 'admin_login'
    ):
        admin_page = (
            request.path == '/admin'
            or request.path.startswith('/admin/')
            or request.path == '/report'
            or request.path.startswith('/report/')
        )

        if admin_page:
            return redirect(
                url_for(
                    'admin_login',
                    next=request.full_path.rstrip('?')
                )
            )


# Keep required borrower agreement checks.
from borrower_terms import install_terms

install_terms(app)


# Add the new category choices without changing existing stock.
from equipment_categories import install_categories

install_categories(app)


if __name__ == '__main__':
    print('Share Committee: http://127.0.0.1:5050')
    print(
        'Borrower login: '
        'http://127.0.0.1:5050/borrower/login'
    )
    print(
        'Administrator login: '
        'http://127.0.0.1:5050/admin/login'
    )
    print(f'Single configured administrator: {ADMIN_EMAIL}')

    app.run(
        host='127.0.0.1',
        port=5050,
        debug=False
    )