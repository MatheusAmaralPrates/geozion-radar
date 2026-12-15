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

# ---------------------------------------------------------------- 3. Comex Stat: NCM das frutas e produtos, exportações 2019+
BD = 'https://balanca.economia.gov.br/balanca/bd'
txt = get(f'{BD}/tabelas/NCM.csv', 300, raw=True)
ncms = {}
if txt:
    for r in csv.DictReader(io.StringIO(txt.decode('latin-1')), delimiter=';'):
        nome = r.get('NO_NCM_POR', ''); ks = acha(nome)
        if ks: ncms[r['CO_NCM']] = {'ncm': r['CO_NCM'], 'nome': nome, 'frutas': ks}
    for v in ncms.values(): print(f"NCM {v['ncm']}: {v['nome'][:110]} → {','.join(v['frutas'])}", flush=True)
catalogo['ncm'] = list(ncms.values())
pais = {}
p = get(f'{BD}/tabelas/PAIS.csv', 120, raw=True)
if p:
    for r in csv.DictReader(io.StringIO(p.decode('latin-1')), delimiter=';'): pais[r['CO_PAIS']] = [r.get('NO_PAIS'), r.get('NO_PAIS_ING'), r.get('CO_PAIS_ISOA3')]
agg = {}
for ano in range(2019, 2027):
    url = f'{BD}/comexstat-bd/ncm/EXP_{ano}.csv'
    try:
        r = urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=600)
    except Exception as e:
        print(f'Comex {ano}: indisponível ({type(e).__name__})', flush=True); continue
    n = 0
    for linha in io.TextIOWrapper(r, encoding='latin-1'):
        c = linha.rstrip('\n').replace('"', '').split(';')
        if len(c) < 11 or c[2] not in ncms: continue
        # CO_ANO;CO_MES;CO_NCM;CO_UNID;CO_PAIS;SG_UF_NCM;CO_VIA;CO_URF;QT_ESTAT;KG_LIQUIDO;VL_FOB
        k = (c[0], c[1], c[2], c[4], c[5]); a = agg.setdefault(k, [0, 0]); a[0] += float(c[9] or 0); a[1] += float(c[10] or 0); n += 1
    print(f'Comex {ano}: {n} linhas das frutas', flush=True)
json.dump({'pais': pais, 'ncm': ncms, 'linhas': [[*k, round(v[0]), round(v[1])] for k, v in sorted(agg.items())],
           'colunas': ['ano', 'mes', 'ncm', 'pais', 'uf', 'kg', 'fob_usd']}, open(f'{OUT}/comex_exp.json', 'w', encoding='utf-8'), ensure_ascii=False)
json.dump(catalogo, open(f'{OUT}/catalogo_{PARTE}.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
print('resumo:', json.dumps({'ibge': len(catalogo['ibge']), 'pia': len(catalogo['pia']), 'ncm': len(ncms), 'comex_linhas': len(agg)}), flush=True)
