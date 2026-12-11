"""
Share Committee - Cloud-based Instrument Sharing Platform (Flask + SQLite)
* Sign-in required: equipment is visible ONLY after register + sign in
* Public registration is BORROWER-ONLY; ONE owner/admin account (ADMIN_* below)
* Rental & payment:
    - Borrower chooses quantity + NUMBER OF DAYS (1..MAX_LOAN_DAYS); due_date = today + days automatically
    - Each item has rent_per_day (INR); rent = days x qty x rent_per_day (min 1 day)
    - Cash: pay at handover/delivery -> Admin clicks "Mark paid" when received
    - Online: pays directly to ADMIN_UPI_ID / ADMIN_BANK_* (phone shown) -> borrower enters UTR -> Admin verifies & approves
* Stock changes ONLY on Admin Approve (-qty) and Admin Confirm Return (+qty)
Run: python app.py  ->  http://127.0.0.1:5050
"""

import os
import csv
import io
import re
import shutil
import sqlite3
from datetime import date, datetime, timedelta
from functools import wraps
from urllib.parse import urlencode

from flask import (
    Flask, g, render_template, request, redirect, url_for,
    session, flash, jsonify, Response
)
from werkzeug.security import generate_password_hash, check_password_hash

# ------------------------- Configuration ----------------------------------
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, 'instruments.db')

app = Flask(__name__)
app.secret_key = os.environ.get('SECRET_KEY', 'dev-secret-change-me')

# SINGLE ADMIN (OWNER) ACCOUNT: public sign-up NEVER creates admins.
ADMIN_NAME = os.environ.get('ADMIN_NAME', 'Shivani')
ADMIN_EMAIL = os.environ.get('ADMIN_EMAIL', 'shivani22@gmail.com').strip().lower()
ADMIN_PASSWORD = os.environ.get('ADMIN_PASSWORD', 'Shi@#222')

# ONLINE PAYMENT DESTINATION: set YOUR real UPI ID (GPay / PhonePe / Paytm / bank UPI).
# Online rent paid by borrowers goes directly to this UPI account; Admin verifies UTR.
ADMIN_UPI_ID = os.environ.get('ADMIN_UPI_ID', 'your-upi-id@okaxis').strip()
ADMIN_UPI_NAME = os.environ.get('ADMIN_UPI_NAME', ADMIN_NAME).strip()

# ADMIN BANK & CONTACT DETAILS shown to borrowers on Online payment screens.
# Fill your real receiving details below. Blank bank rows stay hidden, so no fake
# account number / IFSC is shown. NEVER put UPI PIN, OTP, CVV or passwords here.
ADMIN_PHONE = os.environ.get('ADMIN_PHONE', '9876543210').strip()         # Admin contact / UPI mobile no.
ADMIN_BANK_HOLDER = os.environ.get('ADMIN_BANK_HOLDER', ADMIN_UPI_NAME or ADMIN_NAME).strip()
ADMIN_BANK_NAME = os.environ.get('ADMIN_BANK_NAME', '').strip()           # e.g. 'State Bank of India'
ADMIN_BANK_BRANCH = os.environ.get('ADMIN_BANK_BRANCH', '').strip()       # e.g. 'Bengaluru Main Branch'
ADMIN_BANK_ACCOUNT = os.environ.get('ADMIN_BANK_ACCOUNT', '').strip()     # e.g. '123456789012'
ADMIN_BANK_IFSC = os.environ.get('ADMIN_BANK_IFSC', '').strip().upper()   # e.g. 'SBIN0001234'

DEFAULT_RENT_PER_DAY = 50.0     # default daily rent for existing/new items (editable by Admin)

CATEGORIES = ['Lab Instruments', 'Electronics', 'Computing', 'Tools', 'Audio/Video', 'Other']
MAX_LOAN_DAYS = 30
DUE_SOON_DAYS = 2

ACTIVE_STATUS_SQL = "'borrowed', 'return_requested'"
COUNTED_STATUS_SQL = "'borrowed', 'return_requested', 'returned'"


# ------------------------- Database & safe upgrade ------------------------
def get_db():
    if 'db' not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
        g.db.execute('PRAGMA foreign_keys = ON')
    return g.db


@app.teardown_appcontext
def close_db(exception=None):
    db = g.pop('db', None)
    if db is not None:
        db.close()


BORROW_RECORDS_DDL = """
CREATE TABLE IF NOT EXISTS borrow_records (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    equipment_id INTEGER NOT NULL REFERENCES equipment(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    quantity INTEGER NOT NULL,
    borrow_date TEXT NOT NULL,
    due_date TEXT NOT NULL,
    return_date TEXT,
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'borrowed', 'return_requested', 'returned', 'rejected', 'cancelled')),
    purpose TEXT,
    requested_at TEXT,
    decided_at TEXT,
    decided_by INTEGER REFERENCES users(id),
    return_requested_at TEXT,
    admin_note TEXT,
    payment_method TEXT NOT NULL DEFAULT 'cash',
    rent_per_day REAL NOT NULL DEFAULT 0,
    rent_days INTEGER NOT NULL DEFAULT 1,
    rent_amount REAL NOT NULL DEFAULT 0,
    payment_ref TEXT,
    payment_status TEXT NOT NULL DEFAULT 'unpaid',
    paid_at TEXT
)
"""

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    email TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('admin', 'borrower')),
    phone TEXT,
    organization TEXT,
    created_at TEXT NOT NULL DEFAULT (DATE('now'))
);
CREATE TABLE IF NOT EXISTS equipment (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    category TEXT NOT NULL,
    description TEXT,
    location TEXT,
    total_qty INTEGER NOT NULL,
    available_qty INTEGER NOT NULL,
    low_stock_threshold INTEGER NOT NULL DEFAULT 2,
    estimated_value REAL NOT NULL DEFAULT 0,
    rent_per_day REAL NOT NULL DEFAULT 50,
    created_at TEXT NOT NULL DEFAULT (DATE('now'))
);
""" + BORROW_RECORDS_DDL + ";"


def now_text():
    return datetime.now().strftime('%Y-%m-%d %H:%M:%S')


def migrate_db(db):
    """Upgrade older instruments.db files in place without deleting any data."""
    eq_cols = {r['name'] for r in db.execute('PRAGMA table_info(equipment)')}
    if eq_cols and 'rent_per_day' not in eq_cols:
        db.execute(f'ALTER TABLE equipment ADD COLUMN rent_per_day REAL NOT NULL DEFAULT {DEFAULT_RENT_PER_DAY}')

    row = db.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='borrow_records'").fetchone()
    if row is None:
        db.commit()
        return
    cols = {r['name'] for r in db.execute('PRAGMA table_info(borrow_records)')}
    added_rent = 'rent_amount' not in cols

    # Very old v1 DB had CHECK (status IN ('borrowed', 'returned')) -> rebuild once with backup.
    if "'pending'" not in (row['sql'] or ''):
        backup_path = os.path.join(BASE_DIR, 'instruments_backup_before_approval.db')
        if os.path.exists(DB_PATH) and not os.path.exists(backup_path):
            db.commit()
            shutil.copy2(DB_PATH, backup_path)
        old_isolation = db.isolation_level
        db.isolation_level = None
        db.execute('PRAGMA foreign_keys = OFF')
        try:
            db.execute('BEGIN IMMEDIATE')
            db.execute('ALTER TABLE borrow_records RENAME TO borrow_records_old')
            db.execute(BORROW_RECORDS_DDL)
            db.execute('''INSERT INTO borrow_records
                (id, equipment_id, user_id, quantity, borrow_date, due_date, return_date, status, purpose, requested_at)
                SELECT id, equipment_id, user_id, quantity, borrow_date, due_date, return_date, status, purpose, borrow_date
                FROM borrow_records_old''')
            db.execute('DROP TABLE borrow_records_old')
            if db.execute('PRAGMA foreign_key_check').fetchall():
                db.execute('ROLLBACK')
                raise RuntimeError('DB upgrade rolled back: foreign key check failed.')
            db.execute('COMMIT')
        except Exception:
            if db.in_transaction:
                db.execute('ROLLBACK')
            raise
        finally:
            db.execute('PRAGMA foreign_keys = ON')
            db.isolation_level = old_isolation
        cols = {r['name'] for r in db.execute('PRAGMA table_info(borrow_records)')}

    new_columns = {
        'requested_at': 'TEXT', 'decided_at': 'TEXT',
        'decided_by': 'INTEGER REFERENCES users(id)',
        'return_requested_at': 'TEXT', 'admin_note': 'TEXT',
        'payment_method': "TEXT NOT NULL DEFAULT 'cash'",
        'rent_per_day': 'REAL NOT NULL DEFAULT 0',
        'rent_days': 'INTEGER NOT NULL DEFAULT 1',
        'rent_amount': 'REAL NOT NULL DEFAULT 0',
        'payment_ref': 'TEXT',
        'payment_status': "TEXT NOT NULL DEFAULT 'unpaid'",
        'paid_at': 'TEXT',
    }
    for col, col_type in new_columns.items():
        if col not in cols:
            db.execute(f'ALTER TABLE borrow_records ADD COLUMN {col} {col_type}')
    db.execute('UPDATE borrow_records SET requested_at = borrow_date WHERE requested_at IS NULL')

    # One-time backfill of rent for pre-payment records using each item's current daily rent.
    if added_rent:
        db.execute('''UPDATE borrow_records SET
            rent_days = MAX(1, CAST(julianday(due_date) - julianday(borrow_date) AS INTEGER)),
            rent_per_day = COALESCE((SELECT rent_per_day FROM equipment e WHERE e.id = borrow_records.equipment_id), 0)''')
        db.execute('UPDATE borrow_records SET rent_amount = ROUND(quantity * rent_per_day * rent_days, 2)')
    db.commit()


def ensure_single_admin(db):
    """Keep exactly ONE admin (ADMIN_*). Extra old admins become borrowers (rows kept)."""
    by_email = db.execute('SELECT * FROM users WHERE email = ?', (ADMIN_EMAIL,)).fetchone()
    first_admin = db.execute("SELECT * FROM users WHERE role='admin' ORDER BY id LIMIT 1").fetchone()
    owner = by_email or first_admin
    if owner is None:
        db.execute("INSERT INTO users (name, email, password_hash, role, phone) VALUES (?, ?, ?, 'admin', ?)",
                   (ADMIN_NAME, ADMIN_EMAIL, generate_password_hash(ADMIN_PASSWORD), ADMIN_PHONE))
    else:
        if check_password_hash(owner['password_hash'], ADMIN_PASSWORD):
            db.execute("UPDATE users SET name=?, email=?, role='admin' WHERE id=?",
                       (ADMIN_NAME, ADMIN_EMAIL, owner['id']))
        else:
            db.execute("UPDATE users SET name=?, email=?, password_hash=?, role='admin' WHERE id=?",
                       (ADMIN_NAME, ADMIN_EMAIL, generate_password_hash(ADMIN_PASSWORD), owner['id']))
        db.execute("UPDATE users SET role='borrower' WHERE role='admin' AND id != ?", (owner['id'],))
    db.commit()


def init_db():
    db = get_db()
    db.executescript(SCHEMA)
    migrate_db(db)
    if db.execute('SELECT COUNT(*) FROM users').fetchone()[0] == 0:
        seed_demo_data(db)
    ensure_single_admin(db)


def seed_demo_data(db):
    today = date.today()
    first_this_month = today.replace(day=1)
    first_prev_month = (first_this_month - timedelta(days=1)).replace(day=1)
    first_prev2_month = (first_prev_month - timedelta(days=1)).replace(day=1)

    def this_month(k):
        return max(first_this_month, today - timedelta(days=k))

    users = [
        (ADMIN_NAME, ADMIN_EMAIL, generate_password_hash(ADMIN_PASSWORD), 'admin', ADMIN_PHONE, 'College Instrumentation Lab'),
        ('Rohan Kumar', 'rohan@demo.com', generate_password_hash('borrow123'), 'borrower', '9876500001', 'Dept. of ECE'),
        ('Priya Nair', 'priya@demo.com', generate_password_hash('borrow123'), 'borrower', '9876500002', 'Robotics Club'),
    ]
    db.executemany('INSERT INTO users (name, email, password_hash, role, phone, organization) VALUES (?, ?, ?, ?, ?, ?)', users)
    admin_id = db.execute('SELECT id FROM users WHERE email = ?', (ADMIN_EMAIL,)).fetchone()['id']

    # name, category, description, location, total_qty, threshold, value, rent_per_day
    equipment = [
        ('Digital Multimeter', 'Lab Instruments', 'Auto-ranging meter for V, I and R.', 'Lab Block A - Rack 1', 8, 2, 2500, 40),
        ('Digital Storage Oscilloscope', 'Lab Instruments', '100 MHz, 2-channel scope with probes.', 'Lab Block A - Bench 3', 3, 1, 45000, 250),
        ('Arduino Starter Kit', 'Electronics', 'Board, breadboard, sensors and jumper wires.', 'Project Room - Cabinet 2', 10, 2, 3500, 50),
        ('Raspberry Pi 4 (4GB)', 'Computing', 'Single-board computer with adapter and SD card.', 'Project Room - Cabinet 1', 5, 1, 6500, 80),
        ('Soldering Station', 'Tools', 'Temperature-controlled iron with stand and solder.', 'Workshop - Bench 2', 4, 1, 4000, 40),
        ('DC Power Supply', 'Lab Instruments', '0-30 V, 0-5 A regulated bench supply.', 'Lab Block A - Rack 2', 6, 2, 8000, 60),
        ('3D Printer', 'Tools', 'Entry-level FDM printer, 220 x 220 x 250 mm.', 'Fab Lab - Corner', 2, 1, 55000, 200),
        ('Thermal Imaging Camera', 'Lab Instruments', 'Handheld thermal camera for heat maps.', 'Lab Block B - Locker 4', 2, 1, 30000, 300),
        ('Portable Projector', 'Audio/Video', 'Full HD projector with HDMI and remote.', 'Seminar Hall Store', 3, 1, 28000, 150),
        ('Vernier Caliper (Digital)', 'Tools', '0-150 mm digital caliper, 0.01 mm.', 'Workshop - Drawer 5', 6, 2, 1800, 20),
    ]
    db.executemany('INSERT INTO equipment (name, category, description, location, total_qty, available_qty, '
                   'low_stock_threshold, estimated_value, rent_per_day) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)',
                   [(n, c, d, l, t, t, th, v, r) for (n, c, d, l, t, th, v, r) in equipment])
    rates = {i + 1: eq[7] for i, eq in enumerate(equipment)}

    def record(eq, uid, qty, day, loan, returned_after, purpose, idx):
        due_d = day + timedelta(days=loan)
        days = max(1, loan)
        amt = round(qty * rates[eq] * days, 2)
        ret = None if returned_after is None else min(day + timedelta(days=returned_after), today).isoformat()
        status = 'returned' if ret else 'borrowed'
        method = 'online' if idx % 2 else 'cash'
        is_paid = bool(ret) or idx % 3 != 0
        return (eq, uid, qty, day.isoformat(), due_d.isoformat(), ret, status, purpose,
                day.isoformat(), day.isoformat(), admin_id, None, None, method,
                rates[eq], days, amt, 'DEMO' + str(100000 + idx) if method == 'online' else None,
                'paid' if is_paid else 'unpaid', day.isoformat() if is_paid else None)

    samples = [
        (1, 2, 1, this_month(0), 7, None, 'Circuit debugging'),
        (3, 3, 2, this_month(2), 7, None, 'Robotics prototype'),
        (4, 3, 1, this_month(1), 7, 2, 'IoT mini project'),
        (9, 2, 1, this_month(2), 3, 1, 'Seminar presentation'),
        (5, 3, 1, this_month(0), 7, None, 'PCB assembly'),
        (10, 2, 2, this_month(1), 7, 0, 'Measurements'),
        (1, 2, 2, first_prev_month + timedelta(days=2), 7, 5, 'Lab experiment'),
        (6, 3, 1, first_prev_month + timedelta(days=5), 7, 6, 'Motor driver testing'),
        (7, 2, 1, first_prev_month + timedelta(days=9), 7, 8, 'Enclosure printing'),
        (2, 3, 1, first_prev_month + timedelta(days=12), 7, 7, 'Signal analysis'),
        (3, 2, 3, first_prev_month + timedelta(days=15), 7, 4, 'Workshop'),
        (8, 3, 1, first_prev_month + timedelta(days=18), 7, 6, 'PCB heat check'),
        (4, 2, 2, first_prev2_month + timedelta(days=3), 7, 7, 'IoT workshop'),
        (9, 3, 1, first_prev2_month + timedelta(days=8), 7, 3, 'Club event'),
        (1, 3, 1, first_prev2_month + timedelta(days=14), 7, 5, 'Lab experiment'),
        (5, 2, 1, first_prev2_month + timedelta(days=20), 7, 6, 'PCB repair'),
        (2, 2, 1, today - timedelta(days=12), 5, None, 'Signal analysis lab'),
        (7, 3, 1, today - timedelta(days=6), 3, None, 'Enclosure printing'),
        (6, 2, 1, today - timedelta(days=5), 6, None, 'Power supply testing'),
        (8, 2, 2, today - timedelta(days=9), 12, None, 'Thermal survey'),
    ]
    insert_sql = ('INSERT INTO borrow_records (equipment_id, user_id, quantity, borrow_date, due_date, return_date, '
                  'status, purpose, requested_at, decided_at, decided_by, return_requested_at, admin_note, '
                  'payment_method, rent_per_day, rent_days, rent_amount, payment_ref, payment_status, paid_at) '
                  'VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)')
    db.executemany(insert_sql, [record(*s, i + 1) for i, s in enumerate(samples)])

    # Sample pending ONLINE request (UTR submitted, awaiting admin verification; stock not reduced)
    db.execute(insert_sql, (9, 3, 1, today.isoformat(), (today + timedelta(days=5)).isoformat(), None, 'pending',
                            'Robotics club demo', now_text(), None, None, None, None, 'online',
                            150, 5, 750, 'DEMO99887766', 'verification', None))
    # Sample return awaiting confirmation (cash already received)
    d2 = (today - timedelta(days=2)).isoformat()
    db.execute(insert_sql, (7, 3, 1, d2, (today + timedelta(days=4)).isoformat(), None, 'return_requested',
                            'Chassis prototype', d2, d2, admin_id, now_text(), None, 'cash',
                            200, 6, 1200, 'Cash received', 'paid', d2))
    db.execute(f'''UPDATE equipment SET available_qty = total_qty - (
               SELECT COALESCE(SUM(quantity), 0) FROM borrow_records
               WHERE equipment_id = equipment.id AND status IN ({ACTIVE_STATUS_SQL}))''')
    db.commit()


# ------------------------- Auth & template helpers ------------------------
def current_user():
    if 'user_id' not in session:
        return None
    if 'user' not in g:
        g.user = get_db().execute('SELECT * FROM users WHERE id = ?', (session['user_id'],)).fetchone()
    return g.user


def home_for(user):
    return url_for('admin_dashboard') if user['role'] == 'admin' else url_for('index')


def safe_next_url(default):
    nxt = (request.values.get('next') or '').strip()
    return nxt if nxt.startswith('/') and not nxt.startswith('//') else default


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if current_user() is None:
            flash('Please register and sign in first to view the equipment.', 'warning')
            return redirect(url_for('login', next=request.full_path.rstrip('?')))
        return view(*args, **kwargs)
    return wrapped


def admin_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        user = current_user()
        if user is None:
            flash('Please sign in as the admin to continue.', 'warning')
            return redirect(url_for('login', next=request.full_path.rstrip('?')))
        if user['role'] != 'admin':
            flash('Only the single owner / admin account can open that page.', 'danger')
            return redirect(url_for('dashboard'))
        return view(*args, **kwargs)
    return wrapped


def due_status(record):
    status = record['status']
    if status in ('returned', 'rejected', 'cancelled', 'pending', 'return_requested'):
        return status
    due = datetime.strptime(record['due_date'], '%Y-%m-%d').date()
    if due < date.today():
        return 'overdue'
    if due <= date.today() + timedelta(days=DUE_SOON_DAYS):
        return 'due-soon'
    return 'ok'


def calc_rent(rate, qty, days):
    return round(max(0.0, float(rate or 0)) * max(1, int(qty)) * max(1, int(days)), 2)


def upi_link(amount, note):
    """UPI deep link that opens GPay/PhonePe/Paytm on a phone pre-filled to Admin's UPI ID."""
    q = urlencode({'pa': ADMIN_UPI_ID, 'pn': ADMIN_UPI_NAME, 'am': f'{float(amount or 0):.2f}',
                   'cu': 'INR', 'tn': (note or 'Share Committee rent')[:40]})
    return 'upi://pay?' + q


def admin_counts():
    db = get_db()
    today = date.today().isoformat()
    low = db.execute('SELECT COUNT(*) FROM equipment WHERE available_qty <= low_stock_threshold').fetchone()[0]
    overdue = db.execute(f"SELECT COUNT(*) FROM borrow_records WHERE status IN ({ACTIVE_STATUS_SQL}) AND due_date < ?", (today,)).fetchone()[0]
    pending = db.execute("SELECT COUNT(*) FROM borrow_records WHERE status='pending'").fetchone()[0]
    returns = db.execute("SELECT COUNT(*) FROM borrow_records WHERE status='return_requested'").fetchone()[0]
    return dict(low=low, overdue=overdue, pending=pending, returns=returns, total=low + overdue + pending + returns)


def month_options(n=12):
    year, month = date.today().year, date.today().month
    options = []
    for _ in range(n):
        options.append((f'{year:04d}-{month:02d}', date(year, month, 1).strftime('%B %Y')))
        month -= 1
        if month == 0:
            month, year = 12, year - 1
    return options


def valid_month(value):
    try:
        return datetime.strptime(value, '%Y-%m').strftime('%Y-%m')
    except (ValueError, TypeError):
        return date.today().strftime('%Y-%m')


def outstanding(db, equipment_id):
    return db.execute(f"SELECT COALESCE(SUM(quantity), 0) FROM borrow_records "
                      f"WHERE equipment_id = ? AND status IN ({ACTIVE_STATUS_SQL})", (equipment_id,)).fetchone()[0]


def pending_units(db, equipment_id):
    return db.execute("SELECT COALESCE(SUM(quantity), 0) FROM borrow_records "
                      "WHERE equipment_id = ? AND status = 'pending'", (equipment_id,)).fetchone()[0]


@app.template_filter('pretty_date')
def pretty_date(value):
    return datetime.strptime(value[:10], '%Y-%m-%d').strftime('%d %b %Y') if value else '-'


@app.template_filter('rupees')
def rupees(value):
    v = float(value or 0)
    return f'{v:,.0f}' if v.is_integer() else f'{v:,.2f}'


def admin_payment_details():
    """Admin receiving details shared with borrowers (UPI + bank transfer + phone)."""
    return dict(
        holder=ADMIN_BANK_HOLDER, bank=ADMIN_BANK_NAME, branch=ADMIN_BANK_BRANCH,
        account=ADMIN_BANK_ACCOUNT, ifsc=ADMIN_BANK_IFSC,
        upi_id=ADMIN_UPI_ID, upi_name=ADMIN_UPI_NAME, phone=ADMIN_PHONE,
        tel=re.sub(r'[^0-9+]', '', ADMIN_PHONE),
        has_bank=bool(ADMIN_BANK_NAME or ADMIN_BANK_ACCOUNT or ADMIN_BANK_IFSC),
        upi_warning=('@' not in ADMIN_UPI_ID or ADMIN_UPI_ID.lower().startswith('your-upi-id')),
        ifsc_warning=bool(ADMIN_BANK_IFSC and not re.fullmatch(r'[A-Z]{4}0[A-Z0-9]{6}', ADMIN_BANK_IFSC)),
    )


@app.context_processor
def inject_globals():
    user = current_user()
    counts = admin_counts() if user and user['role'] == 'admin' else None
    borrower_open = 0
    if user and user['role'] == 'borrower':
        borrower_open = get_db().execute(
            "SELECT COUNT(*) FROM borrow_records WHERE user_id = ? "
            "AND status IN ('pending', 'borrowed', 'return_requested')", (user['id'],)).fetchone()[0]
    return dict(current_user=user, alert_count=counts['total'] if counts else 0,
                pending_count=counts['pending'] if counts else 0, borrower_open=borrower_open,
                admin_email=ADMIN_EMAIL, admin_upi_id=ADMIN_UPI_ID, admin_upi_name=ADMIN_UPI_NAME,
                admin_phone=ADMIN_PHONE, admin_bank=admin_payment_details(),
                default_rent=DEFAULT_RENT_PER_DAY, max_loan_days=MAX_LOAN_DAYS, today=date.today().isoformat())


app.jinja_env.globals.update(due_status=due_status, upi_link=upi_link)


# ------------------------- Catalogue (sign-in required) -------------------
@app.route('/')
@login_required
def index():
    db = get_db()
    q = request.args.get('q', '').strip()
    category = request.args.get('category', '').strip()
    only_available = request.args.get('available') == '1'
    sql = '''SELECT e.*, (SELECT COALESCE(SUM(b.quantity), 0) FROM borrow_records b
             WHERE b.equipment_id = e.id AND b.status = 'pending') AS pending_units
             FROM equipment e WHERE 1 = 1'''
    params = []
    if q:
        sql += ' AND (e.name LIKE ? OR e.description LIKE ? OR e.location LIKE ?)'
        params += [f'%{q}%'] * 3
    if category:
        sql += ' AND e.category = ?'
        params.append(category)
    if only_available:
        sql += ' AND e.available_qty > 0'
    sql += ' ORDER BY e.name'
    items = db.execute(sql, params).fetchall()
    categories = [r['category'] for r in db.execute('SELECT DISTINCT category FROM equipment ORDER BY category')]
    my_status = {}
    user = current_user()
    if user['role'] == 'borrower':
        rows = db.execute("SELECT equipment_id, status FROM borrow_records WHERE user_id = ? "
                          "AND status IN ('pending', 'borrowed', 'return_requested')", (user['id'],)).fetchall()
        my_status = {r['equipment_id']: r['status'] for r in rows}
    return render_template('index.html', items=items, q=q, category=category,
                           only_available=only_available, categories=categories, my_status=my_status)


# ------------------------- Authentication (sign-up = borrower only) -------
@app.route('/register', methods=['GET', 'POST'])
def register():
    user = current_user()
    if user is not None:
        return redirect(home_for(user))
    if request.method == 'POST':
        name = request.form.get('name', '').strip()
        email = request.form.get('email', '').strip().lower()
        password = request.form.get('password', '')
        phone = request.form.get('phone', '').strip()
        organization = request.form.get('organization', '').strip()
        role = 'borrower'
        if not name or not email or not password:
            flash('Name, email and password are required.', 'danger')
            return redirect(url_for('register'))
        if len(password) < 6:
            flash('Password must be at least 6 characters.', 'danger')
            return redirect(url_for('register'))
        db = get_db()
        if email == ADMIN_EMAIL:
            flash('That email belongs to the lab Admin. Please sign in instead.', 'warning')
            return redirect(url_for('login'))
        if db.execute('SELECT id FROM users WHERE email = ?', (email,)).fetchone():
            flash('An account with that email already exists. Please sign in.', 'danger')
            return redirect(url_for('login'))
        db.execute('INSERT INTO users (name, email, password_hash, role, phone, organization) VALUES (?, ?, ?, ?, ?, ?)',
                   (name, email, generate_password_hash(password), role, phone, organization))
        db.commit()
        flash('Borrower registration successful. Now sign in to view all equipment.', 'success')
        return redirect(url_for('login'))
    return render_template('register.html')


@app.route('/login', methods=['GET', 'POST'])
def login():
    signed_in = current_user()
    if signed_in is not None:
        return redirect(home_for(signed_in))
    if request.method == 'POST':
        email = request.form.get('email', '').strip().lower()
        password = request.form.get('password', '')
        user = get_db().execute('SELECT * FROM users WHERE email = ?', (email,)).fetchone()
        if user and check_password_hash(user['password_hash'], password):
            session.clear()
            session['user_id'] = user['id']
            flash(f"Welcome back, {user['name']}!", 'success')
            return redirect(safe_next_url(home_for(user)))
        flash('Invalid email or password.', 'danger')
    return render_template('login.html')


@app.route('/logout')
def logout():
    session.clear()
    flash('You have been signed out. Sign in again to view equipment.', 'info')
    return redirect(url_for('login'))


# ------------------------- Borrower dashboard -----------------------------
@app.route('/dashboard')
@login_required
def dashboard():
    user = current_user()
    if user['role'] == 'admin':
        return redirect(url_for('admin_dashboard'))
    db = get_db()
    uid = user['id']
    base_sql = '''SELECT b.*, e.name AS equipment_name, e.category, e.location
                  FROM borrow_records b JOIN equipment e ON e.id = b.equipment_id'''
    pending = db.execute(base_sql + " WHERE b.user_id = ? AND b.status = 'pending' ORDER BY b.requested_at DESC, b.id DESC", (uid,)).fetchall()
    active = db.execute(base_sql + f" WHERE b.user_id = ? AND b.status IN ({ACTIVE_STATUS_SQL}) ORDER BY b.due_date, b.id DESC", (uid,)).fetchall()
    history = db.execute(base_sql + " WHERE b.user_id = ? AND b.status = 'returned' ORDER BY b.return_date DESC, b.id DESC LIMIT 20", (uid,)).fetchall()
    closed_requests = db.execute(base_sql + " WHERE b.user_id = ? AND b.status IN ('rejected', 'cancelled') "
                                 "ORDER BY COALESCE(b.decided_at, b.requested_at) DESC, b.id DESC LIMIT 10", (uid,)).fetchall()
    return render_template('dashboard.html', pending=pending, active=active, history=history, closed_requests=closed_requests)


# ------------------------- Shared borrow / return / payment rules ---------
def create_borrow_request(data):
    """Create 'pending' request with rent + payment choice. Stock changes ONLY on Admin approve."""
    user = current_user()
    if user['role'] != 'borrower':
        return None, 'Only borrower accounts can request equipment. Admin manages approvals.', 403
    try:
        # Borrower enters ONLY whole-number days (1..MAX_LOAN_DAYS); due date is computed here.
        equipment_id = int(str(data.get('equipment_id', '')).strip())
        quantity = int(str(data.get('quantity', 1)).strip())
        days = int(str(data.get('days', '')).strip())
        purpose = str(data.get('purpose') or '').strip()[:200]
    except (TypeError, ValueError):
        return None, f'Enter whole numbers for quantity and number of days (1 to {MAX_LOAN_DAYS}).', 400

    method = str(data.get('payment_method') or 'cash').strip().lower()
    if method not in ('cash', 'online'):
        return None, 'Choose Cash at handover/delivery or Online payment.', 400
    ref = str(data.get('payment_ref') or '').strip()[:80] if method == 'online' else ''

    if quantity < 1:
        return None, 'Quantity must be at least 1.', 400
    if days < 1 or days > MAX_LOAN_DAYS:
        return None, f'Number of days must be between 1 and {MAX_LOAN_DAYS}.', 400
    today = date.today()
    due = today + timedelta(days=days)

    db = get_db()
    item = db.execute('SELECT * FROM equipment WHERE id = ?', (equipment_id,)).fetchone()
    if item is None:
        return None, 'Equipment not found.', 404
    existing = db.execute("SELECT status FROM borrow_records WHERE user_id = ? AND equipment_id = ? "
                          "AND status IN ('pending', 'borrowed', 'return_requested')", (user['id'], equipment_id)).fetchone()
    if existing:
        if existing['status'] == 'pending':
            return None, f"You already have a pending request for {item['name']}.", 400
        return None, f"You already have {item['name']} with you. Return it before requesting again.", 400
    if item['available_qty'] < quantity:
        return None, f"Only {item['available_qty']} unit(s) of {item['name']} currently available.", 400

    rate = float(item['rent_per_day'] or 0)
    amount = calc_rent(rate, quantity, days)
    now = now_text()
    if amount == 0:
        pay_status, paid_at = 'paid', now
    elif method == 'online' and ref:
        pay_status, paid_at = 'verification', None
    else:
        pay_status, paid_at = 'unpaid', None

    cur = db.execute('''INSERT INTO borrow_records
        (equipment_id, user_id, quantity, borrow_date, due_date, status, purpose, requested_at,
         payment_method, rent_per_day, rent_days, rent_amount, payment_ref, payment_status, paid_at)
        VALUES (?, ?, ?, ?, ?, 'pending', ?, ?, ?, ?, ?, ?, ?, ?, ?)''',
        (equipment_id, user['id'], quantity, today.isoformat(), due.isoformat(), purpose, now,
         method, rate, days, amount, ref, pay_status, paid_at))
    db.commit()

    summary = (f"Duration: {days} day(s), return by {pretty_date(due.isoformat())}. "
               f"Rent: Rs.{amount:,.2f} ({days} day(s) x {quantity} x Rs.{rate:,.2f}/day).")
    if amount == 0:
        pay_msg = 'No rent due.'
    elif method == 'cash':
        pay_msg = 'Pay CASH at handover / delivery.'
    elif ref:
        pay_msg = f"Online UTR {ref} submitted - Admin will verify Rs.{amount:,.2f} received in {ADMIN_UPI_ID}."
    else:
        pay_msg = f"Pay Rs.{amount:,.2f} online to Admin (UPI {ADMIN_UPI_ID} / bank details in My Borrows) and add your UTR."
    msg = f"Request #{cur.lastrowid} sent for {quantity} x {item['name']}. {summary} {pay_msg} Stock unchanged until Admin approves."
    return cur.lastrowid, msg, 201


def confirm_return(record_id):
    db = get_db()
    rec = db.execute('''SELECT b.*, e.name AS equipment_name FROM borrow_records b
                        JOIN equipment e ON e.id = b.equipment_id WHERE b.id = ?''', (record_id,)).fetchone()
    if rec is None:
        return 'Borrow record not found.', 404, True
    if rec['status'] == 'returned':
        return 'This equipment was already returned.', 400, True
    if rec['status'] not in ('borrowed', 'return_requested'):
        return 'This request has not been approved as an active borrow.', 400, True
    cur = db.execute(f"UPDATE borrow_records SET status = 'returned', return_date = ? "
                     f"WHERE id = ? AND status IN ({ACTIVE_STATUS_SQL})", (date.today().isoformat(), record_id))
    if cur.rowcount == 0:
        db.rollback()
        return 'This record changed already. Please refresh.', 400, True
    db.execute('UPDATE equipment SET available_qty = MIN(total_qty, available_qty + ?) WHERE id = ?',
               (rec['quantity'], rec['equipment_id']))
    db.commit()
    due_note = '' if rec['payment_status'] == 'paid' or not rec['rent_amount'] else f" (Rent Rs.{rec['rent_amount']:,.2f} still marked unpaid.)"
    return f"Return confirmed: {rec['quantity']} x {rec['equipment_name']} added back to stock.{due_note}", 200, False


def request_return(record_id):
    db = get_db()
    rec = db.execute('''SELECT b.*, e.name AS equipment_name FROM borrow_records b
                        JOIN equipment e ON e.id = b.equipment_id WHERE b.id = ?''', (record_id,)).fetchone()
    if rec is None:
        return 'Borrow record not found.', 404, True
    user = current_user()
    if user['role'] != 'admin' and rec['user_id'] != user['id']:
        return 'You can only return equipment you borrowed.', 403, True
    if user['role'] == 'admin':
        return confirm_return(record_id)
    if rec['status'] == 'return_requested':
        return f"Return for {rec['equipment_name']} is already waiting for admin confirmation.", 400, True
    if rec['status'] != 'borrowed':
        return 'Only an approved borrow can be returned.', 400, True
    db.execute("UPDATE borrow_records SET status = 'return_requested', return_requested_at = ? "
               "WHERE id = ? AND status = 'borrowed'", (now_text(), record_id))
    db.commit()
    return (f"Return requested for {rec['quantity']} x {rec['equipment_name']}. "
            "Hand it over to the admin/lab - stock updates after admin confirms."), 200, False


# ---- HTML form endpoints ----
@app.route('/borrow', methods=['POST'])
@login_required
def borrow():
    _, message, code = create_borrow_request(request.form)
    flash(message, 'success' if code == 201 else 'danger')
    return redirect(url_for('dashboard') if code == 201 else (request.referrer or url_for('index')))


@app.route('/borrow/<int:record_id>/pay', methods=['POST'])
@login_required
def submit_payment_ref(record_id):
    """Borrower adds/updates their online UPI UTR while request is still pending."""
    db = get_db()
    rec = db.execute('SELECT * FROM borrow_records WHERE id = ?', (record_id,)).fetchone()
    ref = (request.form.get('payment_ref') or '').strip()[:80]
    if rec is None or rec['user_id'] != current_user()['id']:
        flash('Request not found.', 'danger')
    elif rec['status'] != 'pending' or rec['payment_method'] != 'online':
        flash('UTR can be updated only on your own pending online-payment request.', 'warning')
    elif rec['payment_status'] == 'paid':
        flash('This rent is already marked paid.', 'info')
    elif len(ref) < 4:
        flash('Enter a valid UPI / bank transaction UTR reference (at least 4 characters).', 'danger')
    else:
        db.execute("UPDATE borrow_records SET payment_ref = ?, payment_status = 'verification' "
                   "WHERE id = ? AND status = 'pending'", (ref, record_id))
        db.commit()
        flash(f"UTR {ref} saved. Admin will verify Rs.{rec['rent_amount']:,.2f} in {ADMIN_UPI_ID} before approving.", 'success')
    return redirect(url_for('dashboard'))


@app.route('/borrow/<int:record_id>/cancel', methods=['POST'])
@login_required
def cancel_request(record_id):
    db = get_db()
    rec = db.execute('''SELECT b.*, e.name AS equipment_name FROM borrow_records b
                        JOIN equipment e ON e.id = b.equipment_id WHERE b.id = ?''', (record_id,)).fetchone()
    if rec is None or rec['user_id'] != current_user()['id']:
        flash('Request not found.', 'danger')
    elif rec['status'] != 'pending':
        flash('Only a pending request can be cancelled.', 'warning')
    else:
        db.execute("UPDATE borrow_records SET status = 'cancelled', decided_at = ? WHERE id = ? AND status = 'pending'",
                   (now_text(), record_id))
        db.commit()
        flash(f"Your request for {rec['equipment_name']} was cancelled. Stock unchanged.", 'info')
    return redirect(url_for('dashboard'))


@app.route('/return/<int:record_id>', methods=['POST'])
@login_required
def return_item(record_id):
    message, _, is_error = request_return(record_id)
    flash(message, 'danger' if is_error else 'success')
    if current_user()['role'] == 'admin':
        return redirect(url_for('admin_dashboard', _anchor='returns'))
    return redirect(url_for('dashboard'))


# ---- JSON API endpoints ----
@app.route('/api/equipment')
def api_equipment():
    if current_user() is None:
        return jsonify(error='Please sign in first to view equipment.'), 401
    rows = get_db().execute('SELECT id, name, category, description, location, total_qty, available_qty, '
                            'low_stock_threshold, estimated_value, rent_per_day FROM equipment ORDER BY name').fetchall()
    return jsonify([dict(row) for row in rows])


@app.route('/api/borrow', methods=['POST'])
@login_required
def api_borrow():
    record_id, message, code = create_borrow_request(request.get_json(silent=True) or request.form)
    if code != 201:
        return jsonify(error=message), code
    flash(message, 'success')
    return jsonify(message=message, id=record_id, status='pending'), code


@app.route('/api/return/<int:record_id>', methods=['POST'])
@login_required
def api_return(record_id):
    message, code, is_error = request_return(record_id)
    if is_error:
        return jsonify(error=message), code
    flash(message, 'success')
    return jsonify(message=message)


# ------------------------- Admin dashboard & decisions --------------------
@app.route('/admin')
@admin_required
def admin_dashboard():
    db = get_db()
    today = date.today().isoformat()
    equipment = db.execute('''SELECT e.*, (SELECT COALESCE(SUM(b.quantity), 0) FROM borrow_records b
        WHERE b.equipment_id = e.id AND b.status = 'pending') AS pending_units
        FROM equipment e ORDER BY e.name''').fetchall()
    join_sql = '''SELECT b.*, e.name AS equipment_name, e.available_qty, e.total_qty,
        u.name AS borrower_name, u.email, u.phone, u.organization
        FROM borrow_records b JOIN equipment e ON e.id = b.equipment_id JOIN users u ON u.id = b.user_id'''
    pending_requests = db.execute(join_sql + " WHERE b.status = 'pending' ORDER BY b.requested_at, b.id").fetchall()
    return_requests = db.execute(join_sql + " WHERE b.status = 'return_requested' ORDER BY b.return_requested_at, b.id").fetchall()
    active = db.execute(join_sql + f" WHERE b.status IN ({ACTIVE_STATUS_SQL}) ORDER BY b.due_date, b.id").fetchall()
    recent_decisions = db.execute('''SELECT b.*, e.name AS equipment_name, u.name AS borrower_name, a.name AS decided_by_name
        FROM borrow_records b JOIN equipment e ON e.id = b.equipment_id JOIN users u ON u.id = b.user_id
        LEFT JOIN users a ON a.id = b.decided_by
        WHERE b.status IN ('rejected', 'cancelled')
           OR (b.decided_at IS NOT NULL AND b.status IN ('borrowed', 'return_requested', 'returned'))
        ORDER BY b.decided_at DESC, b.id DESC LIMIT 8''').fetchall()
    borrowers = db.execute(f'''SELECT u.id, u.name, u.email, u.phone, u.organization,
        COALESCE(SUM(CASE WHEN b.status IN ({ACTIVE_STATUS_SQL}) THEN 1 ELSE 0 END), 0) AS active_borrows,
        COALESCE(SUM(CASE WHEN b.status = 'pending' THEN 1 ELSE 0 END), 0) AS pending_requests,
        COALESCE(SUM(CASE WHEN b.status IN ({ACTIVE_STATUS_SQL}) AND b.payment_status != 'paid' THEN b.rent_amount ELSE 0 END), 0) AS rent_due
        FROM users u LEFT JOIN borrow_records b ON b.user_id = u.id
        WHERE u.role = 'borrower' GROUP BY u.id ORDER BY u.name''').fetchall()

    low_stock = [e for e in equipment if e['available_qty'] <= e['low_stock_threshold']]
    overdue = [r for r in active if r['due_date'] < today]
    rent_row = db.execute(f'''SELECT
        COALESCE(SUM(CASE WHEN payment_status = 'paid' THEN rent_amount ELSE 0 END), 0) AS received,
        COALESCE(SUM(CASE WHEN payment_status != 'paid' AND status IN ({ACTIVE_STATUS_SQL}) THEN rent_amount ELSE 0 END), 0) AS due
        FROM borrow_records''').fetchone()
    stats = dict(
        equipment_count=len(equipment), total_units=sum(e['total_qty'] for e in equipment),
        units_out=sum(e['total_qty'] - e['available_qty'] for e in equipment),
        active_borrows=len(active), pending_requests=len(pending_requests),
        return_requests=len(return_requests), overdue=len(overdue), low_stock=len(low_stock),
        borrowers=len(borrowers), rent_received=rent_row['received'], rent_due=rent_row['due'])

    edit_item = None
    edit_id = request.args.get('edit', type=int)
    if edit_id:
        edit_item = db.execute('SELECT * FROM equipment WHERE id = ?', (edit_id,)).fetchone()
    return render_template('admin_dashboard.html', equipment=equipment, active=active,
                           pending_requests=pending_requests, return_requests=return_requests,
                           recent_decisions=recent_decisions, borrowers=borrowers,
                           low_stock=low_stock, overdue=overdue, stats=stats,
                           edit_item=edit_item, categories=CATEGORIES)


def get_request_joined(db, record_id):
    return db.execute('''SELECT b.*, e.name AS equipment_name, u.name AS borrower_name
        FROM borrow_records b JOIN equipment e ON e.id = b.equipment_id
        JOIN users u ON u.id = b.user_id WHERE b.id = ?''', (record_id,)).fetchone()


@app.route('/admin/requests/<int:record_id>/approve', methods=['POST'])
@admin_required
def approve_request(record_id):
    """Approve: stock -qty atomically; ONLINE approval also verifies rent received to Admin UPI."""
    db = get_db()
    rec = get_request_joined(db, record_id)
    target = url_for('admin_dashboard', _anchor='requests')
    if rec is None:
        flash('Request not found.', 'danger')
        return redirect(target)
    if rec['status'] != 'pending':
        flash('This request was already processed.', 'warning')
        return redirect(target)
    today = date.today().isoformat()
    if rec['due_date'] < today:
        flash('The requested return date has passed. Reject and ask the borrower to send a new request with more days.', 'danger')
        return redirect(target)

    cur = db.execute('UPDATE equipment SET available_qty = available_qty - ? WHERE id = ? AND available_qty >= ?',
                     (rec['quantity'], rec['equipment_id'], rec['quantity']))
    if cur.rowcount == 0:
        db.rollback()
        stock = db.execute('SELECT available_qty FROM equipment WHERE id = ?', (rec['equipment_id'],)).fetchone()
        left = stock['available_qty'] if stock else 0
        flash(f"Cannot approve: only {left} unit(s) of {rec['equipment_name']} left in stock.", 'danger')
        return redirect(target)

    note = (request.form.get('admin_note') or '').strip()
    now = now_text()
    amount = rec['rent_amount'] or 0
    if rec['payment_method'] == 'online' or amount == 0:
        # Clicking "Verify payment & Approve" confirms Admin checked their UPI/bank account.
        db.execute("UPDATE borrow_records SET status='borrowed', borrow_date=?, decided_at=?, decided_by=?, "
                   "admin_note=?, payment_status='paid', paid_at=? WHERE id=? AND status='pending'",
                   (today, now, current_user()['id'], note, now if amount > 0 else (rec['paid_at'] or now), record_id))
        pay_msg = (f"Online rent Rs.{amount:,.2f} marked VERIFIED in {ADMIN_UPI_ID}." if amount > 0 else "No rent due.")
        if rec['payment_method'] == 'online' and not rec['payment_ref'] and amount > 0:
            pay_msg += ' (No UTR was entered by borrower.)'
    else:
        db.execute("UPDATE borrow_records SET status='borrowed', borrow_date=?, decided_at=?, decided_by=?, "
                   "admin_note=? WHERE id=? AND status='pending'",
                   (today, now, current_user()['id'], note, record_id))
        pay_msg = (f"Rent Rs.{amount:,.2f} ALREADY PAID." if rec['payment_status'] == 'paid'
                   else f"Collect Rs.{amount:,.2f} CASH at handover/delivery (then click Mark paid).")
    db.commit()
    flash(f"Approved {rec['quantity']} x {rec['equipment_name']} for {rec['borrower_name']}. {pay_msg} Stock reduced.", 'success')
    return redirect(target)


@app.route('/admin/requests/<int:record_id>/reject', methods=['POST'])
@admin_required
def reject_request(record_id):
    db = get_db()
    rec = get_request_joined(db, record_id)
    if rec is None:
        flash('Request not found.', 'danger')
    elif rec['status'] != 'pending':
        flash('This request was already processed.', 'warning')
    else:
        note = (request.form.get('admin_note') or '').strip()
        db.execute("UPDATE borrow_records SET status='rejected', decided_at=?, decided_by=?, admin_note=? "
                   "WHERE id=? AND status='pending'", (now_text(), current_user()['id'], note, record_id))
        db.commit()
        extra = ' If online rent was already received, refund it to the borrower.' if rec['payment_status'] == 'paid' and rec['rent_amount'] else ''
        flash(f"Rejected {rec['borrower_name']}'s request for {rec['equipment_name']}. Stock unchanged.{extra}", 'info')
    return redirect(url_for('admin_dashboard', _anchor='requests'))


@app.route('/admin/payments/<int:record_id>/mark-paid', methods=['POST'])
@admin_required
def mark_payment_paid(record_id):
    """Admin marks cash received (or manually verifies an online payment) exactly once."""
    db = get_db()
    rec = get_request_joined(db, record_id)
    if rec is None:
        flash('Record not found.', 'danger')
    elif rec['payment_status'] == 'paid':
        flash('This rent is already marked paid.', 'info')
    elif rec['status'] in ('rejected', 'cancelled'):
        flash('Cannot collect rent on a rejected/cancelled request.', 'warning')
    else:
        receipt = (request.form.get('payment_ref') or '').strip()[:80]
        ref = receipt or rec['payment_ref'] or ('Cash received' if rec['payment_method'] == 'cash' else 'Verified by Admin')
        db.execute("UPDATE borrow_records SET payment_status='paid', paid_at=?, payment_ref=? WHERE id=?",
                   (now_text(), ref, record_id))
        db.commit()
        flash(f"Marked Rs.{rec['rent_amount']:,.2f} PAID ({rec['payment_method']}) for {rec['equipment_name']} - {rec['borrower_name']}.", 'success')
    return redirect(request.referrer or url_for('admin_dashboard'))


@app.route('/admin/returns/<int:record_id>/confirm', methods=['POST'])
@admin_required
def admin_confirm_return(record_id):
    message, _, is_error = confirm_return(record_id)
    flash(message, 'danger' if is_error else 'success')
    return redirect(url_for('admin_dashboard', _anchor='returns'))


def read_equipment_form(form):
    try:
        fields = (form['name'].strip(), form['category'].strip(), form.get('description', '').strip(),
                  form.get('location', '').strip(), int(form['total_qty']),
                  int(form.get('low_stock_threshold') or 2), float(form.get('estimated_value') or 0),
                  float(form.get('rent_per_day') or 0))
    except (KeyError, ValueError):
        return None, 'Please fill in all equipment fields correctly.'
    name, category, _, _, total_qty, threshold, value, rent = fields
    if not name or not category:
        return None, 'Name and category are required.'
    if total_qty < 1 or threshold < 0 or value < 0 or rent < 0:
        return None, 'Quantity must be at least 1; threshold, value and rent cannot be negative.'
    return fields, None


@app.route('/admin/equipment/add', methods=['POST'])
@admin_required
def add_equipment():
    fields, error = read_equipment_form(request.form)
    if error:
        flash(error, 'danger')
        return redirect(url_for('admin_dashboard', _anchor='inventory'))
    name, category, description, location, total_qty, threshold, value, rent = fields
    db = get_db()
    db.execute('INSERT INTO equipment (name, category, description, location, total_qty, available_qty, '
               'low_stock_threshold, estimated_value, rent_per_day) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)',
               (name, category, description, location, total_qty, total_qty, threshold, value, rent))
    db.commit()
    flash(f'"{name}" added at Rs.{rent:,.2f}/day rent.', 'success')
    return redirect(url_for('admin_dashboard', _anchor='inventory'))


@app.route('/admin/equipment/<int:item_id>/edit', methods=['POST'])
@admin_required
def edit_equipment(item_id):
    fields, error = read_equipment_form(request.form)
    if error:
        flash(error, 'danger')
        return redirect(url_for('admin_dashboard', edit=item_id, _anchor='inventory'))
    name, category, description, location, total_qty, threshold, value, rent = fields
    db = get_db()
    if not db.execute('SELECT id FROM equipment WHERE id = ?', (item_id,)).fetchone():
        flash('Equipment not found.', 'danger')
        return redirect(url_for('admin_dashboard'))
    out = outstanding(db, item_id)
    if total_qty < out:
        flash(f'Total quantity cannot be less than {out}: that many units are out with borrowers.', 'danger')
        return redirect(url_for('admin_dashboard', edit=item_id, _anchor='inventory'))
    db.execute('UPDATE equipment SET name=?, category=?, description=?, location=?, total_qty=?, available_qty=?, '
               'low_stock_threshold=?, estimated_value=?, rent_per_day=? WHERE id=?',
               (name, category, description, location, total_qty, total_qty - out, threshold, value, rent, item_id))
    db.commit()
    flash(f'"{name}" updated (new requests use Rs.{rent:,.2f}/day; existing requests keep their quoted rent).', 'success')
    return redirect(url_for('admin_dashboard', _anchor='inventory'))


@app.route('/admin/equipment/<int:item_id>/delete', methods=['POST'])
@admin_required
def delete_equipment(item_id):
    db = get_db()
    if outstanding(db, item_id):
        flash('Cannot delete equipment that is currently borrowed. Confirm its return first.', 'danger')
    elif pending_units(db, item_id):
        flash('Cannot delete equipment that has pending borrow requests. Reject them first.', 'danger')
    else:
        db.execute('DELETE FROM equipment WHERE id = ?', (item_id,))
        db.commit()
        flash('Equipment removed from the inventory.', 'success')
    return redirect(url_for('admin_dashboard', _anchor='inventory'))


# ------------------------- Monthly report & CSV ---------------------------
REPORT_SQL = '''SELECT b.*, e.name AS equipment_name, e.category, e.estimated_value,
    u.name AS borrower_name, u.organization FROM borrow_records b
    JOIN equipment e ON e.id = b.equipment_id JOIN users u ON u.id = b.user_id'''


def report_data(db, month):
    summary = db.execute(f'''SELECT COUNT(*) AS total_borrows,
        COALESCE(SUM(b.quantity), 0) AS units_borrowed, COUNT(DISTINCT b.user_id) AS unique_borrowers,
        COALESCE(SUM(CASE WHEN b.status = 'returned' THEN 1 ELSE 0 END), 0) AS returned_count,
        COALESCE(SUM(CASE WHEN b.status IN ({ACTIVE_STATUS_SQL}) THEN 1 ELSE 0 END), 0) AS pending_count,
        COALESCE(SUM(b.quantity * e.estimated_value), 0) AS value_shared,
        COALESCE(SUM(CASE WHEN b.payment_status = 'paid' THEN b.rent_amount ELSE 0 END), 0) AS rent_collected,
        COALESCE(SUM(CASE WHEN b.payment_status != 'paid' THEN b.rent_amount ELSE 0 END), 0) AS rent_due
        FROM borrow_records b JOIN equipment e ON e.id = b.equipment_id
        WHERE b.status IN ({COUNTED_STATUS_SQL}) AND strftime('%Y-%m', b.borrow_date) = ?''', (month,)).fetchone()
    requests_summary = db.execute('''SELECT
        COALESCE(SUM(CASE WHEN status = 'pending' THEN 1 ELSE 0 END), 0) AS awaiting,
        COALESCE(SUM(CASE WHEN status = 'rejected' THEN 1 ELSE 0 END), 0) AS rejected,
        COALESCE(SUM(CASE WHEN status = 'cancelled' THEN 1 ELSE 0 END), 0) AS cancelled
        FROM borrow_records WHERE strftime('%Y-%m', COALESCE(requested_at, borrow_date)) = ?''', (month,)).fetchone()
    top_equipment = db.execute(f'''SELECT e.name, e.category, COUNT(*) AS times, SUM(b.quantity) AS units,
        SUM(b.quantity * e.estimated_value) AS value, COALESCE(SUM(b.rent_amount), 0) AS rent
        FROM borrow_records b JOIN equipment e ON e.id = b.equipment_id
        WHERE b.status IN ({COUNTED_STATUS_SQL}) AND strftime('%Y-%m', b.borrow_date) = ?
        GROUP BY e.id ORDER BY units DESC, times DESC''', (month,)).fetchall()
    by_category = db.execute(f'''SELECT e.category, COUNT(*) AS times, SUM(b.quantity) AS units
        FROM borrow_records b JOIN equipment e ON e.id = b.equipment_id
        WHERE b.status IN ({COUNTED_STATUS_SQL}) AND strftime('%Y-%m', b.borrow_date) = ?
        GROUP BY e.category ORDER BY units DESC''', (month,)).fetchall()
    records = db.execute(REPORT_SQL + f" WHERE b.status IN ({COUNTED_STATUS_SQL}) "
                         "AND strftime('%Y-%m', b.borrow_date) = ? ORDER BY b.borrow_date DESC, b.id DESC", (month,)).fetchall()
    trend = db.execute(f"SELECT strftime('%Y-%m', borrow_date) AS month, SUM(quantity) AS units "
                       f"FROM borrow_records WHERE status IN ({COUNTED_STATUS_SQL}) "
                       "GROUP BY month ORDER BY month DESC LIMIT 6").fetchall()
    return dict(summary=summary, requests_summary=requests_summary, top_equipment=top_equipment,
                by_category=by_category, records=records, trend=list(reversed(trend)))


@app.route('/report')
@admin_required
def report():
    month = valid_month(request.args.get('month'))
    return render_template('report.html', month=month, months=month_options(), **report_data(get_db(), month))


@app.route('/report/export.csv')
@admin_required
def report_csv():
    month = valid_month(request.args.get('month'))
    records = report_data(get_db(), month)['records']
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(['Record ID', 'Equipment', 'Category', 'Borrower', 'Organization', 'Quantity',
                     'Requested On', 'Approved / Borrow Date', 'Due Date', 'Return Date', 'Status',
                     'Rent/Day (INR)', 'Days', 'Rent (INR)', 'Payment Method', 'Payment Status',
                     'Payment Ref / UTR', 'Paid At', 'Admin Note', 'Estimated Value (INR)'])
    for r in records:
        writer.writerow([r['id'], r['equipment_name'], r['category'], r['borrower_name'],
                         r['organization'], r['quantity'], r['requested_at'] or r['borrow_date'],
                         r['borrow_date'], r['due_date'], r['return_date'] or '', r['status'],
                         r['rent_per_day'], r['rent_days'], r['rent_amount'], r['payment_method'],
                         r['payment_status'], r['payment_ref'] or '', r['paid_at'] or '',
                         r['admin_note'] or '', r['quantity'] * r['estimated_value']])
    return Response(output.getvalue(), mimetype='text/csv',
                    headers={'Content-Disposition': f'attachment; filename=usage-report-{month}.csv'})


@app.route('/health')
def health():
    return jsonify(status='ok', service='instrument-sharing-platform')


with app.app_context():
    init_db()


if __name__ == '__main__':
    host = os.environ.get('HOST', '127.0.0.1')
    port = int(os.environ.get('PORT', 5050))
    debug = os.environ.get('FLASK_DEBUG', '0') == '1'
    print(f'Share Committee is running at http://{host}:{port}')
    print(f'Admin sign-in: {ADMIN_EMAIL} | Online rent UPI: {ADMIN_UPI_ID} | Phone: {ADMIN_PHONE}')
    if ADMIN_BANK_NAME or ADMIN_BANK_ACCOUNT or ADMIN_BANK_IFSC:
        print(f'Admin bank shown to borrowers: {ADMIN_BANK_NAME} | A/C: {ADMIN_BANK_ACCOUNT} | IFSC: {ADMIN_BANK_IFSC}')
    else:
        print('Admin bank A/C & IFSC not set yet (add ADMIN_BANK_* near the top of app.py to show bank transfer details).')
    app.run(host=host, port=port, debug=debug)
