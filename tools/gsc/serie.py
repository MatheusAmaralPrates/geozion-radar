"""Diagnóstico do platô de impressões: série diária e páginas/buscas antes e depois de uma data de corte.
Uso: serie.py [AAAA-MM-DD de corte, padrão 2026-12-03]. Só números agregados do Search Console."""
import os, json, sys, time, datetime as dt, urllib.parse
from google.oauth2 import service_account
from google.auth.transport.requests import AuthorizedSession
cred = service_account.Credentials.from_service_account_info(json.loads(os.environ['GSC_SA_JSON']), scopes=['https://www.googleapis.com/auth/webmasters.readonly'])
s = AuthorizedSession(cred)
CORTE = sys.argv[1] if len(sys.argv) > 1 and sys.argv[1] else '2026-12-03'
def q(site, ini, fim, dims, limit=500):
    r = s.post(f"https://searchconsole.googleapis.com/webmasters/v3/sites/{urllib.parse.quote(site, safe='')}/searchAnalytics/query",
               json={'startDate': ini, 'endDate': fim, 'dimensions': dims, 'rowLimit': limit, 'dataState': 'all'})
    r.raise_for_status(); return r.json().get('rows', [])
hoje = dt.date.today().isoformat(); c = dt.date.fromisoformat(CORTE)
antes = ((c - dt.timedelta(days=9)).isoformat(), (c - dt.timedelta(days=1)).isoformat()); depois = (CORTE, hoje)
nd = lambda a: (dt.date.fromisoformat(a[1]) - dt.date.fromisoformat(a[0])).days + 1
for site in ('sc-domain:geozion.com.br', 'sc-domain:geozion.com'):
    print(f'\n===== {site}  (corte {CORTE}: antes {antes[0]}..{antes[1]}, depois {depois[0]}..{depois[1]})')
    for x in q(site, '2026-11-20', hoje, ['date']):
        print(f"  {x['keys'][0]}  imp {int(x['impressions']):5d}  cli {int(x['clicks']):3d}  pos {x['position']:.1f}")
    for dim in ('page', 'query'):
        A = {x['keys'][0]: x['impressions'] for x in q(site, *antes, [dim])}; D = {x['keys'][0]: x['impressions'] for x in q(site, *depois, [dim])}
        lin = sorted(set(A) | set(D), key=lambda k: -(A.get(k, 0) / nd(antes) - D.get(k, 0) / nd(depois)))
        print(f'  -- {dim}: impressões por dia antes -> depois (maiores perdas primeiro)')
        for k in lin[:15]: print(f'     {A.get(k,0)/nd(antes):6.1f} -> {D.get(k,0)/nd(depois):6.1f}   {k[:110]}')
        print(f'  -- {dim}: maiores ganhos')
        for k in lin[::-1][:8]: print(f'     {A.get(k,0)/nd(antes):6.1f} -> {D.get(k,0)/nd(depois):6.1f}   {k[:110]}')
    time.sleep(1)
