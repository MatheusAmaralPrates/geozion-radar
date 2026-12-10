"""Sonda da faixa 2 (traga sua imagem): procura no Replicate modelos de detecção de árvores, mostra as
entradas de cada um e roda os candidatos numa imagem pública de exemplo (DeepForest, NEON/OSBS).
Só imprime nomes de modelos, entradas e contagens."""
import json, os, time, urllib.request, urllib.parse
TOK = os.environ['REPLICATE_API_TOKEN']
def api(path, body=None, method=None):
    r = urllib.request.Request('https://api.replicate.com/v1' + path, data=None if body is None else json.dumps(body).encode(),
        method=method or ('POST' if body is not None else 'GET'), headers={'Authorization': 'Bearer ' + TOK, 'Content-Type': 'application/json'})
    with urllib.request.urlopen(r, timeout=120) as x: return json.load(x)
IMGS = ['https://raw.githubusercontent.com/weecology/DeepForest/main/src/deepforest/data/OSBS_029.png',
        'https://raw.githubusercontent.com/weecology/DeepForest/main/deepforest/data/OSBS_029.png']
img = None
for u in IMGS:
    try:
        with urllib.request.urlopen(u, timeout=60) as x:
            if x.status == 200: img = u; break
    except Exception: pass
print('imagem de exemplo:', img)
achados = {}
for q in ['tree detection', 'tree crown', 'deepforest', 'object detection open vocabulary', 'yolo', 'grounding dino', 'count trees aerial']:
    try:
        js = api('/search?' + urllib.parse.urlencode({'query': q, 'limit': 10}))
        ms = js.get('models') or js.get('results') or []
        for m in ms:
            m = m.get('model', m); k = f"{m.get('owner')}/{m.get('name')}"
            achados.setdefault(k, m.get('run_count', 0))
    except Exception as e: print('busca falhou', q, type(e).__name__, getattr(e, 'code', ''))
for k, n in sorted(achados.items(), key=lambda x: -(x[1] or 0))[:30]: print(f'  {k}  runs={n}')
CAND = ['adirik/grounding-dino', 'idea-research/grounded-sam'] + [k for k in achados if any(w in k.lower() for w in ('tree', 'forest', 'crown'))][:4]
for k in dict.fromkeys(CAND):
    try:
        m = api('/models/' + k); v = m['latest_version']; sch = v['openapi_schema']['components']['schemas']['Input']['properties']
        print('\n==', k, 'versão', v['id'][:12], 'entradas:', list(sch))
        inp = {}
        for nm in ('image', 'input_image', 'img'):
            if nm in sch: inp[nm] = img; break
        if not inp: continue
        for nm, val in (('query', 'tree'), ('prompt', 'tree'), ('text_prompt', 'tree'), ('box_threshold', 0.25), ('text_threshold', 0.25)):
            if nm in sch: inp[nm] = val
        p = api('/predictions', {'version': v['id'], 'input': inp}); t0 = time.time()
        while p['status'] not in ('succeeded', 'failed', 'canceled') and time.time() - t0 < 300:
            time.sleep(4); p = api('/predictions/' + p['id'])
        out = p.get('output'); print('  status', p['status'], 'tempo', p.get('metrics', {}).get('predict_time'))
        s = json.dumps(out)[:600] if out is not None else p.get('error')
        print('  saída:', s)
        if isinstance(out, dict):
            for kk in ('detections', 'boxes', 'predictions', 'objects'):
                if kk in out: print('  objetos detectados:', len(out[kk]))
    except Exception as e: print('  falhou:', k, type(e).__name__, getattr(e, 'code', ''))
