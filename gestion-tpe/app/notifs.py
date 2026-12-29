"""Notifications push du gérant (Web Push standard : Android, ordinateur, iPhone installé sur l'écran d'accueil).

Le gérant choisit, appareil par appareil, d'activer les notifications ; ses préférences (ventes, dépenses,
écarts de caisse, ses propres actions) sont communes à tous ses appareils.
Chiffrement RFC 8291 (aes128gcm) et authentification VAPID (RFC 8292) faits ici avec `cryptography`,
sans dépendance supplémentaire. Clés : VAPID_PUBLIC_KEY / VAPID_PRIVATE_KEY (base64url, voir `generer_cles`).
Un envoi qui échoue n'empêche jamais l'enregistrement de la vente ou de la dépense.
"""
import base64
import json
import os
import time
from urllib.parse import urlparse

import httpx
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from sqlalchemy import delete, insert, select, update

from . import db

PREFS = {'ventes': 'Ventes et paiements reçus', 'depenses': 'Dépenses et achats payés',
         'ecarts': 'Écarts à la clôture de caisse'}


def _b64(b):
    return base64.urlsafe_b64encode(b).rstrip(b'=').decode()


def _unb64(s):
    s = s.strip()
    return base64.urlsafe_b64decode(s + '=' * (-len(s) % 4))


def cle_publique():
    return os.environ.get('VAPID_PUBLIC_KEY', '').strip()


def actif():
    return bool(cle_publique() and os.environ.get('VAPID_PRIVATE_KEY'))


def generer_cles():
    """Retourne (publique, privée) au format attendu par les variables d'environnement."""
    k = ec.generate_private_key(ec.SECP256R1())
    pub = k.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    return _b64(pub), _b64(k.private_numbers().private_value.to_bytes(32, 'big'))


def _cle_privee():
    return ec.derive_private_key(int.from_bytes(_unb64(os.environ['VAPID_PRIVATE_KEY']), 'big'), ec.SECP256R1())


def _jwt(endpoint):
    u = urlparse(endpoint)
    entete = _b64(json.dumps({'typ': 'JWT', 'alg': 'ES256'}).encode())
    corps = _b64(json.dumps({'aud': f'{u.scheme}://{u.netloc}', 'exp': int(time.time()) + 12 * 3600,
                             'sub': os.environ.get('VAPID_CONTACT', 'https://kit-gestion-tpe.vercel.app')}).encode())
    signe = f'{entete}.{corps}'.encode()
    r, s = decode_dss_signature(_cle_privee().sign(signe, ec.ECDSA(hashes.SHA256())))
    return f'{entete}.{corps}.' + _b64(r.to_bytes(32, 'big') + s.to_bytes(32, 'big'))


def _hkdf(sel, ikm, info, n):
    return HKDF(algorithm=hashes.SHA256(), length=n, salt=sel, info=info).derive(ikm)


def chiffrer(message, p256dh, auth):
    """Chiffre `message` (bytes) pour l'abonnement (RFC 8291, un seul enregistrement)."""
    ua_pub = _unb64(p256dh)
    secret_auth = _unb64(auth)
    eph = ec.generate_private_key(ec.SECP256R1())
    as_pub = eph.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    partage = eph.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), ua_pub))
    ikm = _hkdf(secret_auth, partage, b'WebPush: info\x00' + ua_pub + as_pub, 32)
    sel = os.urandom(16)
    cek = _hkdf(sel, ikm, b'Content-Encoding: aes128gcm\x00', 16)
    nonce = _hkdf(sel, ikm, b'Content-Encoding: nonce\x00', 12)
    chiffre = AESGCM(cek).encrypt(nonce, message + b'\x02', None)
    return sel + (4096).to_bytes(4, 'big') + bytes([len(as_pub)]) + as_pub + chiffre


def pousser(abo, charge):
    """Envoie une notification à un abonnement. Retourne le code HTTP du service de push."""
    corps = chiffrer(json.dumps(charge, ensure_ascii=False).encode(), abo['p256dh'], abo['auth'])
    r = httpx.post(abo['endpoint'], content=corps, timeout=4, headers={
        'Content-Encoding': 'aes128gcm', 'Content-Type': 'application/octet-stream', 'TTL': '86400', 'Urgency': 'high',
        'Authorization': f'vapid t={_jwt(abo["endpoint"])}, k={cle_publique()}'})
    return r.status_code


# ------------------------------------------------------------------ abonnements et préférences
def reglages(cx, uid):
    r = cx.execute(select(db.notif_reglages).where(db.notif_reglages.c.utilisateur_id == uid)).mappings().first()
    return dict(r) if r else {'utilisateur_id': uid, 'ventes': True, 'depenses': True, 'ecarts': True, 'miennes': False}


def enregistrer_reglages(cx, uid, sid, vals):
    vals = {k: bool(vals.get(k)) for k in (*PREFS, 'miennes')}
    if cx.execute(select(db.notif_reglages.c.utilisateur_id).where(db.notif_reglages.c.utilisateur_id == uid)).first():
        cx.execute(update(db.notif_reglages).where(db.notif_reglages.c.utilisateur_id == uid).values(**vals))
    else:
        cx.execute(insert(db.notif_reglages).values(utilisateur_id=uid, societe_id=sid, **vals))


def abonner(cx, uid, sid, endpoint, p256dh, auth, appareil=''):
    if not (endpoint.startswith('https://') and p256dh and auth) or len(endpoint) > 1000:
        raise ValueError('Abonnement invalide.')
    _unb64(p256dh), _unb64(auth)
    cx.execute(delete(db.push_abonnements).where(db.push_abonnements.c.endpoint == endpoint))
    cx.execute(insert(db.push_abonnements).values(societe_id=sid, utilisateur_id=uid, endpoint=endpoint,
                                                  p256dh=p256dh[:200], auth=auth[:100], appareil=appareil[:120]))
    if not cx.execute(select(db.notif_reglages.c.utilisateur_id).where(db.notif_reglages.c.utilisateur_id == uid)).first():
        enregistrer_reglages(cx, uid, sid, reglages(cx, uid))


def desabonner(cx, uid, endpoint):
    cx.execute(delete(db.push_abonnements).where(db.push_abonnements.c.endpoint == endpoint,
                                                 db.push_abonnements.c.utilisateur_id == uid))


def appareils(cx, uid):
    return cx.execute(select(db.push_abonnements).where(db.push_abonnements.c.utilisateur_id == uid)
                      .order_by(db.push_abonnements.c.id)).mappings().all()


# ------------------------------------------------------------------ envoi
def _destinataires(sid, auteur_id, pref):
    with db.moteur().connect() as cx:
        q = (select(db.push_abonnements, db.notif_reglages)
             .select_from(db.push_abonnements.join(db.notif_reglages,
                                                   db.notif_reglages.c.utilisateur_id == db.push_abonnements.c.utilisateur_id)
                          .join(db.utilisateurs, db.utilisateurs.c.id == db.push_abonnements.c.utilisateur_id))
             .where(db.push_abonnements.c.societe_id == sid, db.utilisateurs.c.role == 'gerant',
                    db.utilisateurs.c.actif.is_(True)))
        lignes = cx.execute(q).mappings().all()
    return [l for l in lignes if (pref == 'demandes' or l[pref]) and (l['miennes'] or l['utilisateur_id'] != auteur_id)]


def signaler(sid, auteur_id, pref, titre, texte, url='/tableau'):
    """Prévient les gérants abonnés. Ne lève jamais d'exception."""
    if pref not in PREFS and pref != 'demandes':  # une demande à valider est toujours signalée
        return 0
    try:
        if not actif():
            return 0
        envoyes, perimes = 0, []
        for abo in _destinataires(sid, auteur_id, pref):
            try:
                code = pousser(abo, {'titre': titre, 'texte': texte, 'url': url, 'tag': pref})
            except Exception:
                continue
            if code >= 300:
                print('push refusé', code, abo['endpoint'][:40], flush=True)
            if code in (404, 410):
                perimes.append(abo['endpoint'])
            elif code < 300:
                envoyes += 1
        if perimes:
            with db.moteur().begin() as cx:
                cx.execute(delete(db.push_abonnements).where(db.push_abonnements.c.endpoint.in_(perimes)))
        return envoyes
    except Exception:
        return 0
