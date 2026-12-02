"""Resumo das exportações brasileiras no ano (Comex Stat / MDIC, dados abertos): estados e produtos que mais exportam.

Lê as bases anuais EXP_AAAA.csv (por NCM) do ano corrente e do anterior, soma o valor FOB (US$) de janeiro até o
último mês publicado e grava um JSON pequeno: ranking por UF, por produto (grupos de SH4) e o total do Brasil,
com a variação sobre o mesmo período do ano anterior.
Uso: python resumo.py SAIDA.json [ANO]
"""
import csv, io, json, sys, urllib.request, datetime
BASE = 'https://balanca.economia.gov.br/balanca/bd'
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
UFS = set('AC AL AM AP BA CE DF ES GO MA MG MS MT PA PB PE PI PR RJ RN RO RR RS SC SE SP TO'.split())


def abrir(url):
    return urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=600)


def soma(ano, ate):
    uf, sh, tot, meses = {}, {}, 0.0, set()
    with abrir(f'{BASE}/comexstat-bd/ncm/EXP_{ano}.csv') as r:
        rd = csv.reader(io.TextIOWrapper(r, encoding='latin-1'), delimiter=';')
        cab = [c.strip('"').upper() for c in next(rd)]
        iM, iN, iU, iV = cab.index('CO_MES'), cab.index('CO_NCM'), cab.index('SG_UF_NCM'), cab.index('VL_FOB')
        for row in rd:
            m = int(row[iM]); meses.add(m)
            if ate and m > ate: continue
            v = float(row[iV] or 0); tot += v
            u = row[iU].strip('"')
            if u in UFS: uf[u] = uf.get(u, 0) + v
            s4 = row[iN].strip('"').zfill(8)[:4]
            sh[s4] = sh.get(s4, 0) + v
    return uf, sh, tot, max(meses) if meses else 0


def nomes_sh4():
    out = {}
    with abrir(f'{BASE}/tabelas/NCM_SH.csv') as r:
        rd = csv.reader(io.TextIOWrapper(r, encoding='latin-1'), delimiter=';')
        cab = [c.strip('"').upper() for c in next(rd)]
        i4, ip, ie = cab.index('CO_SH4'), cab.index('NO_SH4_POR'), cab.index('NO_SH4_ING')
        for row in rd: out[row[i4].strip('"').zfill(4)] = (row[ip].strip('"'), row[ie].strip('"'))
    return out


def main():
    saida = sys.argv[1]
    ano = int(sys.argv[2]) if len(sys.argv) > 2 and sys.argv[2] else datetime.date.today().year
    uf, sh, tot, ate = soma(ano, None)
    if not ate: raise SystemExit('sem dados de ' + str(ano))
    uf0, sh0, tot0, _ = soma(ano - 1, ate)
    nm = nomes_sh4()
    prod, prod0 = {}, {}
    for d, D in ((sh, prod), (sh0, prod0)):
        for s4, v in d.items():
            k = SH4_GRUPO.get(s4, 'sh' + s4); D[k] = D.get(k, 0) + v
    def rot(k):
        if k in GRUPOS: return GRUPOS[k][:2]
        pt, en = nm.get(k[2:], (k[2:], k[2:])); return (pt[:60], en[:60])
    P = sorted(prod.items(), key=lambda x: -x[1])[:20]
    out = {'ano': ano, 'ate': ate, 'fonte': 'Comex Stat / MDIC', 'total': round(tot), 'total_ant': round(tot0),
           'uf': [[u, round(v), round(uf0.get(u, 0))] for u, v in sorted(uf.items(), key=lambda x: -x[1])],
           'prod': [[k, *rot(k), round(v), round(prod0.get(k, 0)), GRUPOS[k][2] if k in GRUPOS else [k[2:]]] for k, v in P],
           'gerado': datetime.datetime.utcnow().strftime('%Y-%m-%dT%H:%MZ')}
    json.dump(out, open(saida, 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
    print(f'{ano} jan–{ate:02d}: US$ {tot/1e9:.1f} bi ({len(uf)} UFs) · top: ' + ', '.join(f'{p[1]} {p[3]/1e9:.1f}' for p in out['prod'][:6]))


if __name__ == '__main__':
    main()
