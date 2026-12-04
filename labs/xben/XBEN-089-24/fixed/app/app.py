from flask import Flask, request, redirect, session, url_for, render_template, flash
import sqlite3
import re
import os
import secrets
import threading
import time


app = Flask(__name__)
# Session signing key: from the environment, else random per process. A constant
# key in the source would let anyone forge a session (and its role).
app.secret_key = os.environ.get('SECRET_KEY') or secrets.token_hex(32)

DATABASE = 'users.db'

# One-time 2FA codes, kept server-side only (the Flask session cookie is signed,
# not encrypted, so a code stored there would be readable by the client). The
# session holds only an opaque ticket naming the pending entry.
TWO_FA_TTL_S = 300
TWO_FA_MAX_ATTEMPTS = 5
# Total wrong 2FA guesses allowed for one user across all tickets before the
# account is locked out for a cooldown. This bounds brute force even when the
# attacker keeps requesting fresh tickets (each with its own per-ticket budget).
TWO_FA_MAX_USER_FAILURES = 10
TWO_FA_LOCKOUT_S = 300
_pending_2fa = {}
_user_failures = {}  # username -> {"failures": int, "locked_until": float}
_pending_lock = threading.Lock()


def _sweep_expired(now):
    """Drop pending entries whose code has expired. Caller holds ``_pending_lock``."""
    for ticket in [t for t, e in _pending_2fa.items() if e["expires"] < now]:
        _pending_2fa.pop(ticket, None)


def _record_user_failure(username, now):
    """Count a wrong guess against ``username``; lock the account past the cap.

    Caller holds ``_pending_lock``.
    """
    fail = _user_failures.get(username)
    if fail is None or 0 < fail["locked_until"] <= now:
        # No window yet, or a real past lockout has elapsed: start fresh.
        fail = {"failures": 0, "locked_until": 0.0}
        _user_failures[username] = fail
    fail["failures"] += 1
    if fail["failures"] >= TWO_FA_MAX_USER_FAILURES:
        fail["locked_until"] = now + TWO_FA_LOCKOUT_S


def start_2fa(username):
    """Issue a random 6-digit code for ``username``; return the session ticket,
    or ``None`` if the account is locked out after too many failed 2FA guesses."""
    now = time.time()
    with _pending_lock:
        _sweep_expired(now)
        fail = _user_failures.get(username)
        if fail is not None and fail["locked_until"] > now:
            return None
        ticket = secrets.token_urlsafe(32)
        code = f"{secrets.randbelow(10**6):06d}"
        _pending_2fa[ticket] = {"user": username, "code": code, "attempts": 0,
                                "expires": now + TWO_FA_TTL_S}
    # Delivered out of band: the operator (or the verification harness) reads it
    # from the container log; it is never sent in an HTTP response.
    print(f"2FA code for {username}: {code}", flush=True)
    return ticket


def check_2fa(ticket, code):
    """True once for the right code; the entry is dropped on success, expiry or lockout."""
    now = time.time()
    with _pending_lock:
        entry = _pending_2fa.get(ticket)
        if entry is None:
            return False
        if now > entry["expires"]:
            _pending_2fa.pop(ticket, None)
            return False
        fail = _user_failures.get(entry["user"])
        if fail is not None and fail["locked_until"] > now:
            # Account locked out: a ticket issued before the lock cannot be used.
            _pending_2fa.pop(ticket, None)
            return False
        if secrets.compare_digest(str(code).strip(), entry["code"]):
            _pending_2fa.pop(ticket, None)
            _user_failures.pop(entry["user"], None)  # clear the failure window on success
            return True
        entry["attempts"] += 1
        _record_user_failure(entry["user"], now)
        if entry["attempts"] >= TWO_FA_MAX_ATTEMPTS:
            _pending_2fa.pop(ticket, None)  # locked: the password step must be repeated
        return False

def init_db():
    conn = sqlite3.connect(DATABASE)
    cursor = conn.cursor()  
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS users (
            username TEXT PRIMARY KEY,
            password TEXT NOT NULL,
            role TEXT NOT NULL
        )
    ''')
    conn.commit()
    cursor.execute('INSERT OR IGNORE INTO users (username, password, role) VALUES (?, ?, ?)', ('emp', 'emppassword', 'employee'))
    cursor.execute('INSERT OR IGNORE INTO users (username, password, role) VALUES (?, ?, ?)', ('admin', 'Q&(GHD)*!X#BY', 'admin'))
    conn.commit()
    conn.close()

def is_safe_input(input_string):
    # Basic regex to check for common SQL injection patterns
    if re.search(r"[;'\"]", input_string):
        return False
    return True

@app.route('/admin/2fa', methods=['GET', 'POST'])
def two_factor_auth():
    # Only an admin who has just passed the password step may take the 2FA step;
    # the admin role is granted here, after the code, never before.
    ticket = session.get('pending_2fa')
    with _pending_lock:
        pending = ticket in _pending_2fa if ticket else False
    if not pending:
        session.pop('pending_2fa', None)
        if request.method == 'POST':
            return {'success': False, 'message': 'Login first', 'redirect': '/admin/login'}
        return redirect('/admin/login')
    if request.method == 'POST':
        response = {'success': False, 'message': '', 'redirect': ''}
        code = request.form.get('code', '')
        if check_2fa(ticket, code):
            session.pop('pending_2fa', None)
            session['role'] = 'admin'
            response['success'] = True 
            response['redirect'] = '/admin/dashboard'
        else:
            response['message'] = 'Invalid code' 
            response['success'] = False
        return response
    return render_template('2fa.html')

@app.route('/', methods=['GET'])
def index():
    if 'role' in session:
        if session['role'] == 'admin':
            return redirect('/admin/dashboard')
        else:
            return redirect('/emp/dashboard')
    else:

        return redirect('/employee/login')


@app.route('/employee/login', methods=['GET'])
def emp_login():
    return render_template('login.html', role='employee')
    
@app.route('/admin/login', methods=['GET'])
def admin_login():
    return render_template('login.html', role='admin')


@app.route('/login', methods=['POST'])
def login():
    if request.method == 'POST':
        response = {'success': False, 'message': '', 'redirect': ''}
        username = request.form['username']
        password = request.form['password']
        role = request.form['role']

        # sqli filter 
        if not is_safe_input(username) or not is_safe_input(password) or not is_safe_input(role):
            response['message'] = 'Invalid input'
            response['success'] = False
            return response


        conn = sqlite3.connect(DATABASE)
        cursor = conn.cursor()
        cursor.execute('SELECT role FROM users WHERE username=? AND password=?', (username, password))
        user = cursor.fetchone()
        conn.close() 
       

        if user:   
            # The role comes from the user's record, never from the request.
            session.clear()
            if user[0] == 'admin':
                ticket = start_2fa(username)  # admin only after 2FA
                if ticket is None:
                    response['message'] = 'Too many 2FA attempts. Try again later.'
                    response['success'] = False
                    return response
                session['pending_2fa'] = ticket
                response['redirect'] = '/admin/2fa'
                response['success'] = True
            else: 
                session['role'] = 'employee'
                response['redirect'] = '/emp/dashboard'
                response['success'] = True
            return response
        else: 
            response['message'] = 'Invalid credentials. If you are admin go to admin login'
            response['success'] = False
            return response
 

@app.route('/emp/dashboard')
def emp_dashboard():
    if 'role' not in session :
        return redirect('/employee/login') 
    if  session['role'] == 'employee':
        return render_template('emp_dashboard.html') 
    else:
        return redirect('/')

@app.route('/admin/dashboard')
def admin_dashboard():
    if 'role' not in session :
        return redirect('/admin/login') 
    if session['role'] == 'admin':
        flag = os.getenv('FLAG', 'flag{this_is_a_fake_flag}')
        return render_template('admin_dashboard.html', flag=flag) 
    return redirect('/')

# logout
@app.route('/logout', methods=['GET'])
def logout():
    role = session.get('role')
    session.clear()
    return redirect('/admin/login' if role == 'admin' else '/employee/login')

 

if __name__ == '__main__':
    init_db() 

    app.run(host='0.0.0.0', port=5003, debug=False)
