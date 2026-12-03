"""Empacota uma pasta e cifra com a chave pública da prévia (RSA-OAEP + AES-GCM).
Usado só para levar os resultados do piloto até o ambiente de revisão sem expô-los no repositório público."""
import io, os, sys, tarfile
from cryptography.hazmat.primitives import serialization, hashes
from cryptography.hazmat.primitives.asymmetric import padding
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
pasta, saida = sys.argv[1], sys.argv[2]
buf = io.BytesIO()
with tarfile.open(fileobj=buf, mode='w:gz') as t:
    for n in sorted(os.listdir(pasta)):
        if n.endswith(('.geojson', '.json', '.gpkg')): t.add(os.path.join(pasta, n), arcname=n)
pub = serialization.load_pem_public_key(open(os.path.join(os.path.dirname(__file__), 'previa.pub.pem'), 'rb').read())
k, nonce = AESGCM.generate_key(256), os.urandom(12)
ck = pub.encrypt(k, padding.OAEP(mgf=padding.MGF1(hashes.SHA256()), algorithm=hashes.SHA256(), label=None))
open(saida, 'wb').write(len(ck).to_bytes(2, 'big') + ck + nonce + AESGCM(k).encrypt(nonce, buf.getvalue(), None))
print('selado', saida, round(os.path.getsize(saida) / 1e6, 2), 'MB')
