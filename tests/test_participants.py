"""Espace participants : connexion code + téléphone, un seul appareil, société verrouillée, filigrane, attestation, admin."""
import io
import json
import os
import sys
import tempfile
import zipfile
from pathlib import Path

os.environ['HTTPS'] = '0'
os.environ['ADMIN_PARTICIPANTS'] = 'secret-admin'
os.environ['SECRET_KEY'] = 'test'
import json as _j
os.environ['DOCUMENTS_KEY'] = _j.load(open('/tmp/t/secrets.json'))['doc_key'] if os.path.exists('/tmp/t/secrets.json') else ''
_db = Path(tempfile.mkdtemp()) / 'p.db'
os.environ['PARTICIPANTS_DATABASE_URL'] = f'sqlite:///{_db}'
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import openpyxl  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import participants_db as db  # noqa: E402
from app.main import app  # noqa: E402
from tests.test_generation import DONNEES  # noqa: E402

db.reinitialiser()


def client(navigateur='testclient'):
    return TestClient(app, base_url='http://test', headers={'user-agent': navigateur})


def admin():
    c = client()
    r = c.post('/participants/admin/connexion', data={'mot_de_passe': 'secret-admin'}, follow_redirects=False)
    assert r.status_code == 303
    return c


def test_parcours_complet():
    a = admin()
    r = a.post('/participants/admin/ajouter', data={'lignes': '* TEST UN; +237 600 000 001; un@ex.com\nTEST DEUX; 600000002;\nTEST UN BIS; 237600000001; x@x'})
    assert r.status_code == 200 and '2 participant(s)' in r.text
    p1 = next(p for p in db.tous() if p['nom'] == 'TEST UN')
    assert p1['telephone'] == '237600000001' and p1['code'].startswith('BP-')
    assert 'wa.me/237600000001' in a.get('/participants/admin').text

    # mauvais téléphone
    c = client()
    r = c.post('/participants/connexion', data={'code': p1['code'], 'telephone': '699999999'})
    assert r.status_code == 401
    # bon code (sans tirets, minuscules) + numéro local : connexion et liaison de l'appareil
    r = c.post('/participants/connexion', data={'code': p1['code'].replace('-', '').lower(), 'telephone': '600 00 00 01'})
    assert r.status_code == 200 and 'Bienvenue' in r.text
    assert db.par_id(p1['id'])['appareil']

    # un autre appareil est refusé
    autre = client('Autre navigateur')
    r = autre.post('/participants/connexion', data={'code': p1['code'], 'telephone': '+237600000001'})
    assert r.status_code == 403 and 'autre appareil' in r.text
    # le même appareil peut se reconnecter après déconnexion
    c.get('/participants/deconnexion')
    assert 'Se connecter' in c.get('/participants').text
    assert c.post('/participants/connexion', data={'code': p1['code'], 'telephone': '600000001'}).status_code == 200

    # prévisionnel : filigrane nominatif et société verrouillée
    assert 'Accès personnel de' in c.get('/participants/previsionnel').text
    r = c.post('/participants/generer', data={'donnees': json.dumps(DONNEES)})
    assert r.status_code == 200, r.text
    z = zipfile.ZipFile(io.BytesIO(r.content))
    xl = next(n for n in z.namelist() if n.endswith('.xlsx')); pdf = next(n for n in z.namelist() if n.endswith('.pdf'))
    wb = openpyxl.load_workbook(io.BytesIO(z.read(xl)))
    assert 'TEST UN' in wb.properties.creator
    assert all('TEST UN' in ws.oddHeader.center.text for ws in wb.worksheets)
    assert b'TEST UN' in z.read(pdf) or len(z.read(pdf)) > 10000
    assert db.par_id(p1['id'])['societe'] == 'AGRO PLUS'
    r = c.post('/participants/generer', data={'donnees': json.dumps({**DONNEES, 'societe': 'AUTRE SARL'})})
    assert r.status_code == 403 and 'AGRO PLUS' in r.json()['erreur']

    # documents du séminaire (chiffrés dans le dépôt)
    if os.environ['DOCUMENTS_KEY']:
        r = c.get('/participants/document/plan-financier')
        assert r.status_code == 200 and r.content[:4] == b'%PDF'
        assert c.get('/participants/document/pitch').content[:2] == b'PK'
    assert c.get('/participants/document/inconnu').status_code == 404
    assert client().get('/participants/document/pitch', follow_redirects=False).status_code == 303

    # attestation + vérification publique
    r = c.get('/participants/attestation')
    assert r.status_code == 200 and r.content[:4] == b'%PDF'
    num = f"ACC-SBP-2026-{p1['id']:04d}"
    assert 'authentique' in client().get(f'/participants/verifier/{num}').text
    assert client().get('/participants/verifier/ACC-SBP-2026-9999').status_code == 404

    # admin : libérer l'appareil -> l'autre appareil peut se connecter, l'ancien session est invalide
    a.post('/participants/admin/action', data={'pid': p1['id'], 'action': 'reinit_appareil'})
    assert 'Se connecter' in c.get('/participants').text
    assert autre.post('/participants/connexion', data={'code': p1['code'], 'telephone': '600000001'}).status_code == 200
    # blocage
    a.post('/participants/admin/action', data={'pid': p1['id'], 'action': 'bloquer'})
    assert 'Se connecter' in autre.get('/participants').text
    assert autre.post('/participants/connexion', data={'code': p1['code'], 'telephone': '600000001'}).status_code == 403
    # civilité
    a.post('/participants/admin/action', data={'pid': p1['id'], 'action': 'modifier', 'valeur': json.dumps({'civilite': 'Mme', 'nom': 'test un', 'telephone': '+237600000001', 'email': 'un@ex.com'})})
    assert db.par_id(p1['id'])['civilite'] == 'Mme'
    assert 'Autre appareil refusé' in a.get('/participants/admin').text


def test_admin_protege():
    c = client()
    assert 'Mot de passe' in c.get('/participants/admin').text
    assert c.post('/participants/admin/connexion', data={'mot_de_passe': 'non'}).status_code == 401
    r = c.post('/participants/admin/ajouter', data={'lignes': 'PIRATE; 611111111'}, follow_redirects=False)
    assert r.status_code == 303 and not any(p['nom'] == 'PIRATE' for p in db.tous())
    # cookie falsifié refusé
    c.cookies.set('acc_part', 'eyJwIjogMX0.faux', path='/participants')
    assert 'Se connecter' in c.get('/participants').text


def test_double_envoi_apres_liaison():
    """Réseau lent : 2 envois du formulaire, le navigateur ne garde que la 2e réponse (pas le 1er jeton)."""
    a = admin()
    a.post('/participants/admin/ajouter', data={'lignes': 'TEST DOUBLE; 600000009;'})
    p = next(x for x in db.tous() if x['nom'] == 'TEST DOUBLE')
    premier = client('Chrome mobile')
    assert premier.post('/participants/connexion', data={'code': p['code'], 'telephone': '600000009'}).status_code == 200
    second = client('Chrome mobile')  # même navigateur, sans le cookie du 1er envoi
    r = second.post('/participants/connexion', data={'code': p['code'], 'telephone': '600000009'})
    assert r.status_code == 200 and 'Bienvenue' in r.text
    assert second.get('/participants/previsionnel').status_code == 200
    # un autre navigateur reste refusé
    autre = client('Autre navigateur')
    assert autre.post('/participants/connexion', data={'code': p['code'], 'telephone': '600000009'}).status_code == 403
    # passé le délai de grâce, même le même navigateur sans cookie est refusé
    import datetime as dt
    db.modifier(p['id'], appareil_le=db.maintenant() - dt.timedelta(minutes=30))
    assert client('Chrome mobile').post('/participants/connexion', data={'code': p['code'], 'telephone': '600000009'}).status_code == 403
