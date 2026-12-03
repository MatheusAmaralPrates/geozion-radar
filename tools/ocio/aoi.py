"""Monta a área do piloto a partir da malha municipal do IBGE: GeoJSON dos municípios e bbox."""
import json, sys, urllib.request, unicodedata
nomes = sys.argv[1].split(','); uf = sys.argv[2]; saida = sys.argv[3]
sem = lambda s: unicodedata.normalize('NFKD', s).encode('ascii', 'ignore').decode().lower()
mun = json.load(urllib.request.urlopen(f'https://servicodados.ibge.gov.br/api/v1/localidades/estados/{uf}/municipios', timeout=60))
cod = {sem(m['nome']): str(m['id']) for m in mun}
feats = []
for n in nomes:
    c = cod[sem(n)]
    g = json.load(urllib.request.urlopen(f'https://servicodados.ibge.gov.br/api/v3/malhas/municipios/{c}?formato=application/vnd.geo%2Bjson&qualidade=intermediaria', timeout=60))
    f = g['features'][0]; f['properties'] = {'cod': c, 'nome': n}; feats.append(f)
xs, ys = [], []
def walk(c):
    if isinstance(c[0], (int, float)): xs.append(c[0]); ys.append(c[1])
    else: [walk(x) for x in c]
[walk(f['geometry']['coordinates']) for f in feats]
json.dump({'bbox': [min(xs), min(ys), max(xs), max(ys)], 'municipios': {'type': 'FeatureCollection', 'features': feats}}, open(saida, 'w'))
print('aoi', [f['properties'] for f in feats], [round(v, 3) for v in (min(xs), min(ys), max(xs), max(ys))])
