"""Procura amora e framboesa nas tabelas do Censo Agropecuário 2017 (IBGE/SIDRA) e baixa os valores por UF e município.
Grava censo2017/frutas_vermelhas.json. O log mostra só tabelas, categorias e contagens (dados públicos)."""
import json, os, re, sys, unicodedata, urllib.request, time
UA = {'User-Agent': 'GeoZion-radar/1.0'}
def get(url, t=120):
    for k in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=t) as r: return json.loads(r.read())
        except Exception as e:
            print('  tentativa', k + 1, 'falhou:', type(e).__name__, url[:110], flush=True); time.sleep(5)
    return None
low = lambda s: unicodedata.normalize('NFKD', s or '').encode('ascii', 'ignore').decode().lower()
ALVO = re.compile(r'\b(amora|framboesa|mirtilo|amora-preta)\b')
achados = []
for t in list(range(6947, 6975)):
    m = get(f'https://servicodados.ibge.gov.br/api/v3/agregados/{t}/metadados')
    if not m: continue
    nome = m.get('nome', '')
    for c in m.get('classificacoes', []):
        for cat in c.get('categorias', []):
            if ALVO.search(low(cat.get('nome'))):
                achados.append({'tabela': t, 'tabela_nome': nome, 'classif': c['id'], 'classif_nome': c['nome'], 'cat': cat['id'], 'cat_nome': cat['nome'],
                                'variaveis': [[v['id'], v['nome'], v.get('unidade')] for v in m.get('variaveis', [])],
                                'niveis': m.get('nivelTerritorial', {})})
print('tabelas com as frutas:', len(achados), flush=True)
for a in achados: print(f"  {a['tabela']} · {a['classif_nome']} = {a['cat_nome']} · {len(a['variaveis'])} variáveis · níveis {a['niveis'].get('Administrativo')}", flush=True)
out = {'gerado': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), 'achados': achados, 'valores': {}}
for a in achados:
    vs = '|'.join(str(v[0]) for v in a['variaveis'])
    for nivel in ('N1', 'N3', 'N6'):
        if nivel not in (a['niveis'].get('Administrativo') or []): continue
        url = f"https://servicodados.ibge.gov.br/api/v3/agregados/{a['tabela']}/periodos/2017/variaveis/{vs}?localidades={nivel}[all]&classificacao={a['classif']}[{a['cat']}]"
        d = get(url, 300)
        if d is None: print('  sem resposta', a['tabela'], nivel, flush=True); continue
        k = f"{a['tabela']}|{a['cat']}|{nivel}"; out['valores'][k] = d
        n = sum(1 for v in d for r in v.get('resultados', []) for s in r.get('series', []) if (s.get('serie', {}).get('2017') or '-') not in ('-', '...', 'X', '0'))
        print(f"  {a['tabela']} {a['cat_nome']} {nivel}: {n} valores preenchidos", flush=True)
os.makedirs('censo2017', exist_ok=True)
json.dump(out, open('censo2017/frutas_vermelhas.json', 'w', encoding='utf-8'), ensure_ascii=False)
print('ok', os.path.getsize('censo2017/frutas_vermelhas.json'), 'bytes', flush=True)
