"""Lot 2, option « Atelier » : lieux, dépôt-vente, achats, fiches techniques, fabrication, variantes, soldes, scan."""
from datetime import timedelta
from urllib.parse import unquote

from sqlalchemy import select, text, update

from app import atelier, db, metier

from test_controle import AUJ, client, commande, employe, ident_doc, soldes, tous, un
from test_parcours import article, base, espace  # noqa: F401


def msg(r):
    return unquote(r.headers['location'])


def post(c, url, **d):
    return c.post(url, data=d, follow_redirects=False)


def ouvrir(**kw):
    c = espace(**kw)
    c.post('/societe/atelier', data={'atelier': '1', 'reception_separee': '1', 'cout_horaire': '1200'})
    return c


def matiere(c, nom, stock=0, cout=0, **kw):
    c.post('/articles', data={'nom': nom, 'type': 'produit', 'prix_vente': 0, 'tva': 0, 'unite': 'mètre', 'nature': 'matiere',
                              'stock_initial': stock, 'prix_achat': cout, **kw})
    return un(select(db.articles.c.id).where(db.articles.c.nom == nom))


def lieu(c, nom, type_, **kw):
    c.post('/lieux', data={'nom': nom, 'type': type_, **kw})
    return un(select(db.lieux.c.id).where(db.lieux.c.nom == nom))


def fournisseur(c, nom='Tissus Mokolo'):
    c.post('/fournisseurs', data={'nom': nom, 'telephone': '677'})
    return un(select(db.fournisseurs.c.id).where(db.fournisseurs.c.nom == nom))


def stock(aid, lieu_id=None):
    with db.moteur().connect() as cx:
        return metier.quantite_lieu(cx, metier.article(cx, 1, aid), lieu_id)


def total(aid):
    return un(select(db.articles.c.stock).where(db.articles.c.id == aid))


def magasin():
    return un(select(db.lieux.c.id).where(db.lieux.c.principal.is_(True)))


def test_option_invisible_sans_activation(base):
    c = espace()
    a = article(c, 'Savon', 1000, stock=5, cout=600)
    for p in ['/achats', '/fabrication', '/lieux', '/modeles', '/stocks/ancien', '/fournisseurs', f'/articles/{a}']:
        assert msg(c.get(p, follow_redirects=False)).startswith('/societe'), p
    t = c.get('/tableau').text
    assert '/fabrication' not in t and 'Scanner' not in c.get('/vente').text and 'Nature du stock' not in c.get('/articles').text
    c.post('/societe/atelier', data={'atelier': '1', 'reception_separee': '1'})
    assert '/fabrication' in c.get('/tableau').text and [l['nom'] for l in tous(db.lieux)] == ['Magasin', 'Défectueux']
    c.post('/societe/atelier', data={})
    c.post('/societe/atelier', data={'atelier': '1'})
    assert len(tous(db.lieux)) == 2 and tous(db.societes)[0]['reception_separee'] is False


def test_lieux_et_transferts(base):
    c = ouvrir()
    e, a = employe(c), article(c, 'Robe', 10000, stock=10, cout=4000)
    show = lieu(c, 'Show-room Akwa', 'showroom', responsable='Linda')
    r = post(e, '/transferts', de_id=magasin(), vers_id=show, art=[a], q=['4'])
    assert f'T-{AUJ.year}-0001' in msg(r)
    assert (total(a), stock(a), stock(a, show)) == (10, 6, 4)
    assert 'il en reste 6 à « Magasin »' in e.post('/transferts', data={'de_id': magasin(), 'vers_id': show, 'art': [a], 'q': ['7']}).text
    assert (stock(a), stock(a, show), len(tous(db.transferts))) == (6, 4, 1)
    # vente : le stock sort du lieu choisi, et un lieu ne vend pas ce qu'il n'a pas
    assert 'il en reste 4' in msg(post(c, '/vente', art=[a], q=['5'], mode='especes', lieu_id=show))
    c.post('/vente', data={'art': [a], 'q': ['3'], 'mode': 'especes', 'lieu_id': show})
    assert (total(a), stock(a), stock(a, show)) == (7, 6, 1)
    # le retour revient là d'où l'article est parti
    f = tous(db.documents)[0]
    c.post(f'/documents/{f["id"]}/avoir', data={'motif': 'erreur'})
    assert (total(a), stock(a, show)) == (10, 4)
    # inventaire d'un seul lieu
    c.post('/stocks/inventaire', data={'lieu_id': show, f'a_{a}': '3'})
    assert (total(a), stock(a), stock(a, show)) == (9, 6, 3)
    assert 'contient encore du stock' in msg(post(c, '/lieux', id=show, fermer='1'))
    post(c, '/transferts', de_id=show, vers_id=magasin(), art=[a], q=['3'])
    assert 'fermé' in msg(post(c, '/lieux', id=show, fermer='1')) and stock(a) == 9
    assert c.get('/transferts/1/pdf').content[:4] == b'%PDF'
    # les transferts ne touchent ni le coût des ventes ni la marge
    with db.moteur().connect() as cx:
        assert metier.cout_ventes(cx, 1, AUJ, AUJ) == 0


def test_depot_vente(base):
    c = ouvrir()
    a = article(c, 'Robe', 10000, stock=10, cout=4000)
    d = lieu(c, 'Boutique Chic', 'depot', commission='20')
    post(c, '/transferts', de_id=magasin(), vers_id=d, art=[a], q=['6'])
    with db.moteur().connect() as cx:
        assert metier.tableau_de_bord(cx, 1, f'{AUJ:%Y-%m}')['ca_ht'] == 0
    assert 'n’en détient que 6' in msg(post(c, f'/lieux/{d}/ventes', **{f'v_{a}': '7'}))
    r = post(c, f'/lieux/{d}/ventes', **{f'v_{a}': '2'})
    f = tous(db.documents)[0]
    assert ident_doc(r) == f['id'] and f['canal'] == 'partenaire' and f['client_nom'] == 'Boutique Chic'
    assert f['total_ht'] == 16000 and f['total_ttc'] == 19080 and f['commission'] == 23850 - 19080 and f['paye'] == 0
    assert (total(a), stock(a, d)) == (8, 4) and soldes()['especes'] == 0
    c.post(f'/documents/{f["id"]}/encaisser', data={'montant': 19080, 'mode': 'orange_money'})
    assert soldes()['orange_money'] == 19080
    post(c, '/transferts', de_id=d, vers_id=magasin(), art=[a], q=['4'])   # invendus repris
    assert (total(a), stock(a), stock(a, d)) == (8, 8, 0)
    assert 'Commission gardée' in c.get(f'/lieux/{d}').text and c.get('/transferts/1/pdf').status_code == 200
    # le dépôt n'est pas un lieu de vente au comptoir
    assert f'value="{d}"' not in c.get('/vente').text


def test_achat_reception_paiement(base):
    c = ouvrir()
    e, f = employe(c), fournisseur(c)
    t = matiere(c, 'Wax', stock=10, cout=1000, unite_achat='rouleau', coef_achat='50')
    r = post(e, '/achats', fournisseur_id=f, art=[t], q=['2'], prix=['60000'])
    aid = int(msg(r).split('/')[2].split('?')[0])
    a = lambda: tous(db.achats, db.achats.c.id == aid)[0]
    assert a()['statut'] == 'a_valider' and a()['numero'] == f'BCF-{AUJ.year}-0001' and a()['total_ttc'] == 120000
    ligne = tous(db.achat_lignes)[0]['id']
    # ni réception ni paiement avant l'accord, ni paiement avant la réception
    assert 'n’attend pas' in msg(post(c, f'/achats/{aid}/recevoir', **{f'ok_{ligne}': '2', 'version': 0}))
    assert msg(post(e, f'/achats/{aid}/valider')).startswith('/vente?erreur')
    c.post(f'/achats/{aid}/valider')
    assert 'après la réception' in msg(post(c, f'/achats/{aid}/payer', montant='1000', mode='especes'))
    # l'acheteur ne contrôle pas sa propre livraison
    assert 'un autre membre' in msg(post(e, f'/achats/{aid}/recevoir', **{f'ok_{ligne}': '2', 'version': 0}))
    r = post(c, f'/achats/{aid}/recevoir', **{f'ok_{ligne}': '1', f'ko_{ligne}': '1', 'version': 0, 'note': 'Un rouleau taché'})
    assert 'avec un écart' in msg(r) and 'Wax : 1 reçu sur 2, 1 refusé' in msg(r)
    assert a()['statut'] == 'partielle' and a()['recu_ttc'] == 60000 and total(t) == 60
    assert round(un(select(db.articles.c.cump).where(db.articles.c.id == t)), 2) == round((10 * 1000 + 50 * 1200) / 60, 2)
    # double envoi du même formulaire : rien n'entre deux fois
    assert 'vient déjà' in msg(post(c, f'/achats/{aid}/recevoir', **{f'ok_{ligne}': '1', 'version': 0})) and total(t) == 60
    c.post('/societe/regles', data={'seuil_justificatif': '50000'})
    assert 'Photo du reçu' in msg(post(c, f'/achats/{aid}/payer', montant='60000', mode='especes'))
    c.post(f'/achats/{aid}/payer', data={'montant': '40000', 'mode': 'especes'})
    assert 'entre 1 et 20000' in msg(post(c, f'/achats/{aid}/payer', montant='20001', mode='especes'))
    m = tous(db.tresorerie)[-1]
    assert m['categorie'] == 'achats_matieres' and m['montant'] == 40000 and a()['paye'] == 40000 and soldes()['especes'] == -40000
    c.post(f'/tresorerie/{m["id"]}/annuler')
    assert a()['paye'] == 0 and soldes()['especes'] == 0
    c.post(f'/achats/{aid}/arreter')
    assert a()['statut'] == 'close'
    assert c.get('/receptions/1/pdf').content[:4] == b'%PDF' and c.get(f'/achats/{aid}/pdf').content[:4] == b'%PDF'
    assert 'Un rouleau taché' in c.get(f'/achats/{aid}').text and 'Wax : 1 sur 2' in c.get('/controles').text


def test_achat_mixte_reparti_entre_rubriques(base):
    c = ouvrir()
    f, t, s = fournisseur(c), matiere(c, 'Fil'), article(c, 'Sac', 5000)
    aid = int(msg(post(c, '/achats', fournisseur_id=f, art=[t, s], q=['3', '1'], prix=['1000', '7000'], tva='10')).split('/')[2].split('?')[0])
    ls = [x['id'] for x in tous(db.achat_lignes)]
    # seul dans l'espace : le gérant peut contrôler lui-même, et le mois le signale
    post(c, f'/achats/{aid}/recevoir', version=0, **{f'ok_{ls[0]}': '3', f'ok_{ls[1]}': '1'})
    c.post(f'/achats/{aid}/payer', data={'montant': '11000', 'mode': 'banque'})
    m = {x['categorie']: (x['montant'], x['tva']) for x in tous(db.tresorerie)}
    assert m == {'achats_matieres': (3300, 300), 'achats_marchandises': (7700, 700)}
    assert tous(db.achats)[0]['statut'] == 'recue' and tous(db.achats)[0]['paye'] == 11000
    assert 'par la même personne' in c.get('/controles').text


def test_prix_fournisseurs_et_reapprovisionnement(base):
    c = ouvrir()
    f1, f2 = fournisseur(c), fournisseur(c, 'Chez Ali')
    t = matiere(c, 'Wax', stock=20, cout=1000, unite_achat='rouleau', coef_achat='50', seuil_alerte='30', seuil_max='200')
    c.post(f'/fournisseurs/{f1}/prix', data={'article_id': t, 'prix': '55000'})
    c.post(f'/fournisseurs/{f2}/prix', data={'article_id': t, 'prix': '52000'})
    c.post(f'/fournisseurs/{f1}/prix', data={'article_id': t, 'prix': '50000'})
    with db.moteur().connect() as cx:
        o = atelier.comparer_prix(cx, 1)[0]['offres']
        assert [(x['fournisseur_id'], x['prix'], x['avant']) for x in o] == [(f1, 50000, 55000), (f2, 52000, None)]
        g = atelier.reapprovisionner(cx, 1)
    assert g[0]['fournisseur_id'] == f1 and g[0]['lignes'][0]['q'] == 4 and g[0]['total'] == 200000   # 180 m manquants = 4 rouleaux
    assert '"q": 4' in c.get(f'/achats/nouveau?reappro=1&fournisseur={f1}').text
    post(c, '/achats', fournisseur_id=f1, art=[t], q=['4'], prix=['50000'])
    with db.moteur().connect() as cx:
        assert atelier.reapprovisionner(cx, 1) == []     # déjà en route
    assert len(tous(db.prix_fournisseurs)) == 3          # même prix : pas de doublon


def test_fiche_et_fabrication(base):
    c = ouvrir()
    e = employe(c)
    t, b = matiere(c, 'Wax', stock=20, cout=1500), matiere(c, 'Bouton', stock=100, cout=50)
    r = article(c, 'Robe Awa', 15000)
    c.post(f'/modeles/{r}', data={'art': [t, b], 'q': ['3', '5'], 'minutes': '120', 'autres': '250'})
    with db.moteur().connect() as cx:
        f = atelier.fiche(cx, 1, metier.article(cx, 1, r), 1200)
    assert (f['matieres'], f['mo'], f['cout'], f['marge']) == (4750, 2400, 7400, 7600)
    # le tissu augmente : le coût suit sans rien ressaisir
    c.post('/stocks/entree', data={'article_id': t, 'quantite': '20', 'cout': '2500'})
    with db.moteur().connect() as cx:
        assert atelier.fiche(cx, 1, metier.article(cx, 1, r), 1200)['matieres'] == 3 * 2000 + 250
    c.post('/fabrication/equipe', data={'nom': 'Mireille', 'metier': 'Couture'})
    cid = client(c)
    did = ident_doc(commande(c, cid, r, q=2, pu=['15000']))
    oid = int(msg(post(c, '/fabrication', article_id=r, quantite='2', art=[t, b], q=['6', '10'], artisan_id=1, document_id=did, lancer='0',
                       date_limite=(AUJ - timedelta(days=1)).isoformat())).split('/')[2].split('?')[0])
    assert total(t) == 40 and tous(db.ordres)[0]['main_oeuvre'] == 2400
    assert 'en retard' in c.get('/fabrication').text and 'Robe Awa' in c.get(f'/documents/{did}').text
    e.post(f'/fabrication/{oid}/lancer')
    assert (total(t), total(b)) == (34, 90) and tous(db.documents)[0]['statut'] == 'en_cours'
    assert 'déjà été faite' in msg(post(e, f'/fabrication/{oid}/lancer')) and total(t) == 34
    ls = {x['article_id']: x['id'] for x in tous(db.ordre_lignes)}
    assert 'chutes' in msg(post(e, f'/fabrication/{oid}/terminer', produit='1', rebuts='1', **{f'u_{ls[t]}': '5', f'c_{ls[t]}': '6'}))
    assert tous(db.ordres)[0]['statut'] == 'en_cours'
    e.post(f'/fabrication/{oid}/terminer', data={'produit': '1', 'rebuts': '1', f'u_{ls[t]}': '5,5', f'c_{ls[t]}': '0,5', f'u_{ls[b]}': '10'})
    o = tous(db.ordres)[0]
    cout = 5.5 * 2000 + 500 + 2 * (2400 + 250)
    assert o['statut'] == 'termine' and o['cout_total'] == cout == 16800
    assert total(t) == 34.5 and total(r) == 1 and un(select(db.articles.c.cump).where(db.articles.c.id == r)) == cout
    assert 'déjà été faite' in msg(post(e, f'/fabrication/{oid}/terminer', produit='1')) and total(r) == 1
    # l'employé ne voit pas les coûts
    assert 'Coût' not in e.get(f'/fabrication/{oid}').text and 'Coût par pièce' in c.get(f'/fabrication/{oid}').text
    assert msg(e.get(f'/modeles/{r}', follow_redirects=False)).startswith('/vente')
    p = c.get('/controles').text
    assert 'rebut(s) de Robe Awa' in p and 'Chutes de matières' in p
    assert c.get(f'/fabrication/{oid}/pdf').content[:4] == b'%PDF' and '4 800' in c.get('/fabrication/equipe').text.replace('\u202f', ' ').replace('\xa0', ' ')


def test_fabrication_manque_annulation_et_lieux(base):
    c = ouvrir()
    t, r = matiere(c, 'Wax', stock=10, cout=1000), article(c, 'Robe', 9000)
    at = lieu(c, 'Atelier Bali', 'atelier')
    d = dict(article_id=r, quantite='2', art=[t], q=['6'], lieu_id=at, lieu_entree_id=magasin(), lancer='1')
    assert 'il manque 6 mètre' in c.post('/fabrication', data=d).text and not tous(db.ordres)
    post(c, '/transferts', de_id=magasin(), vers_id=at, art=[t], q=['6'])
    c.post('/fabrication', data=d)
    assert (total(t), stock(t, at)) == (4, 0)
    c.post(f'/fabrication/{tous(db.ordres)[0]["id"]}/annuler')
    assert (total(t), stock(t, at)) == (10, 6) and tous(db.ordres)[0]['statut'] == 'annule'
    assert 'Un produit ne peut pas' in c.post(f'/modeles/{r}', data={'art': [r], 'q': ['1']}).text
    # sans fiche ni matière : refusé, la saisie est réaffichée
    assert 'au moins une matière' in c.post('/fabrication', data={'article_id': r, 'quantite': '1'}).text


def test_variantes_codes_et_etiquettes(base):
    c = ouvrir()
    r = article(c, 'Robe Awa', 15000, stock=1, cout=5000)
    assert 'encore 1 en stock' in msg(post(c, f'/articles/{r}/variantes', tailles='S, M'))
    c.post('/stocks/inventaire', data={f'a_{r}': '0'})
    t = matiere(c, 'Wax', stock=10, cout=1000)
    c.post(f'/modeles/{r}', data={'art': [t], 'q': ['3']})
    assert '4 variantes' in msg(post(c, f'/articles/{r}/variantes', tailles='S, M, s', couleurs='Noir; Rouge'))
    assert '1 variante' in msg(post(c, f'/articles/{r}/variantes', tailles='S, L', couleurs='Noir'))
    vs = tous(db.articles, db.articles.c.modele_id == r)
    assert [v['nom'] for v in vs][:2] == ['Robe Awa · S · Noir', 'Robe Awa · S · Rouge'] and len(vs) == 5 and vs[0]['nature'] == 'fini'
    v = vs[0]['id']
    with db.moteur().connect() as cx:      # la variante hérite de la fiche du modèle
        assert atelier.fiche(cx, 1, metier.article(cx, 1, v))['matieres'] == 3000
    c.post('/stocks/entree', data={'article_id': v, 'quantite': '4', 'cout': '6000'})
    p = c.get('/vente').text
    assert f'data-choix="{r}"' in p and f'data-id="{r}"' not in p and f'"code": "KG{v:06d}"' in p and 'Wax' not in p
    c.post('/vente', data={'art': [v], 'q': ['1'], 'mode': 'especes'})
    assert total(v) == 3
    # le modèle n'est plus stockable ; son prix se répercute à la demande
    assert 'est un modèle' in c.post('/transferts', data={'de_id': magasin(), 'vers_id': 2, 'art': [r], 'q': ['1']}).text
    base_ = {'type': 'produit', 'nom': 'Robe Awa', 'tva': '19.25', 'nature': 'fini', 'unite': 'unité'}
    c.post('/articles', data={**base_, 'id': r, 'prix_vente': '18000', 'propager': '1'})
    assert {x['prix_vente'] for x in tous(db.articles, db.articles.c.modele_id == r)} == {18000}
    c.post('/articles', data={**base_, 'id': v, 'nom': 'S', 'prix_vente': '18000', 'code': '6181'})
    assert 'déjà utilisé' in msg(post(c, '/articles', **{**base_, 'id': vs[1]['id'], 'nom': 'M', 'prix_vente': '1', 'code': '6181'}))
    pdf = c.post('/stocks/etiquettes', data={f'n_{v}': '30', 'prix': '1'})
    assert pdf.content[:4] == b'%PDF' and pdf.content.count(b'/Type /Page\n') == 2
    assert 'combien' in msg(post(c, '/stocks/etiquettes', **{f'n_{v}': ''}))


def test_stock_ancien_solde_et_perte(base):
    c = ouvrir()
    e, a = employe(c), article(c, 'Boubou', 20000, stock=10, cout=8000)
    c.post('/stocks/entree', data={'article_id': a, 'quantite': '5', 'cout': '8000'})
    with db.moteur().begin() as cx:
        cx.execute(update(db.stock_mvts).where(db.stock_mvts.c.quantite == 10).values(date=AUJ - timedelta(days=400)))
    c.post('/vente', data={'art': [a], 'q': ['7'], 'mode': 'especes'})
    post(c, '/transferts', de_id=magasin(), vers_id=2, art=[a], q=['1'])      # un défectueux mis de côté
    with db.moteur().connect() as cx:
        vieux, tot = atelier.anciennete(cx, 1)
    assert vieux[0]['douze'] == 2 and vieux[0]['jours'] == 400 and tot == {'recent': 40000, 'six': 0, 'douze': 16000, 'defectueux': 8000}
    assert msg(post(e, f'/articles/{a}/solde', prix='1')).startswith('/vente?erreur')
    assert 'inférieur au prix normal' in msg(post(c, f'/articles/{a}/solde', prix='20000'))
    c.post(f'/articles/{a}/solde', data={'prix': '12000', 'fin': AUJ.isoformat()})
    e.post('/vente', data={'art': [a], 'q': ['1'], 'mode': 'especes'})
    assert tous(db.documents)[-1]['total_ht'] == 12000
    with db.moteur().begin() as cx:
        cx.execute(update(db.articles).values(solde_fin=AUJ - timedelta(days=1)))
    e.post('/vente', data={'art': [a], 'q': ['1'], 'mode': 'especes'})
    assert tous(db.documents)[-1]['total_ht'] == 20000
    c.post('/stocks/perte', data={'article_id': a, 'quantite': '1', 'motif': 'Brûlé', 'lieu_id': 2})
    assert total(a) == 5 and stock(a, 2) == 0 and 'Brûlé' in c.get('/controles').text
    with db.moteur().connect() as cx:
        assert metier.cout_ventes(cx, 1, AUJ, AUJ) == 9 * 8000      # la perte n'est pas une vente


def test_remise_validee_garde_le_lieu(base):
    c = ouvrir()
    e, a = employe(c), article(c, 'Robe', 10000, stock=5, cout=4000)
    show = lieu(c, 'Akwa', 'showroom')
    post(c, '/transferts', de_id=magasin(), vers_id=show, art=[a], q=['2'])
    e.post('/vente', data={'art': [a], 'q': ['1'], 'mode': 'especes', 'remise': '10', 'motif': 'fidèle', 'lieu_id': show})
    c.post('/demandes/1/accepter')
    assert (stock(a), stock(a, show)) == (3, 1)


def test_societes_separees_pages_export_suppression(base):
    c = ouvrir()
    t, r, f = matiere(c, 'Wax', stock=10, cout=1000), article(c, 'Robe', 9000, stock=2, cout=100), fournisseur(c)
    d = lieu(c, 'Partenaire', 'depot', commission='10')
    c.post(f'/modeles/{r}', data={'art': [t], 'q': ['2']})
    c.post('/fabrication', data={'article_id': r, 'quantite': '1', 'art': [t], 'q': ['2'], 'lancer': '1'})
    c.post('/achats', data={'fournisseur_id': f, 'art': [t], 'q': ['1'], 'prix': ['900']})
    post(c, '/transferts', de_id=magasin(), vers_id=d, art=[r], q=['1'])
    pages = ['/achats', '/achats/1', '/achats/nouveau', '/achats/a-commander', '/fournisseurs', f'/fournisseurs/{f}', '/fabrication', '/fabrication/1',
             f'/fabrication/nouveau?article={r}', '/fabrication/equipe', '/modeles', f'/modeles/{r}', '/lieux', f'/lieux/{d}', '/transferts/nouveau',
             f'/articles/{r}', '/articles', '/stocks', '/stocks?nature=matiere', '/stocks/ancien', '/stocks/etiquettes', f'/stocks/inventaire?lieu={d}',
             '/vente', '/tableau', '/controles', '/societe', '/export/tout', '/documents/nouveau?type=commande']
    for p in pages:
        assert c.get(p, follow_redirects=False).status_code == 200, p
    e = employe(c)
    for p in ['/achats', '/achats/1', '/achats/nouveau', '/fabrication', '/fabrication/1', '/lieux', f'/lieux/{d}', '/transferts/nouveau',
              '/stocks', '/stocks/etiquettes', '/vente']:
        assert e.get(p, follow_redirects=False).status_code == 200, p
    # une autre société ne voit et ne touche rien
    x = ouvrir(cle='DEMO-2', ident='autre@test.cm', raison='AUTRE')
    for p in ['/achats/1', f'/fournisseurs/{f}', '/fabrication/1', f'/modeles/{r}', f'/lieux/{d}', f'/articles/{r}', '/transferts/1/pdf',
              '/achats/1/pdf', '/receptions/1/pdf', '/fabrication/1/pdf']:
        assert x.get(p, follow_redirects=False).status_code == 303, p
    sien = tous(db.lieux, db.lieux.c.societe_id == 2)[0]['id']
    assert 'Choisissez le lieu' in x.post('/transferts', data={'de_id': sien, 'vers_id': d, 'art': [r], 'q': ['1']}).text
    assert 'Article introuvable' in x.post('/achats', data={'fournisseur_id': fournisseur(x, 'Le sien'), 'art': [t], 'q': ['1'], 'prix': ['1']}).text
    for p in ['/achats/1/valider', '/fabrication/1/annuler', f'/articles/{r}/solde', f'/lieux/{d}/ventes']:
        assert 'erreur=' in post(x, p, prix='1', **{f'v_{r}': '1'}).headers['location'], p
    # suppression de l'espace : tout part, l'autre société reste
    c.post('/societe/supprimer', data={'confirmation': 'BOUTIQUE TEST', 'mot_de_passe': 'motdepasse1'})
    for tb in db.meta.sorted_tables:
        if 'societe_id' in tb.c:
            assert not tous(tb, tb.c.societe_id == 1) if 'id' in tb.c else True, tb.name
    assert len(tous(db.societes)) == 1


def test_base_du_lot_1_mise_a_jour(base):
    """La production tourne avec le lot 1 : ajout des colonnes et des tables, sans toucher aux données."""
    c = espace()
    a = article(c, 'Savon', 1000, stock=50, cout=600)
    c.post('/vente', data={'art': [a], 'q': ['10'], 'mode': 'especes'})
    nouvelles = {'societes': ['atelier', 'reception_separee', 'cout_horaire'], 'documents': ['lieu_id', 'commission'], 'tresorerie': ['achat_id'],
                 'stock_mvts': ['lieu_id'], 'articles': ['seuil_max', 'nature', 'unite_achat', 'coef_achat', 'code', 'modele_id', 'est_modele',
                                                        'taille', 'couleur', 'prix_solde', 'solde_fin']}
    ajoutees = ['ordre_lignes', 'ordres', 'artisans', 'fiche_lignes', 'fiches', 'reception_lignes', 'receptions', 'achat_lignes', 'achats',
                'prix_fournisseurs', 'fournisseurs', 'transfert_lignes', 'transferts', 'stock_lieux', 'lieux']
    with db.moteur().begin() as cx:
        for t in ajoutees:
            cx.execute(text(f'DROP TABLE {t}'))
        for t, cols in nouvelles.items():
            for col in cols:
                cx.execute(text(f'ALTER TABLE {t} DROP COLUMN {col}'))
    db.moteur().dispose()
    db.reinitialiser()
    s, x = tous(db.societes)[0], tous(db.articles)[0]
    assert not s['atelier'] and s['reception_separee'] and x['nature'] == 'marchandise' and x['coef_achat'] == 1 and x['stock'] == 40
    c.post('/vente', data={'art': [a], 'q': ['1'], 'mode': 'especes'})
    c.post('/societe/atelier', data={'atelier': '1'})
    assert total(a) == 39 and stock(a) == 39
    for p in ['/tableau', '/vente', '/stocks', '/articles', f'/articles/{a}', '/lieux', '/controles']:
        assert c.get(p).status_code == 200, p
