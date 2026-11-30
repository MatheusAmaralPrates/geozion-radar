"""Alertas do Monitor de buscas: grava em trends:alertas (KV) e avisa o administrador por e-mail pelo site.

O aviso usa um código de uso único: gravamos {n, ids} em trends:aviso e chamamos /api/admin/trends-aviso com o mesmo n.
O site confere o código no KV, apaga e manda o e-mail (Resend) para ADMIN_EMAILS. Nenhum segredo novo é necessário.
"""
import hashlib, json, os, re, secrets, time, unicodedata, urllib.error, urllib.request

SITE = 'https://geozion.com.br'


def kv(metodo, chave, corpo=None):
    acc, ns, tok = os.environ['CF_ACCOUNT_ID'], os.environ['CF_KV_ID'], os.environ['CF_API_TOKEN']
    url = f'https://api.cloudflare.com/client/v4/accounts/{acc}/storage/kv/namespaces/{ns}/values/{chave}'
    req = urllib.request.Request(url, method=metodo, data=corpo.encode() if corpo is not None else None,
                                 headers={'Authorization': 'Bearer ' + tok, 'Content-Type': 'text/plain'})
    try:
        with urllib.request.urlopen(req, timeout=30) as r: return r.read().decode()
    except urllib.error.HTTPError as e:
        if e.code == 404: return None
        raise


def norm(s):
    s = unicodedata.normalize('NFKD', str(s).lower()); s = ''.join(c for c in s if not unicodedata.combining(c))
    return re.sub(r'\s+', ' ', re.sub(r'[^\w\s]', ' ', s)).strip()


def keywords_painel():
    """Keywords que o administrador acrescentou no painel (trends:kw)."""
    try: k = json.loads(kv('GET', 'trends:kw') or '{}')
    except Exception as e: print('KV trends:kw:', e); k = {}
    return {'pt': list(k.get('pt') or []), 'en': list(k.get('en') or [])}


def registrar(novos, seco=False):
    """novos: [{lg, tipo, busca, valor?, termo?, grupo?, noticia?, link?, chave?}]. Devolve os que eram inéditos."""
    agora = int(time.time() * 1000)
    if seco:
        for a in novos: print('  alerta', a['lg'], a['tipo'], a['busca'], a.get('valor', ''))
        return novos
    try: cur = json.loads(kv('GET', 'trends:alertas') or '[]')
    except Exception as e: print('KV trends:alertas:', e); cur = []
    idx, frescos = {a['id']: a for a in cur}, []
    for a in novos:
        a = dict(a); chave = a.pop('chave', '')
        a['id'] = hashlib.sha1(f"{a['lg']}|{a['tipo']}|{norm(a['busca'])}|{chave}".encode()).hexdigest()[:12]
        if a['id'] in idx:
            idx[a['id']].update(visto=agora, valor=a.get('valor')); continue
        a.update(status='novo', criado=agora, visto=agora); cur.append(a); idx[a['id']] = a; frescos.append(a)
    cur = sorted(cur, key=lambda x: -x.get('criado', 0))[:300]
    kv('PUT', 'trends:alertas', json.dumps(cur, ensure_ascii=False, separators=(',', ':')))
    print(f'{len(frescos)} alertas novos ({len(novos)} encontrados)')
    if frescos: avisar([a['id'] for a in frescos])
    return frescos


def avisar(ids):
    n = secrets.token_hex(24)
    kv('PUT', 'trends:aviso', json.dumps({'n': n, 'ids': ids}))
    req = urllib.request.Request(SITE + '/api/admin/trends-aviso', method='POST', data=json.dumps({'n': n}).encode(),
                                 headers={'Content-Type': 'application/json', 'User-Agent': 'geozion-radar'})
    try:
        with urllib.request.urlopen(req, timeout=30) as r: print('aviso por e-mail:', r.read().decode()[:200])
    except Exception as e: print('aviso por e-mail falhou:', e)
