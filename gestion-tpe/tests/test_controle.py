"""Lot 1 « contrôle » : reçus, commandes, remises, comptes, dépenses, retours, livraisons, canaux, mise à jour de la base."""
import base64
import io
from datetime import date, timedelta

import openpyxl
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from app import db, metier
from app.main import app

from test_parcours import article, base, espace  # noqa: F401

AUJ = date.today()
JPEG = 'data:image/jpeg;base64,' + base64.b64encode(b'\xff\xd8\xff\xe0' + b'0' * 50).decode()


def employe(c, ident='moussa'):
    c.post('/equipe', data={'nom': 'Moussa', 'identifiant': ident, 'pin': '4321'})
    e = TestClient(app)
    e.post('/connexion', data={'identifiant': ident, 'secret': '4321'})
    return e


def client(c, nom='Mme Ngo'):
    c.post('/clients', data={'nom': nom, 'telephone': '699'})
    return un(select(db.clients.c.id).where(db.clients.c.nom == nom))


def un(q):
    with db.moteur().connect() as cx:
        return cx.execute(q).scalar()


def tous(t, *cond):
    with db.moteur().connect() as cx:
        return [dict(r) for r in cx.execute(select(t).where(*cond).order_by(t.c.id)).mappings()]


def soldes():
    with db.moteur().connect() as cx:
        return metier.soldes(cx, 1)


def ca():
    with db.moteur().connect() as cx:
        return metier.tableau_de_bord(cx, 1, f'{AUJ:%Y-%m}')


def ident_doc(r):
    return int(r.headers['location'].split('/')[2].split('?')[0])


def commande(c, cid, art, q=1, **kw):
    return c.post('/documents', data={'type': 'commande', 'client_id': cid, 'date': AUJ.isoformat(),
                                      'echeance': (AUJ + timedelta(days=7)).isoformat(), 'art': [art], 'des': ['Robe'],
                                      'q': [q], 'pu': ['1'], 'rem': ['0'], 'tva': ['0'], **kw}, follow_redirects=False)


def test_commande_avec_acompte(base):
    c = espace()
    a = article(c, 'Robe sur mesure', 40000, stock=3, cout=15000)
    cid, e = client(c), employe(c)
    # l'employé prend la commande : prix du catalogue imposé, acompte sur Orange Money
    r = commande(e, cid, a, note='Tour de taille 72', acompte='20000', mode='orange_money', canal='whatsapp')
    did = ident_doc(r)
    bc = tous(db.documents, db.documents.c.id == did)[0]
    assert bc['numero'] == f'BC-{AUJ.year}-0001' and bc['statut'] == 'recue' and bc['total_ttc'] == 47700 and bc['paye'] == 20000
    # argent en compte, mais ni chiffre d'affaires ni sortie de stock avant la livraison
    assert soldes()['orange_money'] == 20000 and ca()['ca_ht'] == 0
    assert un(select(db.articles.c.stock)) == 3
    m = tous(db.tresorerie)[0]
    assert m['recu'] == f'R-{AUJ.year}-0001' and m['categorie'] == 'acompte'
    assert c.get(f'/recus/{m["id"]}/pdf').content[:4] == b'%PDF' and c.get(f'/documents/{did}/pdf').content[:4] == b'%PDF'
    assert 'Tour de taille 72' in c.get(f'/documents/{did}').text
    assert 'Acompte à encaisser entre' in e.post(f'/documents/{did}/acompte', data={'montant': 99999, 'mode': 'especes'}).text
    e.post(f'/documents/{did}/avancer', data={'statut': 'prete'})
    # livraison par l'employé avec le solde
    r = e.post(f'/documents/{did}/livrer', data={'montant': '27700', 'mode': 'especes'}, follow_redirects=False)
    fid = ident_doc(r)
    f = tous(db.documents, db.documents.c.id == fid)[0]
    assert f['type'] == 'facture' and f['statut'] == 'valide' and f['paye'] == f['total_ttc'] == 47700 and f['canal'] == 'whatsapp'
    assert f['origine_id'] == did and un(select(db.documents.c.statut).where(db.documents.c.id == did)) == 'livree'
    assert ca()['ca_ht'] == 40000 and un(select(db.articles.c.stock)) == 2
    assert [x['recu'][-4:] for x in tous(db.tresorerie, db.tresorerie.c.document_id == fid)] == ['0001', '0002']
    # déjà livrée : rien ne peut être refait
    assert 'déjà livrée' in e.post(f'/documents/{did}/livrer', data={'montant': '0'}).text
    assert len(tous(db.documents, db.documents.c.type == 'facture')) == 1


def test_commande_retard_et_annulation(base):
    c = espace()
    a = article(c, 'Robe', 10000, type_='service')
    cid, e = client(c), employe(c)
    did = ident_doc(commande(c, cid, a, acompte='5000', mode='mtn_momo', pu=['10000'],
                             echeance=(AUJ - timedelta(days=2)).isoformat()))
    assert 'En retard' in c.get('/documents?type=commande&statut=retard').text and 'promise pour le' in c.get('/tableau').text
    assert 'R%C3%A9serv%C3%A9' in e.post(f'/documents/{did}/annuler-commande', data={}, follow_redirects=False).headers['location']
    c.post(f'/documents/{did}/annuler-commande', data={'motif': 'Cliente en voyage', 'mode': 'mtn_momo'})
    d = tous(db.documents, db.documents.c.id == did)[0]
    assert d['statut'] == 'annulee' and d['paye'] == 0 and soldes()['mtn_momo'] == 0
    assert 'En retard' not in c.get('/documents?type=commande').text.split('<table')[1]
    # commande annulée, acompte conservé
    did = ident_doc(commande(c, cid, a, acompte='5000', mode='especes', pu=['10000']))
    c.post(f'/documents/{did}/annuler-commande', data={'motif': 'Désistement', 'mode': ''})
    assert soldes()['especes'] == 5000 and 'acompte conservé' in tous(db.documents, db.documents.c.id == did)[0]['note']
    # sans client : refusée, et la saisie est réaffichée sans numéro de document
    r = c.post('/documents', data={'type': 'commande', 'date': AUJ.isoformat(), 'des': ['Robe'], 'q': ['1'], 'pu': ['1'], 'acompte': '10'})
    assert 'Choisissez le client' in r.text and 'name="id"' not in r.text


def test_devis_en_commande(base):
    c = espace()
    cid = client(c)
    did = ident_doc(c.post('/documents', data={'type': 'devis', 'client_id': cid, 'date': AUJ.isoformat(), 'des': ['Uniformes'],
                                               'q': ['10'], 'pu': ['5000'], 'tva': ['0'], 'livraison': '2000'}, follow_redirects=False))
    bid = ident_doc(c.post(f'/documents/{did}/convertir', data={'vers': 'commande'}, follow_redirects=False))
    b = tous(db.documents, db.documents.c.id == bid)[0]
    assert b['type'] == 'commande' and b['numero'].startswith('BC-') and b['origine_id'] == did
    assert [l['nature'] for l in tous(db.lignes, db.lignes.c.document_id == bid)] == ['', 'livraison']
    assert c.get(f'/documents/{bid}/modifier').status_code == 200


def test_remise_plafonnee(base):
    c = espace()
    a = article(c, 'Chemise', 10000, stock=10, cout=6000)
    e = employe(c)
    c.post('/societe/regles', data={'remise_max_employe': '10', 'seuil_justificatif': '0', 'seuil_validation': '0'})
    vente = {'art': [a], 'q': ['1'], 'mode': 'especes'}
    assert 'motif' in e.post('/vente', data={**vente, 'remise': '10'}).text
    e.post('/vente', data={**vente, 'remise': '10', 'motif': 'Cliente fidèle'})
    f = tous(db.documents)[-1]
    assert f['total_ht'] == 9000 and 'Cliente fidèle' in f['note']
    # au-dessus : rien n'est enregistré avant l'accord
    r = e.post('/vente', data={**vente, 'remise': '30', 'motif': 'Défaut', 'canal': 'whatsapp'})
    assert 'En attente' in r.text and len(tous(db.documents)) == 1 and un(select(db.articles.c.stock)) == 9
    dem = tous(db.demandes)[0]
    assert '1 demande' in c.get('/tableau').text and 'Remise de 30' in c.get('/demandes').text
    # l'employé ne peut pas s'accorder sa propre remise
    assert e.post(f'/demandes/{dem["id"]}/accepter', follow_redirects=False).headers['location'].startswith('/vente?erreur')
    c.post(f'/demandes/{dem["id"]}/accepter')
    f = tous(db.documents)[-1]
    moussa = un(select(db.utilisateurs.c.id).where(db.utilisateurs.c.nom == 'Moussa'))
    assert f['total_ht'] == 7000 and f['cree_par'] == moussa and f['canal'] == 'whatsapp' and un(select(db.articles.c.stock)) == 8
    assert 'déjà été traitée' in c.post(f'/demandes/{dem["id"]}/accepter').text and len(tous(db.documents)) == 2
    # refus : aucune vente
    e.post('/vente', data={**vente, 'remise': '50', 'motif': 'Ami'})
    c.post(f'/demandes/{tous(db.demandes)[-1]["id"]}/refuser')
    assert len(tous(db.documents)) == 2
    # en commande aussi, le plafond s'applique
    r = commande(e, client(c), a, rem=['40'])
    assert r.status_code == 200 and 'plafond' in r.text
    # registre du mois : 1 000 + 3 000 de remises
    with db.moteur().connect() as cx:
        k = metier.controles(cx, 1, *metier.periode_mois(f'{AUJ:%Y-%m}'))
    assert k['total_remises'] == 4000 and len(k['remises']) == 2
    # une demande d'une autre société est invisible
    e.post('/vente', data={**vente, 'remise': '50', 'motif': 'Ami'})
    c2 = espace('DEMO-B', 'b@b.ci', raison='AUTRE')
    did = tous(db.demandes)[-1]['id']
    assert 'Remise de' not in c2.get('/demandes').text and 'déjà été traitée' in c2.post(f'/demandes/{did}/accepter').text
    assert tous(db.demandes)[-1]['statut'] == 'attente'


def test_acceptation_impossible_reste_en_attente(base):
    c = espace()
    a = article(c, 'Sac', 10000, stock=1, cout=6000)
    e = employe(c)
    e.post('/vente', data={'art': [a], 'q': ['1'], 'mode': 'especes', 'remise': '20', 'motif': 'Ami'})
    c.post('/vente', data={'art': [a], 'q': ['1'], 'mode': 'especes'})
    assert 'Stock insuffisant' in c.post(f'/demandes/{tous(db.demandes)[0]["id"]}/accepter').text
    assert tous(db.demandes)[0]['statut'] == 'attente' and len(tous(db.documents)) == 1


def test_comptes_virement_rapprochement(base):
    c = espace()
    a = article(c, 'Savon', 1000, stock=50, cout=600)
    for mode in ('especes', 'orange_money', 'compte_perso'):
        c.post('/vente', data={'art': [a], 'q': ['10'], 'mode': mode})
    assert soldes() == {'especes': 11925, 'orange_money': 11925, 'mtn_momo': 0, 'mobile_money': 0, 'banque': 0, 'compte_perso': 11925}
    avant = ca()
    c.post('/comptes/virement', data={'de': 'compte_perso', 'vers': 'mtn_momo', 'montant': '11925'})
    c.post('/comptes/virement', data={'de': 'especes', 'vers': 'banque', 'montant': '5000'})
    assert soldes()['compte_perso'] == 0 and soldes()['mtn_momo'] == 11925 and soldes()['banque'] == 5000
    # un virement n'est ni une recette ni une dépense
    assert (ca()['recettes'], ca()['depenses']) == (avant['recettes'], avant['depenses']) == (35775, 0)
    assert 'Virement' not in c.get('/livres?sens=depense').text.split('<table')[1]
    assert 'insuffisant' in c.post('/comptes/virement', data={'de': 'banque', 'vers': 'especes', 'montant': '9000'}).text
    assert 'différents' in c.post('/comptes/virement', data={'de': 'banque', 'vers': 'banque', 'montant': '10'}).text
    mid = tous(db.tresorerie, db.tresorerie.c.categorie == 'virement_interne')[0]['id']
    assert 'virement inverse' in c.post(f'/tresorerie/{mid}/annuler').text
    # rapprochement : l'écart est signalé, le solde du kit ne bouge pas
    assert 'écart de' in c.post('/comptes/rapprochement', data={'mode': 'orange_money', 'solde': '11 000'}).text
    assert soldes()['orange_money'] == 11925 and '-925' in c.get('/controles').text
    assert 'identiques' in c.post('/comptes/rapprochement', data={'mode': 'orange_money', 'solde': '11925'}).text
    assert '-925' not in c.get('/controles').text
    assert 'relevé' in c.post('/comptes/rapprochement', data={'mode': 'banque', 'solde': ''}).text
    # apport et prélèvement
    c.post('/caisse/mouvement', data={'sens': 'recette', 'mode': 'banque', 'categorie': 'apport', 'montant': '100000'})
    c.post('/caisse/mouvement', data={'sens': 'depense', 'mode': 'banque', 'categorie': 'prelevement', 'montant': '30000'})
    with db.moteur().connect() as cx:
        g = metier.compte_gerant(cx, 1)
    assert (g['apports'], g['prelevements'], g['perso']) == (100000, 30000, 0)
    wb = openpyxl.load_workbook(io.BytesIO(c.get(f'/livres/export?periode={AUJ:%Y-%m}').content))
    entete = [x.value for x in wb['Livre des recettes'][4]]
    assert 'Orange Money' in entete and entete[-3:] == ['Total', 'dont TVA', 'Saisi par']


def test_depenses_photo_et_validation(base):
    c = espace()
    e = employe(c)
    c.post('/societe/regles', data={'remise_max_employe': '0', 'seuil_justificatif': '10 000', 'seuil_validation': '50000'})
    dep = {'sens': 'depense', 'mode': 'especes', 'categorie': 'transport', 'libelle': 'Taxi'}
    e.post('/caisse/mouvement', data={**dep, 'montant': '9999'})
    assert soldes()['especes'] == -9999
    for x in (e, c):
        assert 'Photo du reçu obligatoire' in x.post('/caisse/mouvement', data={**dep, 'montant': '10000'}).text
    assert 'format JPEG' in e.post('/caisse/mouvement', data={**dep, 'montant': '10000', 'justificatif': 'data:text/html;base64,PGI+'}).text
    assert 'illisible' in e.post('/caisse/mouvement', data={**dep, 'montant': '10000', 'justificatif': 'data:image/png;base64,PGI+'}).text
    e.post('/caisse/mouvement', data={**dep, 'montant': '10000', 'justificatif': JPEG})
    m = tous(db.tresorerie)[-1]
    r = c.get(f'/tresorerie/{m["id"]}/justificatif')
    assert r.headers['content-type'] == 'image/jpeg' and r.content[:2] == b'\xff\xd8'
    c2 = espace('DEMO-B', 'b@b.ci', raison='AUTRE')
    assert c2.get(f'/tresorerie/{m["id"]}/justificatif', follow_redirects=False).status_code == 303
    # un prélèvement n'a pas de reçu
    c.post('/caisse/mouvement', data={**dep, 'categorie': 'prelevement', 'montant': '20000'})
    assert soldes()['especes'] == -39999
    # grosse dépense d'un employé : attend l'accord ; celle du gérant passe
    r = e.post('/caisse/mouvement', data={**dep, 'montant': '60000', 'justificatif': JPEG})
    assert 'accord' in r.text and soldes()['especes'] == -39999
    did = tous(db.demandes)[0]['id']
    assert c.get(f'/demandes/{did}/justificatif').content[:2] == b'\xff\xd8' and 'voir la photo' in c.get('/demandes').text
    c.post(f'/demandes/{did}/accepter')
    assert soldes()['especes'] == -99999 and tous(db.tresorerie)[-1]['justificatif'] == JPEG
    # rubriques posées par le kit : jamais saisies à la main ; compte du gérant réservé au gérant
    assert 'rubrique' in e.post('/caisse/mouvement', data={**dep, 'categorie': 'virement_interne', 'montant': '10'}).text
    assert 'Réservé au gérant' in e.post('/caisse/mouvement', data={**dep, 'mode': 'compte_perso', 'montant': '10'}).text
    # la photo n'encombre pas l'export complet
    assert c.get('/export/tout').status_code == 200


def test_retours(base):
    c = espace()
    a = article(c, 'Pantalon', 10000, stock=10, cout=6000)
    cid = client(c)
    fid = ident_doc(c.post('/documents', data={'type': 'facture', 'client_id': cid, 'date': AUJ.isoformat(), 'art': [a], 'des': ['Pantalon'],
                                               'q': ['3'], 'pu': ['10000'], 'tva': ['0'], 'valider': '1'}, follow_redirects=False))
    c.post(f'/documents/{fid}/encaisser', data={'montant': '25000', 'mode': 'especes'})
    lid = tous(db.lignes)[0]['id']
    assert '3 au maximum' in c.post(f'/documents/{fid}/retour', data={f'r_{lid}': '4', 'mode': 'especes', 'motif': 'x'}).text
    # 1 rendu : 5 000 effacent le reste dû, 5 000 sont remboursés
    r = c.post(f'/documents/{fid}/retour', data={f'r_{lid}': '1', 'mode': 'especes', 'motif': 'Taille', 'stock': '1'})
    assert '5 000 FCFA à rendre' in r.text.replace('\u202f', ' ').replace('\xa0', ' ')
    f = tous(db.documents, db.documents.c.id == fid)[0]
    assert (f['avoir_ttc'], f['paye'], f['statut']) == (10000, 20000, 'valide') and soldes()['especes'] == 20000
    assert un(select(db.articles.c.stock)) == 8 and ca()['ca_ht'] == 20000 and ca()['total_impayes'] == 0 and ca()['marge'] == 8000
    with db.moteur().connect() as cx:
        mg = metier.marges_articles(cx, 1, AUJ.replace(day=1), AUJ)[0]
    assert (mg['quantite'], mg['ca'], mg['cout']) == (2, 20000, 12000)
    # 2e retour, article abîmé : pas de remise en stock
    c.post(f'/documents/{fid}/retour', data={f'r_{lid}': '2', 'mode': 'orange_money', 'motif': 'Abîmé'})
    assert un(select(db.articles.c.stock)) == 8 and soldes()['orange_money'] == -20000
    assert 'Retournée' in c.get(f'/documents/{fid}').text and '0 au maximum' in c.post(f'/documents/{fid}/retour', data={f'r_{lid}': '1'}).text
    assert 'déjà été retournés' in c.post(f'/documents/{fid}/avoir', data={}).text
    # annuler le remboursement le remet dans les paiements reçus
    mid = tous(db.tresorerie)[-1]['id']
    c.post(f'/tresorerie/{mid}/annuler')
    assert un(select(db.documents.c.paye).where(db.documents.c.id == fid)) == 20000
    assert 'Retouche sur F-' in c.get(f'/documents/nouveau?type=facture&retouche={fid}').text


def test_livraison_canal_offert(base):
    c = espace()
    a = article(c, 'Sac', 10000, stock=10, cout=4000)
    c.post('/vente', data={'art': [a], 'q': ['1'], 'mode': 'especes', 'canal': 'whatsapp', 'livraison': '1500', 'livreur': 'Paul',
                           'remise': '10'})
    f = tous(db.documents)[0]
    lgs = tous(db.lignes)
    # la remise ne touche pas la livraison
    assert [l['nature'] for l in lgs] == ['', 'livraison'] and lgs[1]['remise'] == 0 and lgs[0]['remise'] == 10
    assert f['canal'] == 'whatsapp' and f['livreur'] == 'Paul' and f['total_ttc'] == 10733 + 1500
    c.post('/caisse/mouvement', data={'sens': 'depense', 'mode': 'especes', 'categorie': 'livraison', 'tiers': 'paul', 'montant': '2000'})
    c.post('/stocks/offert', data={'article_id': a, 'quantite': '2', 'beneficiaire': 'Influenceuse', 'motif': 'Partenariat'})
    assert un(select(db.articles.c.stock)) == 7
    with db.moteur().connect() as cx:
        k = metier.controles(cx, 1, AUJ.replace(day=1), AUJ)
    assert k['livreurs'] == [{'nom': 'Paul', 'nb': 1, 'facture': 1500, 'paye': 2000}]
    assert k['total_offerts'] == 8000 and k['canaux'] == [{'canal': 'WhatsApp', 'ca': 9000 + lgs[1]['prix'], 'nb': 1}]
    assert 'Stock insuffisant' in c.post('/stocks/offert', data={'article_id': a, 'quantite': '99', 'beneficiaire': 'X'}).text
    # brouillon avec livraison : la ligne revient dans son champ, sans doublon à l'enregistrement
    cid = client(c)
    d = {'type': 'facture', 'client_id': cid, 'date': AUJ.isoformat(), 'art': [a], 'des': ['Sac'], 'q': ['1'], 'pu': ['10000'],
         'tva': ['0'], 'livraison': '1500', 'canal': 'evenement'}
    fid = ident_doc(c.post('/documents', data=d, follow_redirects=False))
    page = c.get(f'/documents/{fid}/modifier').text
    assert 'name="livraison" inputmode="numeric" value="1500"' in page
    c.post('/documents', data={**d, 'id': fid})
    assert len(tous(db.lignes, db.lignes.c.document_id == fid)) == 2
    for p in ['/comptes', '/demandes', '/controles', '/stocks', '/caisse', '/societe', '/tableau', '/vente', '/clients',
              '/documents/nouveau?type=commande', '/documents/nouveau?type=devis', '/recherche?q=sac']:
        assert c.get(p).status_code == 200, p


def test_droits_employe(base):
    c = espace()
    e = employe(c)
    for p in ['/comptes', '/controles', '/documents/nouveau?type=facture']:
        assert e.get(p, follow_redirects=False).status_code == 303, p
    for p in ['/documents/nouveau?type=commande', '/documents?type=commande', '/demandes', '/caisse', '/vente', '/stocks']:
        assert e.get(p).status_code == 200, p
    for p in ['/comptes/virement', '/comptes/rapprochement', '/societe/regles', '/stocks/offert']:
        assert e.post(p, data={}, follow_redirects=False).headers['location'].startswith('/vente?erreur'), p


def test_montant_en_lettres():
    from app.pdf import en_lettres
    assert en_lettres(47700) == 'quarante-sept mille sept cents'
    assert en_lettres(280000) == 'deux cent quatre-vingt mille'
    assert en_lettres(1000071) == 'un million soixante-et-onze'


def test_base_existante_mise_a_jour(base):
    """La base en production date d'avant ce lot : les colonnes s'ajoutent sans toucher aux données."""
    c = espace()
    a = article(c, 'Savon', 1000, stock=50, cout=600)
    c.post('/vente', data={'art': [a], 'q': ['10'], 'mode': 'mobile_money'})
    nouvelles = {'societes': ['remise_max_employe', 'seuil_justificatif', 'seuil_validation'],
                 'documents': ['avoir_ttc', 'canal', 'livreur'], 'lignes': ['nature', 'ligne_origine_id'],
                 'tresorerie': ['recu', 'justificatif']}
    with db.moteur().begin() as cx:
        cx.execute(text('DROP INDEX uq_recu'))
        cx.execute(text('DROP TABLE demandes'))
        cx.execute(text('DROP TABLE rapprochements'))
        for t, cols in nouvelles.items():
            for col in cols:
                cx.execute(text(f'ALTER TABLE {t} DROP COLUMN {col}'))
    db.moteur().dispose()
    db.reinitialiser()
    d = tous(db.documents)[0]
    assert d['canal'] == 'boutique' and d['avoir_ttc'] == 0 and d['total_ttc'] == 11925 and soldes()['mobile_money'] == 11925
    assert tous(db.societes)[0]['seuil_validation'] == 0
    for p in ['/tableau', '/vente', '/caisse', '/comptes', '/controles', '/livres', f'/documents/{d["id"]}', f'/documents/{d["id"]}/pdf']:
        assert c.get(p).status_code == 200, p
    c.post('/vente', data={'art': [a], 'q': ['1'], 'mode': 'especes'})
    assert tous(db.tresorerie)[-1]['recu'] == f'R-{AUJ.year}-0001'
    db.reinitialiser()  # une seconde ouverture ne change rien
    assert len(tous(db.documents)) == 2
