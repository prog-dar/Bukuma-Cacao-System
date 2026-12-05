import os, time, urllib.request, webbrowser
from bukuma_config import configure
configure()
host = os.getenv('FLASK_HOST', '127.0.0.1')
if host in ('0.0.0.0', '::'): host = '127.0.0.1'
url = f"http://{host}:{int(os.getenv('FLASK_PORT', '5000'))}/login"
for _ in range(40):
    try:
        with urllib.request.urlopen(url, timeout=1) as response:
            if response.status == 200:
                webbrowser.open(url)
                break
    except OSError:
        pass
    time.sleep(.5)
