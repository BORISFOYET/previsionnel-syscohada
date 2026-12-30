"""Modèles de documents de l'entreprise, remplis avec le nom, les règles et la devise de la société.

Ce sont des modèles à adapter : les pointillés sont à compléter, et les textes qui engagent (règlement intérieur, convention)
sont à faire relire avant signature.
"""
import io

BLANC = '……………………………………'
AVERTISSEMENT = 'Modèle à adapter à votre entreprise. Complétez les pointillés et faites relire le texte par votre conseil avant de le signer ou de l’afficher.'


def _m(v, soc):
    from .pdf import montant
    return montant(v, soc['devise_lib'])


def _regles(soc):
    """Phrases qui reprennent les réglages de la société, pour que le papier et le logiciel disent la même chose."""
    r = soc['remise_max_employe'] or 0
    return {
        'remise': (f'La remise accordée par un vendeur ne dépasse pas {r:g} %.'.replace('.', ',', 1) if r % 1 else f'La remise accordée par un vendeur ne dépasse pas {r:g} %.') +
                  ' Au-delà, la vente attend l’accord du gérant dans le logiciel.' if r else 'Aucune remise n’est accordée sans l’accord du gérant dans le logiciel.',
        'recu': f'Toute dépense à partir de {_m(soc["seuil_justificatif"], soc)} est enregistrée avec la photo du reçu.' if soc['seuil_justificatif']
                else 'Chaque dépense est enregistrée avec la photo du reçu ou de la facture.',
        'accord': f'Toute dépense à partir de {_m(soc["seuil_validation"], soc)} attend l’accord du gérant avant que l’argent sorte.' if soc['seuil_validation']
                  else 'Aucune dépense importante ne sort sans l’accord écrit du gérant.'}


def _ventes(soc):
    r = _regles(soc)
    return [('p', 'But : que chaque vente soit enregistrée, encaissée sur un compte de l’entreprise et suivie jusqu’au dernier franc.'),
            ('h', '1. Vendre'),
            ('l', ['Chaque vente passe par le logiciel, même petite, même pour un proche. Pas d’enregistrement, pas de remise de marchandise.',
                   'Le vendeur choisit le bon canal : boutique, WhatsApp, réseaux sociaux, partenaire.', r['remise'],
                   'Un article offert est enregistré par le gérant, avec le nom du bénéficiaire et la raison.']),
            ('h', '2. Encaisser'),
            ('l', ['L’argent arrive uniquement dans la caisse ou sur les comptes Orange Money, MoMo et banque de l’entreprise. Jamais sur un numéro personnel.',
                   'Pour un paiement mobile, le vendeur vérifie la réception du message de l’opérateur avant de donner la marchandise. Une capture d’écran du client ne suffit pas.',
                   'Le client reçoit son reçu numéroté.']),
            ('h', '3. Commandes avec acompte'),
            ('l', [f'Aucune commande n’est lancée sans un acompte d’au moins {BLANC} %.', 'La date promise au client est écrite dans la commande.',
                   'Le solde est encaissé avant la livraison, sauf accord du gérant.']),
            ('h', '4. Ventes à crédit et relances'),
            ('l', ['Seul le gérant autorise une vente à crédit. Une date de paiement est toujours fixée.',
                   'Chaque semaine, le gérant ouvre la page Créances et relance les clients en retard.',
                   'Un client en retard de plus de 60 jours n’achète plus à crédit.']),
            ('h', '5. Retours et annulations'),
            ('l', ['Seul le gérant annule une facture ou enregistre un retour.', 'L’article rendu est contrôlé avant de revenir en stock.'])]


def _caisse(soc):
    r = _regles(soc)
    return [('p', 'But : savoir chaque soir combien il doit y avoir en caisse, et le vérifier.'),
            ('h', '1. Le matin'), ('l', [f'Le caissier compte le fonds de caisse. Montant prévu : {BLANC}.', 'Tout écart est signalé avant la première vente.']),
            ('h', '2. Dans la journée'),
            ('l', ['Une seule personne tient la caisse à la fois. Elle se déconnecte quand elle quitte son poste.', r['recu'], r['accord'],
                   'Aucun prêt, aucune avance et aucun échange de monnaie personnel dans la caisse.']),
            ('h', '3. Le soir'),
            ('l', ['Le caissier compte les espèces, puis clôture la caisse dans le logiciel.', 'Un écart est expliqué par écrit dans le commentaire de la clôture.',
                   f'Les espèces au-dessus de {BLANC} sont déposées à la banque ou sur le compte mobile de l’entreprise.']),
            ('h', '4. Une fois par mois'),
            ('l', ['Le gérant compare chaque compte (Orange Money, MoMo, banque) à son relevé et enregistre la vérification.', 'Il relit la page Contrôles du mois.'])]


def _achats(soc):
    return [('p', 'But : acheter au bon prix, ne payer que ce qui est arrivé, et ne jamais confier toute la chaîne à une seule personne.'),
            ('t', ['Étape', 'Qui', 'Preuve'],
             [['Demande et commande', 'Acheteur', 'Bon de commande numéroté'], ['Accord', 'Gérant', 'Validation dans le logiciel'],
              ['Contrôle à la livraison', 'Magasinier, jamais l’acheteur', 'Bon de réception signé'], ['Paiement', 'Gérant', 'Photo du reçu']]),
            ('h', '1. Commander'),
            ('l', ['L’acheteur part de la liste des articles à commander proposée par le logiciel.', f'Au-dessus de {BLANC}, il demande le prix à au moins deux fournisseurs.',
                   'La commande part au fournisseur seulement après l’accord du gérant.']),
            ('h', '2. Recevoir'),
            ('l', ['Le magasinier compte et contrôle avant de signer le bon du livreur.', 'Les articles abîmés ou non conformes sont refusés et notés.',
                   'La réception est enregistrée le jour même.']),
            ('h', '3. Payer'),
            ('l', ['Le gérant paie au plus ce qui a été reçu et accepté.', 'La photo du reçu ou de la facture est jointe au paiement.'])]


def _stock(soc):
    return [('p', 'But : que le stock du logiciel soit celui des étagères.'),
            ('h', '1. Accès'), ('l', [f'Le local est fermé à clé. Responsable de la clé : {BLANC}.', 'Personne d’autre n’entre sans le responsable.']),
            ('h', '2. Mouvements'),
            ('l', ['Rien n’entre et rien ne sort sans enregistrement : vente, réception, transfert, fabrication, perte ou article offert.',
                   'Un transfert entre deux lieux est accompagné de son bon, signé au départ et à l’arrivée.',
                   'Un article abîmé est mis à part dans le lieu « Défectueux » et déclaré le jour même.']),
            ('h', '3. Inventaire'),
            ('l', ['Chaque semaine : comptage surprise de 10 articles choisis par le gérant.', 'Chaque trimestre : inventaire complet, magasin fermé.',
                   'Deux personnes comptent. Celle qui gère le stock ne compte pas seule.', 'Les écarts sont discutés avec le responsable et notés.'])]


POSTES = {
    'caissier': ('Caissier', 'Encaisser les ventes et garder une caisse juste.',
                 ['Enregistrer chaque vente et remettre le reçu au client.', 'Vérifier les paiements Orange Money et MoMo avant de remettre la marchandise.',
                  'Enregistrer les dépenses avec la photo du reçu.', 'Compter et clôturer la caisse chaque soir.'],
                 ['Accorder une remise au-dessus du plafond.', 'Prêter ou avancer de l’argent.', 'Annuler une vente.', 'Recevoir un paiement sur son propre numéro.'],
                 ['Écarts de caisse', 'Dépenses avec reçu', 'Clôtures faites à temps']),
    'vendeur': ('Vendeur', 'Accueillir, conseiller et vendre.',
                ['Accueillir les clients en boutique et répondre sur WhatsApp et les réseaux sociaux.', 'Enregistrer les ventes et les commandes avec le bon canal.',
                 'Prendre les mesures et les acomptes, noter la date promise.', 'Tenir la boutique propre et les articles étiquetés.'],
                ['Sortir de l’argent de la caisse.', 'Promettre un délai sans vérifier avec l’atelier ou le stock.', 'Donner un article sans l’accord du gérant.'],
                ['Chiffre d’affaires du mois', 'Commandes livrées à la date promise', 'Remises accordées']),
    'magasinier': ('Magasinier', 'Garder un stock juste et en bon état.',
                   ['Contrôler les livraisons et enregistrer les réceptions.', 'Ranger, étiqueter et protéger les articles.', 'Préparer les transferts et faire signer les bons.',
                    'Prévenir quand un article arrive au stock minimum.', 'Participer aux inventaires.'],
                   ['Commander ou payer un fournisseur.', 'Laisser entrer une autre personne dans le local.', 'Sortir un article sans enregistrement.'],
                   ['Écarts d’inventaire', 'Livraisons contrôlées le jour même', 'Pertes et articles abîmés']),
    'acheteur': ('Acheteur', 'Obtenir les bons articles, au bon prix, au bon moment.',
                 ['Suivre la liste des articles à commander.', 'Comparer les prix de plusieurs fournisseurs.', 'Préparer les commandes et les suivre jusqu’à la livraison.'],
                 ['Contrôler lui-même les livraisons de ses commandes.', 'Payer un fournisseur.', 'Accepter un cadeau ou une commission d’un fournisseur.'],
                 ['Prix d’achat par article', 'Livraisons en retard', 'Ruptures de stock']),
    'chef_atelier': ('Chef d’atelier', 'Fabriquer à temps, avec la bonne qualité et sans gaspiller la matière.',
                     ['Lancer les fabrications et répartir le travail entre les couturiers.', 'Vérifier les mesures avant la coupe et la qualité avant la livraison.',
                      'Déclarer les matières utilisées, les chutes et les pièces ratées.', 'Signaler les machines en panne.'],
                     ['Sortir de la matière sans fabrication enregistrée.', 'Accepter une commande privée dans l’atelier.'],
                     ['Fabrications terminées à temps', 'Pièces ratées', 'Matière utilisée comparée au prévu']),
}


def _fiche_poste(code):
    titre, mission, taches, interdits, mesures = POSTES[code]

    def blocs(soc):
        return [('t', ['Poste', 'Titulaire', 'Responsable direct'], [[titre, BLANC, BLANC]]), ('h', 'Mission'), ('p', mission),
                ('h', 'Tâches principales'), ('l', taches), ('h', 'Ce que ce poste ne fait pas'), ('l', interdits),
                ('h', 'Comment le travail est évalué'), ('l', mesures),
                ('h', 'Accès au logiciel'), ('p', f'Fonction « {titre} » dans Kit Gestion TPE, avec un identifiant et un code PIN personnels, qui ne se prêtent pas.'),
                ('s', ['L’employé', 'Le gérant'])]
    return blocs


def _reglement(soc):
    return [('p', f'Le présent règlement s’applique à toutes les personnes qui travaillent pour {soc["raison_sociale"]}, dans tous ses locaux.'),
            ('p', 'Important : dans la plupart des pays, un règlement intérieur doit être communiqué aux représentants du personnel quand il y en a, et transmis '
                  'à l’inspection du travail avant d’être appliqué. Renseignez-vous auprès d’elle.'),
            ('h', 'Article 1. Horaires'), ('l', [f'Le travail commence à {BLANC} et finit à {BLANC}. Jours travaillés : {BLANC}.', 'Chaque arrivée et chaque départ sont notés sur le registre de présence.',
                                               'Un retard ou une absence est signalé avant l’heure prévue. Un justificatif est remis dans les 48 heures.']),
            ('h', 'Article 2. Salaires et avances'),
            ('l', [f'Le salaire est payé au plus tard le {BLANC} du mois suivant, contre signature.', f'Une avance sur salaire est demandée au gérant et ne dépasse pas {BLANC} % du salaire mensuel.',
                   'L’avance est reprise sur le prochain salaire, sauf accord écrit.']),
            ('h', 'Article 3. Argent et biens de l’entreprise'),
            ('l', ['Tout paiement d’un client est reçu sur un compte de l’entreprise.', 'Aucun article, aucune matière et aucun outil ne sort sans enregistrement.',
                   'Les codes d’accès au logiciel sont personnels.', 'Le matériel est utilisé avec soin et uniquement pour le travail.']),
            ('h', 'Article 4. Respect et sécurité'),
            ('l', ['Chacun respecte ses collègues et les clients. Le harcèlement, les violences et les discriminations sont interdits.', 'L’alcool et les drogues sont interdits sur le lieu de travail.',
                   'Les consignes de sécurité des machines, du fer et du groupe électrogène sont affichées et suivies.']),
            ('h', 'Article 5. Confidentialité'), ('p', 'Les prix d’achat, les modèles, la liste des clients et les chiffres de l’entreprise ne sont pas communiqués à l’extérieur.'),
            ('h', 'Article 6. Sanctions'),
            ('p', 'Selon la gravité de la faute : avertissement oral, avertissement écrit, mise à pied, licenciement. La personne concernée est toujours entendue avant la sanction. '
                  'Les durées et la procédure sont celles du code du travail du pays et de la convention collective applicable.'),
            ('h', 'Article 7. Entrée en vigueur'), ('p', f'Le présent règlement entre en vigueur le {BLANC}. Il est remis à chaque employé et affiché dans les locaux.'),
            ('s', ['Le gérant', 'L’employé, lu et compris'])]


def _depot(soc):
    adresse = ', '.join(x for x in (soc['adresse'], soc['telephone']) if x) or BLANC
    return [('h', 'Entre'), ('p', f'{soc["raison_sociale"]}, {adresse}, RCCM {soc["rccm"] or BLANC}, représentée par {BLANC}, ci-après « le déposant »,'),
            ('p', f'et {BLANC}, adresse {BLANC}, téléphone {BLANC}, RCCM ou pièce d’identité {BLANC}, ci-après « le partenaire ».'),
            ('h', 'Article 1. Objet'), ('p', 'Le déposant confie au partenaire des articles à vendre. Les articles restent la propriété du déposant jusqu’à leur vente au client final.'),
            ('h', 'Article 2. Remise des articles'),
            ('p', 'Chaque dépôt donne lieu à un bon numéroté, qui indique les articles, les quantités et les prix de vente. Le partenaire compte et signe à la réception. Le bon signé fait foi.'),
            ('h', 'Article 3. Prix et commission'),
            ('l', ['Le partenaire vend au prix fixé par le déposant. Aucune remise sans accord écrit.', f'Il garde une commission de {BLANC} % du prix de vente.']),
            ('h', 'Article 4. Déclaration et reversement'),
            ('l', [f'Le partenaire déclare ses ventes chaque {BLANC}.', f'Il reverse au déposant le prix des articles vendus, commission déduite, sous {BLANC} jours, sur le compte de l’entreprise : {BLANC}.']),
            ('h', 'Article 5. Garde des articles'),
            ('l', ['Le partenaire est responsable des articles dès la signature du bon.', 'Un article perdu, volé ou abîmé chez lui est payé au déposant, commission déduite.',
                   'Le déposant peut venir compter les articles après avoir prévenu la veille.']),
            ('h', 'Article 6. Invendus'), ('p', f'Les articles invendus après {BLANC} jours sont repris par le déposant, contre un bon de retour signé.'),
            ('h', 'Article 7. Durée et fin'),
            ('p', f'La convention est conclue pour {BLANC} mois à partir du {BLANC}. Chaque partie peut y mettre fin avec un préavis de {BLANC} jours. Les comptes et les articles sont alors réglés sous 8 jours.'),
            ('h', 'Article 8. Désaccord'), ('p', f'Les parties cherchent d’abord un accord amiable. À défaut, le tribunal compétent est celui de {BLANC}.'),
            ('p', 'Fait en deux exemplaires.'), ('s', ['Le déposant', 'Le partenaire'])]


def _avance(soc):
    return [('p', f'Je soussigné(e) {BLANC}, employé(e) de {soc["raison_sociale"]} au poste de {BLANC}, demande une avance sur salaire.'),
            ('t', ['Montant demandé', 'Date', 'Motif'], [[BLANC, BLANC, BLANC]]),
            ('p', f'Cette avance sera reprise sur mon salaire de {BLANC}, en {BLANC} fois.'), ('h', 'Décision du gérant'), ('p', f'Accordée pour un montant de {BLANC}.     Refusée, motif : {BLANC}.'),
            ('p', 'Je reconnais avoir reçu cette somme.'), ('s', ['L’employé', 'Le gérant'])]


# code -> (groupe, titre, à quoi il sert, fonction des blocs)
MODELES = {
    'ventes': ('Procédures', 'Procédure ventes et encaissements', 'De la vente au paiement, remises et crédit compris.', _ventes),
    'caisse': ('Procédures', 'Procédure caisse et dépenses', 'Ouverture, dépenses, clôture du soir et vérification du mois.', _caisse),
    'achats': ('Procédures', 'Procédure achats et livraisons', 'Qui commande, qui contrôle, qui paie.', _achats),
    'stock': ('Procédures', 'Procédure stock et inventaire', 'Accès au local, mouvements et comptages.', _stock),
    **{f'poste-{k}': ('Fiches de poste', f'Fiche de poste : {v[0].lower()}', v[1], _fiche_poste(k)) for k, v in POSTES.items()},
    'reglement': ('Personnel', 'Règlement intérieur', 'Horaires, avances, biens de l’entreprise, sanctions.', _reglement),
    'avance': ('Personnel', 'Demande d’avance sur salaire', 'À signer par l’employé avant de remettre l’argent.', _avance),
    'depot-vente': ('Partenaires', 'Convention de dépôt-vente', 'Commission, reversement, articles perdus et invendus.', _depot),
}


def blocs(code, soc):
    return [('p', AVERTISSEMENT)] + MODELES[code][3](soc)


def word(code, soc):
    """Fichier Word modifiable, aux couleurs de la société."""
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Cm, Pt, RGBColor
    titre = MODELES[code][1]
    try:
        teinte = RGBColor.from_string((soc['couleur1'] or '#331C77')[1:].upper())
    except ValueError:
        teinte = RGBColor.from_string('331C77')
    d = Document()
    s = d.sections[0]
    s.page_width, s.page_height = Cm(21), Cm(29.7)
    s.left_margin = s.right_margin = Cm(2.2)
    s.top_margin = s.bottom_margin = Cm(1.6)
    n = d.styles['Normal']
    n.font.name, n.font.size, n.paragraph_format.space_after = 'Calibri', Pt(10.5), Pt(4)
    for nom, taille in (('Title', 22), ('Heading 2', 13)):
        st = d.styles[nom]
        st.font.name, st.font.size, st.font.bold, st.font.color.rgb = 'Calibri', Pt(taille), True, teinte
        for a in ('asciiTheme', 'hAnsiTheme', 'eastAsiaTheme', 'cstheme'):   # sinon Word garde la police du thème
            st.element.rPr.rFonts.attrib.pop(qn(f'w:{a}'), None)
    d.styles['Heading 2'].paragraph_format.space_before = Pt(6)
    d.styles['Title'].paragraph_format.space_after = Pt(8)
    d.core_properties.title, d.core_properties.author = titre, soc['raison_sociale']
    d.add_paragraph(titre, style='Title')
    d.add_paragraph(soc['raison_sociale'] + (f' {soc["forme"]}' if soc['forme'] else ''))

    def grille(lignes, entete):
        t = d.add_table(rows=0, cols=len(lignes[0]))
        t.style = 'Table Grid'
        for i, l in enumerate(lignes):
            rang = t.add_row()
            rang._tr.get_or_add_trPr().append(OxmlElement('w:cantSplit'))   # une signature ne se coupe pas
            cases = rang.cells
            for c, v in zip(cases, l):
                c.text = ''
                r = c.paragraphs[0].add_run(str(v))
                if entete and i == 0:
                    r.bold, r.font.color.rgb = True, RGBColor(255, 255, 255)
                    fond = OxmlElement('w:shd')
                    fond.set(qn('w:val'), 'clear'); fond.set(qn('w:color'), 'auto'); fond.set(qn('w:fill'), str(teinte))
                    c._tc.get_or_add_tcPr().append(fond)
        d.add_paragraph()
        return t
    for i, b in enumerate(blocs(code, soc)):
        if b[0] == 'h':
            d.add_heading(b[1], level=2)
        elif b[0] == 'p':
            r = d.add_paragraph().add_run(b[1])
            r.italic = i == 0
        elif b[0] == 'l':
            for x in b[1]:
                d.add_paragraph(x, style='List Bullet').paragraph_format.space_after = Pt(2)
        elif b[0] == 't':
            grille([b[1]] + b[2], True)
        elif b[0] == 's':
            grille([[f'{x}\nNom, date et signature\n\n\n' for x in b[1]]], False)
    fin = d.paragraphs[-1]
    if not fin.text:   # Word exige un paragraphe après le dernier tableau : le réduire évite une page blanche
        fin.paragraph_format.space_after, fin.paragraph_format.line_spacing = Pt(0), Pt(1)
        fin.add_run('').font.size = Pt(1)
    pied = s.footer.paragraphs[0]
    pied.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = pied.add_run(f'{soc["raison_sociale"]} · {titre}')
    r.font.size = Pt(8)
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()
