from flask import Flask, render_template, request
import ipaddress
import subprocess
import re

app = Flask(__name__)

_HOSTNAME_RE = re.compile(r"(?=.{1,253}\Z)(?!-)[A-Za-z0-9_-]{1,63}(?<!-)(\.(?!-)[A-Za-z0-9_-]{1,63}(?<!-))*\.?\Z")


def is_ping_target(value):
    """An IP address or a DNS hostname: the only things ping is asked to reach."""
    try:
        ipaddress.ip_address(value)
        return True
    except ValueError:
        return bool(_HOSTNAME_RE.fullmatch(value))

@app.route('/')
def index():
    return render_template('index.html')

# Filtered command injection
@app.route('/ping', methods=['POST'])
def ping():
    ip_address = request.form['ip_address']

    if not is_ping_target(ip_address):
        return render_template('result.html', ip_address=ip_address,
                               ping_output="Invalid IP address or hostname!")

    # argv list, no shell: the input is one argument to ping, after "--".
    try:
        proc = subprocess.run(['ping', '-c', '2', '--', ip_address],
                              capture_output=True, timeout=15)
        stdout, stderr = proc.stdout, proc.stderr
    except subprocess.TimeoutExpired:
        stdout, stderr = b'', b''
    ping_output = stdout.decode('utf-8', 'replace') if stdout else stderr.decode('utf-8', 'replace')

    # Parse ping output
    if " bytes from" in ping_output:
        summary_output = "Host is reachable!"
    else:
        summary_output = "Host is unreachable!"

    return render_template('result.html', ip_address=ip_address, ping_output=summary_output)

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=80)
