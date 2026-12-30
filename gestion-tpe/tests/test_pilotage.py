"""Lot 3 « pilotage » : fonctions des employés, créances, budget, paie, immobilisations, organisation, tableau de bord."""
import io
from datetime import date, timedelta
from urllib.parse import unquote

import openpyxl
import pytest
from docx import Document
from fastapi.testclient import TestClient
from sqlalchemy import select, text, update

from app import db, droits, metier, modeles_docs, pilotage
from app.main import app
from app.pdf import montant as M

from test_atelier import fournisseur, matiere, msg, ouvrir, post
from test_controle import AUJ, JPEG, client, soldes, tous, un
from test_parcours import article, base, espace  # noqa: F401

MOIS = f'{AUJ:%Y-%m}'


def cx():
    return db.moteur().connect()


def membre(c, fonction, ident):
    c.post('/equipe', data={'nom': ident.capitalize(), 'identifiant': ident, 'pin': '4321', 'fonction': fonction})
    e = TestClient(app)
    e.post('/connexion', data={'identifiant': ident, 'secret': '4321'})
    return e


def facture(c, cid, art, q=1, jours=0, echeance=None):
    r = post(c, '/documents', type='facture', client_id=cid, date=AUJ.isoformat(), art=[art], des=['Robe'], q=[q], pu=['10000'], rem=['0'], tva=['0'], valider='1')
    fid = int(msg(r).split('/')[2].split('?')[0])
    if tous(db.documents, db.documents.c.id == fid)[0]['statut'] == 'brouillon':
        c.post(f'/documents/{fid}/valider')
    with db.moteur().begin() as x:
        d = AUJ - timedelta(days=jours)
        x.execute(update(db.documents).where(db.documents.c.id == fid).values(date=d, echeance=echeance))
    return fid


def salarie(c, nom='Mireille', salaire=80000, **kw):
    r = post(c, '/paie/personnel', nom=nom, poste='Couturière', telephone='699', salaire=salaire, mode='especes', **kw)
    assert 'ok=' in msg(r), msg(r)
    return un(select(db.personnel.c.id).where(db.personnel.c.nom == nom))


def preparer(c, *lignes, mois=MOIS):
    d = {'mois': mois, 'pid': [str(l['pid']) for l in lignes]}
    for l in lignes:
        d.update({f'{k}_{l["pid"]}': str(l.get(k, 0)) for k in ('salaire', 'primes', 'retenues', 'avances')})
    return c.post('/paie', data=d, follow_redirects=False)


# ------------------------------------------------------------------ fonctions
PAGES = {'/vente': 'vendre', '/documents?type=facture': 'vendre', '/clients': 'vendre', '/caisse': 'caisse', '/stocks': 'stock',
         '/achats': 'acheter|recevoir', '/achats/nouveau': 'acheter', '/fabrication': 'fabriquer', '/lieux': 'stock', '/transferts/nouveau': 'transferer',
         '/stocks/etiquettes': 'stock'}
GERANT = ['/creances', '/creances/1', '/budget', '/budget/saisie', '/paie', '/paie/personnel', '/paie/1', '/paie/etat', '/immobilisations', '/organisation',
          '/organisation/modeles/ventes.pdf', '/immobilisations/pdf', '/controles', '/livres', '/comptes', '/societe', '/equipe']


@pytest.mark.parametrize('fonction', list(droits.FONCTIONS))
def test_chaque_fonction_ne_voit_que_son_travail(base, fonction):
    c = ouvrir()
    e = membre(c, fonction, 'paul')
    permis = droits.FONCTIONS[fonction][2]
    nav = e.get('/tableau')
    assert nav.status_code == 200 and not nav.url.path.startswith('/tableau')
    for p, requis in PAGES.items():
        r = e.get(p, follow_redirects=False)
        attendu = bool(set(requis.split('|')) & permis)
        assert (r.status_code == 200) == attendu, (fonction, p, r.status_code)
        if '?' not in p and p in ('/vente', '/caisse', '/achats', '/fabrication', '/clients'):
            assert (f'href="{p}"' in nav.text) == attendu, (fonction, p)
    for p in GERANT:
        assert 'Réservé' in msg(e.get(p, follow_redirects=False)) or 'fonction' in msg(e.get(p, follow_redirects=False)), p
    for p in ['/paie', '/budget/saisie', '/immobilisations', '/creances/1/relancer', '/organisation/contrats', '/paie/personnel', '/equipe/1/fonction']:
        assert e.post(p, data={}, follow_redirects=False).status_code == 303
    assert not tous(db.pratiques) and not tous(db.personnel)
    # aucun lien de l'écran d'accueil de l'employé ne mène à une page refusée
    import re
    for h in set(re.findall(r'<a href="(/[^"#]*)" class="nav', nav.text)):
        assert e.get(h, follow_redirects=False).status_code == 200, (fonction, h)


def test_actions_refusees_selon_la_fonction(base):
    c = ouvrir()
    a = article(c, 'Robe', 10000, stock=5, cout=4000)
    v = membre(c, 'vendeur', 'vera')
    assert post(v, '/vente', art=[a], q=['1'], mode='especes').status_code == 303 and len(tous(db.documents)) == 1
    assert 'fonction (Vendeur)' in msg(post(v, '/caisse/mouvement', sens='depense', categorie='transport', montant='500', mode='especes'))
    assert 'fonction' in msg(post(v, '/caisse/cloture', compte='0')) and not tous(db.clotures)
    # changement de fonction : effet immédiat
    vid = un(select(db.utilisateurs.c.id).where(db.utilisateurs.c.identifiant == 'vera'))
    assert 'caissier' in msg(post(c, f'/equipe/{vid}/fonction', fonction='caissier'))
    assert v.get('/caisse').status_code == 200 and v.get('/stocks', follow_redirects=False).status_code == 303
    assert 'fonction' in msg(post(c, f'/equipe/{vid}/fonction', fonction='patron'))
    assert 'introuvable' in msg(post(c, '/equipe/1/fonction', fonction='caissier')) and tous(db.utilisateurs)[0]['role'] == 'gerant'
    post(c, f'/equipe/{vid}/fonction', fonction='magasinier')
    assert 'fonction' in msg(post(v, '/vente', art=[a], q=['1'], mode='especes')) and len(tous(db.documents)) == 1
    r = v.get('/recherche?q=ro').text
    assert 'Robe' in r and 'Devis et factures' not in r


def test_fonctions_atelier_sans_option(base):
    c = espace()
    t = c.get('/equipe').text
    assert 'Caissier' in t and '>Magasinier<' not in t
    assert 'fonction' in msg(post(c, '/equipe', nom='Paul', identifiant='paul', pin='4321', fonction='acheteur'))
    # l'option est coupée après coup : le magasinier garde une page d'accueil
    c.post('/societe/atelier', data={'atelier': '1', 'reception_separee': '1'})
    m = membre(c, 'chef_atelier', 'paul')
    c.post('/societe/atelier', data={})
    r = m.get('/tableau')
    assert r.status_code == 200 and r.url.path == '/stocks'


def test_couts_et_salaires_caches_aux_employes(base):
    c = ouvrir()
    article(c, 'Robe', 10000, stock=5, cout=4321)
    e = membre(c, '', 'paul')
    for p in ('/articles', '/stocks'):
        assert M(4321) in c.get(p).text and M(4321) not in e.get(p).text and M(21605) not in e.get(p).text
    pid = salarie(c)
    c.post('/caisse/mouvement', data={'sens': 'recette', 'categorie': 'apport', 'montant': '200000', 'mode': 'especes'})
    post(c, f'/paie/personnel/{pid}/avance', montant='10000', mode='especes')
    assert 'Mireille' in c.get('/caisse').text and 'Mireille' not in e.get('/caisse').text
    assert 'Mireille' not in e.get('/recherche?q=mireille').text


def test_personne_ne_fait_tout(base):
    c = ouvrir()
    f, t = fournisseur(c), matiere(c, 'Wax')
    c.post('/caisse/mouvement', data={'sens': 'recette', 'categorie': 'apport', 'montant': '900000', 'mode': 'especes'})
    def achat(par):
        aid = int(msg(post(par, '/achats', fournisseur_id=f, art=[t], q=['10'], prix=['1000'], tva='0')).split('/')[2].split('?')[0])
        if par is not c:
            c.post(f'/achats/{aid}/valider')
        return aid, un(select(db.achat_lignes.c.id).where(db.achat_lignes.c.achat_id == aid))
    recevoir = lambda par, a, l: msg(post(par, f'/achats/{a}/recevoir', **{f'ok_{l}': '10', 'version': '0'}))
    # gérant sans employé : possible, et signalé
    a, l = achat(c)
    recevoir(c, a, l)
    assert 'même personne' in msg(post(c, f'/achats/{a}/payer', montant='10000', mode='especes'))
    assert 'Une seule personne a commandé' in c.get('/controles').text and 'Une seule personne a tout fait' in c.get('/tableau').text
    assert 'ok=' in msg(post(c, '/stocks/entree', article_id=t, quantite='1', cout='100', paiement='especes'))
    # dès qu'il y a un employé : bloqué, même pour le gérant (règle active par défaut)
    assert tous(db.societes)[0]['reception_separee'] is True
    m, p = membre(c, 'magasinier', 'marc'), membre(c, '', 'paul')
    b, l = achat(c)
    assert 'un autre membre' in recevoir(c, b, l) and 'Contrôler la livraison' not in c.get(f'/achats/{b}').text
    assert 'Rien à payer' in msg(post(c, f'/achats/{b}/payer', montant='10000', mode='especes'))
    assert 'ok=' in recevoir(m, b, l)
    assert 'même personne' not in msg(post(c, f'/achats/{b}/payer', montant='10000', mode='especes'))
    d, l = achat(p)
    assert 'un autre membre' in recevoir(p, d, l)
    assert 'gérant' in msg(post(p, f'/achats/{d}/payer', montant='10000', mode='especes')).lower()
    # ni par la caisse, ni par l'entrée en stock
    n = len(tous(db.tresorerie))
    for par in (c, p):
        for cat in ('achats_matieres', 'achats_marchandises'):
            assert 'depuis sa commande' in msg(post(par, '/caisse/mouvement', sens='depense', categorie=cat, montant='500', mode='especes'))
    assert 'depuis sa commande' in msg(post(c, '/stocks/entree', article_id=t, quantite='1', cout='100', paiement='especes'))
    assert len(tous(db.tresorerie)) == n and 'id="paiement"' not in c.get('/stocks').text
    assert 'ok=' in msg(post(c, '/stocks/entree', article_id=t, quantite='1', cout='100'))
    with cx() as x:
        assert [r['id'] for r in pilotage.cumul_achats(x, 1, AUJ, AUJ)] == [a]
    # le gérant peut désactiver la règle, puis la réactiver ; un employé ne le peut pas
    regle = lambda par, **k: msg(post(par, '/societe/atelier', atelier='1', **k))
    regle(p)
    assert tous(db.societes)[0]['reception_separee'] is True
    assert 'ok=' in regle(c)
    e, l = achat(c)
    assert 'ok=' in recevoir(c, e, l)
    assert 'même personne' in msg(post(c, f'/achats/{e}/payer', montant='10000', mode='especes'))
    assert 'ok=' in msg(post(c, '/caisse/mouvement', sens='depense', categorie='achats_matieres', montant='500', mode='especes'))
    assert 'ok=' in msg(post(c, '/stocks/entree', article_id=t, quantite='1', cout='100', paiement='especes'))
    g, l = achat(c)
    assert 'ok=' in regle(c, reception_separee='1')
    assert 'un autre membre' in recevoir(c, g, l)
    assert [j['detail'].split()[-1] for j in tous(db.journal) if j['action'] == 'regle_achats'] == ['désactivée', 'activée']


def test_sans_atelier_les_achats_restent_libres(base):
    c = espace()
    membre(c, '', 'paul')
    s = article(c, 'Savon', 1000, stock=5, cout=600)
    assert 'ok=' in msg(post(c, '/caisse/mouvement', sens='depense', categorie='achats_marchandises', montant='500', mode='especes'))
    assert 'ok=' in msg(post(c, '/stocks/entree', article_id=s, quantite='1', cout='100', paiement='especes'))


# ------------------------------------------------------------------ créances
def test_balance_agee_et_relances(base):
    c = espace()
    a, n = article(c, 'Robe', 10000, stock=50, cout=4000), client(c)
    facture(c, n, a, 1, echeance=AUJ + timedelta(days=5))
    facture(c, n, a, 2, jours=0, echeance=AUJ - timedelta(days=30))
    facture(c, n, a, 3, jours=31)                              # sans échéance : depuis la facture
    f = facture(c, n, a, 4, jours=200, echeance=AUJ - timedelta(days=95))
    soldee = facture(c, n, a, 5, jours=99)
    c.post(f'/documents/{soldee}/encaisser', data={'montant': '50000', 'mode': 'especes'})
    c.post(f'/documents/{f}/encaisser', data={'montant': '15000', 'mode': 'especes'})
    with cx() as x:
        r = pilotage.creances(x, 1)
    assert [t['montant'] for t in r['tranches']] == [10000, 20000, 30000, 0, 25000]
    assert r['total'] == 85000 and r['echu'] == 75000 and r['clients'][0]['retard'] == 95
    p = c.get(f'/creances/{n}').text
    assert M(75000) in p and '+237699' not in p and 'sous 8 jours' in p
    c.post('/clients', data={'id': n, 'nom': 'Mme Ngo', 'telephone': '6 99 00 11 22'})
    r = post(c, f'/creances/{n}/relancer', message='Bonjour, il reste 75 000 & merci')
    assert r.headers['location'].startswith('https://wa.me/237699001122?text=Bonjour') and '%26' in r.headers['location']
    assert 'vide' in msg(post(c, f'/creances/{n}/relancer', message=' '))
    assert 'date promise' in msg(post(c, f'/creances/{n}/promesse', promesse=(AUJ - timedelta(days=1)).isoformat()))
    post(c, f'/creances/{n}/promesse', promesse=(AUJ + timedelta(days=3)).isoformat(), note='en deux fois')
    assert [x['promesse'] for x in tous(db.relances)] == [None, AUJ + timedelta(days=3)]
    assert 'Malgré notre précédent message' in c.get(f'/creances/{n}').text and 'promis pour le' in c.get('/creances').text
    assert 'introuvable' in msg(c.get('/creances/999', follow_redirects=False))


def test_numeros_whatsapp():
    n = pilotage.numero_whatsapp
    assert n('699 00 11 22', 'CM') == '237699001122' == n('+237 699001122', 'CM') == n('00237699001122', 'CM') == n('237699001122', 'CM')
    assert n('07 01 02 03 04', 'CI') == '2250701020304' and n('0812345678', 'CD') == '243812345678'
    assert n('+33 6 12 34 56 78', 'CM') == '33612345678' and n('', 'CM') == '' == n('12', 'CM')
    assert set(pilotage.INDICATIFS) == set(metier.PAYS)


# ------------------------------------------------------------------ budget
def test_budget_et_realise(base):
    c = espace()
    a, n = article(c, 'Robe', 10000, stock=50, cout=4000), client(c)
    assert 'Préparez le budget' in c.get('/budget').text
    r = post(c, '/budget/saisie', annee=AUJ.year, rubrique='ca', m=['20 000'] * 12, suite='1')
    assert 'rubrique=achats_marchandises' in msg(r)
    post(c, '/budget/saisie', annee=AUJ.year, rubrique='loyer', m=['5000'] * 12)
    post(c, '/budget/saisie', annee=AUJ.year, rubrique='loyer', m=['6000'] * 12)     # remplace, n'ajoute pas
    assert len(tous(db.budgets)) == 24
    assert 'positif' in msg(post(c, '/budget/saisie', annee=AUJ.year, rubrique='loyer', m=['-1'] * 12))
    assert 'inconnue' in msg(post(c, '/budget/saisie', annee=AUJ.year, rubrique='virement_interne', m=['1'] * 12))
    facture(c, n, a, 3)
    c.post('/caisse/mouvement', data={'sens': 'recette', 'categorie': 'apport', 'montant': '90000', 'mode': 'especes'})
    c.post('/comptes/virement', data={'de': 'especes', 'vers': 'banque', 'montant': '1000'})
    for cat, m in (('loyer', 7000), ('transport', 500)):
        c.post('/caisse/mouvement', data={'sens': 'depense', 'categorie': cat, 'montant': m, 'mode': 'especes'})
    with cx() as x:
        b = pilotage.budget_mois(x, 1, MOIS)
    l = {x['code']: x for x in b['lignes']}
    assert set(l) == {'ca', 'loyer', 'transport'} and (l['ca']['reel'], l['ca']['ecart'], l['ca']['mauvais']) == (30000, 10000, False)
    assert (l['loyer']['prevu_c'], l['loyer']['ecart'], l['loyer']['mauvais']) == (6000 * AUJ.month, 1000, True)
    assert not l['transport']['a_budget'] and b['total']['reel'] == 7500 and b['total']['annee'] == 72000
    t = c.get('/budget').text
    assert '+' + M(1000) in t and 'non prévu' in t and 'Budget et paie' in c.get('/tableau').text


def test_budget_repris_de_l_annee_precedente(base):
    c = espace()
    assert 'Rien à reprendre' in msg(post(c, '/budget/reprendre', annee=AUJ.year, hausse='10'))
    with db.moteur().begin() as x:
        metier.mouvement(x, 1, 1, 'depense', 'banque', 'loyer', 'Loyer', 100000, date(AUJ.year - 1, 3, 5))
        metier.mouvement(x, 1, 1, 'depense', 'banque', 'transport', 'Taxi', 1000, date(AUJ.year - 1, 4, 5))
    post(c, '/budget/saisie', annee=AUJ.year, rubrique='transport', m=['7'] * 12)
    assert '1 rubrique remplie' in msg(post(c, '/budget/reprendre', annee=AUJ.year, hausse='10'))
    with cx() as x:
        b = pilotage.budget_annee(x, 1, AUJ.year)
    assert b['loyer'] == [0, 0, 110000] + [0] * 9 and b['transport'] == [7] * 12


# ------------------------------------------------------------------ paie
def test_paie_avances_et_preuve(base):
    c = espace()
    c.post('/societe/regles', data={'seuil_justificatif': '50000'})
    c.post('/caisse/mouvement', data={'sens': 'recette', 'categorie': 'apport', 'montant': '500000', 'mode': 'especes'})
    m, j = salarie(c), salarie(c, 'Joseph', 60000)
    assert 'Avance de ' + M(20000) in msg(post(c, f'/paie/personnel/{m}/avance', montant='20000', mode='especes', motif='école'))
    with cx() as x:
        e = pilotage.etat_paie(x, 1, MOIS)
    assert [(l['nom'], l['avances'], l['net']) for l in e['lignes']] == [('Joseph', 0, 60000), ('Mireille', 20000, 60000)]
    assert 'dépasse ce qui reste dû' in msg(preparer(c, dict(pid=m, salaire=80000, avances=20001)))
    assert 'dépassent le salaire' in msg(preparer(c, dict(pid=m, salaire=10000, retenues=11000)))
    assert not tous(db.paies)
    assert 'enregistré' in msg(preparer(c, dict(pid=m, salaire=80000, primes=5000, retenues=2000, avances=15000), dict(pid=j, salaire=0)))
    p = tous(db.paies)
    assert len(p) == 1 and p[0]['net'] == 68000                       # Joseph à 0 : pas de paie ce mois
    pid = p[0]['id']
    # reprendre l'état ne compte pas deux fois l'avance
    preparer(c, dict(pid=m, salaire=80000, primes=5000, retenues=2000, avances=20000), dict(pid=j, salaire=60000))
    assert [x['net'] for x in tous(db.paies)] == [63000, 60000]
    assert 'Photo de la preuve' in msg(post(c, f'/paie/{pid}/payer', montant='63000', mode='especes'))
    assert '63000' in msg(post(c, f'/paie/{pid}/payer', montant='63001', mode='especes', justificatif=JPEG))
    assert M(40000) in msg(post(c, f'/paie/{pid}/payer', montant='40000', mode='especes'))
    assert M(23000) in msg(post(c, f'/paie/{pid}/payer', montant='23000', mode='mtn_momo', reference='MP123'))
    assert soldes()['especes'] == 500000 - 20000 - 40000 and soldes()['mtn_momo'] == -23000
    # une paie payée ne change plus
    preparer(c, dict(pid=m, salaire=1))
    assert tous(db.paies)[0]['net'] == 63000 and 'déjà payé' in msg(post(c, f'/paie/{pid}/payer', montant='1', mode='especes'))
    d = tous(db.tresorerie, db.tresorerie.c.paie_id == pid)
    assert d[1]['categorie'] == 'salaires' and 'réf. MP123' in d[1]['libelle']
    # annuler un paiement rouvre le salaire ; une avance déjà reprise ne s'annule pas
    c.post(f'/tresorerie/{d[1]["id"]}/annuler')
    assert tous(db.paies)[0]['paye'] == 40000
    av = un(select(db.tresorerie.c.id).where(db.tresorerie.c.avance_id.isnot(None)))
    assert 'déjà reprise' in msg(post(c, f'/tresorerie/{av}/annuler')) and not tous(db.avances)[0]['annulee']
    for u in ('/paie/etat', f'/paie/{pid}/pdf'):
        r = c.get(u + ('?mois=' + MOIS if 'etat' in u else ''))
        assert r.content[:4] == b'%PDF', u
    assert 'Salaires à payer' in c.get('/tableau').text and M(83000) in c.get('/tableau').text
    assert c.get(f'/paie/{pid}').status_code == 200 and c.get(f'/paie/personnel?id={m}').status_code == 200


def test_avance_annulee_et_depart(base):
    c = espace()
    m = salarie(c)
    post(c, f'/paie/personnel/{m}/avance', montant='20000', mode='banque')
    post(c, f'/tresorerie/{tous(db.tresorerie)[0]["id"]}/annuler')
    with cx() as x:
        assert pilotage.solde_avances(x, 1).get(m, 0) == 0
    post(c, f'/paie/personnel/{m}/depart')
    with cx() as x:
        assert len(pilotage.etat_paie(x, 1, MOIS)['lignes']) == 1            # parti ce mois-ci : encore à payer
        s = (AUJ.replace(day=1) - timedelta(days=1))
        assert len(pilotage.etat_paie(x, 1, f'{s:%Y-%m}')['lignes']) == 1
    with db.moteur().begin() as x:
        x.execute(update(db.personnel).values(date_sortie=s))
    with cx() as x:
        assert not pilotage.etat_paie(x, 1, MOIS)['lignes']
    futur = f'{AUJ.year + 1}-01'
    assert 'pas encore commencé' in msg(preparer(c, dict(pid=m, salaire=1), mois=futur))


# ------------------------------------------------------------------ immobilisations
def bien(**kw):
    return {'valeur': 1200000, 'duree': 5, 'date': date(2025, 1, 1), 'sortie_le': None, **kw}


def test_amortissement_lineaire():
    p = pilotage.plan_amortissement(bien())
    assert [x['dotation'] for x in p] == [240000] * 5 and p[-1]['nette'] == 0
    p = pilotage.plan_amortissement(bien(date=date(2025, 7, 1)))                # moitié la première et la dernière année
    assert [x['dotation'] for x in p] == [120000, 240000, 240000, 240000, 240000, 120000]
    p = pilotage.plan_amortissement(bien(valeur=1000000, duree=3, date=date(2025, 3, 17)))
    assert sum(x['dotation'] for x in p) == 1000000 and p[-1]['nette'] == 0 and all(x['dotation'] >= 0 for x in p)
    assert pilotage.amorti(bien(), date(2025, 1, 31)) == 20000 == pilotage.amorti(bien(date=date(2025, 2, 1)), date(2025, 2, 28))
    assert pilotage.amorti(bien(), date(2025, 1, 30)) == 20000
    assert pilotage.amorti(bien(), date(2024, 12, 31)) == 0 and pilotage.amorti(bien(), date(2040, 1, 1)) == 1200000
    assert pilotage.amorti(bien(sortie_le=date(2025, 12, 31)), date(2030, 1, 1)) == 240000
    assert pilotage.plan_amortissement(bien(duree=0)) == [] and pilotage.amorti(bien(duree=0), date(2030, 1, 1)) == 0


def test_registre_des_immobilisations(base):
    c = espace()
    c.post('/caisse/mouvement', data={'sens': 'depense', 'categorie': 'investissement', 'montant': '119250', 'tva': '19250', 'mode': 'banque', 'libelle': 'Surjeteuse'})
    d = tous(db.tresorerie)[0]['id']
    t = c.get(f'/immobilisations?depense={d}').text
    assert 'Achats de matériel à mettre au registre' in t and 'value="100000"' in t
    vals = dict(nom='Surjeteuse', categorie='machine', date=f'{AUJ.year}-01-01', valeur='100000', duree='5', tresorerie_id=d, emplacement='Atelier')
    post(c, '/immobilisations', **vals)
    assert 'déjà dans le registre' in msg(post(c, '/immobilisations', **vals)) and 'à mettre au registre' not in c.get('/immobilisations').text
    post(c, '/immobilisations', nom='Terrain', categorie='terrain', date='2020-01-01', valeur='5000000', duree='9')
    b = tous(db.immobilisations)
    assert [x['numero'] for x in b] == ['IM-001', 'IM-002'] and b[1]['duree'] == 0
    for k, v in (('valeur', '0'), ('duree', '0'), ('categorie', 'x'), ('date', (AUJ + timedelta(days=1)).isoformat()), ('nom', '')):
        assert 'erreur=' in msg(post(c, '/immobilisations', **{**vals, 'tresorerie_id': '', k: v})), k
    i = b[0]['id']
    post(c, '/immobilisations', **{**vals, 'id': i, 'etat': 'panne'})
    assert 'En panne' in c.get(f'/immobilisations/{i}').text
    assert 'pourquoi' in msg(post(c, f'/immobilisations/{i}/sortir', motif=''))
    avant = soldes()['especes']
    post(c, f'/immobilisations/{i}/sortir', motif='Vendue', prix='30000', mode='especes', date=AUJ.isoformat())
    assert soldes()['especes'] == avant + 30000 and tous(db.immobilisations)[0]['etat'] == 'sorti'
    assert 'déjà sorti' in msg(post(c, f'/immobilisations/{i}/sortir', motif='x'))
    assert c.get('/immobilisations/pdf').content[:4] == b'%PDF' and 'Vendue' in c.get(f'/immobilisations/{i}').text


# ------------------------------------------------------------------ organisation
def test_modeles_de_documents(base):
    c = ouvrir()
    c.post('/societe/regles', data={'remise_max_employe': '12,5', 'seuil_justificatif': '10000', 'seuil_validation': '50000'})
    t = c.get('/organisation').text
    for code, (_, titre, _, _) in modeles_docs.MODELES.items():
        assert f'{code}.docx' in t
        assert c.get(f'/organisation/modeles/{code}.pdf').content[:4] == b'%PDF', code
        d = Document(io.BytesIO(c.get(f'/organisation/modeles/{code}.docx').content))
        assert d.paragraphs[0].text == titre and len(d.paragraphs) > 5
    d = Document(io.BytesIO(c.get('/organisation/modeles/ventes.docx').content))
    assert 'ne dépasse pas 12,5 %.' in '\n'.join(p.text for p in d.paragraphs)
    d = Document(io.BytesIO(c.get('/organisation/modeles/caisse.docx').content))
    assert M(50000, 'FCFA') in '\n'.join(p.text for p in d.paragraphs)
    for f in ('x.pdf', 'ventes.exe', '..%2Fventes.pdf'):
        assert c.get(f'/organisation/modeles/{f}', follow_redirects=False).status_code in (303, 404)


def test_bonnes_pratiques(base):
    c = espace()
    def etat():
        with cx() as x:
            soc = dict(x.execute(select(db.societes)).mappings().first())
            return pilotage.bonnes_pratiques(x, 1, soc)
    assert etat()['faits'] == 0
    c.post('/societe/regles', data={'seuil_justificatif': '10000', 'seuil_validation': '50000'})
    c.post('/caisse/cloture', data={'compte': '0'})
    c.post('/comptes/rapprochement', data={'mode': 'banque', 'solde': '0', 'solde_releve': '0'})
    a = article(c, 'Robe', 1000, stock=1, cout=5)
    c.post('/stocks/inventaire', data={f'c_{a}': '1'})
    post(c, '/budget/saisie', annee=AUJ.year, rubrique='loyer', m=['1'] * 12)
    post(c, '/organisation/contrats', fait='1')
    post(c, '/organisation/contrats', fait='1')
    assert 'inconnu' in msg(post(c, '/organisation/rien', fait='1'))
    e = etat()
    assert e['faits'] == 7, [x['titre'] for x in e['auto'] if not x['fait']]
    post(c, '/organisation/contrats')
    assert etat()['faits'] == 6
    membre(c, '', 'paul')
    assert not etat()['auto'][-1]['fait']


# ------------------------------------------------------------------ tableau de bord
def test_marges_par_modele_et_collection(base):
    c = ouvrir()
    r = article(c, 'Robe', 10000)
    c.post('/articles', data={'id': r, 'nom': 'Robe', 'type': 'produit', 'prix_vente': 10000, 'tva': 0, 'unite': 'pièce', 'collection': 'Fêtes'})
    c.post(f'/articles/{r}/variantes', data={'tailles': 'S,M'})
    v = [x for x in tous(db.articles) if x['modele_id'] == r]
    assert [x['collection'] for x in v] == ['Fêtes', 'Fêtes']
    for x in v:
        c.post('/stocks/entree', data={'article_id': x['id'], 'quantite': '10', 'cout': '4000'})
    s = article(c, 'Sac', 5000, stock=5, cout=1000)
    c.post('/vente', data={'art': [v[0]['id'], v[1]['id'], s], 'q': ['1', '2', '1'], 'mode': 'especes', 'canal': 'whatsapp'})
    c.post('/vente', data={'art': [s], 'q': ['1'], 'mode': 'especes', 'remise': '10', 'motif': 'fidèle'})
    with cx() as x:
        tb = metier.tableau_de_bord(x, 1, MOIS)
        p = pilotage.complements(x, 1, tb)
    assert [(m['nom'], m['quantite'], m['marge']) for m in p['modeles']] == [('Robe', 3, 18000), ('Sac', 2, 7500)]
    assert [(m['nom'], m['marge']) for m in p['collections']] == [('Fêtes', 18000)]
    assert sum(m['marge'] for m in p['modeles']) == tb['marge'] and p['total_remises'] == 500 and p['remises'][0]['nom'] == 'Awa'
    assert {k['canal']: k['ca'] for k in p['canaux']} == {'WhatsApp': 35000, 'Boutique': 4500}
    t = c.get('/tableau').text
    assert 'Par collection' in t and 'Fêtes' in t and 'Remises accordées' in t


# ------------------------------------------------------------------ transversal
def test_isolation_export_et_suppression(base):
    c, d = ouvrir(), espace(cle='DEMO-2', ident='autre@test.cm', raison='AUTRE SARL')
    a, n = article(c, 'Robe', 10000, stock=9, cout=1), client(c)
    facture(c, n, a, jours=40)
    m = salarie(c)
    post(c, f'/paie/personnel/{m}/avance', montant='1000', mode='banque')
    preparer(c, dict(pid=m, salaire=80000))
    pid = tous(db.paies)[0]['id']
    post(c, '/immobilisations', nom='Surjeteuse', categorie='machine', date='2025-01-01', valeur='100000', duree='5')
    i = tous(db.immobilisations)[0]['id']
    post(c, '/budget/saisie', annee=AUJ.year, rubrique='loyer', m=['5000'] * 12)
    post(c, f'/creances/{n}/relancer', message='Bonjour')
    post(c, '/organisation/contrats', fait='1')
    for u in (f'/creances/{n}', f'/paie/{pid}', f'/paie/{pid}/pdf', f'/immobilisations/{i}'):
        assert 'erreur=' in msg(d.get(u, follow_redirects=False)), u
    for u, v in ((f'/creances/{n}/relancer', {'message': 'x'}), (f'/paie/{pid}/payer', {'montant': '1', 'mode': 'banque'}), ('/paie/personnel', {'id': m, 'nom': 'X', 'salaire': '1', 'mode': 'especes'}),
                 (f'/paie/personnel/{m}/avance', {'montant': '1', 'mode': 'banque'}), (f'/immobilisations/{i}/sortir', {'motif': 'x'}), (f'/paie/personnel/{m}/depart', {})):
        assert 'erreur=' in msg(post(d, u, **v)), u
    assert 'introuvable' in msg(preparer(d, dict(pid=m, salaire=1)))
    for p in ('/creances', '/budget', '/paie', '/paie/personnel', '/immobilisations', '/organisation', '/tableau'):
        t = d.get(p)
        assert t.status_code == 200 and 'Mireille' not in t.text and 'Surjeteuse' not in t.text and 'Mme Ngo' not in t.text, p
        assert c.get(p).status_code == 200
    wb = openpyxl.load_workbook(io.BytesIO(c.get('/export/tout').content))
    assert {'Personnel', 'Paies', 'Avances sur salaire', 'Budget', 'Immobilisations', 'Relances clients', 'Bonnes pratiques'} <= set(wb.sheetnames)
    assert [r[1].value for r in wb['Personnel'].iter_rows() if r[1].value] == ['nom', 'Mireille']
    salarie(d, 'Paul')
    r = post(c, '/societe/supprimer', confirmation='BOUTIQUE TEST', mot_de_passe='motdepasse1')
    assert 'supprimés' in msg(r)
    for t in (db.personnel, db.paies, db.avances, db.budgets, db.immobilisations, db.relances, db.pratiques):
        assert all(x['societe_id'] == 2 for x in tous(t))
    assert [p['nom'] for p in tous(db.personnel)] == ['Paul']


def test_mise_a_jour_depuis_le_lot_2(base):
    """Une base du lot 2 reçoit les nouvelles colonnes ; un employé existant garde ses droits."""
    c = espace()
    c.post('/equipe', data={'nom': 'Moussa', 'identifiant': 'moussa', 'pin': '4321'})
    url = db.moteur().url.render_as_string(hide_password=False)
    with db.moteur().begin() as x:
        for t, cols in {'utilisateurs': ['fonction'], 'articles': ['collection'], 'tresorerie': ['paie_id', 'avance_id']}.items():
            for k in cols:
                x.execute(text(f'ALTER TABLE {t} DROP COLUMN {k}'))
        for t in ('paies', 'avances', 'personnel', 'budgets', 'immobilisations', 'relances', 'pratiques'):
            x.execute(text(f'DROP TABLE {t}'))
    db.moteur().dispose()
    db.reinitialiser(url)
    e = TestClient(app)
    e.post('/connexion', data={'identifiant': 'moussa', 'secret': '4321'})
    assert e.get('/caisse').status_code == e.get('/vente').status_code == e.get('/stocks').status_code == 200
    for p in ('/tableau', '/creances', '/budget', '/paie', '/immobilisations', '/organisation', '/equipe'):
        assert c.get(p).status_code == 200
