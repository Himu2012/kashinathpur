import json, os, time, requests
import google.auth.transport.requests
from google.oauth2 import service_account

# বাংলাদেশ ও আশেপাশের এলাকা: যেকোনো মাত্রা >= BD_MIN; বিশ্বের যেকোনো জায়গা >= WORLD_MIN
BD = dict(minlatitude=20.4, maxlatitude=26.8, minlongitude=87.8, maxlongitude=92.8)
BD_MIN = float(os.environ.get('BD_MIN', 2.0))
WORLD_MIN = float(os.environ.get('WORLD_MIN', 3.5))
STATE = os.path.join(os.path.dirname(__file__), 'state.json')
BASE = 'https://earthquake.usgs.gov/fdsnws/event/1/query'

def fetch(extra):
    start = time.strftime('%Y-%m-%dT%H:%M:%S', time.gmtime(time.time() - 3 * 3600))
    p = dict(format='geojson', starttime=start, orderby='time', **extra)
    r = requests.get(BASE, params=p, timeout=30)
    r.raise_for_status()
    return r.json()['features']

def send(info, creds, title, body):
    url = 'https://fcm.googleapis.com/v1/projects/%s/messages:send' % info['project_id']
    msg = {'message': {'topic': 'quake', 'data': {'title': title, 'body': body},
           'android': {'priority': 'HIGH', 'ttl': '600s'}}}
    return requests.post(url, headers={'Authorization': 'Bearer ' + creds.token}, json=msg, timeout=30)

def main():
    if os.environ.get('GITHUB_EVENT_NAME') == 'workflow_dispatch':
        info = json.loads(os.environ['FCM_SERVICE_ACCOUNT'])
        creds = service_account.Credentials.from_service_account_info(
            info, scopes=['https://www.googleapis.com/auth/firebase.messaging'])
        creds.refresh(google.auth.transport.requests.Request())
        r = send(info, creds, 'পরীক্ষা: ভূমিকম্প অ্যালার্ম', 'এটি পরীক্ষামূলক বার্তা। অ্যালার্ম ঠিক আছে।')
        print('TEST', r.status_code, r.text[:300])
        return
    st = json.load(open(STATE))
    seen = set(st.get('seen', []))
    events = {}
    for f in fetch(dict(minmagnitude=BD_MIN, **BD)) + fetch(dict(minmagnitude=WORLD_MIN)):
        events[f['id']] = f
    new = [f for i, f in events.items() if i not in seen]
    if new:
        info = json.loads(os.environ['FCM_SERVICE_ACCOUNT'])
        creds = service_account.Credentials.from_service_account_info(
            info, scopes=['https://www.googleapis.com/auth/firebase.messaging'])
        creds.refresh(google.auth.transport.requests.Request())
        url = 'https://fcm.googleapis.com/v1/projects/%s/messages:send' % info['project_id']
        for f in new:
            pr = f['properties']
            mag = pr.get('mag')
            place = pr.get('place') or ''
            ago = int((time.time() * 1000 - pr['time']) / 60000)
            msg = {'message': {'topic': 'quake',
                   'data': {'title': 'ভূমিকম্প! মাত্রা %s' % mag,
                            'body': '%s — প্রায় %d মিনিট আগে (USGS তথ্য)' % (place, ago)},
                   'android': {'priority': 'HIGH', 'ttl': '600s'}}}
            r = requests.post(url, headers={'Authorization': 'Bearer ' + creds.token}, json=msg, timeout=30)
            print(f['id'], r.status_code, r.text[:200])
            if r.ok:
                seen.add(f['id'])
    keep = [i for i in events] + [i for i in seen if i not in events]
    st['seen'] = list(dict.fromkeys(keep))[-300:]
    json.dump(st, open(STATE, 'w'), indent=1)

main()
