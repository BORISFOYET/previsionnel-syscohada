"""Offres Standard et Équipe : nombre d'employés, passage, renouvellement, retour à Standard."""
from datetime import date, timedelta
from urllib.parse import unquote

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update

from app import db, licences
from app.main import app

from test_parcours import base, espace  # noqa: F401

AUJ = date.today()


def soc():
    with db.moteur().connect() as cx:
        return dict(cx.execute(select(db.societes)).mappings().first())


def regler(**kw):
    with db.moteur().begin() as cx:
        cx.execute(update(db.societes).values(**kw))


def ajouter(c, *noms):
    return [unquote(c.post('/equipe', data={'nom': n, 'identifiant': f'{n}-x', 'pin': '4321', 'fonction': ''},
                           follow_redirects=False).headers['location']) for n in noms]


def cle(c, k, **kw):
    return unquote(c.post('/renouveler', data={'cle': k, **kw}, follow_redirects=False).headers['location'])


def employe(n):
    e = TestClient(app)
    e.post('/connexion', data={'identifiant': f'{n}-x', 'secret': '4321'})
    return e


def test_limite_selon_offre(base):
    c = espace()
    r = ajouter(c, 'ali', 'bea', 'cyr')
    assert 'ok=' in r[1] and 'Nombre maximum' in r[2]
    assert 'Passer à l\'offre Équipe' in c.get('/equipe').text
    # désactiver puis réactiver ne permet pas de dépasser
    c.post('/equipe/2/actif')
    assert 'ok=' in ajouter(c, 'cyr')[0]
    assert 'Nombre maximum' in unquote(c.post('/equipe/2/actif', follow_redirects=False).headers['location'])


def test_kit_equipe(base):
    c = espace('DEMO-EQUIPE-1')
    assert soc()['offre'] == 'equipe'
    r = ajouter(c, *[f'e{i}' for i in range(11)])
    assert all('ok=' in x for x in r[:10]) and 'Nombre maximum' in r[10]


def test_passage(base):
    c = espace()
    avant = soc()['expire_le']
    assert cle(c, 'DEMO-PASSAGE-1').startswith('/equipe?ok=Offre Équipe activée')
    s = soc()
    assert (s['offre'], s['expire_le'], s['offre_suivante']) == ('equipe', avant, '')
    assert 'déjà l’offre Équipe' in cle(c, 'DEMO-PASSAGE-2')
    assert all('ok=' in x for x in ajouter(c, 'ali', 'bea', 'cyr'))


def test_passage_un_an_au_plus(base):
    c = espace()
    regler(expire_le=AUJ + timedelta(days=600))
    cle(c, 'DEMO-PASSAGE-1')
    s = soc()
    assert s['offre'] == 'equipe' and s['offre_suivante'] == 'standard' and s['offre_suivante_le'] == licences.echeance(None, AUJ)


def test_passage_refuse_si_expire(base):
    c = espace()
    regler(expire_le=AUJ - timedelta(days=1))
    assert 'a expiré' in cle(c, 'DEMO-PASSAGE-1')
    assert soc()['offre'] == 'standard'


@pytest.mark.parametrize('jours, tout_de_suite', [(-5, True), (30, True), (200, False)])
def test_renouvellement_equipe(base, jours, tout_de_suite):
    c = espace()
    fin = AUJ + timedelta(days=jours)
    regler(expire_le=fin)
    r = cle(c, 'DEMO-EQUIPE-RENOUV-1')
    s = soc()
    assert s['expire_le'] == licences.echeance(None, max(fin, AUJ))
    assert licences.offre_active(s) == ('equipe' if tout_de_suite else 'standard')
    assert licences.offre_active(s, max(fin, AUJ)) == 'equipe'
    assert ('à partir du' in r) != tout_de_suite


def test_retour_a_standard(base):
    c = espace('DEMO-EQUIPE-1')
    ajouter(c, 'ali', 'bea', 'cyr')
    fin = soc()['expire_le']
    r = cle(c, 'DEMO-RENOUV-1')
    assert r.startswith('/renouveler?confirmer=1') and soc()['expire_le'] == fin
    assert 'name="confirme"' in c.get(r).text
    cle(c, 'DEMO-RENOUV-1', confirme='1')     # la clé n'avait pas été consommée
    s = soc()
    assert licences.offre_active(s) == 'equipe' and licences.offre_active(s, fin) == 'standard'
    assert 'déjà prévu' in cle(c, 'DEMO-EQUIPE-RENOUV-2')
    # le jour venu, le plus récent est suspendu ; le gérant choisit en désactivant
    assert employe('cyr').get('/vente', follow_redirects=False).status_code == 200
    e = employe('cyr')
    regler(offre_suivante_le=AUJ)
    assert 'accès est suspendu' in e.get('/vente').text
    assert employe('ali').get('/vente', follow_redirects=False).status_code == 200
    assert 'Suspendu' in c.get('/equipe').text
    c.post('/equipe/2/actif')
    assert employe('cyr').get('/vente', follow_redirects=False).status_code == 200


def test_renouvellement_n_ouvre_pas_un_espace(base):
    for k in ('DEMO-RENOUV-1', 'DEMO-PASSAGE-1'):
        r = TestClient(app).post('/activer', data={
            'cle': k, 'raison_sociale': 'X', 'pays': 'CM', 'forme': '', 'nom': 'A', 'identifiant': 'x@x.cm',
            'mot_de_passe': 'motdepasse1', 'confirmation': 'motdepasse1'})
        assert r.status_code == 400 and 'espace déjà créé' in r.text


def test_produit_chariow(monkeypatch):
    monkeypatch.setenv('CHARIOW_API_KEY', 'x')
    monkeypatch.setenv('PRODUIT_EQUIPE', 'prd_equipe')
    monkeypatch.setenv('URL_BOUTIQUE', 'https://b.mychariow.store/prd_zi4o2op2')
    rep = {}
    monkeypatch.setattr(licences, '_get', lambda chemin: {'data': {'activations': {'count': 0}, 'product': rep}})
    for i, attendu in {'prd_zi4o2op2': ('kit', 'standard'), 'prd_qfzj5afs': ('renouvellement', 'standard'),
                       'prd_equipe': ('kit', 'equipe')}.items():
        rep['id'] = i
        x = licences.verifier_neuve('ABC')
        assert (x['nature'], x['offre']) == attendu
    for i in ('prd_247q3yxn', None, ''):      # prévisionnel, ou réponse sans produit
        rep['id'] = i
        with pytest.raises(licences.ErreurLicence, match='autre produit'):
            licences.verifier_neuve('ABC')
    assert licences.lien('kit', 'equipe') == 'https://b.mychariow.store/prd_equipe'
    assert licences.lien('passage', 'equipe') == ''      # pas encore en vente : rien n'est proposé


def test_android_sans_lien_d_achat(base):
    c = espace()
    ajouter(c, 'ali', 'bea')
    c.get('/tableau?canal=android')
    for p in ('/equipe', '/renouveler'):
        assert 'chariow' not in c.get(p).text.lower()
