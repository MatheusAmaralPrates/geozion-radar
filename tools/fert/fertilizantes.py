"""Fertilizantes: importações do Brasil (Comex Stat / MDIC, dados abertos), capítulo 31 do SH.

Grava site/sidra/fertilizantes.json com:
  - série mensal desde 2019 por grupo (nitrogenados, fosfatados, potássicos, NPK/mistos e orgânicos) em toneladas e US$;
  - principais produtos (ureia, cloreto de potássio, MAP, DAP, sulfato de amônio, superfosfatos, nitrato de amônio, NPK)
    com toneladas e preço médio FOB (US$/t) por mês;
  - ranking de países de origem, estados importadores e portos (URF de despacho) nos últimos 12 meses e nos 12 anteriores.
Uso: python tools/fertilizantes.py site/sidra/fertilizantes.json
"""
import json, sys, datetime, urllib.request

UA = {'User-Agent': 'Mozilla/5.0 (GeoZion Monitor)'}
API = 'https://api-comexstat.mdic.gov.br'
CAP = ['3101', '3102', '3103', '3104', '3105']
GRUPO_SH4 = {'3101': 'organicos', '3102': 'nitrogenados', '3103': 'fosfatados', '3104': 'potassicos', '3105': 'mistos'}
# produtos pelo início do código NCM (8 dígitos)
PRODUTOS = {
    'ureia': ('Ureia', 'Urea', ['310210']), 'kcl': ('Cloreto de potássio', 'Potassium chloride', ['310420']),
    'map': ('MAP (fosfato monoamônico)', 'MAP (monoammonium phosphate)', ['310540']),
    'dap': ('DAP (fosfato diamônico)', 'DAP (diammonium phosphate)', ['310530']),
    'sulfato_amonio': ('Sulfato de amônio', 'Ammonium sulphate', ['310221']),
    'nitrato_amonio': ('Nitrato de amônio', 'Ammonium nitrate', ['310230']),
    'superfosfatos': ('Superfosfatos', 'Superphosphates', ['310311', '310319']),
    'npk': ('NPK (adubos com N, P e K)', 'NPK fertilizers', ['310520']),
}
NOME_UF = {'Acre':'AC','Alagoas':'AL','Amazonas':'AM','Amapá':'AP','Bahia':'BA','Ceará':'CE','Distrito Federal':'DF','Espírito Santo':'ES','Goiás':'GO','Maranhão':'MA','Minas Gerais':'MG','Mato Grosso do Sul':'MS','Mato Grosso':'MT','Pará':'PA','Paraíba':'PB','Pernambuco':'PE','Piauí':'PI','Paraná':'PR','Rio de Janeiro':'RJ','Rio Grande do Norte':'RN','Rondônia':'RO','Roraima':'RR','Rio Grande do Sul':'RS','Santa Catarina':'SC','Sergipe':'SE','São Paulo':'SP','Tocantins':'TO'}


def api(caminho, corpo=None, lang='pt'):
    dados = json.dumps(corpo).encode() if corpo is not None else None
    url = f'{API}{caminho}' + (f'?language={lang}' if lang != 'pt' else '')
    req = urllib.request.Request(url, data=dados, headers={**UA, 'Content-Type': 'application/json', 'Accept': 'application/json'}, method='POST' if dados else 'GET')
    for i in range(4):
        try:
            with urllib.request.urlopen(req, timeout=300) as r: return json.loads(r.read().decode('utf-8'))
        except Exception as e:
            print('  tentativa', i + 1, 'falhou:', str(e)[:150], flush=True)
    raise SystemExit('Comex Stat sem resposta: ' + caminho)


def consulta(det, de, ate, mensal=False, lang='pt', filtros=None):
    dets = det if isinstance(det, list) else [det]
    j = api('/general', {'flow': 'import', 'monthDetail': mensal, 'period': {'from': de, 'to': ate},
                         'filters': filtros or [{'filter': 'heading', 'values': CAP}], 'details': dets, 'metrics': ['metricFOB', 'metricKG']}, lang)
    L = (j.get('data') or {}).get('list') or []
    print(f'  {dets} {de}..{ate}: {len(L)} linhas', (L[0] if L else ''), flush=True)
    return L


def campo(r, *nomes):
    for n in nomes:
        if n in r and r[n] not in (None, ''): return r[n]
    return None


num = lambda v: float(v or 0)


def main():
    saida = sys.argv[1]
    up = api('/general/dates/updated')['data']; ano, mes = int(up['year']), int(up['monthNumber'])
    fim = datetime.date(ano, mes, 1)
    menos = lambda d, n: datetime.date(d.year + (d.month - n - 1) // 12, (d.month - n - 1) % 12 + 1, 1)
    f = lambda d: d.strftime('%Y-%m')
    j0, j1 = menos(fim, 11), fim                      # últimos 12 meses publicados
    p0, p1 = menos(fim, 23), menos(fim, 12)           # 12 meses anteriores
    out = {'fonte': 'Comex Stat (MDIC), importações, capítulo 31 do SH', 'atualizado': f(fim), 'janela': [f(j0), f(j1)], 'anterior': [f(p0), f(p1)]}

    # série mensal por NCM desde 2019 (ano a ano para não estourar a consulta)
    serie, prod = {}, {k: {} for k in PRODUTOS}
    nomes_ncm = {}
    for a in range(2019, ano + 1):
        ate = f(fim) if a == ano else f'{a}-12'
        for r in consulta('ncm', f'{a}-01', ate, mensal=True):
            cod = str(campo(r, 'coNcm', 'ncm', 'noNcm_cod') or '')[:8]
            m = f"{campo(r, 'year', 'coAno')}-{int(campo(r, 'monthNumber', 'coMes')):02d}"
            t, usd = num(campo(r, 'metricKG')) / 1000, num(campo(r, 'metricFOB'))
            g = GRUPO_SH4.get(cod[:4])
            if not g: continue
            s = serie.setdefault(m, {}); x = s.setdefault(g, [0, 0]); x[0] += t; x[1] += usd
            for k, (_, _, pre) in PRODUTOS.items():
                if any(cod.startswith(p) for p in pre):
                    y = prod[k].setdefault(m, [0, 0]); y[0] += t; y[1] += usd
            nomes_ncm[cod] = campo(r, 'ncm', 'noNcm', 'noNcmpt')
    out['grupos'] = {'organicos': ['Orgânicos', 'Organic'], 'nitrogenados': ['Nitrogenados', 'Nitrogen'], 'fosfatados': ['Fosfatados', 'Phosphate'],
                     'potassicos': ['Potássicos', 'Potash'], 'mistos': ['Mistos (NPK, MAP, DAP)', 'Compound (NPK, MAP, DAP)']}
    out['serie'] = {m: {g: [round(v[0]), round(v[1])] for g, v in s.items()} for m, s in sorted(serie.items())}
    out['produtos'] = {k: {'nome': [PRODUTOS[k][0], PRODUTOS[k][1]], 'mensal': {m: [round(v[0]), round(v[1])] for m, v in sorted(d.items())}} for k, d in prod.items()}

    def ranking(det, chave, rotulo):
        res = {}
        # o Comex Stat não aceita período que atravessa o ano: consulta ano a ano, mês a mês, e filtra a janela
        linhas = []
        for a_ in range(p0.year, j1.year + 1):
            linhas += consulta(det, f'{a_}-01', f(j1) if a_ == j1.year else f'{a_}-12', mensal=True)
        for r in linhas:
            m = datetime.date(int(campo(r, 'year', 'coAno')), int(campo(r, 'monthNumber', 'coMes')), 1)
            nome = 'atual' if j0 <= m <= j1 else 'anterior' if p0 <= m <= p1 else None
            if nome:
                k = rotulo(r)
                if not k: continue
                x = res.setdefault(k, {'atual': [0, 0], 'anterior': [0, 0]})[nome]
                x[0] += num(campo(r, 'metricKG')) / 1000; x[1] += num(campo(r, 'metricFOB'))
        L = [{'nome': k, 't': round(v['atual'][0]), 'usd': round(v['atual'][1]), 't_ant': round(v['anterior'][0])} for k, v in res.items()]
        return sorted(L, key=lambda x: -x['t'])
    out['paises'] = ranking('country', 'pais', lambda r: campo(r, 'country', 'noPaispt', 'noPais'))[:25]
    try:   # nomes em inglês dos países: mesma consulta em inglês, casada pelo código do país
        en = {}
        pt = {campo(r, 'coPais', 'coCountry'): campo(r, 'country') for r in consulta('country', f'{j1.year}-01', f(j1))}
        for r in consulta('country', f'{j1.year}-01', f(j1), lang='en'):
            c = campo(r, 'coPais', 'coCountry')
            if c in pt: en[pt[c]] = campo(r, 'country')
        out['paises_en'] = en
    except SystemExit: pass
    out['estados'] = [x for x in ranking('state', 'uf', lambda r: NOME_UF.get(campo(r, 'state', 'noUf')) or campo(r, 'state'))][:27]
    try:
        out['portos'] = ranking('urf', 'urf', lambda r: campo(r, 'urf', 'noUrf'))[:15]
    except SystemExit:
        out['portos'] = []
    json.dump(out, open(saida, 'w'), ensure_ascii=False, separators=(',', ':'))
    tot = sum(x['t'] for x in out['paises'])
    print('gravado', saida, 'meses', len(out['serie']), 'países', len(out['paises']), f'{tot/1e6:.1f} Mt em 12 meses')


if __name__ == '__main__':
    main()
