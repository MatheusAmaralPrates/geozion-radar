"""GeoZion · Minhas fazendas (faixa Pro). Processa as fazendas que os assinantes cadastraram no Monitor.

Para cada fazenda na fila (chaves talhao:f:<id> no KV da Cloudflare):
  1. Sentinel-2 L2A (Planetary Computer): NDVI médio por mês nos últimos ~12 meses, mapa de vigor da
     cena limpa mais recente e % da área com vigor abaixo da média da própria fazenda.
  2. CBERS-4A WPM fusionado (INPE, 2 m): detecta fileiras de plantio por blocos de 128 m (FFT),
     mede espaçamento entre linhas, comprimento total das fileiras e trechos sem copa (falhas).
     Plantas estimadas = comprimento das fileiras × (1 − falhas) ÷ espaçamento entre plantas.
Resultado em talhao:r:<id>. O repositório é público: o log mostra só o id e contagens, nunca
coordenadas, nomes ou e-mails.

Modo de teste: python processar.py --demo fazenda.geojson --cultura citros --saida res.json
"""
import argparse, base64, datetime as dt, io, json, math, os, sys, time, urllib.parse, urllib.request, warnings
import numpy as np
from PIL import Image, ImageDraw
from pyproj import Geod, Transformer
from scipy import ndimage as ndi
from shapely.geometry import mapping, shape
from shapely.ops import transform as stransform
import rasterio
from rasterio.features import geometry_mask
from rasterio.warp import Resampling, calculate_default_transform, reproject
from rasterio.windows import from_bounds

warnings.filterwarnings('ignore')
GEOD = Geod(ellps='WGS84')
INPE = 'https://data.inpe.br/bdc/stac/v1/search'
# espaçamento típico entre plantas na linha (m), usado quando o assinante não informa
CULT = {'citros': 3.0, 'macadamia': 4.0, 'manga': 5.0, 'abacate': 6.0, 'coco': 7.5, 'dende': 9.0,
        'seringueira': 3.0, 'outra': None}
HOJE = dt.date.today()


# ---------------------------------------------------------------- KV da Cloudflare
def _kv_url(path):
    return f"https://api.cloudflare.com/client/v4/accounts/{os.environ['CF_ACCOUNT_ID']}/storage/kv/namespaces/{os.environ['CF_KV_ID']}/{path}"

def _req(url, method='GET', data=None, ctype=None):
    h = {'Authorization': 'Bearer ' + os.environ['CF_API_TOKEN']}
    if ctype: h['Content-Type'] = ctype
    r = urllib.request.Request(url, method=method, data=data, headers=h)
    with urllib.request.urlopen(r, timeout=120) as resp: return resp.read()

def kv_get(k):
    try: return json.loads(_req(_kv_url('values/' + urllib.parse.quote(k, safe=''))))
    except urllib.error.HTTPError as e:
        if e.code == 404: return None
        raise

def kv_put(k, obj):
    _req(_kv_url('values/' + urllib.parse.quote(k, safe='')), 'PUT',
         json.dumps(obj, ensure_ascii=False, separators=(',', ':')).encode(), 'application/octet-stream')

def kv_list(prefix):
    out, cur = [], None
    while True:
        q = {'prefix': prefix, 'limit': 1000}
        if cur: q['cursor'] = cur
        js = json.loads(_req(_kv_url('keys?' + urllib.parse.urlencode(q))))
        out += [k['name'] for k in js.get('result', [])]
        cur = (js.get('result_info') or {}).get('cursor')
        if not cur: return out


# ---------------------------------------------------------------- utilidades de imagem
def area_ha(g):
    return abs(GEOD.geometry_area_perimeter(g)[0]) / 1e4

def stretch(a, m=None):
    v = a[m] if m is not None and m.any() else a[a > 0]
    if v.size == 0: return np.zeros(a.shape, np.uint8)
    lo, hi = np.percentile(v, 2), np.percentile(v, 98)
    return np.clip((a - lo) / max(hi - lo, 1e-6) * 255, 0, 255).astype(np.uint8)

def para_4326(arr, T, crs, maxpx=1600):
    """arr HxWxC uint8 em (T, crs) -> imagem em EPSG:4326 e limites [[sul, oeste], [norte, leste]]."""
    h, w, c = arr.shape
    dst_T, dw, dh = calculate_default_transform(crs, 'EPSG:4326', w, h, T.c, T.f + T.e * h, T.c + T.a * w, T.f)
    k = min(1.0, maxpx / max(dw, dh)); dw2, dh2 = max(1, int(dw * k)), max(1, int(dh * k))
    dst_T = dst_T * dst_T.scale(dw / dw2, dh / dh2)
    out = np.zeros((c, dh2, dw2), np.uint8)
    for i in range(c):
        reproject(arr[..., i], out[i], src_transform=T, src_crs=crs, dst_transform=dst_T, dst_crs='EPSG:4326',
                  resampling=Resampling.bilinear if c == 3 else Resampling.nearest)
    oeste, norte = dst_T.c, dst_T.f; leste, sul = oeste + dst_T.a * dw2, norte + dst_T.e * dh2
    return np.moveaxis(out, 0, -1), [[sul, oeste], [norte, leste]]

def data_url(arr, fmt='PNG'):
    b = io.BytesIO()
    im = Image.fromarray(arr)
    if fmt == 'JPEG': im.convert('RGB').save(b, 'JPEG', quality=82, optimize=True)
    else: im.save(b, 'PNG', optimize=True)
    return f"data:image/{fmt.lower()};base64," + base64.b64encode(b.getvalue()).decode()

def cor_ndvi(v):
    """NDVI -> RGB (marrom, amarelo, verde)."""
    st = np.array([[0.1, 166, 97, 26], [0.35, 223, 194, 125], [0.55, 245, 245, 160], [0.7, 128, 205, 110], [0.85, 26, 120, 50]])
    x = np.clip(v, st[0, 0], st[-1, 0])
    return np.stack([np.interp(x, st[:, 0], st[:, i]) for i in (1, 2, 3)], -1).astype(np.uint8)


# ---------------------------------------------------------------- 1. Sentinel-2
def sentinel(geom):
    import planetary_computer, pystac_client, odc.stac
    bbox = list(geom.bounds); ini = HOJE - dt.timedelta(days=395)
    cat = pystac_client.Client.open('https://planetarycomputer.microsoft.com/api/stac/v1', modifier=planetary_computer.sign_inplace)
    its = list(cat.search(collections=['sentinel-2-l2a'], bbox=bbox, datetime=f'{ini}/{HOJE}',
                          query={'eo:cloud_cover': {'lt': 70}}).items())
    if not its: return None
    ds = odc.stac.load(its, bands=['B04', 'B08', 'SCL'], groupby='solar_day', crs='EPSG:4326', resolution=0.0001, bbox=bbox)
    T = ds.odc.geobox.affine; ny, nx = ds.sizes['latitude'], ds.sizes['longitude']
    dentro = ~geometry_mask([mapping(geom)], out_shape=(ny, nx), transform=T)
    if dentro.sum() < 4: return None
    base = {str(it.datetime.date()): it.properties.get('s2:processing_baseline', '00') for it in its}
    datas, serie, limpa = [], {}, None
    for i, t in enumerate(ds.time.values):
        d = str(np.datetime_as_string(t, unit='D'))
        scl = ds.SCL.values[i]; ok = dentro & np.isin(scl, [4, 5])
        fr = ok.sum() / dentro.sum()
        if fr < 0.6: continue
        off = 1000 if base.get(d, '00') >= '04.00' else 0
        r = ds.B04.values[i].astype('float32') - off; n = ds.B08.values[i].astype('float32') - off
        nd = np.where(ok, (n - r) / np.maximum(n + r, 1), np.nan)
        m = float(np.nanmean(nd)); datas.append(d); serie.setdefault(d[:7], []).append(m)
        if fr >= 0.9: limpa = (d, nd)
    if not datas: return None
    res = {'cenas': len(datas), 'serie': [{'m': k, 'ndvi': round(float(np.median(v)), 3)} for k, v in sorted(serie.items())]}
    if limpa:
        d, nd = limpa; v = nd[dentro & ~np.isnan(nd)]; med = float(np.median(v))
        rgba = np.zeros((ny, nx, 4), np.uint8); ok = dentro & ~np.isnan(nd)
        rgba[..., :3] = cor_ndvi(np.nan_to_num(nd)); rgba[..., 3] = np.where(ok, 215, 0)
        fraco = ok & (nd < med - 0.1)
        oeste, norte = T.c, T.f
        res['atual'] = {'data': d, 'ndvi_med': round(med, 3), 'p10': round(float(np.percentile(v, 10)), 3),
                        'p90': round(float(np.percentile(v, 90)), 3), 'fraco_pct': round(100 * fraco.sum() / ok.sum(), 1),
                        'png': data_url(rgba), 'bounds': [[norte + T.e * ny, oeste], [norte, oeste + T.a * nx]]}
    return res


# ---------------------------------------------------------------- 2. CBERS-4A, fileiras e falhas
def cena_cbers(geom):
    ini = HOJE - dt.timedelta(days=550)
    q = {'collections': 'CB4A-WPM-PCA-FUSED-1', 'bbox': ','.join(f'{x:.5f}' for x in geom.bounds),
         'datetime': f'{ini}T00:00:00Z/{HOJE}T23:59:59Z', 'limit': 100}
    with urllib.request.urlopen(INPE + '?' + urllib.parse.urlencode(q), timeout=120) as r: js = json.load(r)
    fs = sorted(js.get('features', []), key=lambda f: f['properties']['datetime'], reverse=True)
    for f in fs[:10]:
        try:
            with rasterio.open('/vsicurl/' + f['assets']['tci']['href']) as src:
                tr = Transformer.from_crs('EPSG:4326', src.crs, always_xy=True)
                g = stransform(tr.transform, geom); b = g.bounds; pad = 30
                w = from_bounds(b[0] - pad, b[1] - pad, b[2] + pad, b[3] + pad, src.transform).round_offsets().round_lengths()
                a = src.read(window=w, boundless=True, fill_value=0).astype('float32')
                T, crs, px = src.window_transform(w), src.crs, abs(src.transform.a)
        except Exception: continue
        dentro = ~geometry_mask([mapping(g)], out_shape=a.shape[1:], transform=T)
        vazio = a.sum(0) == 0; lum = a.mean(0)
        if dentro.sum() == 0 or (dentro & ~vazio).sum() / dentro.sum() < 0.95: continue
        ref = np.median(lum[dentro & ~vazio]); nuvem = (dentro & (lum > ref * 2.2)).sum() / dentro.sum()
        if nuvem > 0.03: continue
        return {'id': f['id'], 'data': f['properties']['datetime'][:10], 'a': a, 'T': T, 'crs': crs, 'px': px, 'dentro': dentro, 'g': g}
    return None

def bloco(v, m, px):
    """FFT de um bloco: devolve (período em px, ângulo da frequência, força do pico) ou None."""
    B = v.shape[0]; z = (v - v[m].mean()) * m
    win = np.outer(np.hanning(B), np.hanning(B)); F = np.abs(np.fft.fftshift(np.fft.fft2(z * win)))
    f = np.fft.fftshift(np.fft.fftfreq(B)); FX, FY = np.meshgrid(f, f); R = np.hypot(FX, FY)
    anel = (R >= 1 / 6.0) & (R <= 1 / 2.6)
    if not anel.any(): return None
    Fa = np.where(anel, F, 0); i = np.unravel_index(Fa.argmax(), F.shape)
    forca = F[i] / (np.median(F[anel]) + 1e-9)
    return 1 / R[i], math.atan2(FY[i], FX[i]), forca

def falhas_bloco(v, m, per):
    """Gira o bloco para as fileiras ficarem horizontais (testa as duas rotações candidatas) e mede
    a fração do comprimento das linhas sem copa em trechos de 3 px (6 m) ou mais."""
    melhor = None
    for ang in per['angs']:
        rv = ndi.rotate(v, ang, reshape=False, order=1, mode='nearest'); rm = ndi.rotate(m.astype('float32'), ang, reshape=False, order=0) > 0.5
        lin = rm.sum(1) > rm.shape[1] * 0.3
        if lin.sum() < per['p'] * 2: continue
        prof = np.where(lin, (rv * rm).sum(1) / np.maximum(rm.sum(1), 1), np.nan)
        var = np.nanvar(prof)
        if melhor is None or var > melhor[0]: melhor = (var, rv, rm, prof)
    if melhor is None: return None
    _, rv, rm, prof = melhor; p = per['p']
    pf = np.nan_to_num(prof, nan=np.nanmin(prof))
    picos = [y for y in range(1, len(pf) - 1) if pf[y] >= pf[y - 1] and pf[y] >= pf[y + 1] and lin_ok(rm, y)]
    picos = sel_espacados(picos, pf, 0.6 * p)
    vales = [y for y in range(1, len(pf) - 1) if pf[y] <= pf[y - 1] and pf[y] <= pf[y + 1]]
    if len(picos) < 2 or not vales: return None
    lim = (np.median(pf[picos]) + np.median(pf[vales])) / 2
    tot = gap = 0
    for y in picos:
        x = np.nonzero(rm[y])[0]
        if x.size < 6: continue
        faixa = np.max(rv[max(0, y - 1):y + 2][:, x], axis=0)   # a linha da fileira pode cair entre dois pixels
        l = ndi.uniform_filter1d(faixa, 3) < lim
        rot, n = ndi.label(l)
        tam = ndi.sum(l, rot, range(1, n + 1)) if n else []
        gap += sum(t for t in tam if t >= 3); tot += x.size
    return gap / tot if tot else None

def lin_ok(rm, y): return rm[y].sum() > 6

def sel_espacados(picos, pf, dmin):
    out = []
    for y in sorted(picos, key=lambda y: -pf[y]):
        if all(abs(y - o) >= dmin for o in out): out.append(y)
    return sorted(out)

def cbers(geom, esp_planta):
    c = cena_cbers(geom)
    if not c: return None
    a, T, crs, px, dentro = c['a'], c['T'], c['crs'], c['px'], c['dentro']
    r, gr = a[0], a[1]; v = ndi.gaussian_filter(gr - r, 0.6)
    B = 64; H, W = v.shape; blocos = []
    cor = np.zeros((H, W, 4), np.uint8)
    for y0 in range(0, H - B + 1, B):
        for x0 in range(0, W - B + 1, B):
            m = dentro[y0:y0 + B, x0:x0 + B]
            if m.mean() < 0.6: continue
            vb = v[y0:y0 + B, x0:x0 + B]; res = bloco(vb, m, px)
            area = m.sum() * px * px
            if not res or res[2] < 12:
                blocos.append({'rows': False, 'area': area}); continue
            p, th, forca = res; angd = math.degrees(th)
            fal = falhas_bloco(vb, m, {'p': p, 'angs': [90 - angd, angd - 90]})
            blocos.append({'rows': True, 'area': area, 'p': p * px, 'ang': (angd + 90) % 180, 'forca': forca, 'falha': fal})
            if fal is not None:
                c3 = (46, 160, 67) if fal < 0.05 else (240, 190, 40) if fal < 0.15 else (220, 60, 50)
                cor[y0:y0 + B, x0:x0 + B][m] = (*c3, 120)
    com = [b for b in blocos if b['rows']]; area_tot = sum(b['area'] for b in blocos) or 1
    rgb = np.dstack([stretch(a[i], dentro) for i in range(3)])
    # contorno da fazenda em amarelo
    borda = dentro ^ ndi.binary_erosion(dentro, iterations=2); rgb[borda] = (255, 214, 0)
    img, bnd = para_4326(rgb, T, crs)
    res = {'cena': c['id'], 'data': c['data'], 'pixel_m': round(px, 1), 'jpg': data_url(img, 'JPEG'), 'bounds': bnd,
           'fileiras_pct': round(100 * sum(b['area'] for b in com) / area_tot, 1)}
    if com:
        ov, _ = para_4326(cor, T, crs); res['falhas_png'] = data_url(ov)
        # blocos de borda (menos de 60% dentro) ficam de fora da FFT: extrapola para a área toda da fazenda
        area_faz = dentro.sum() * px * px; p_med = float(np.median([b['p'] for b in com]))
        comp = area_faz * (sum(b['area'] for b in com) / area_tot) / p_med
        fs = [b for b in com if b['falha'] is not None]
        fal = sum(b['falha'] * b['area'] / b['p'] for b in fs) / max(sum(b['area'] / b['p'] for b in fs), 1) if fs else None
        res.update({'esp_linhas_m': round(float(np.median([b['p'] for b in com])), 1),
                    'orientacao_graus': round(float(np.median([b['ang'] for b in com]))),
                    'fileiras_km': round(comp / 1000, 1), 'falhas_pct': None if fal is None else round(100 * fal, 1)})
        if esp_planta and fal is not None:
            res['plantas_est'] = int(round(comp * (1 - fal) / esp_planta, -2)); res['esp_planta_m'] = esp_planta
        pct, forca = res['fileiras_pct'], float(np.median([b['forca'] for b in com]))
        res['confianca'] = 'alta' if pct >= 60 and forca >= 10 else 'media' if pct >= 30 else 'baixa'
    else:
        res['confianca'] = 'sem_fileiras'
    return res


# ---------------------------------------------------------------- orquestração
def processa(f):
    g = shape(f['geom']); t0 = time.time()
    esp = f.get('esp_planta') or CULT.get(f.get('cultura') or 'outra')
    out = {'id': f['id'], 'gerado': dt.datetime.now(dt.timezone.utc).strftime('%Y-%m-%dT%H:%MZ'),
           'area_ha': round(area_ha(g), 1), 'cultura': f.get('cultura'), 's2': None, 'cbers': None}
    try: out['s2'] = sentinel(g)
    except Exception as e: print('   sentinel-2 falhou:', type(e).__name__, flush=True)
    try: out['cbers'] = cbers(g, esp)
    except Exception as e: print('   cbers falhou:', type(e).__name__, flush=True)
    out['seg'] = round(time.time() - t0)
    return out

def resumo(o):
    s, c = o.get('s2') or {}, o.get('cbers') or {}
    return f"s2 {s.get('cenas', 0)} cenas · cbers {'sim' if c else 'não'} · fileiras {c.get('fileiras_pct', '-')}% · conf {c.get('confianca', '-')} · {o['seg']} s"

def main():
    ap = argparse.ArgumentParser(); ap.add_argument('--demo'); ap.add_argument('--cultura', default='citros'); ap.add_argument('--saida')
    ap.add_argument('--max', type=int, default=6); a = ap.parse_args()
    if a.demo:
        gj = json.load(open(a.demo)); geom = gj['features'][0]['geometry'] if 'features' in gj else gj.get('geometry', gj)
        o = processa({'id': 'demo', 'geom': geom, 'cultura': a.cultura}); json.dump(o, open(a.saida, 'w'), ensure_ascii=False)
        print('demo', resumo(o)); return
    agora = dt.datetime.now(dt.timezone.utc); fila = []
    for k in kv_list('talhao:f:'):
        f = kv_get(k)
        if not f: continue
        st, ger = f.get('status'), f.get('gerado') or f.get('mudou') or '2000-01-01T00:00Z'
        idade = (agora - dt.datetime.fromisoformat(ger.replace('Z', '+00:00'))).total_seconds() / 3600
        if st == 'fila' or (st == 'pronto' and idade > 24 * 7) or (st == 'processando' and idade > 3) \
           or (st == 'erro' and f.get('tentativas', 0) < 3 and idade > 6):
            fila.append(f)
    fila.sort(key=lambda f: (f.get('status') != 'fila', f.get('criado', '')))
    print(f'{len(fila)} fazenda(s) para processar', flush=True)
    for f in fila[:a.max]:
        k = 'talhao:f:' + f['id']; f['status'] = 'processando'; f['mudou'] = agora.strftime('%Y-%m-%dT%H:%MZ'); kv_put(k, f)
        print('->', f['id'], flush=True)
        try:
            o = processa(f)
            if not kv_get(k): print('   removida durante o processamento'); continue
            kv_put('talhao:r:' + f['id'], o)
            f.update(status='pronto', gerado=o['gerado'], msg='', tentativas=0)
            if not o['s2'] and not o['cbers']: f.update(status='erro', msg='Sem imagem utilizável por enquanto; tentaremos de novo.')
            print('  ', resumo(o), flush=True)
        except Exception as e:
            f.update(status='erro', tentativas=f.get('tentativas', 0) + 1, msg='Falha no processamento; tentaremos de novo.',
                     mudou=dt.datetime.now(dt.timezone.utc).strftime('%Y-%m-%dT%H:%MZ'))
            print('   erro:', type(e).__name__, flush=True)
        if kv_get(k): kv_put(k, f)

if __name__ == '__main__':
    main()
