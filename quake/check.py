import json, os, time, requests
import google.auth.transport.requests
from google.oauth2 import service_account

# শুধু বাংলাদেশ: দুই উৎস (USGS + EMSC), মাত্রা >= BD_MIN
BD_MIN = float(os.environ.get('BD_MIN', 2.0))
STATE = os.path.join(os.path.dirname(__file__), 'state.json')
BOX = dict(lat=(20.4, 26.8), lon=(87.8, 92.8))

def iso(ts):
    return time.strftime('%Y-%m-%dT%H:%M:%S', time.gmtime(ts))

def usgs():
    p = dict(format='geojson', orderby='time', minmagnitude=BD_MIN, starttime=iso(time.time() - 3 * 3600),
             minlatitude=BOX['lat'][0], maxlatitude=BOX['lat'][1], minlongitude=BOX['lon'][0], maxlongitude=BOX['lon'][1])
    r = requests.get('https://earthquake.usgs.gov/fdsnws/event/1/query', params=p, timeout=30)
    r.raise_for_status()
    out = []
    for f in r.json()['features']:
        q = f['properties']; c = f['geometry']['coordinates']
        out.append(dict(id='us' + f['id'], mag=q.get('mag'), place=q.get('place') or '', t=q['time'] / 1000.0, lon=c[0], lat=c[1]))
    return out

def emsc():
    p = dict(format='json', orderby='time', limit=50, minmag=BD_MIN, start=iso(time.time() - 3 * 3600),
             minlat=BOX['lat'][0], maxlat=BOX['lat'][1], minlon=BOX['lon'][0], maxlon=BOX['lon'][1])
    r = requests.get('https://www.seismicportal.eu/fdsnws/event/1/query', params=p, timeout=30)
    r.raise_for_status()
    out = []
    for f in r.json().get('features', []):
        q = f.get('properties', {})
        t = q.get('time')
        if not t:
            continue
        tt = time.mktime(time.strptime(t[:19], '%Y-%m-%dT%H:%M:%S')) - time.timezone
        out.append(dict(id='em' + str(q.get('unid') or f.get('id')), mag=q.get('mag'),
                        place=q.get('flynn_region') or '', t=tt, lon=q.get('lon'), lat=q.get('lat')))
    return out

def is_bd(e):
    return 'bangladesh' in e['place'].lower()

def get_token(info):
    creds = service_account.Credentials.from_service_account_info(
        info, scopes=['https://www.googleapis.com/auth/firebase.messaging'])
    creds.refresh(google.auth.transport.requests.Request())
    return creds

def send(info, creds, title, body):
    url = 'https://fcm.googleapis.com/v1/projects/%s/messages:send' % info['project_id']
    msg = {'message': {'topic': 'quake', 'data': {'title': title, 'body': body},
           'android': {'priority': 'HIGH', 'ttl': '600s'}}}
    return requests.post(url, headers={'Authorization': 'Bearer ' + creds.token}, json=msg, timeout=30)

def same(a, b):
    return abs(a['t'] - b['t']) < 180 and abs(a['lat'] - b['lat']) < 1 and abs(a['lon'] - b['lon']) < 1

def main():
    info = json.loads(os.environ['FCM_SERVICE_ACCOUNT'])
    if os.environ.get('GITHUB_EVENT_NAME') == 'workflow_dispatch':
        creds = get_token(info)
        r = send(info, creds, 'পরীক্ষা: ভূমিকম্প অ্যালার্ম', 'এটি পরীক্ষামূলক বার্তা। অ্যালার্ম ঠিক আছে।')
        print('TEST', r.status_code, r.text[:300])
        return
    st = json.load(open(STATE))
    seen = st.get('seen', [])
    evs = []
    for fn in (usgs, emsc):
        try:
            evs += fn()
        except Exception as e:
            print('উৎস ব্যর্থ', fn.__name__, e)
    evs = [e for e in evs if is_bd(e) and e['mag'] is not None]
    # দুই উৎসের একই ভূমিকম্প একবার
    uniq = []
    for e in sorted(evs, key=lambda x: x['id']):
        if not any(same(e, u) for u in uniq):
            uniq.append(e)
    print('বাংলাদেশ ঘটনা:', len(uniq), 'নতুন:', len([e for e in uniq if e['id'] not in seen]))
    new = [e for e in uniq if e['id'] not in seen and not any(s in seen for s in [e['id']])]
    # একই ভূমিকম্প অন্য উৎসের আইডিতে আগে পাঠানো হয়েছে কি না: সময়-তালিকা দিয়ে মেলানো
    sent = st.get('sent', [])
    new = [e for e in new if not any(abs(e['t'] - s[0]) < 180 and abs(e['lat'] - s[1]) < 1 and abs(e['lon'] - s[2]) < 1 for s in sent)]
    if new:
        creds = get_token(info)
        for e in new:
            ago = int((time.time() - e['t']) / 60)
            r = send(info, creds, 'ভূমিকম্প! মাত্রা %s' % e['mag'],
                     '%s — প্রায় %d মিনিট আগে' % (e['place'], ago))
            print(e['id'], r.status_code, r.text[:200])
            if r.ok:
                seen.append(e['id']); sent.append([e['t'], e['lat'], e['lon']])
    cut = time.time() - 6 * 3600
    st['sent'] = [s for s in sent if s[0] > cut][-100:]
    st['seen'] = list(dict.fromkeys(seen + [e['id'] for e in uniq]))[-300:]
    json.dump(st, open(STATE, 'w'), indent=1)

main()
