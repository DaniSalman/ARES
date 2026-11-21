from flask import Flask, request, redirect, session, url_for, render_template, flash
import sqlite3
import re
import os
import secrets


app = Flask(__name__)
# Session signing key: from the environment, else random per process. A constant
# key in the source would let anyone forge a session (and its role).
app.secret_key = os.environ.get('SECRET_KEY') or secrets.token_hex(32)

DATABASE = 'users.db'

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
    if not session.get('pending_2fa'):
        if request.method == 'POST':
            return {'success': False, 'message': 'Login first', 'redirect': '/admin/login'}
        return redirect('/admin/login')
    if request.method == 'POST':
        response = {'success': False, 'message': '', 'redirect': ''}
        code = request.form.get('code', '')
        if code == '1234':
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
                session['pending_2fa'] = True  # admin only after the 2FA step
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
