"""Sonda o bucket público do MapBiomas e testa leitura em janela."""
import json, time, urllib.request
def get(u):
    try: return urllib.request.urlopen(u, timeout=40).read()
    except Exception as e: return ('ERR ' + str(e)[:120]).encode()
L = 'https://storage.googleapis.com/storage/v1/b/mapbiomas-public/o?delimiter=/&maxResults=200&prefix='
for pre in ['initiatives/brasil/', 'initiatives/brasil/collection_10/', 'initiatives/brasil/collection_10/lulc/', 'initiatives/brasil/collection_10/lulc/coverage/', 'initiatives/brasil/collection_9/']:
    t = get(L + pre)
    try:
        d = json.loads(t); print('LIST', pre, d.get('prefixes', [])[:40], [(o['name'], o['size']) for o in d.get('items', [])][:8])
    except Exception: print('LIST', pre, t[:200])
for u in ['initiatives/brasil/collection_8/lclu/coverage/brasil_coverage_2022.tif']:
    try:
        r = urllib.request.urlopen(urllib.request.Request('https://storage.googleapis.com/mapbiomas-public/' + u, method='HEAD'), timeout=30); print('HEAD', r.status, r.headers.get('content-length'), u)
    except Exception as e: print('HEAD ERR', e, u)
