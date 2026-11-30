"""Tendências do Google em tempo real (Trending Now, RSS público) filtradas pelo vocabulário do agro.

Roda a cada 3 horas (.github/workflows/trends-diario.yml). Uma busca em alta no Brasil ou nos EUA que cite termos do
agro, os termos monitorados ou as keywords do painel vira alerta no /admin/ e e-mail para o administrador.
Teste local sem gravar: python tools/trends/diario.py --seco
"""
import json, os, re, sys, urllib.request, xml.etree.ElementTree as ET
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from alertas import norm, registrar, keywords_painel

RAIZ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CFG = json.load(open(os.path.join(RAIZ, 'config', 'trends.json'), encoding='utf-8'))
SECO = '--seco' in sys.argv
NS = {'ht': 'https://trends.google.com/trending/rss'}
GEO = {'pt': 'BR', 'en': 'US'}


def vocabulario(lg, extra):
    v = set(norm(x) for x in CFG.get('vocab', {}).get(lg, []))
    for g in CFG[lg]['grupos']: v.update(norm(t) for t in g['termos'] if t.lower() not in ('ibge', 'lca', 'cra', 'frete', 'exportação'))
    v.update(norm(x) for x in extra); v.discard('')
    return v


def casa(texto, vocab):
    t = ' ' + norm(texto) + ' '
    for w in sorted(vocab, key=len, reverse=True):
        if (' ' + w) in t and (re.search(r'\b' + re.escape(w), t)): return w
    return None


def main():
    extra, achados = keywords_painel() if not SECO else {'pt': [], 'en': []}, []
    for lg, geo in GEO.items():
        with urllib.request.urlopen(urllib.request.Request(f'https://trends.google.com/trending/rss?geo={geo}', headers={'User-Agent': 'Mozilla/5.0'}), timeout=30) as r:
            raiz = ET.fromstring(r.read())
        vocab = vocabulario(lg, extra[lg])
        itens = raiz.findall('./channel/item'); print(f'{geo}: {len(itens)} buscas em alta')
        for it in itens:
            q = it.findtext('title') or ''
            news = [(n.findtext('ht:news_item_title', '', NS), n.findtext('ht:news_item_url', '', NS)) for n in it.findall('ht:news_item', NS)]
            w = casa(q, vocab) or next((casa(t, vocab) for t, _ in news if casa(t, vocab)), None)
            if not w: continue
            print(f'  {q}  ←  "{w}"')
            achados.append({'lg': lg, 'tipo': 'trending', 'busca': q, 'valor': it.findtext('ht:approx_traffic', '', NS) + (' buscas' if lg == 'pt' else ' searches'),
                            'termo': w, 'noticia': news[0][0] if news else '', 'link': news[0][1] if news else ''})
    registrar(achados, SECO)


if __name__ == '__main__':
    main()
