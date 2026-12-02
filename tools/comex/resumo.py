"""Resumo das exportações brasileiras no ano (Comex Stat / MDIC, dados abertos): estados e produtos que mais exportam.

Consulta a API do Comex Stat (ano corrente e anterior), soma o valor FOB (US$) de janeiro até o
último mês publicado e grava um JSON pequeno: ranking por UF, por produto (grupos de SH4) e o total do Brasil,
com a variação sobre o mesmo período do ano anterior.
Uso: python resumo.py SAIDA.json [ANO]
"""
import csv, io, json, sys, urllib.request, datetime
UA = {'User-Agent': 'Mozilla/5.0 (GeoZion Monitor)'}
# grupos de produtos (posições SH4) com nome próprio; o resto entra pelo nome oficial da posição
GRUPOS = {
 'soja': ('Soja', 'Soybeans', ['1201']), 'petroleo': ('Petróleo bruto', 'Crude oil', ['2709']),
 'carnes': ('Carnes', 'Meat', ['0201', '0202', '0203', '0207', '0210', '1602']), 'minerio': ('Minério de ferro', 'Iron ore', ['2601']),
 'combust': ('Óleos combustíveis', 'Fuel oils', ['2710']), 'cafe': ('Café', 'Coffee', ['0901', '2101']),
 'celulose': ('Celulose', 'Wood pulp', ['4703']), 'farelo': ('Farelo de soja', 'Soybean meal', ['2304']),
 'acucar': ('Açúcar', 'Sugar', ['1701']), 'ouro': ('Ouro', 'Gold', ['7108']), 'cobre': ('Minério de cobre', 'Copper ore', ['2603']),
 'gusa': ('Ferro-gusa', 'Pig iron', ['7201']), 'milho': ('Milho', 'Corn', ['1005']), 'algodao': ('Algodão', 'Cotton', ['5201']),
 'suco': ('Suco de laranja', 'Orange juice', ['2009']), 'aeronaves': ('Aeronaves', 'Aircraft', ['8802']),
 'semiacabados': ('Semiacabados de ferro e aço', 'Semi-finished iron and steel', ['7207']), 'fumo': ('Fumo', 'Tobacco', ['2401']),
 'oleosoja': ('Óleo de soja', 'Soybean oil', ['1507']), 'automoveis': ('Automóveis', 'Passenger cars', ['8703']),
 'aluminio': ('Alumínio e alumina', 'Aluminium and alumina', ['2818', '7601']), 'ferroligas': ('Ferroligas', 'Ferroalloys', ['7202']),
 'madeira': ('Madeira', 'Wood', ['4407', '4412']), 'couros': ('Couros', 'Hides and leather', ['4104', '4107']),
}
SH4_GRUPO = {sh: g for g, (_, _, L) in GRUPOS.items() for sh in L}
NOME_UF = {'Acre':'AC','Alagoas':'AL','Amazonas':'AM','Amapá':'AP','Bahia':'BA','Ceará':'CE','Distrito Federal':'DF','Espírito Santo':'ES','Goiás':'GO','Maranhão':'MA','Minas Gerais':'MG','Mato Grosso do Sul':'MS','Mato Grosso':'MT','Pará':'PA','Paraíba':'PB','Pernambuco':'PE','Piauí':'PI','Paraná':'PR','Rio de Janeiro':'RJ','Rio Grande do Norte':'RN','Rondônia':'RO','Roraima':'RR','Rio Grande do Sul':'RS','Santa Catarina':'SC','Sergipe':'SE','São Paulo':'SP','Tocantins':'TO'}
UFS = set('AC AL AM AP BA CE DF ES GO MA MG MS MT PA PB PE PI PR RJ RN RO RR RS SC SE SP TO'.split())


API = 'https://api-comexstat.mdic.gov.br'


def api(caminho, corpo=None, lang='pt'):
    dados = json.dumps(corpo).encode() if corpo is not None else None
    url = f'{API}{caminho}' + (f'?language={lang}' if lang != 'pt' else '')
    req = urllib.request.Request(url, data=dados, headers={**UA, 'Content-Type': 'application/json', 'Accept': 'application/json'}, method='POST' if dados else 'GET')
    for i in range(4):
        try:
            with urllib.request.urlopen(req, timeout=300) as r: return json.loads(r.read().decode('utf-8'))
        except Exception as e:
            print('  tentativa', i + 1, 'falhou:', e, flush=True)
    raise SystemExit('Comex Stat sem resposta: ' + caminho)


def consulta(det, de, ate, lang='pt', filtros=None, metricas=('metricFOB',)):
    dets = det if isinstance(det, list) else [det]
    j = api('/general', {'flow': 'export', 'monthDetail': False, 'period': {'from': de, 'to': ate}, 'filters': filtros or [], 'details': dets, 'metrics': list(metricas)}, lang)
    L = (j.get('data') or {}).get('list') or []
    if L: print('  exemplo', det, L[0], flush=True)
    return L


def campo(row, *nomes):
    for n in nomes:
        if n in row and row[n] not in (None, ''): return row[n]
    return None


def main():
    saida = sys.argv[1]
    up = api('/general/dates/updated')['data']
    ano = int(sys.argv[2]) if len(sys.argv) > 2 and sys.argv[2] else int(up['year'])
    ate = int(up['monthNumber']) if ano == int(up['year']) else 12
    per = lambda a: (f'{a}-01', f'{a}-{ate:02d}')
    uf, uf0, sh, sh0, nm_en = {}, {}, {}, {}, {}
    nm_pt = {}
    for D, a in ((uf, ano), (uf0, ano - 1)):
        for r in consulta('state', *per(a)):
            sig = campo(r, 'stateCode', 'state_code', 'uf', 'siglaUf')
            nome = campo(r, 'state', 'stateName')
            k = sig if sig in UFS else NOME_UF.get(nome)
            if k: D[k] = D.get(k, 0) + float(campo(r, 'metricFOB') or 0)
    for D, a, lang in ((sh, ano, 'pt'), (sh0, ano - 1, 'pt'), (None, ano, 'en')):
        for r in consulta('heading', *per(a), lang):
            c = str(campo(r, 'headingCode', 'sh4Code', 'coSh4', 'sh4') or '').zfill(4)[:4]
            n = campo(r, 'heading', 'sh4Description', 'noSh4', 'sh4Name')
            if D is None: nm_en[c] = n; continue
            nm_pt.setdefault(c, n); D[c] = D.get(c, 0) + float(campo(r, 'metricFOB') or 0)
    tot, tot0 = sum(sh.values()), sum(sh0.values())
    prod, prod0 = {}, {}
    for d, Dd in ((sh, prod), (sh0, prod0)):
        for s4, v in d.items():
            k = SH4_GRUPO.get(s4, 'sh' + s4); Dd[k] = Dd.get(k, 0) + v
    def rot(k):
        if k in GRUPOS: return GRUPOS[k][:2]
        c = k[2:]; return ((nm_pt.get(c) or c)[:70], (nm_en.get(c) or nm_pt.get(c) or c)[:70])
    P = sorted(prod.items(), key=lambda x: -x[1])[:20]
    out = {'ano': ano, 'ate': ate, 'fonte': 'Comex Stat / MDIC', 'atualizado_mdic': up.get('updated'), 'total': round(tot), 'total_ant': round(tot0),
           'uf': [[u, round(v), round(uf0.get(u, 0))] for u, v in sorted(uf.items(), key=lambda x: -x[1])],
           'prod': [[k, *rot(k), round(v), round(prod0.get(k, 0)), GRUPOS[k][2] if k in GRUPOS else [k[2:]]] for k, v in P],
           'gerado': datetime.datetime.utcnow().strftime('%Y-%m-%dT%H:%MZ')}
    # complexo soja por estado: grão (1201), farelo (2304) e óleo (1507), em US$ e toneladas
    cs = {}
    for r in consulta(['state', 'heading'], *per(ano), filtros=[{'filter': 'heading', 'values': ['1201', '2304', '1507']}], metricas=('metricFOB', 'metricKG')):
        sig = NOME_UF.get(campo(r, 'state', 'stateName')); c = str(campo(r, 'headingCode') or '')
        if not sig or c not in ('1201', '2304', '1507'): continue
        d = cs.setdefault(sig, {}); d[c] = [round(float(campo(r, 'metricFOB') or 0)), round(float(campo(r, 'metricKG') or 0) / 1000)]
    out['soja_uf'] = cs
    if len(out['uf']) < 20 or tot <= 0: raise SystemExit('resposta incompleta do Comex Stat')
    json.dump(out, open(saida, 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
    print(f'{ano} jan–{ate:02d}: US$ {tot/1e9:.1f} bi ({len(uf)} UFs) · top: ' + ', '.join(f'{p[1]} {p[3]/1e9:.1f}' for p in out['prod'][:8]))
    print('UFs: ' + ', '.join(f'{u} {v/1e9:.1f}' for u, v, _ in out['uf'][:8]))


if __name__ == '__main__':
    main()
