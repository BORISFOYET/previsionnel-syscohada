import datetime as dt
import os

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv('MOT_DE_PASSE', 'secret-test')
    monkeypatch.setenv('SECRET_KEY', 'cle-test')
    monkeypatch.delenv('CODE_LECTURE', raising=False)
    from app import db
    db.reinitialiser(f"sqlite:///{tmp_path / 't.db'}")
    from app.main import app
    return TestClient(app)


def connecter(c):
    r = c.post('/connexion', data={'nom': 'Boris', 'mot_de_passe': 'secret-test', 'suite': '/'}, follow_redirects=False)
    assert r.status_code == 303


def test_seed_et_pages(client):
    assert client.get('/sante').json()['videos'] == 68
    r = client.get('/')
    assert r.status_code == 200 and 'Ta caisse n&#39;est pas ton porte-monnaie' in r.text
    assert client.get('/tournages').status_code == 200
    r = client.get('/tournage/2026-12-08')
    assert r.text.count('class="video"') == 6
    assert client.get('/video/1').status_code == 200
    assert client.get('/video/1/imprimer').status_code == 200
    assert client.get('/?categorie=formation').text.count('class="ligne"') == 27
    assert 'Colobane' in client.get('/export.csv').text
    assert client.get('/robots.txt').text.startswith('User-agent')


def test_dates_tournage():
    from app.db import date_tournage_par_defaut as f
    assert f(dt.date(2026, 12, 17)) == dt.date(2026, 12, 10)   # jeudi -> jeudi précédent
    assert f(dt.date(2026, 12, 21)) == dt.date(2026, 12, 15)   # lundi -> mardi d'avant
    assert f(dt.date(2026, 12, 23)) == dt.date(2026, 12, 15)
    assert f(dt.date(2026, 12, 25)) == dt.date(2026, 12, 17)


def test_modification_protegee(client):
    r = client.get('/video/1/modifier', follow_redirects=False)
    assert r.status_code == 303 and '/connexion' in r.headers['location']
    r = client.post('/connexion', data={'nom': 'X', 'mot_de_passe': 'faux', 'suite': '/'}, follow_redirects=False)
    assert r.status_code == 200 and 'incorrect' in r.text
    assert client.post('/video/1/statut', data={'statut': 'publie'}, follow_redirects=False).status_code == 303
    assert 'Publiée' not in client.get('/video/1').text.split('Avancement')[1][:200]


def test_modifier_ajouter_supprimer(client):
    connecter(client)
    v = client.get('/video/1/modifier')
    assert v.status_code == 200
    data = {'date_publication': '2026-12-09', 'date_tournage': '', 'categorie': 'entrepreneurs', 'titre': 'Nouveau titre',
            'pays': 'Sénégal', 'lieu': 'Dakar', 'produit': '', 'statut': 'tourne', 'hook': 'H', 'presentation': 'P',
            'probleme': 'Pb', 'solution': 'S', 'cta': 'C', 'ecran': 'E1\nE2', 'notes': '', 'lien': ''}
    r = client.post('/video/1/modifier', data=data)
    assert 'Nouveau titre' in r.text and 'Boris' in r.text and 'Tournée' in r.text
    client.post('/video/1/statut', data={'statut': 'publie'})
    assert 'Publiée' in client.get('/video/1').text
    r = client.post('/ajouter', data={**data, 'titre': 'Bonus', 'date_publication': '2027-03-15'}, follow_redirects=False)
    nid = int(r.headers['location'].split('/')[2].split('?')[0])
    assert client.get('/sante').json()['videos'] == 69
    client.post(f'/video/{nid}/supprimer', data={'confirmation': 'non'})
    assert client.get('/sante').json()['videos'] == 69
    client.post(f'/video/{nid}/supprimer', data={'confirmation': 'SUPPRIMER'})
    assert client.get('/sante').json()['videos'] == 68


def test_code_lecture(client, monkeypatch):
    monkeypatch.setenv('CODE_LECTURE', 'acc2027')
    assert client.get('/', follow_redirects=False).status_code == 303
    client.post('/acces', data={'code': 'acc2027'})
    assert client.get('/').status_code == 200
