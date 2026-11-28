#!/usr/bin/env python3
"""
Blue plaques beyond London, from Open Plaques' published UK dump, with each
photo's licence and author read from where the photo lives: Wikimedia
Commons, Geograph or Flickr. Writes data/plaques_uk.json.

The dumps are files on S3 that Open Plaques publishes for reuse (PDDL 1.0).
openplaques.org itself is NEVER fetched: a bulk request on 4 October 2026
took the site down, and the apology promised no more. The dump gives a
photo's thumbnail and an attribution string only, so the licence is read
again from the photo's own host and that reading is the one used.

London is left out by Open Plaques' own London dump: its plaques come from
Commons' London tree (blueplaques_harvest.py), with richer descriptions.

Sources, his call on 28 November 2026 (options B, C and D, all three):
  commons   Commons API, 50 files a call
  geograph  Geograph's oEmbed, one call a photo (all CC BY-SA 2.0)
  flickr    Flickr's oEmbed by short URL, one call a photo; free licences only.
            OFF: see SOURCES below.
A photo the dump already marks NC, ND or all rights reserved is not looked
up: licence_ok() would refuse it whatever its host says.

Lookups are cached in data/photo_meta.json, so a re-run asks only for photos
it has not seen. A lookup that fails is not cached and is tried next run.

Also writes data/op_wikidata.json: Open Plaques subject id to English
Wikipedia article, from Wikidata's P1430, for the reply cards.

Usage:
    python3 blueplaques_harvest_uk.py              # newest dump in data/openplaques/
    python3 blueplaques_harvest_uk.py --limit 50   # first 50 plaques, for a trial
"""

import argparse
import json
import re
import subprocess
import sys
import time
import urllib.parse

from plaques import (DATA, OP_WIKIDATA_FILE, PLAIN_AGENT, UK_FILE, USER_AGENT, commons, curl_json,
                     licence_ok, load_json, op_town, save_json, strip_html)

DUMPS = DATA / 'openplaques'
META_FILE = DATA / 'photo_meta.json'
FLOOR = 700           # 922 postable plaques (Commons and Geograph) in the 15 November 2026 dump
PAUSE = 0.3
SPARQL = 'https://query.wikidata.org/sparql'
# Flickr is OFF. Its image servers answer 403 to any User-Agent that says it
# is a bot (measured 28 November 2026: ours and a 'Mozilla/5.0 (compatible;
# ...bot...)' form both refused, plain curl let through), and dressing the bot
# up as something else to get past a block Flickr chose is not on. His call
# that day: ship Commons and Geograph. The Flickr lookup stays for the day
# there is an honest route; add 'flickr' back here then.
SOURCES = ('commons', 'geograph')
B58 = '123456789abcdefghijkmnopqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ'

# Open Plaques' London dump is its "London" area only: 69 current blue
# plaques inside Greater London sit under their own towns (Twickenham,
# Bromley, Purley) and would otherwise come in twice. So a plaque is London's
# if it is in the London dump, OR inside Greater London's boundary
# (OpenStreetMap relation 175342, simplified; © OpenStreetMap contributors,
# ODbL), OR, with no position, its area names a London borough.
BOUNDARY = DATA.parent / 'london_boundary.geojson'
LONDON_BOROUGHS = {
    'barking and dagenham', 'barnet', 'bexley', 'brent', 'bromley', 'camden', 'city of london',
    'croydon', 'ealing', 'enfield', 'greenwich', 'hackney', 'hammersmith and fulham', 'haringey',
    'harrow', 'havering', 'hillingdon', 'hounslow', 'islington', 'kensington and chelsea',
    'kingston upon thames', 'lambeth', 'lewisham', 'merton', 'newham', 'redbridge',
    'richmond upon thames', 'southwark', 'sutton', 'tower hamlets', 'waltham forest', 'wandsworth',
    'westminster', 'city of westminster', 'london'}


def london_rings():
    shape = json.loads(BOUNDARY.read_text())
    polys = shape['coordinates'] if shape['type'] == 'MultiPolygon' else [shape['coordinates']]
    return [p[0] for p in polys]


def inside(rings, lat, lon):
    """Ray casting: is (lat, lon) inside any outer ring?"""
    hit = False
    for ring in rings:
        j = len(ring) - 1
        for i in range(len(ring)):
            (xi, yi), (xj, yj) = ring[i], ring[j]
            if (yi > lat) != (yj > lat) and lon < (xj - xi) * (lat - yi) / (yj - yi) + xi:
                hit = not hit
            j = i
    return hit


def in_london(r, london_ids, rings):
    if r['id'] in london_ids:
        return True
    if r.get('latitude') is not None and r.get('longitude') is not None:
        return inside(rings, r['latitude'], r['longitude'])
    parts = [p.strip().lower() for p in ((r.get('area') or {}).get('name') or '').split(',')]
    return any(p in LONDON_BOROUGHS for p in parts[:2])


def newest(pattern):
    found = sorted(DUMPS.glob(pattern))
    if not found:
        sys.exit(f'No dump matching {pattern} in {DUMPS}')
    return found[-1]


def source_of(url):
    url = url or ''
    if 'wikimedia.org' in url:
        return 'commons'
    if 'geograph.org.uk' in url:
        return 'geograph'
    if 'flickr.com' in url:
        return 'flickr'
    return None


def photo_key(url):
    """A stable name for a photo: 'File:X.jpg', 'geograph:4221749' or
    'flickr:22460471452'. None if the URL does not say."""
    src = source_of(url)
    if src == 'commons':
        m = re.search(r'Special:FilePath/([^?#]+)', url) or re.search(
            r'/commons/(?:thumb/)?[0-9a-f]/[0-9a-f]{2}/([^/?#]+)', url)
        return 'File:' + urllib.parse.unquote(m.group(1)).replace('_', ' ') if m else None
    if src == 'geograph':
        m = re.search(r'/(\d+)_[0-9a-f]+', url)
        return f'geograph:{m.group(1)}' if m else None
    if src == 'flickr':
        m = re.search(r'/(\d+)_[0-9a-f]+', url)
        return f'flickr:{m.group(1)}' if m else None
    return None


def dump_refuses(attribution):
    """The dump's own attribution says the photo is not free: no lookup."""
    a = (attribution or '').upper()
    return bool(re.search(r'\bNC\b|-NC|\bND\b|-ND|ALL RIGHTS RESERVED', a))


def cc_from_url(url):
    """'http://creativecommons.org/licenses/by-sa/2.0/' -> 'CC BY-SA 2.0'."""
    u = url or ''
    if 'publicdomain/zero' in u:
        return 'CC0'
    if 'publicdomain/mark' in u:
        return 'Public Domain Mark'
    m = re.search(r'/licenses/([a-z-]+)/(\d\.\d)', u)
    return f'CC {m.group(1).upper()} {m.group(2)}' if m else ''


def b58(n):
    s = ''
    while n:
        n, r = divmod(n, 58)
        s = B58[r] + s
    return s


def look_up_commons(keys):
    """{key: record} for up to 50 Commons files; None if the call failed."""
    d = commons(titles='|'.join(keys), prop='imageinfo|coordinates', iiprop='extmetadata|url|size')
    if not d or 'query' not in d:
        return None
    norm = {n['to']: n['from'] for n in d['query'].get('normalized', [])}
    out = {}
    for p in d['query'].get('pages', {}).values():
        key = norm.get(p['title'], p['title'])
        if 'imageinfo' not in p:
            out[key] = {'missing': True}
            continue
        ii = p['imageinfo'][0]
        m = ii.get('extmetadata', {})
        co = (p.get('coordinates') or [{}])[0]
        out[key] = {
            'title': p['title'], 'source': 'commons', 'page': ii.get('descriptionurl'),
            'artist': strip_html(m.get('Artist', {}).get('value', '')),
            'licence': strip_html(m.get('LicenseShortName', {}).get('value', '')),
            'description': strip_html(m.get('ImageDescription', {}).get('value', '')),
            'lat': co.get('lat'), 'lon': co.get('lon'),
            'width': ii.get('width'), 'height': ii.get('height'),
        }
    return out


def look_up_geograph(key):
    gid = key.split(':')[1]
    d = curl_json('https://api.geograph.org.uk/api/oembed?' + urllib.parse.urlencode(
        {'url': f'https://www.geograph.org.uk/photo/{gid}', 'format': 'json'}))
    if not d:
        return None
    if not d.get('url'):
        return {'missing': True}
    geo = d.get('geo') or {}
    return {'title': key, 'source': 'geograph', 'page': d.get('web_page'),
            'artist': d.get('author_name', ''), 'licence': cc_from_url(d.get('license_url')),
            'description': d.get('title', ''), 'image': d['url'],
            'lat': float(geo['lat']) if geo.get('lat') else None,
            'lon': float(geo['long']) if geo.get('long') else None,
            'width': int(d.get('width') or 0), 'height': int(d.get('height') or 0)}


def look_up_flickr(key):
    fid = int(key.split(':')[1])
    r = subprocess.run(['curl', '-s', '-A', PLAIN_AGENT, '--max-time', '60', '-w', '\n%{http_code}',
                        'https://www.flickr.com/services/oembed/?' + urllib.parse.urlencode(
                            {'format': 'json', 'url': f'https://flic.kr/p/{b58(fid)}'})],
                       capture_output=True, text=True)
    if r.returncode != 0:
        return None
    body, _, code = r.stdout.rpartition('\n')
    if code == '404':
        return {'missing': True}       # deleted or made private: an answer, cached
    try:
        d = json.loads(body)
    except ValueError:
        return None
    if not d.get('url'):
        return {'missing': True}       # a bare "link" answer: private or restricted
    return {'title': key, 'source': 'flickr', 'page': d.get('web_page'),
            'artist': d.get('author_name', ''), 'licence': d.get('license', ''),
            'description': d.get('title', ''), 'image': d.get('url'),
            'lat': None, 'lon': None,
            'width': d.get('width'), 'height': d.get('height')}


def subject_articles():
    """{Open Plaques subject id: English Wikipedia URL} from Wikidata, or None."""
    q = ('SELECT ?op ?article WHERE { ?item wdt:P1430 ?op . ?article schema:about ?item ; '
         'schema:isPartOf <https://en.wikipedia.org/> . }')
    r = subprocess.run(['curl', '-s', '-A', USER_AGENT, '--max-time', '120',
                        '-H', 'Accept: application/sparql-results+json',
                        '--data-urlencode', f'query={q}', SPARQL], capture_output=True, text=True)
    try:
        rows = json.loads(r.stdout)['results']['bindings']
    except (ValueError, KeyError):
        return None
    return {x['op']['value']: x['article']['value'] for x in rows}


def erected(when):
    """'1997-07-10' -> '10 July 1997'; '2017-01-01', which is how the dump
    stores a bare year, -> '2017'."""
    m = re.fullmatch(r'(\d{4})-(\d\d)-(\d\d)', when or '')
    if not m:
        return ''
    y, mo, d = m.groups()
    if (mo, d) == ('01', '01'):
        return y
    months = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August',
              'September', 'October', 'November', 'December']
    return f'{int(d)} {months[int(mo) - 1]} {y}'


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('--limit', type=int, default=0, help='first N plaques only (a trial; not written as the roster)')
    args = ap.parse_args()

    uk_path, london_path = newest('open-plaques-United-Kingdom-*.json'), newest('open-plaques-london-*.json')
    uk, london = json.loads(uk_path.read_text()), json.loads(london_path.read_text())
    london_ids, rings = {r['id'] for r in london}, london_rings()
    rows = [r for r in uk if r.get('colour_name') == 'blue' and r.get('is_current')
            and not in_london(r, london_ids, rings)]
    rows.sort(key=lambda r: r['id'])
    if args.limit:
        rows = rows[:args.limit]
    print(f'{uk_path.name}: {len(rows)} current blue plaques outside London.')

    meta = load_json(META_FILE, {})
    wanted = {}
    for r in rows:
        for p in r.get('photos') or []:
            key = photo_key(p.get('thumbnail_url'))
            if key and source_of(p['thumbnail_url']) in SOURCES and not dump_refuses(p.get('attribution')):
                wanted[key] = True
    todo = [k for k in wanted if k not in meta]
    print(f'{len(wanted)} photos to know, {len(todo)} not yet looked up.')

    failed = 0
    commons_todo = [k for k in todo if k.startswith('File:')]
    for i in range(0, len(commons_todo), 50):
        got = look_up_commons(commons_todo[i:i + 50])
        if got is None:
            failed += len(commons_todo[i:i + 50])
        else:
            meta.update(got)
            save_json(META_FILE, meta)
        time.sleep(PAUSE)
    run = 0
    for n, k in enumerate(k for k in todo if not k.startswith('File:')):
        rec = look_up_geograph(k) if k.startswith('geograph:') else look_up_flickr(k)
        if rec is None:
            failed += 1
            run += 1
            if run >= 10:
                sys.exit(f'NOT WRITTEN: ten lookups failed in a row at {k}; {failed} failed in all')
        else:
            run = 0
            meta[k] = rec
            if n % 25 == 0:
                save_json(META_FILE, meta)
        if n % 500 == 0:
            print(f'  {n} looked up')
        time.sleep(PAUSE)
    save_json(META_FILE, meta)

    plaques = {}
    for r in rows:
        files = []
        for p in r.get('photos') or []:
            rec = meta.get(photo_key(p.get('thumbnail_url')) or '')
            if (rec and not rec.get('missing') and rec['source'] in SOURCES
                    and rec['title'] not in {f['title'] for f in files}):
                files.append(dict(rec, shot=p.get('shot_name')))
        plaques[f'openplaques:{r["id"]}'] = {
            'title': r.get('title') or '', 'source': 'openplaques', 'borough': None,
            'town': op_town(r.get('area')), 'uri': r.get('uri'),
            'address': (r.get('address') or '').strip(),
            'scheme': ' and '.join(o['name'] for o in r.get('organisations') or []),
            'when': erected(r.get('erected_at')),
            'lat': r.get('latitude'), 'lon': r.get('longitude'),
            'people': [{'id': re.search(r'/people/(\d+)', x['uri']).group(1), 'name': x['full_name']}
                       for x in r.get('people') or [] if re.search(r'/people/(\d+)', x.get('uri', ''))],
            'files': files,
        }

    # Only plaques that can go out: a freely licensed photo, and a subject
    # Wikidata ties to an English article (the card, which is required). The
    # poster passes over or waits on anything less, and with alternation a run
    # of UK plaques that can never post would stall every other slot.
    articles = subject_articles()
    if articles is None:
        articles = load_json(OP_WIKIDATA_FILE, None)
        print('Wikidata did not answer: using the op_wikidata.json already saved.')
        if articles is None:
            sys.exit('NOT WRITTEN: no Wikidata map of Open Plaques subjects')
    else:
        save_json(OP_WIKIDATA_FILE, articles)
        print(f'{len(articles)} Open Plaques subjects with an English Wikipedia article.')
    total = len(plaques)
    plaques = {k: p for k, p in plaques.items()
               if any(licence_ok(f['licence'], f['artist']) for f in p['files'])
               and any(x['id'] in articles for x in p['people'])}
    print(f'{total} plaques; {len(plaques)} with a free photo and a subject article.')
    by_source = {s: sum(1 for p in plaques.values() if any(
        f['source'] == s and licence_ok(f['licence'], f['artist']) for f in p['files'])) for s in SOURCES}
    print(f'Postable plaques with a free photo from each source (a plaque can have several): '
          f'{", ".join(f"{s} {n}" for s, n in by_source.items())}; {failed} lookups failed.')


    if args.limit:
        print('Trial (--limit): roster not written.')
        return
    if len(plaques) < FLOOR:
        sys.exit(f'NOT WRITTEN: only {len(plaques)} plaques, under the floor of {FLOOR}')
    save_json(UK_FILE, plaques)
    print(f'Wrote {UK_FILE}.')


if __name__ == '__main__':
    main()
