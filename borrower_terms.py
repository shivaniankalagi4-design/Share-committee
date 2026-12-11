"""Required borrower agreement, contact snapshot and administrator review."""
import re
from datetime import date, datetime, timedelta, timezone
from flask import render_template
import share_core as core

TERMS_VERSION = '1.0'
TERMS = (
    'I will use the item carefully and only for its intended purpose.',
    'I will return the item on the agreed date and in the same condition as received.',
    'I agree to pay the rental amount plus any damage amount assessed and set by the administrator.',
    'My request is valid only after the administrator approves it.',
    'I confirm that my name, address, and phone number provided with this request are correct.',
)
TERMS_TEXT = '\n'.join(f'{i}. {text}' for i, text in enumerate(TERMS, 1))


def create_request_with_terms(data):
    """Create the request and its agreement together in one DB transaction."""
    if not hasattr(data, 'get'):
        return None, 'Submit a valid request object.', 400
    user = core.current_user()
    if user is None:
        return None, 'Please sign in first.', 401
    if user['role'] != 'borrower':
        return None, 'Only borrower accounts can request equipment.', 403
    accepted = data.get('terms_accepted')
    if accepted is not True and accepted != '1':
        return None, 'Read and accept all five Terms and Conditions before submitting.', 400
    if data.get('terms_version') != TERMS_VERSION:
        return None, 'The terms have changed. Refresh the catalogue and accept the current terms.', 400

    name = str(user['name'] or '').strip()
    address = str(data.get('borrower_address') or '').strip()
    phone = str(data.get('borrower_phone') or '').strip()
    if not name:
        return None, 'Your account must have a name before requesting equipment.', 400
    if not 10 <= len(address) <= 500:
        return None, 'Enter your address using 10 to 500 characters.', 400
    digits = re.sub(r'\D', '', phone)
    if not re.fullmatch(r'\+?[0-9 ()-]{7,25}', phone) or not 7 <= len(digits) <= 15:
        return None, 'Enter a valid phone number containing 7 to 15 digits.', 400

    try:
        equipment_id = int(str(data.get('equipment_id', '')).strip())
        quantity = int(str(data.get('quantity', '')).strip())
        days = int(str(data.get('days', '')).strip())
    except (TypeError, ValueError):
        return None, 'Enter whole numbers for equipment, quantity, and rental days.', 400
    if quantity < 1:
        return None, 'Quantity must be at least 1.', 400
    if not 1 <= days <= core.MAX_LOAN_DAYS:
        return None, f'Number of days must be between 1 and {core.MAX_LOAN_DAYS}.', 400
    method = str(data.get('payment_method') or 'cash').strip().lower()
    if method not in ('cash', 'online'):
        return None, 'Choose Cash or Online payment.', 400
    purpose = str(data.get('purpose') or '').strip()[:200]
    ref = str(data.get('payment_ref') or '').strip()[:80] if method == 'online' else ''
    if ref and len(ref) < 4:
        return None, 'Enter a transaction reference of at least 4 characters, or leave it blank until paid.', 400

    db = core.get_db()
    item = db.execute('SELECT * FROM equipment WHERE id = ?', (equipment_id,)).fetchone()
    if item is None:
        return None, 'Equipment not found.', 404
    existing = db.execute(
        "SELECT id FROM borrow_records WHERE user_id = ? AND equipment_id = ? "
        "AND status IN ('pending', 'borrowed', 'return_requested')",
        (user['id'], equipment_id)
    ).fetchone()
    if existing:
        return None, 'You already have a pending or active request for this equipment.', 400
    if item['available_qty'] < quantity:
        return None, f"Only {item['available_qty']} unit(s) currently available.", 400

    today = date.today()
    due = today + timedelta(days=days)
    rate = float(item['rent_per_day'] or 0)
    amount = core.calc_rent(rate, quantity, days)
    now = core.now_text()
    if amount == 0:
        payment_status, paid_at = 'paid', now
    elif method == 'online' and ref:
        payment_status, paid_at = 'verification', None
    else:
        payment_status, paid_at = 'unpaid', None
    accepted_at = datetime.now(timezone.utc).isoformat(timespec='seconds')

    # Neither INSERT changes equipment stock. Both succeed or both roll back.
    with db:
        cur = db.execute(
            "INSERT INTO borrow_records "
            "(equipment_id, user_id, quantity, borrow_date, due_date, status, purpose, "
            "requested_at, payment_method, rent_per_day, rent_days, rent_amount, "
            "payment_ref, payment_status, paid_at) "
            "VALUES (?, ?, ?, ?, ?, 'pending', ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (equipment_id, user['id'], quantity, today.isoformat(), due.isoformat(),
             purpose, now, method, rate, days, amount, ref, payment_status, paid_at)
        )
        record_id = cur.lastrowid
        db.execute(
            'INSERT INTO borrower_agreements '
            '(borrow_record_id, full_name, address, phone, terms_version, terms_text, accepted_at) '
            'VALUES (?, ?, ?, ?, ?, ?, ?)',
            (record_id, name, address, phone, TERMS_VERSION, TERMS_TEXT, accepted_at)
        )

    if amount == 0:
        payment_note = 'No rent due.'
    elif method == 'cash':
        payment_note = 'Pay cash at handover / delivery.'
    elif ref:
        payment_note = 'Online reference submitted for manual administrator verification.'
    else:
        payment_note = 'Pay online using Admin details and add your UTR in My Borrows.'
    message = (
        f'Request #{record_id} sent with your accepted Terms and Conditions. '
        f'Rent: Rs.{amount:,.2f}; return by {core.pretty_date(due.isoformat())}. '
        f'{payment_note} Stock changes only after Admin approval.'
    )
    return record_id, message, 201


def install_terms(app):
    if app.extensions.get('borrower_terms_installed'):
        return
    with app.app_context():
        db = core.get_db()
        db.execute('''CREATE TABLE IF NOT EXISTS borrower_agreements (
            borrow_record_id INTEGER PRIMARY KEY REFERENCES borrow_records(id) ON DELETE CASCADE,
            full_name TEXT NOT NULL,
            address TEXT NOT NULL,
            phone TEXT NOT NULL,
            terms_version TEXT NOT NULL,
            terms_text TEXT NOT NULL,
            accepted_at TEXT NOT NULL
        )''')
        db.commit()

    # Existing HTML /borrow and JSON /api/borrow both call this core function.
    core.create_borrow_request = create_request_with_terms

    @app.context_processor
    def agreement_globals():
        return {'borrower_terms': TERMS, 'borrower_terms_version': TERMS_VERSION}

    @app.route('/admin/agreements')
    @core.admin_required
    def admin_agreements():
        rows = core.get_db().execute('''
            SELECT a.*, b.status, b.quantity, b.rent_days, b.rent_amount,
                   e.name AS equipment_name
            FROM borrower_agreements a
            JOIN borrow_records b ON b.id = a.borrow_record_id
            JOIN equipment e ON e.id = b.equipment_id
            ORDER BY a.borrow_record_id DESC LIMIT 200
        ''').fetchall()
        return render_template('admin_agreements.html', agreements=rows)

    app.extensions['borrower_terms_installed'] = True
