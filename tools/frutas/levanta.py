"""Levantamento das frutas brasileiras para o Monitor (grupo "Frutas do Brasil").

1. IBGE (servicodados v3): procura as frutas nas categorias da PAM (1613), da PEVS (289), do Censo Agropecuário 2017
   (tabelas 6947–6975) e da PIA-Produto (produtos industriais: polpa, suco, xarope, energético, chocolate…) e baixa
   os valores por Brasil, UF e município (PIA: só Brasil).
2. Comex Stat (arquivos completos do MDIC): acha os NCM de cada fruta e produto pela descrição e soma as exportações
   por ano, mês, NCM, país de destino e UF de origem (2019 em diante).
Grava em frutas_br/ (vai para a branch dados-brutos). Tudo é dado público; o log mostra só o que achou e contagens.
"""
import csv, gzip, io, json, os, re, sys, time, unicodedata, urllib.request, urllib.parse
UA = {'User-Agent': 'GeoZion-radar/1.0 (+https://geozion.com.br)'}
OUT = 'frutas_br'; os.makedirs(OUT, exist_ok=True)
PARTE = (sys.argv[sys.argv.index('--parte') + 1] if '--parte' in sys.argv else 'tudo')   # ibge | censo | comex | tudo
faz = lambda p: PARTE in (p, 'tudo')
low = lambda s: unicodedata.normalize('NFKD', s or '').encode('ascii', 'ignore').decode().lower()
FRUTAS = {   # chave do Monitor → expressão (texto sem acento, minúsculo)
    'acai': r'\bacai', 'cacau': r'\bcacau', 'cupuacu': r'cupuacu|cupulate', 'goiaba': r'goiaba', 'mangaba': r'mangaba',
    'jabuticaba': r'jabuticaba', 'pitanga': r'pitanga', 'caja': r'\bcaja\b|tapereba', 'camucamu': r'camu', 'bacuri': r'bacuri',
    'umbu': r'\bumbu', 'castanha': r'castanha.do.(para|brasil)|castanha-do-brasil', 'guarana': r'guarana', 'piquia': r'piquia',
    'biriba': r'biriba', 'uvai': r'uvaia|uvai\b', 'jurubeba': r'jurubeba', 'jenipapo': r'jenipapo', 'caju': r'\bcaju|cajuina',
}
PRODUTOS = r'polpa|suco|nectar|refresco|xarope|energetic|chocolate|cacau em po|manteiga de cacau|guarana|acai|cupuacu|refrigerante|bebida'
def acha(nome):
    n = low(nome); return [k for k, rx in FRUTAS.items() if re.search(rx, n)]
def get(url, t=180, raw=False):
    for k in range(4):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=t) as r:
                b = r.read(); return b if raw else json.loads(b)
        except Exception as e:
            print(f'   tentativa {k + 1} falhou ({type(e).__name__}): {url[:100]}', flush=True); time.sleep(8 * (k + 1))
    return None
API = 'https://servicodados.ibge.gov.br/api/v3/agregados'
catalogo = {'gerado': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), 'ibge': [], 'pia': [], 'ncm': []}

def metadados(t):
    m = get(f'{API}/{t}/metadados', 120)
    if not m: print(f'   tabela {t}: sem metadados', flush=True)
    return m
def baixa_valores(t, var, classif, cat, periodos, niveis, nome, arquivo=None):
    out = {}
    if arquivo and os.path.exists(f'{OUT}/{arquivo}'):
        try: out = json.load(open(f'{OUT}/{arquivo}', encoding='utf-8'))
        except Exception: out = {}
    for nv in niveis:
        if out.get(nv): continue   # já baixado numa rodada anterior
        if nv == 'N6' and '-' in periodos:   # município com vários anos não responde: um ano por vez
            a, b = map(int, periodos.split('-')); partes = {}
            for ano in range(a, b + 1):
                d = get(f'{API}/{t}/periodos/{ano}/variaveis/{var}?localidades=N6[all]&classificacao={classif}[{cat}]', 400)
                if d is not None: partes[str(ano)] = d
            print(f'   {nome} · tabela {t} · N6: {len(partes)} de {b - a + 1} anos', flush=True)
            if partes: out['N6_por_ano'] = partes; out['N6'] = True
            continue
        url = f'{API}/{t}/periodos/{periodos}/variaveis/{var}?localidades={nv}[all]&classificacao={classif}[{cat}]'
        d = get(url, 400)
        if d is None: print(f'   {nome} {nv}: sem resposta', flush=True); continue
        n = sum(1 for v in d for r in v.get('resultados', []) for s in r.get('series', []) for x in s.get('serie', {}).values() if x not in ('-', '...', 'X', '0', None))
        print(f'   {nome} · tabela {t} · {nv}: {n} valores', flush=True); out[nv] = d
    return out

# ---------------------------------------------------------------- 1. IBGE: PAM, PEVS e Censo 2017
TABS = ([(1613, '2015-2025', ['N1', 'N3', 'N6'], 'PAM'), (289, '2015-2025', ['N1', 'N3', 'N6'], 'PEVS')] if faz('ibge') else []) + \
       ([(t, '2017', ['N1', 'N3', 'N6'], 'Censo 2017') for t in range(6947, 6976)] if faz('censo') else [])
for t, per, niv, fonte in TABS:
    m = metadados(t)
    if not m: continue
    adm = (m.get('nivelTerritorial') or {}).get('Administrativo') or []
    for c in m.get('classificacoes', []):
        for cat in c.get('categorias', []):
            ks = acha(cat.get('nome'))
            if not ks: continue
            reg = {'fonte': fonte, 'tabela': t, 'tabela_nome': m.get('nome'), 'classif': c['id'], 'cat': cat['id'], 'cat_nome': cat['nome'], 'frutas': ks,
                   'variaveis': [[v['id'], v['nome'], v.get('unidade')] for v in m.get('variaveis', [])]}
            print(f"{fonte} {t}: {cat['nome']} → {','.join(ks)}", flush=True)
            vs = '|'.join(str(v['id']) for v in m.get('variaveis', [])[:8])
            reg['arquivo'] = f"ibge_{t}_{cat['id']}.json"
            v = baixa_valores(t, vs, c['id'], cat['id'], per, [n for n in niv if n in adm], cat['nome'], reg['arquivo'])
            json.dump(v, open(f"{OUT}/{reg['arquivo']}", 'w', encoding='utf-8'), ensure_ascii=False)
            catalogo['ibge'].append(reg)

# ---------------------------------------------------------------- 2. IBGE: PIA-Produto (produção industrial por produto)
todas = (get(API, 300) or []) if faz('censo') else []
pia = [a for g in todas for a in g.get('agregados', []) if re.search(r'pia.produto|produtos? industria|prodlist', low(g.get('nome', '') + ' ' + a.get('nome', '')))]
print('PIA-Produto: tabelas candidatas', len(pia), flush=True)
for a in pia[:12]:
    m = metadados(a['id'])
    if not m: continue
    per = '|'.join(str(p['id']) for p in get(f"{API}/{a['id']}/periodos", 120) or [])[-200:] or 'all'
    for c in m.get('classificacoes', []):
        for cat in c.get('categorias', []):
            nm = low(cat.get('nome'))
            if not (re.search(PRODUTOS, nm) and (acha(nm) or re.search(r'polpa|suco|xarope|energetic|chocolate|refrigerante', nm))): continue
            reg = {'fonte': 'PIA-Produto', 'tabela': a['id'], 'tabela_nome': m.get('nome'), 'classif': c['id'], 'cat': cat['id'], 'cat_nome': cat['nome'], 'frutas': acha(nm),
                   'variaveis': [[v['id'], v['nome'], v.get('unidade')] for v in m.get('variaveis', [])]}
            print(f"PIA {a['id']}: {cat['nome']}", flush=True)
            vs = '|'.join(str(v['id']) for v in m.get('variaveis', [])[:6]); reg['arquivo'] = f"pia_{a['id']}_{cat['id']}.json"
            json.dump(baixa_valores(a['id'], vs, c['id'], cat['id'], 'all', ['N1'], cat['nome'], reg['arquivo']), open(f"{OUT}/{reg['arquivo']}", 'w', encoding='utf-8'), ensure_ascii=False)
            catalogo['pia'].append(reg)
json.dump(catalogo, open(f'{OUT}/catalogo_{PARTE}.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
if not faz('comex'): print('resumo:', json.dumps({'parte': PARTE, 'ibge': len(catalogo['ibge']), 'pia': len(catalogo['pia'])}), flush=True); sys.exit(0)

# ---------------------------------------------------------------- 3. Comex Stat (API do MDIC, a mesma dos alertas de cotas)
CAPS = ['0801', '0804', '0810', '0811', '0812', '0813', '1302', '1801', '1802', '1803', '1804', '1805', '1806', '2007', '2008', '2009', '2101', '2106', '2202']
# NCM genéricos que carregam produtos das frutas sem nome próprio (polpa de açaí em "outras frutas congeladas" etc.)
GENERICOS = r'outras frutas.*congeladas|outros sucos|outras preparacoes.*bebidas|bebidas energeticas|refrigerantes|outras bebidas nao alcoolicas|xarope'
def comex(corpo):
    r = urllib.request.Request('https://api-comexstat.mdic.gov.br/general', data=json.dumps(corpo).encode(), headers={**UA, 'Content-Type': 'application/json'})
    for k in range(4):
        try:
            with urllib.request.urlopen(r, timeout=300) as x: return json.loads(x.read())['data']['list']
        except Exception as e: print(f'   comex tentativa {k + 1} ({type(e).__name__})', flush=True); time.sleep(10 * (k + 1))
    return None
def campo(row, *nomes):
    for n in nomes:
        if n in row: return row[n]
    return None
ncms = {}
L = comex({'flow': 'export', 'monthDetail': False, 'period': {'from': '2023-01', 'to': '2025-12'}, 'filters': [{'filter': 'heading', 'values': CAPS}],
           'details': ['ncm'], 'metrics': ['metricFOB', 'metricKG']}) or []
if L: print('Comex: campos', sorted(L[0].keys()), flush=True)
for r in L:
    cod = str(campo(r, 'coNcm', 'ncmCode', 'ncm_code') or ''); nome = str(campo(r, 'ncm', 'noNcmpt', 'ncmDescription', 'description') or '')
    if not re.fullmatch(r'\d{8}', cod): cod, nome = (nome, cod) if re.fullmatch(r'\d{8}', nome) else (cod, nome)
    ks = acha(nome); gen = bool(re.search(GENERICOS, low(nome)))
    if ks or gen: ncms[cod] = {'ncm': cod, 'nome': nome, 'frutas': ks, 'generico': gen and not ks}
for v in ncms.values(): print(f"NCM {v['ncm']}: {v['nome'][:110]} → {','.join(v['frutas']) or 'genérico'}", flush=True)
catalogo['ncm'] = list(ncms.values())
linhas = []
up = None
try: up = json.loads(urllib.request.urlopen(urllib.request.Request('https://api-comexstat.mdic.gov.br/general/dates/updated', headers=UA), timeout=60).read())['data']
except Exception: pass
ult = f"{up['year']}-{int(up['monthNumber']):02d}" if up else '2026-10'
for ano in range(2019, int(ult[:4]) + 1):
    if not ncms: break
    ate = ult if ano == int(ult[:4]) else f'{ano}-12'
    L = comex({'flow': 'export', 'monthDetail': True, 'period': {'from': f'{ano}-01', 'to': ate}, 'filters': [{'filter': 'ncm', 'values': list(ncms)}],
               'details': ['ncm', 'country', 'state'], 'metrics': ['metricFOB', 'metricKG']})
    if L is None: print(f'Comex {ano}: sem resposta', flush=True); continue
    for r in L:
        cod = str(campo(r, 'coNcm', 'ncmCode') or campo(r, 'ncm')); cod = cod if re.fullmatch(r'\d{8}', cod) else str(campo(r, 'ncm'))
        linhas.append([str(campo(r, 'year', 'coAno')), int(campo(r, 'monthNumber', 'coMes') or 0), cod, campo(r, 'country', 'noPaispt') or '', campo(r, 'state', 'noUf', 'sgUf') or '',
                       round(float(r.get('metricKG') or 0)), round(float(r.get('metricFOB') or 0))])
    print(f'Comex {ano}: {len(L)} linhas', flush=True)
json.dump({'atualizado': ult, 'ncm': ncms, 'linhas': linhas, 'colunas': ['ano', 'mes', 'ncm', 'pais', 'uf', 'kg', 'fob_usd']},
          open(f'{OUT}/comex_exp.json', 'w', encoding='utf-8'), ensure_ascii=False)
json.dump(catalogo, open(f'{OUT}/catalogo_{PARTE}.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
print('resumo:', json.dumps({'ncm': len(ncms), 'comex_linhas': len(linhas), 'ate': ult}), flush=True)
