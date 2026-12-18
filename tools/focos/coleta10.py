"""Focos de queimada quase em tempo real (INPE, arquivos de 10 em 10 minutos).

Cada rodada:
  1. lista os arquivos novos em dataserver-coids.inpe.br/queimadas/queimadas/focos/csv/10min/
  2. localiza cada foco no município e estado (malha do IBGE em tools/focos/municipios.json)
  3. grava no KV da Cloudflare a chave focos:dados = {recentes (48 h), arquivos já lidos, colunas}
  4. grava a ordem (código + focos novos) dentro de focos:dados e chama /api/focos/disparo, que confere as áreas
     dos assinantes e manda os e-mails. As áreas e os e-mails ficam só na Cloudflare.
O log mostra só contagens (repositório público). --seco roda sem gravar nada.
"""
import csv, io, json, os, re, secrets, sys, time, urllib.request, urllib.parse, datetime as dt

BASE = 'https://dataserver-coids.inpe.br/queimadas/queimadas/focos/csv/10min/'
SITE = os.environ.get('SITE_URL', 'https://geozion.com.br')
SECO = '--seco' in sys.argv
JANELA_H = 48          # o mapa mostra 48 h
ALERTA_H = 3           # foco mais velho que isso não gera e-mail (evita avisar atraso)
AGORA = dt.datetime.now(dt.timezone.utc)
UA = {'User-Agent': 'GeoZion-radar/1.0 (+https://geozion.com.br)'}

def baixa(url, t=60, dados=None, h=None):
    r = urllib.request.Request(url, data=dados, headers={**UA, **(h or {})}, method='POST' if dados is not None else 'GET')
    with urllib.request.urlopen(r, timeout=t) as x: return x.read()

def kv_url(k):
    return f"https://api.cloudflare.com/client/v4/accounts/{os.environ['CF_ACCOUNT_ID']}/storage/kv/namespaces/{os.environ['CF_KV_ID']}/values/{urllib.parse.quote(k, safe='')}"
def kv_get(k):
    if SECO or 'CF_API_TOKEN' not in os.environ: return None
    try: return json.loads(baixa(kv_url(k), h={'Authorization': 'Bearer ' + os.environ['CF_API_TOKEN']}))
    except Exception: return None
def kv_put(k, obj, ttl=None):
    if SECO or 'CF_API_TOKEN' not in os.environ: return
    url = kv_url(k) + (f'?expiration_ttl={ttl}' if ttl else '')
    r = urllib.request.Request(url, data=json.dumps(obj, separators=(',', ':')).encode(), method='PUT',
                               headers={'Authorization': 'Bearer ' + os.environ['CF_API_TOKEN'], 'Content-Type': 'application/octet-stream'})
    urllib.request.urlopen(r, timeout=60).read()

# ---------------------------------------------------------------- municípios (ponto no polígono)
MUN = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'municipios.json'), encoding='utf-8'))
GRADE = {}   # índice por célula de 1 grau para achar candidatos rápido
for cod, (uf, nome, b, rs) in MUN.items():
    for gx in range(int(b[0] // 1), int(b[2] // 1) + 1):
        for gy in range(int(b[1] // 1), int(b[3] // 1) + 1):
            GRADE.setdefault((gx, gy), []).append(cod)
def dentro(x, y, anel):
    d = False; n = len(anel); j = n - 1
    for i in range(n):
        xi, yi = anel[i]; xj, yj = anel[j]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi: d = not d
        j = i
    return d
def municipio(lon, lat):
    for cod in GRADE.get((int(lon // 1), int(lat // 1)), []):
        uf, nome, b, rs = MUN[cod]
        if not (b[0] <= lon <= b[2] and b[1] <= lat <= b[3]): continue
        for p in rs:
            if dentro(lon, lat, p[0]) and not any(dentro(lon, lat, h) for h in p[1:]): return cod
    return None

# ---------------------------------------------------------------- arquivos do INPE
def lista_arquivos():
    try:
        html = baixa(BASE, 60).decode('utf-8', 'replace')
        nomes = sorted(set(re.findall(r'focos_10min_\d{8}_\d{4}\.csv', html)))
        if nomes: return nomes, 'indice'
    except Exception: pass
    # sem índice: monta os nomes das últimas 2 horas (o INPE publica com alguns minutos de atraso)
    t = AGORA.replace(second=0, microsecond=0, minute=AGORA.minute // 10 * 10)
    return [f'focos_10min_{(t - dt.timedelta(minutes=10 * k)):%Y%m%d_%H%M}.csv' for k in range(12, -1, -1)], 'nomes'

def col(cab, *opcoes):
    low = {c.strip().lower(): c for c in cab}
    for o in opcoes:
        if o in low: return low[o]
    return None

def data_min(s):
    s = (s or '').strip().replace('T', ' ').replace('Z', '')
    for f in ('%Y-%m-%d %H:%M:%S', '%Y-%m-%d %H:%M', '%Y/%m/%d %H:%M:%S', '%Y/%m/%d %H:%M', '%d/%m/%Y %H:%M:%S', '%d/%m/%Y %H:%M'):
        try: return int(dt.datetime.strptime(s, f).replace(tzinfo=dt.timezone.utc).timestamp() // 60)
        except ValueError: pass
    return None

def le(nome, conta, cabs):
    try: txt = baixa(BASE + nome, 60).decode('utf-8', 'replace')
    except Exception as e:
        conta['arq_falha'] = conta.get('arq_falha', 0) + 1; return None
    R = csv.DictReader(io.StringIO(txt)); cab = R.fieldnames or []
    cabs.add(','.join(c.strip().lower() for c in cab))
    cla, clo = col(cab, 'lat', 'latitude'), col(cab, 'lon', 'longitude', 'long')
    cs, cd = col(cab, 'satelite', 'satellite', 'sat'), col(cab, 'data', 'data_hora_gmt', 'datahora', 'data_pas', 'date', 'acq_datetime')
    if not (cla and clo): conta['sem_colunas'] = conta.get('sem_colunas', 0) + 1; return []
    m = re.search(r'(\d{8})_(\d{4})', nome); tarq = int(dt.datetime.strptime(m.group(1) + m.group(2), '%Y%m%d%H%M').replace(tzinfo=dt.timezone.utc).timestamp() // 60)
    out = []
    for r in R:
        try: la, lo = float(r[cla]), float(r[clo])
        except (TypeError, ValueError): continue
        t = data_min(r.get(cd)) if cd else None
        out.append([round(la, 4), round(lo, 4), t or tarq, (r.get(cs) or '').strip()[:20]])
    return out

def main():
    t0 = time.time(); conta = {}; cabs = set()
    dados = kv_get('focos:dados') or {'recentes': [], 'arquivos': []}
    primeira = not dados['arquivos']
    nomes, modo = lista_arquivos(); conta['modo_lista'] = modo
    vistos = set(dados['arquivos']); novos_arq = [n for n in nomes if n not in vistos][-18:]
    conta['arquivos_novos'] = len(novos_arq)
    if not novos_arq: print(json.dumps(conta), flush=True); return
    limite = int(AGORA.timestamp() // 60) - JANELA_H * 60
    chaves = {f'{r[3]}|{r[2]}|{r[0]}|{r[1]}' for r in dados['recentes']}
    novos, lidos = [], []
    for n in novos_arq:
        R = le(n, conta, cabs)
        if R is None: continue   # falhou: tenta de novo na próxima rodada
        lidos.append(n)
        for la, lo, t, sat in R:
            k = f'{sat}|{t}|{la}|{lo}'
            if k in chaves or t < limite: continue
            cod = municipio(lo, la)
            if not cod: conta['fora_br'] = conta.get('fora_br', 0) + 1; continue
            chaves.add(k); uf, nome = MUN[cod][0], MUN[cod][1]
            reg = [la, lo, t, sat, cod, uf, nome]; dados['recentes'].append(reg); novos.append(reg)
    dados['recentes'] = sorted([r for r in dados['recentes'] if r[2] >= limite], key=lambda r: r[2])
    dados['arquivos'] = (dados['arquivos'] + lidos)[-400:]
    dados['colunas'] = sorted(cabs)[:5]; dados['gerado'] = AGORA.strftime('%Y-%m-%dT%H:%M:%SZ')
    conta.update(arquivos_lidos=len(lidos), focos_novos=len(novos), focos_48h=len(dados['recentes']), colunas=sorted(cabs)[:3])
    if SECO:
        json.dump(dados, open('focos_teste.json', 'w')); print(json.dumps(conta, ensure_ascii=False), flush=True); return
    recentes = [r for r in novos if r[2] >= int(AGORA.timestamp() // 60) - ALERTA_H * 60]
    conta['para_alerta'] = 0 if primeira else len(recentes)
    # números do sistema por dia (horário de Brasília), lidos pelo resumo diário do admin
    dia = (AGORA - dt.timedelta(hours=3)).strftime('%Y-%m-%d'); st = dados.setdefault('stats', {})
    x = st.setdefault(dia, {'rodadas': 0, 'arquivos': 0, 'falhas_arquivo': 0, 'focos': 0, 'emails': 0, 'falhas_disparo': 0})
    x['rodadas'] += 1; x['arquivos'] += len(lidos); x['falhas_arquivo'] += conta.get('arq_falha', 0); x['focos'] += len(novos)
    dados['stats'] = {k: st[k] for k in sorted(st)[-4:]}
    # a ordem do disparo vai dentro de focos:dados (uma gravação por rodada, em vez de put + delete de focos:disparo:<código>):
    # o limite grátis do KV é de 1.000 gravações/exclusões por dia e o ciclo roda a cada 10 min
    n = None
    if not primeira:   # toda rodada chama o disparo: alertas imediatos e, uma vez por manhã, os resumos diários
        n = secrets.token_hex(16); dados['disparo'] = {'n': n, 'novos': recentes}
    else: dados.pop('disparo', None)
    kv_put('focos:dados', dados)
    if n:
        emails = 0
        try:
            r = json.loads(baixa(f'{SITE}/api/focos/disparo?n={n}', 180, b'{}', {'Content-Type': 'application/json'}))
            emails = r.get('enviados', 0); conta['emails'] = emails; conta['assinantes_com_aviso'] = r.get('avisados', 0)
            if r.get('resumos'): conta['resumos'] = r['resumos']
        except Exception as e: conta['erro_disparo'] = type(e).__name__
        if emails or 'erro_disparo' in conta:   # segunda gravação só quando há algo a contar
            x['emails'] += emails; x['falhas_disparo'] += 1 if 'erro_disparo' in conta else 0
            dados.pop('disparo', None); kv_put('focos:dados', dados)
    conta['segundos'] = round(time.time() - t0, 1)
    print(json.dumps(conta, ensure_ascii=False), flush=True)

if __name__ == '__main__':
    main()
