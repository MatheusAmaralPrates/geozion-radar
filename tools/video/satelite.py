"""Quadros de satélite (Sentinel-2 L2A, cor natural, dado aberto) para o vídeo do topo da página da GeoZion.

Para cada lugar, escolhe a cena com menos nuvem em cada mês pedido (sempre do mesmo tile MGRS, para o enquadramento
não pular) e recorta a mesma janela em 1920x1080 pelo serviço de dados do Microsoft Planetary Computer.
Uso: python tools/video/satelite.py saida/
"""
import json, math, os, sys, time, urllib.parse, urllib.request
import pystac_client, planetary_computer, io
from shapely.geometry import shape, box
from PIL import Image
import numpy as np

SAIDA = sys.argv[1]
W, H = 1920, 1080
# nome: (lon, lat, largura em km, meses)
LUGARES = {
  'sorriso_soja':   (-55.93, -12.47, 16, ['2025-07', '2025-08', '2025-09', '2025-10', '2025-11', '2025-12', '2026-01', '2026-02', '2026-03', '2026-04', '2026-05', '2026-06']),
  'cristalina_pivos': (-47.45, -16.55, 16, ['2025-06', '2025-08', '2025-09', '2025-11', '2026-02', '2026-05', '2026-07']),
  'sertaozinho_cana': (-48.02, -21.13, 14, ['2025-04', '2025-06', '2025-07', '2025-08', '2025-09', '2025-10', '2026-01']),
  'ribeirao_nucleo': (-48.05, -21.05, 30, ['2025-05', '2025-07', '2025-08', '2025-09', '2025-10']),   # núcleo industrial do açúcar: Sertãozinho, Pontal, Barrinha
  'patrocinio_cafe': (-46.98, -18.86, 12, ['2025-05', '2025-07', '2025-08', '2025-09', '2025-11', '2026-02']),
  'santos_porto':   (-46.31, -23.965, 8, ['2025-05', '2025-07', '2025-08', '2025-09', '2026-06', '2026-08']),
}
cat = pystac_client.Client.open('https://planetarycomputer.microsoft.com/api/stac/v1', modifier=planetary_computer.sign_inplace)

def janela(lon, lat, km):
    dx = km / (111.32 * math.cos(math.radians(lat))) / 2
    dy = km * H / W / 110.57 / 2
    return [lon - dx, lat - dy, lon + dx, lat + dy]

def baixa(url, destino):
    for i in range(4):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'GeoZion video'}), timeout=180) as r:
                open(destino, 'wb').write(r.read()); return True
        except Exception as e:
            print('   tentativa', i + 1, 'falhou:', str(e)[:120], flush=True); time.sleep(5 * (i + 1))
    return False

meta = {}
for nome, (lon, lat, km, meses) in LUGARES.items():
    bb = janela(lon, lat, km); os.makedirs(f'{SAIDA}/{nome}', exist_ok=True)
    tile = None; meta[nome] = {'bbox': bb, 'quadros': []}
    for m in meses:
        a, mm = map(int, m.split('-')); fim = f'{a + (mm == 12)}-{(mm % 12) + 1:02d}-01'
        its = list(cat.search(collections=['sentinel-2-l2a'], intersects={'type': 'Polygon', 'coordinates': [[[bb[0], bb[1]], [bb[2], bb[1]], [bb[2], bb[3]], [bb[0], bb[3]], [bb[0], bb[1]]]]},
                              datetime=f'{m}-01/{fim}', query={'eo:cloud_cover': {'lt': 60}}).items())
        its = [i for i in its if shape(i.geometry).contains(box(*bb))]          # a cena cobre a janela inteira (sem faixa preta)
        if tile: its = [i for i in its if i.properties.get('s2:mgrs_tile') == tile] or its
        ok = False
        for it in sorted(its, key=lambda i: i.properties['eo:cloud_cover'])[:6]:
            url = (f"https://planetarycomputer.microsoft.com/api/data/v1/item/bbox/{','.join(f'{v:.5f}' for v in bb)}/{W}x{H}.png?"
                   f"collection=sentinel-2-l2a&item={it.id}&assets=visual&asset_bidx=visual%7C1%2C2%2C3&nodata=0&coord_crs=epsg:4326&dst_crs=epsg:4326")
            dest = f'{SAIDA}/{nome}/{m}.png'
            if not baixa(url, dest): continue
            a_ = np.asarray(Image.open(dest).convert('RGB')).astype(int)
            nuvem = float(((a_.min(axis=2) > 185)).mean()); preto = float((a_.max(axis=2) < 8).mean())
            if nuvem > 0.03 or preto > 0.01:
                print(nome, m, it.id, f'recorte com {nuvem:.0%} de nuvem e {preto:.0%} sem dado, tenta outra', flush=True); os.remove(dest); continue
            tile = tile or it.properties.get('s2:mgrs_tile'); ok = True
            print(nome, m, it.id, f"nuvem no recorte {nuvem:.1%}", 'ok', flush=True)
            meta[nome]['quadros'].append({'mes': m, 'cena': it.id, 'data': it.datetime.date().isoformat(), 'nuvem': round(nuvem, 3)}); break
        if not ok: print(nome, m, 'sem cena boa', flush=True)
json.dump(meta, open(f'{SAIDA}/quadros.json', 'w'), indent=1)
