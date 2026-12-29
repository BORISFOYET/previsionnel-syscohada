"""PDF des devis, commandes, factures, avoirs et reçus, aux couleurs et au logo de la société cliente."""
import base64
import io
from pathlib import Path

from reportlab.lib.colors import HexColor, white
from reportlab.lib.pagesizes import A4, A5, landscape
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

from .metier import PAYS, calcul_ligne, reste_du, totaux

ICI = Path(__file__).resolve().parent
pdfmetrics.registerFont(TTFont('Carlito', str(ICI / 'data' / 'Carlito-Regular.ttf')))
pdfmetrics.registerFont(TTFont('Carlito-Bold', str(ICI / 'data' / 'Carlito-Bold.ttf')))
TITRES = {'devis': 'DEVIS', 'commande': 'BON DE COMMANDE', 'facture': 'FACTURE', 'avoir': 'AVOIR'}
MARQUE = "Réalisé avec Account's"


def unites(q, unite):
    """« 3 rouleaux », « 2 pièces », « 5 kg » : accorde les unités écrites en toutes lettres."""
    u = unite or ''
    if abs(q or 0) >= 2 and u.isalpha() and len(u) > 3 and u[-1] not in 'sxz':
        u += 'x' if u.endswith(('eau', 'au')) else 's'
    return f'{q or 0:.10g} {u}'.strip().replace('.', ',')


def montant(v, devise=''):
    s = f'{int(round(v)):,}'.replace(',', ' ')
    return f'{s} {devise}'.strip()


def qte(v):
    return f'{v:g}'.replace('.', ',')


def _couleur(c, defaut):
    try:
        return HexColor(c or defaut)
    except Exception:
        return HexColor(defaut)


def _wrap(texte, police, taille, largeur):
    mots, lignes, cour = (texte or '').split(), [], ''
    for m in mots:
        essai = (cour + ' ' + m).strip()
        if pdfmetrics.stringWidth(essai, police, taille) <= largeur:
            cour = essai
        else:
            if cour:
                lignes.append(cour)
            cour = m
    if cour:
        lignes.append(cour)
    return lignes or ['']


def document_pdf(soc, doc, lgs):
    devise = PAYS.get(soc['pays'], {}).get('devise_libelle', soc['devise'])
    c1, c2 = _couleur(soc['couleur1'], '#331C77'), _couleur(soc['couleur2'], '#FF2FED')
    buf = io.BytesIO()
    pdf = canvas.Canvas(buf, pagesize=A4)
    W, H = A4
    m = 40
    titre = TITRES[doc['type']]
    pdf.setTitle(f'{titre} {doc["numero"] or "brouillon"} - {soc["raison_sociale"]}')

    def pied():
        pdf.setFillColor(c2)
        pdf.rect(0, 0, W, 4, stroke=0, fill=1)
        pdf.setFillColor(HexColor('#6B6585'))
        pdf.setFont('Carlito', 7.5)
        infos = ' · '.join(x for x in [soc['raison_sociale'] + (f' {soc["forme"]}' if soc['forme'] else ''),
                                       soc['adresse'], f'RCCM {soc["rccm"]}' if soc['rccm'] else '',
                                       f'NIU/IFU {soc["niu"]}' if soc['niu'] else '', soc['regime']] if x)
        pdf.drawCentredString(W / 2, 22, infos[:180])
        pdf.setFont('Carlito', 6.5)
        pdf.drawRightString(W - m, 10, MARQUE)

    # en-tête
    pdf.setFillColor(c1)
    pdf.rect(0, H - 6, W, 6, stroke=0, fill=1)
    y = H - 40
    if soc['logo']:
        try:
            img = ImageReader(io.BytesIO(base64.b64decode(soc['logo'].split(',', 1)[1])))
            iw, ih = img.getSize()
            h = 55
            w = min(160, iw * h / ih)
            pdf.drawImage(img, m, y - h + 10, width=w, height=w * ih / iw, mask='auto')
        except Exception:
            pass
    pdf.setFillColor(c1)
    pdf.setFont('Carlito-Bold', 24)
    pdf.drawRightString(W - m, y - 8, titre)
    pdf.setFont('Carlito', 10)
    pdf.setFillColor(HexColor('#1F1640'))
    pdf.drawRightString(W - m, y - 24, f'N° {doc["numero"] or "BROUILLON"}')
    pdf.drawRightString(W - m, y - 37, f'Date : {doc["date"]:%d/%m/%Y}')
    if doc.get('echeance'):
        pdf.drawRightString(W - m, y - 50, {'devis': 'Valable jusqu’au : ', 'commande': 'Livraison prévue : '}.get(doc['type'], 'Échéance : ')
                            + f'{doc["echeance"]:%d/%m/%Y}')

    # émetteur / client
    y = H - 130
    pdf.setFont('Carlito-Bold', 11)
    pdf.setFillColor(c1)
    pdf.drawString(m, y, soc['raison_sociale'] + (f' {soc["forme"]}' if soc['forme'] else ''))
    pdf.setFont('Carlito', 9)
    pdf.setFillColor(HexColor('#1F1640'))
    yy = y - 13
    for t in [soc['adresse'], soc['telephone'], soc['email'],
              f'RCCM : {soc["rccm"]}' if soc['rccm'] else '', f'NIU / IFU : {soc["niu"]}' if soc['niu'] else '']:
        if t:
            pdf.drawString(m, yy, t[:70])
            yy -= 12
    pdf.setFillColor(HexColor('#F3F0FA'))
    pdf.roundRect(W / 2 + 10, y - 60, W / 2 - m - 10, 75, 6, stroke=0, fill=1)
    pdf.setFillColor(HexColor('#6B6585'))
    pdf.setFont('Carlito', 8)
    pdf.drawString(W / 2 + 22, y, 'CLIENT')
    pdf.setFillColor(HexColor('#1F1640'))
    pdf.setFont('Carlito-Bold', 11)
    pdf.drawString(W / 2 + 22, y - 14, (doc.get('client_nom') or '')[:45])
    pdf.setFont('Carlito', 9)
    yc = y - 27
    for t in [doc.get('client_adresse'), doc.get('client_telephone'),
              f'NIU / IFU : {doc["client_niu"]}' if doc.get('client_niu') else '']:
        if t:
            pdf.drawString(W / 2 + 22, yc, t[:55])
            yc -= 12

    # tableau des lignes
    y = min(yy, y - 70) - 20
    cols = [(m, 'Désignation'), (310, 'Qté'), (360, 'P.U. HT'), (430, 'Remise'), (470, 'TVA'), (W - m, 'Total HT')]

    def entete_tableau(y):
        pdf.setFillColor(c1)
        pdf.rect(m - 4, y - 6, W - 2 * m + 8, 20, stroke=0, fill=1)
        pdf.setFillColor(white)
        pdf.setFont('Carlito-Bold', 9)
        pdf.drawString(cols[0][0] + 2, y, cols[0][1])
        for x, lib in cols[1:]:
            pdf.drawRightString(x if x == W - m else x + 30, y, lib)
        return y - 22

    y = entete_tableau(y)
    pdf.setFont('Carlito', 9)
    for i, l in enumerate(lgs):
        ht, _ = calcul_ligne(l['quantite'], l['prix'], l['remise'], l['tva'])
        des = _wrap(l['designation'], 'Carlito', 9, 255)
        haut = 12 * len(des) + 4
        if y - haut < 170:
            pied()
            pdf.showPage()
            y = entete_tableau(H - 60)
            pdf.setFont('Carlito', 9)
        if i % 2:
            pdf.setFillColor(HexColor('#FAF9FD'))
            pdf.rect(m - 4, y - haut + 10, W - 2 * m + 8, haut, stroke=0, fill=1)
        pdf.setFillColor(HexColor('#1F1640'))
        for k, t in enumerate(des):
            pdf.drawString(m + 2, y - 12 * k, t)
        pdf.drawRightString(340, y, qte(l['quantite']))
        pdf.drawRightString(390, y, montant(l['prix']))
        pdf.drawRightString(460, y, f'{l["remise"]:g} %' if l['remise'] else '')
        pdf.drawRightString(500, y, f'{l["tva"] * 100:g} %'.replace('.', ','))
        pdf.drawRightString(W - m, y, montant(ht))
        y -= haut

    # totaux
    t = totaux(lgs)
    y -= 8
    if y < 190:
        pied()
        pdf.showPage()
        y = H - 80
    pdf.setStrokeColor(HexColor('#E3DEF2'))
    pdf.line(330, y + 6, W - m, y + 6)
    pdf.setFont('Carlito', 10)
    pdf.setFillColor(HexColor('#1F1640'))
    pdf.drawString(340, y - 8, 'Total HT')
    pdf.drawRightString(W - m, y - 8, montant(t['ht'], devise))
    y -= 22
    for taux, (base, tv) in t['par_taux']:
        pdf.drawString(340, y, f'TVA {taux * 100:g} % sur {montant(base)}'.replace('.', ','))
        pdf.drawRightString(W - m, y, montant(tv, devise))
        y -= 14
    pdf.setFillColor(c2)
    pdf.roundRect(330, y - 14, W - m - 330, 24, 5, stroke=0, fill=1)
    pdf.setFillColor(white)
    pdf.setFont('Carlito-Bold', 12)
    pdf.drawString(340, y - 6, 'Total TTC')
    pdf.drawRightString(W - m - 8, y - 6, montant(t['ttc'], devise))
    y -= 32
    if doc.get('avoir_ttc'):
        pdf.setFillColor(HexColor('#1F1640'))
        pdf.setFont('Carlito', 10)
        pdf.drawString(340, y, 'Articles retournés')
        pdf.drawRightString(W - m, y, montant(-doc['avoir_ttc'], devise))
        y -= 14
    if doc['type'] in ('facture', 'commande') and doc.get('paye'):
        pdf.setFillColor(HexColor('#1F1640'))
        pdf.setFont('Carlito', 10)
        pdf.drawString(340, y, 'Acompte versé' if doc['type'] == 'commande' else 'Déjà payé')
        pdf.drawRightString(W - m, y, montant(doc['paye'], devise))
        y -= 14
        pdf.setFont('Carlito-Bold', 10)
        pdf.drawString(340, y, 'Reste à payer')
        pdf.drawRightString(W - m, y, montant(reste_du(doc), devise))
        y -= 14

    # notes et mentions
    pdf.setFillColor(HexColor('#1F1640'))
    pdf.setFont('Carlito', 8.5)
    texte = []
    if doc.get('note'):
        for para in doc['note'].splitlines():
            texte += _wrap(para, 'Carlito', 8.5, W - 2 * m)
    if not soc['assujetti_tva']:
        texte.append('Entreprise non assujettie à la TVA.')
    if soc['mentions']:
        for para in soc['mentions'].splitlines():
            texte += _wrap(para, 'Carlito', 8.5, W - 2 * m)
    yt = max(y - 16, 60 + 11 * len(texte))
    for ligne in texte[:14]:
        pdf.drawString(m, yt, ligne)
        yt -= 11
    pied()
    pdf.save()
    return buf.getvalue()


_UNITES = ['zéro', 'un', 'deux', 'trois', 'quatre', 'cinq', 'six', 'sept', 'huit', 'neuf', 'dix', 'onze', 'douze', 'treize',
           'quatorze', 'quinze', 'seize', 'dix-sept', 'dix-huit', 'dix-neuf']
_DIZAINES = ['', '', 'vingt', 'trente', 'quarante', 'cinquante', 'soixante', 'soixante', 'quatre-vingt', 'quatre-vingt']


def _moins_de_cent(n, final):
    if n < 20:
        return _UNITES[n]
    d, u = divmod(n, 10)
    if d in (7, 9):
        u += 10
    if not u:
        return _DIZAINES[d] + ('s' if d == 8 and final else '')
    return _DIZAINES[d] + ('-et-' if u in (1, 11) and d < 8 else '-') + _UNITES[u]


def _moins_de_mille(n, final=True):
    c, r = divmod(n, 100)
    mots = []
    if c:
        mots.append(('' if c == 1 else _UNITES[c] + ' ') + 'cent' + ('s' if c > 1 and not r and final else ''))
    if r:
        mots.append(_moins_de_cent(r, final))
    return ' '.join(mots)


def en_lettres(n):
    """Montant entier en toutes lettres (« cent vingt-cinq mille »), usage des reçus."""
    n = int(n)
    if not n:
        return 'zéro'
    mots = []
    for valeur, nom in [(10 ** 9, 'milliard'), (10 ** 6, 'million')]:
        q, n = divmod(n, valeur)
        if q:
            mots.append(f'{_moins_de_mille(q) if q < 1000 else en_lettres(q)} {nom}{"s" if q > 1 else ""}')
    q, n = divmod(n, 1000)
    if q:
        mots.append('mille' if q == 1 else _moins_de_mille(q, final=False) + ' mille')
    if n:
        mots.append(_moins_de_mille(n))
    return ' '.join(mots)


def recu_pdf(soc, m, doc, verse, mode, par):
    """Reçu d'un paiement client (acompte, règlement, solde), au format A5 paysage. verse : total payé à ce jour."""
    devise = PAYS.get(soc['pays'], {}).get('devise_libelle', soc['devise'])
    c1, c2 = _couleur(soc['couleur1'], '#331C77'), _couleur(soc['couleur2'], '#FF2FED')
    texte, gris = HexColor('#1F1640'), HexColor('#6B6585')
    buf = io.BytesIO()
    W, H = landscape(A5)
    g = 34
    pdf = canvas.Canvas(buf, pagesize=(W, H))
    pdf.setTitle(f'Reçu {m["recu"]} - {soc["raison_sociale"]}')
    pdf.setFillColor(c1)
    pdf.rect(0, H - 6, W, 6, stroke=0, fill=1)
    x = g
    if soc['logo']:
        try:
            img = ImageReader(io.BytesIO(base64.b64decode(soc['logo'].split(',', 1)[1])))
            iw, ih = img.getSize()
            w = min(90, iw * 42 / ih)
            pdf.drawImage(img, g, H - 66, width=w, height=w * ih / iw, mask='auto')
            x = g + w + 12
        except Exception:
            pass
    pdf.setFillColor(texte)
    pdf.setFont('Carlito-Bold', 12)
    pdf.drawString(x, H - 34, (soc['raison_sociale'] + (f' {soc["forme"]}' if soc['forme'] else ''))[:48])
    pdf.setFont('Carlito', 8.5)
    pdf.setFillColor(gris)
    for i, t in enumerate(t for t in [soc['adresse'], ' · '.join(x for x in [soc['telephone'], soc['email']] if x),
                                      f'NIU / IFU : {soc["niu"]}' if soc['niu'] else ''] if t):
        pdf.drawString(x, H - 46 - 11 * i, t[:70])
    pdf.setFillColor(c1)
    pdf.setFont('Carlito-Bold', 20)
    pdf.drawRightString(W - g, H - 38, 'REÇU DE PAIEMENT')
    pdf.setFillColor(texte)
    pdf.setFont('Carlito', 10)
    pdf.drawRightString(W - g, H - 53, f'N° {m["recu"]}')
    pdf.drawRightString(W - g, H - 66, f'Date : {m["date"]:%d/%m/%Y}')

    # montant
    y = H - 118
    pdf.setFillColor(HexColor('#F3F0FA'))
    pdf.roundRect(g, y - 12, W - 2 * g, 40, 6, stroke=0, fill=1)
    pdf.setFillColor(gris)
    pdf.setFont('Carlito', 10)
    pdf.drawString(g + 14, y + 4, 'Montant reçu')
    pdf.setFillColor(c1)
    pdf.setFont('Carlito-Bold', 20)
    pdf.drawRightString(W - g - 14, y + 1, montant(m['montant'], devise))

    y -= 34
    for lib, val in [('Reçu de', m['tiers'] or doc['client_nom']), ('La somme de', f'{en_lettres(m["montant"])} {devise}'),
                     ('Pour', m['libelle']), ('Payé par', mode)]:
        pdf.setFont('Carlito', 10)
        pdf.setFillColor(gris)
        pdf.drawString(g, y, lib)
        pdf.setFillColor(texte)
        pdf.setFont('Carlito-Bold', 10.5)
        for ligne in _wrap(val, 'Carlito-Bold', 10.5, W - 2 * g - 80)[:2]:
            pdf.drawString(g + 80, y, ligne)
            y -= 13
        y -= 5

    # situation du document après ce paiement
    y = 104
    pdf.setStrokeColor(HexColor('#E3DEF2'))
    pdf.line(g, y + 18, W - g, y + 18)
    reste = doc['total_ttc'] - (doc['avoir_ttc'] or 0) - verse
    nom = 'commande' if doc['type'] == 'commande' else 'facture'
    for i, (lib, val) in enumerate([(f'Total {nom} {doc["numero"]}', montant(doc['total_ttc'], devise)),
                                    ('Total versé à ce jour', montant(verse, devise)),
                                    ('Reste à payer', montant(max(reste, 0), devise))]):
        pdf.setFillColor(texte)
        pdf.setFont('Carlito-Bold' if i == 2 else 'Carlito', 10)
        pdf.drawString(g, y - 15 * i, lib)
        pdf.drawRightString(g + 270, y - 15 * i, val)
    pdf.setFont('Carlito', 9)
    pdf.setFillColor(gris)
    pdf.drawRightString(W - g, y, f'Encaissé par {par}' if par else '')
    pdf.drawRightString(W - g, y - 13, 'Signature et cachet')
    pdf.setFillColor(c2)
    pdf.rect(0, 0, W, 4, stroke=0, fill=1)
    pdf.setFillColor(gris)
    pdf.setFont('Carlito', 6.5)
    pdf.drawRightString(W - g, 12, MARQUE)
    if m['annule']:
        pdf.saveState()
        pdf.translate(W / 2, H / 2)
        pdf.rotate(24)
        pdf.setFillColor(HexColor('#C0392B'), alpha=0.35)
        pdf.setFont('Carlito-Bold', 70)
        pdf.drawCentredString(0, -20, 'ANNULÉ')
        pdf.restoreState()
    pdf.save()
    return buf.getvalue()


def bon_pdf(soc, titre, numero, d, tiers, colonnes, lignes, infos=(), totaux=(), note='', signatures=(), filigrane=''):
    """Bon à signer (commande fournisseur, réception, transfert, fabrication).
    tiers : (étiquette, nom, [détails]). colonnes : [(titre, x depuis la marge, 'g' ou 'd')]."""
    c1, c2 = _couleur(soc['couleur1'], '#331C77'), _couleur(soc['couleur2'], '#FF2FED')
    texte, gris = HexColor('#1F1640'), HexColor('#6B6585')
    buf = io.BytesIO()
    pdf = canvas.Canvas(buf, pagesize=A4)
    W, H = A4
    m = 40
    pdf.setTitle(f'{titre} {numero} - {soc["raison_sociale"]}')

    def pied():
        pdf.setFillColor(c2)
        pdf.rect(0, 0, W, 4, stroke=0, fill=1)
        pdf.setFillColor(gris)
        pdf.setFont('Carlito', 6.5)
        pdf.drawRightString(W - m, 10, MARQUE)
        if filigrane:
            pdf.saveState()
            pdf.translate(W / 2, H / 2)
            pdf.rotate(35)
            pdf.setFillColor(HexColor('#C0392B'), alpha=0.25)
            pdf.setFont('Carlito-Bold', 80)
            pdf.drawCentredString(0, -20, filigrane)
            pdf.restoreState()

    pdf.setFillColor(c1)
    pdf.rect(0, H - 6, W, 6, stroke=0, fill=1)
    y = H - 44
    if soc['logo']:
        try:
            img = ImageReader(io.BytesIO(base64.b64decode(soc['logo'].split(',', 1)[1])))
            iw, ih = img.getSize()
            w = min(130, iw * 45 / ih)
            pdf.drawImage(img, m, y - 34, width=w, height=w * ih / iw, mask='auto')
        except Exception:
            pass
    pdf.setFillColor(c1)
    pdf.setFont('Carlito-Bold', 19)
    pdf.drawRightString(W - m, y - 6, titre)
    pdf.setFillColor(texte)
    pdf.setFont('Carlito', 10)
    yy = y - 22
    for t in [f'N° {numero}', f'Date : {d:%d/%m/%Y}', *infos]:
        if t:
            pdf.drawRightString(W - m, yy, t[:70])
            yy -= 13
    y = min(yy, H - 100) - 14
    pdf.setFillColor(c1)
    pdf.setFont('Carlito-Bold', 11)
    pdf.drawString(m, y, soc['raison_sociale'] + (f' {soc["forme"]}' if soc['forme'] else ''))
    pdf.setFillColor(texte)
    pdf.setFont('Carlito', 9)
    ye = y - 13
    for t in [soc['adresse'], soc['telephone'], soc['email']]:
        if t:
            pdf.drawString(m, ye, t[:55])
            ye -= 12
    nom = _wrap(tiers[1], 'Carlito-Bold', 11, W / 2 - m - 34)[:3]
    details = [l for t in tiers[2] if t for l in _wrap(t, 'Carlito', 9, W / 2 - m - 34)[:2]]
    haut = 24 + 13 * len(nom) + 12 * len(details)
    pdf.setFillColor(HexColor('#F3F0FA'))
    pdf.roundRect(W / 2 + 10, y + 15 - haut, W / 2 - m - 10, haut, 6, stroke=0, fill=1)
    pdf.setFillColor(gris)
    pdf.setFont('Carlito', 8)
    pdf.drawString(W / 2 + 22, y, tiers[0])
    pdf.setFillColor(texte)
    pdf.setFont('Carlito-Bold', 11)
    yc = y - 14
    for t in nom:
        pdf.drawString(W / 2 + 22, yc, t)
        yc -= 13
    pdf.setFont('Carlito', 9)
    for t in details:
        pdf.drawString(W / 2 + 22, yc, t)
        yc -= 12
    y = min(ye, y + 15 - haut) - 24

    def entete(y):
        pdf.setFillColor(c1)
        pdf.rect(m - 4, y - 6, W - 2 * m + 8, 20, stroke=0, fill=1)
        pdf.setFillColor(white)
        pdf.setFont('Carlito-Bold', 9)
        for lib, x, sens in colonnes:
            pdf.drawString(m + x + 2, y, lib) if sens == 'g' else pdf.drawRightString(m + x, y, lib)
        return y - 22

    y, largeur = entete(y), (colonnes[1][1] - 90 if len(colonnes) > 1 else 400)
    for i, l in enumerate(lignes):
        des = _wrap(l[0], 'Carlito', 9.5, largeur)
        haut = 12 * len(des) + 6
        if y - haut < 60:
            pied()
            pdf.showPage()
            y = entete(H - 50)
        if i % 2:
            pdf.setFillColor(HexColor('#FAF9FD'))
            pdf.rect(m - 4, y - haut + 11, W - 2 * m + 8, haut, stroke=0, fill=1)
        pdf.setFillColor(texte)
        pdf.setFont('Carlito', 9.5)
        for k, t in enumerate(des):
            pdf.drawString(m + 2, y - 12 * k, t)
        for (_, x, _s), t in zip(colonnes[1:], l[1:]):
            pdf.drawRightString(m + x, y, str(t))
        y -= haut
    para = [x for p in (note or '').splitlines() for x in _wrap(p, 'Carlito', 9, W - 2 * m)][:25]
    if y - 16 * len(totaux) - 12 * len(para) - 110 < 30:
        pied()
        pdf.showPage()
        y = H - 60
    y -= 6
    for i, (lib, v) in enumerate(totaux):
        dernier = i == len(totaux) - 1
        pdf.setFillColor(c1 if dernier else texte)
        pdf.setFont('Carlito-Bold' if dernier else 'Carlito', 12 if dernier else 10)
        pdf.drawString(330, y, lib)
        pdf.drawRightString(W - m, y, v)
        y -= 16
    pdf.setFillColor(texte)
    pdf.setFont('Carlito', 9)
    y -= 8
    for t in para:
        pdf.drawString(m, y, t)
        y -= 12
    if signatures:
        y -= 14
        l = (W - 2 * m - 20 * (len(signatures) - 1)) / len(signatures)
        pdf.setStrokeColor(HexColor('#D9D4EA'))
        for i, s in enumerate(signatures):
            x = m + i * (l + 20)
            pdf.roundRect(x, y - 62, l, 70, 6, stroke=1, fill=0)
            pdf.setFillColor(gris)
            pdf.setFont('Carlito', 8.5)
            pdf.drawString(x + 10, y - 6, s[:60])
            pdf.drawString(x + 10, y - 18, 'Nom, date et signature')
    pied()
    pdf.save()
    return buf.getvalue()


def etiquettes_pdf(soc, lot):
    """Planches A4 de 24 étiquettes (3 x 8, 70 x 37 mm) avec un QR code à scanner à la vente."""
    from reportlab.graphics import renderPDF
    from reportlab.graphics.barcode.qr import QrCodeWidget
    from reportlab.graphics.shapes import Drawing
    buf = io.BytesIO()
    pdf = canvas.Canvas(buf, pagesize=A4)
    W, H = A4
    l, h, cote = W / 3, H / 8, 66
    pdf.setTitle(f'Étiquettes - {soc["raison_sociale"]}')
    dessins = {}
    for i, e in enumerate(lot):
        if i and i % 24 == 0:
            pdf.showPage()
        x, y = (i % 3) * l, H - (i % 24 // 3 + 1) * h
        if e['code'] not in dessins:
            w = QrCodeWidget(e['code'], barLevel='M', barBorder=1)
            b = w.getBounds()
            dessins[e['code']] = Drawing(cote, cote, transform=[cote / (b[2] - b[0]), 0, 0, cote / (b[3] - b[1]), 0, 0])
            dessins[e['code']].add(w)
        renderPDF.draw(dessins[e['code']], pdf, x + 12, y + (h - cote) / 2)
        tx, large = x + 12 + cote + 6, l - cote - 32
        nom = _wrap(e['nom'], 'Carlito-Bold', 9.5, large)[:3]
        ty = y + h - 28
        pdf.setFillColor(HexColor('#16141F'))
        pdf.setFont('Carlito-Bold', 9.5)
        for t in nom:
            pdf.drawString(tx, ty, t)
            ty -= 11
        if e['prix']:
            pdf.setFont('Carlito-Bold', 12)
            pdf.drawString(tx, ty - 5, e['prix'])
            ty -= 17
        pdf.setFillColor(HexColor('#6B6585'))
        pdf.setFont('Carlito', 7.5)
        pdf.drawString(tx, y + 16, e['code'][:22])
    pdf.save()
    return buf.getvalue()


# ------------------------------------------------------------------ tableaux et documents longs
def _entete_page(soc, titre):
    """Bandeau de couleur, nom de la société et numéro de page, sur chaque page."""
    c1, c2 = _couleur(soc['couleur1'], '#331C77'), _couleur(soc['couleur2'], '#FF2FED')

    def dessiner(pdf, doc):
        W, H = doc.pagesize
        pdf.saveState()
        pdf.setTitle(f'{titre} - {soc["raison_sociale"]}')
        pdf.setFillColor(c1)
        pdf.rect(0, H - 6, W, 6, stroke=0, fill=1)
        pdf.setFillColor(c2)
        pdf.rect(0, 0, W, 4, stroke=0, fill=1)
        pdf.setFillColor(HexColor('#6B6880'))
        pdf.setFont('Carlito', 7.5)
        pdf.drawString(doc.leftMargin, 14, f'{soc["raison_sociale"]} · {titre}')
        pdf.drawRightString(W - doc.rightMargin, 14, f'Page {doc.page} · {MARQUE}')
        pdf.restoreState()
    return dessiner


def _styles(soc):
    from reportlab.lib.styles import ParagraphStyle
    c1, base = _couleur(soc['couleur1'], '#331C77'), ParagraphStyle('t', fontName='Carlito', fontSize=10, leading=14, textColor=HexColor('#1F1B2E'))
    return {'texte': base,
            'titre': ParagraphStyle('ti', base, fontName='Carlito-Bold', fontSize=18, leading=22, textColor=c1),
            'sous': ParagraphStyle('s', base, fontSize=9.5, textColor=HexColor('#6B6880'), spaceAfter=10),
            'h2': ParagraphStyle('h2', base, fontName='Carlito-Bold', fontSize=12, leading=16, textColor=c1, spaceBefore=9, spaceAfter=3, keepWithNext=1),
            'p': ParagraphStyle('p', base, spaceAfter=5),
            'puce': ParagraphStyle('pu', base, leftIndent=14, bulletIndent=3, spaceAfter=3),
            'case': ParagraphStyle('c', base, fontSize=9, leading=11),
            'case_d': ParagraphStyle('cd', base, fontSize=9, leading=11, alignment=2),
            'tete': ParagraphStyle('te', base, fontName='Carlito-Bold', fontSize=8.5, leading=10.5, textColor=white),
            'tete_d': ParagraphStyle('ted', base, fontName='Carlito-Bold', fontSize=8.5, leading=10.5, textColor=white, alignment=2)}


def _propre(t):
    return str('' if t is None else t).replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')


def _tableau(soc, st, colonnes, lignes, total=None, hauteur=None):
    """colonnes : (libellé, largeur, 'g' ou 'd')."""
    from reportlab.platypus import Paragraph, Table, TableStyle
    c1 = _couleur(soc['couleur1'], '#331C77')
    data = [[Paragraph(_propre(l), st['tete_d' if s == 'd' else 'tete']) for l, _, s in colonnes]]
    for r in lignes:
        data.append([Paragraph(_propre(v), st['case_d' if c[2] == 'd' else 'case']) for v, c in zip(r, colonnes)])
    if total:
        data.append([Paragraph(f'<b>{_propre(v)}</b>', st['case_d' if c[2] == 'd' else 'case']) for v, c in zip(total, colonnes)])
    t = Table(data, colWidths=[c[1] for c in colonnes], rowHeights=[None] + [hauteur] * len(lignes) + [None] * bool(total) if hauteur else None, repeatRows=1)
    regles = [('BACKGROUND', (0, 0), (-1, 0), c1), ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'), ('LINEBELOW', (0, 1), (-1, -1), 0.4, HexColor('#D9D4EA')),
              ('LEFTPADDING', (0, 0), (-1, -1), 5), ('RIGHTPADDING', (0, 0), (-1, -1), 5), ('TOPPADDING', (0, 0), (-1, -1), 4), ('BOTTOMPADDING', (0, 0), (-1, -1), 5)]
    if hauteur:
        regles.append(('INNERGRID', (0, 1), (-1, -1), 0.4, HexColor('#D9D4EA')))
        regles.append(('BOX', (0, 0), (-1, -1), 0.4, HexColor('#D9D4EA')))
    if total:
        regles.append(('BACKGROUND', (0, -1), (-1, -1), HexColor('#F3F0FA')))
    t.setStyle(TableStyle(regles))
    return t


def _gras():
    from reportlab.pdfbase.pdfmetrics import registerFontFamily
    registerFontFamily('Carlito', normal='Carlito', bold='Carlito-Bold', italic='Carlito', boldItalic='Carlito-Bold')


def tableau_pdf(soc, titre, sous_titre, colonnes, lignes, total=None, note='', signatures=(), hauteur=None, paysage=True):
    """Un tableau sur autant de pages qu'il faut : état de paie, registre des immobilisations…"""
    from reportlab.platypus import KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    _gras()
    buf, st = io.BytesIO(), _styles(soc)
    doc = SimpleDocTemplate(buf, pagesize=landscape(A4) if paysage else A4, leftMargin=36, rightMargin=36, topMargin=34, bottomMargin=34)
    corps = [Paragraph(_propre(titre), st['titre']), Paragraph(_propre(sous_titre), st['sous']), _tableau(soc, st, colonnes, lignes, total, hauteur)]
    if note:
        corps += [Spacer(1, 10), Paragraph(_propre(note), st['sous'])]
    if signatures:
        t = Table([[Paragraph(_propre(s) + '<br/>Nom, date et signature', st['case']) for s in signatures]],
                  colWidths=[doc.width / len(signatures)] * len(signatures), rowHeights=[70])
        t.setStyle(TableStyle([('BOX', (0, 0), (-1, -1), 0.5, HexColor('#D9D4EA')), ('INNERGRID', (0, 0), (-1, -1), 0.5, HexColor('#D9D4EA')), ('VALIGN', (0, 0), (-1, -1), 'TOP')]))
        corps += [Spacer(1, 12), KeepTogether([t])]
    d = _entete_page(soc, titre)
    doc.build(corps, onFirstPage=d, onLaterPages=d)
    return buf.getvalue()


def texte_pdf(soc, titre, blocs):
    """blocs : ('h', texte), ('p', texte), ('l', [puces]), ('t', entêtes, lignes), ('s', [signataires])."""
    from reportlab.platypus import KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    _gras()
    buf, st = io.BytesIO(), _styles(soc)
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=52, rightMargin=52, topMargin=36, bottomMargin=30)
    corps = [Paragraph(_propre(titre), st['titre']), Paragraph(_propre(soc['raison_sociale'] + (f' {soc["forme"]}' if soc['forme'] else '')), st['sous'])]
    for b in blocs:
        if b[0] == 'h':
            corps.append(Paragraph(_propre(b[1]), st['h2']))
        elif b[0] == 'p':
            corps.append(Paragraph(_propre(b[1]), st['p']))
        elif b[0] == 'l':
            corps += [Paragraph(_propre(x), st['puce'], bulletText='•') for x in b[1]]
        elif b[0] == 't':
            l = doc.width / len(b[1])
            corps += [_tableau(soc, st, [(h, l, 'g') for h in b[1]], b[2]), Spacer(1, 8)]
        elif b[0] == 's':
            t = Table([[Paragraph(_propre(s) + '<br/>Nom, date et signature', st['case']) for s in b[1]]], colWidths=[doc.width / len(b[1])] * len(b[1]), rowHeights=[72])
            t.setStyle(TableStyle([('BOX', (0, 0), (-1, -1), 0.5, HexColor('#D9D4EA')), ('INNERGRID', (0, 0), (-1, -1), 0.5, HexColor('#D9D4EA')), ('VALIGN', (0, 0), (-1, -1), 'TOP')]))
            corps += [Spacer(1, 12), KeepTogether([t])]
    d = _entete_page(soc, titre)
    doc.build(corps, onFirstPage=d, onLaterPages=d)
    return buf.getvalue()
