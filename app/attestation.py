"""Attestation de formation nominative (PDF), d'après le modèle d'attestation de ACCOUNT'S SARL.

Sans date de naissance ni numéro de CNI. Chaque attestation porte un numéro unique et un QR code
qui renvoie vers la page publique de vérification (/participants/verifier/<numéro>).
La signature et le cachet ne sont pas dans le dépôt (public) : ils sont déposés depuis la page admin
et gardés en base de données. Sans eux, un espace est laissé pour signer à la main.
"""
import io
from functools import lru_cache
from pathlib import Path

from PIL import Image
from reportlab.graphics import renderPDF
from reportlab.graphics.barcode.qr import QrCodeWidget
from reportlab.graphics.shapes import Drawing
from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

ICI = Path(__file__).resolve().parent
POLICES = ICI / 'data' / 'polices'
LOGO = ICI / 'static' / 'logo_accounts.png'
MARINE = HexColor('#1F2A5C')   # bleu nuit du modèle
TEXTE = HexColor('#1F2A5C')
GRIS = HexColor('#555555')

_ok = False


def _polices():
    global _ok
    if not _ok:
        for nom, f in (('Att', 'Carlito-Regular'), ('Att-B', 'Carlito-Bold'), ('Att-I', 'Carlito-Italic')):
            pdfmetrics.registerFont(TTFont(nom, str(POLICES / f'{f}.ttf')))
        _ok = True


@lru_cache(maxsize=1)
def _symbole_estompe():
    """Symbole du logo (sans le texte), très pâle, pour le fond de page comme sur le modèle."""
    im = Image.open(LOGO).convert('RGBA').crop((0, 0, 242, 246))
    r, g, b, a = im.split()
    a = a.point(lambda v: int(v * 0.10))
    im = Image.merge('RGBA', (r, g, b, a))
    buf = io.BytesIO(); im.save(buf, 'PNG'); buf.seek(0)
    return buf.getvalue()


def numero(formation_cfg, participant):
    pre = (formation_cfg.get('attestation') or {}).get('numero_prefixe', 'ACC')
    return f"{pre}-{participant['id']:04d}"


def _paragraphe(cv, x, y, largeur, morceaux, taille=12.5, interligne=24):
    """Écrit un paragraphe justifié fait de morceaux (texte, gras). Un morceau qui ne commence pas par une espace
    se colle au mot précédent (ponctuation après un passage en gras). Retourne le y suivant."""
    unites = []  # chaque unité = liste de segments (texte, gras) sans espace entre eux
    fin_espace = True
    for texte, gras in morceaux:
        colle = not fin_espace and not texte.startswith(' ')
        fin_espace = texte.endswith(' ')
        for i, m in enumerate(texte.split(' ')):
            if not m:
                continue
            if i == 0 and unites and colle:
                unites[-1].append((m, gras))
            else:
                unites.append([(m, gras)])
    police = lambda g: 'Att-B' if g else 'Att'
    larg_u = lambda u: sum(pdfmetrics.stringWidth(m, police(g), taille) for m, g in u)
    esp = pdfmetrics.stringWidth(' ', 'Att', taille)
    lignes, cur, lcur = [], [], 0.0
    for u in unites:
        w = larg_u(u)
        if cur and lcur + esp + w > largeur:
            lignes.append(cur); cur, lcur = [], 0.0
        lcur += (esp if cur else 0) + w
        cur.append((u, w))
    if cur:
        lignes.append(cur)
    for n, ligne in enumerate(lignes):
        derniere = n == len(lignes) - 1
        total = sum(w for _, w in ligne)
        gap = esp if derniere or len(ligne) == 1 else (largeur - total) / (len(ligne) - 1)
        xx = x
        for u, w in ligne:
            xs = xx
            for m, g in u:
                cv.setFont(police(g), taille); cv.drawString(xs, y, m)
                xs += pdfmetrics.stringWidth(m, police(g), taille)
            xx += w + gap
        y -= interligne
    return y


def generer(participant, formation_cfg, cabinet, url_verification, signature=None):
    """Retourne les octets du PDF de l'attestation."""
    _polices()
    W, H = A4
    buf = io.BytesIO()
    cv = canvas.Canvas(buf, pagesize=A4)
    att = formation_cfg.get('attestation') or {}
    num = numero(formation_cfg, participant)
    cv.setTitle(f"{att.get('titre', 'Attestation de formation')} — {participant['nom']}")
    cv.setAuthor(cabinet['nom']); cv.setSubject(num)

    # fond : symbole estompé
    sym = ImageReader(io.BytesIO(_symbole_estompe()))
    cv.drawImage(sym, W / 2 - 200, H / 2 - 230, 400, 406, mask='auto')

    # en-tête
    cv.drawImage(ImageReader(str(LOGO)), 50, H - 78, 170, 170 * 246 / 1200, mask='auto')
    cv.setFillColor(MARINE)
    cv.setFont('Att-B', 8.5); cv.drawString(78, H - 92, cabinet['nom'])
    cv.drawString(78, H - 102, cabinet['ville'])
    cv.setFont('Att', 8.5); cv.drawString(78, H - 112, f"E-mail : {cabinet['email']}")
    cv.setFont('Att', 8); cv.setFillColor(GRIS)
    cv.drawRightString(W - 50, H - 92, f'N° {num}')

    # titre
    cv.setFillColor(MARINE); cv.setFont('Att-B', 22)
    cv.drawCentredString(W / 2, H - 205, att.get('titre', 'Attestation de formation'))

    x, larg = 80, W - 160
    cv.setFillColor(TEXTE)
    y = H - 265
    y = _paragraphe(cv, x, y, larg, [
        ('Je soussigné ', False), (f"{cabinet['signataire'].split(' ')[-1].upper()} {' '.join(cabinet['signataire'].split(' ')[:-1])},", True),
        (f" {cabinet['signataire_qualite']} de la société ", False), (cabinet['nom'], True),
        (f", {cabinet['presentation']}.", False)])
    y -= 14
    y = _paragraphe(cv, x, y, larg, [('Atteste par la présente que :', False)])
    y -= 14
    nom = f"{participant.get('civilite') or ''} {participant['nom']}".strip()
    y = _paragraphe(cv, x, y, larg, [
        (nom, True), (' a suivi, au sein de notre cabinet, le ', False),
        (formation_cfg['titre'].lower().replace('séminaire', 'séminaire de formation'), True),
        (f" « {formation_cfg.get('sous_titre', '')} »," if formation_cfg.get('sous_titre') else ',', False),
        (' animé par ', False), (formation_cfg.get('formateur', cabinet['signataire']), True),
        (', le ', False), (formation_cfg['date_texte'], True), (f", à {formation_cfg.get('lieu', 'Douala')}.", False)])
    if att.get('contenu'):
        y -= 14
        y = _paragraphe(cv, x, y, larg, [('La formation a porté sur ', False), (att['contenu'].strip().rstrip('.') + '.', False)])
    y -= 14
    y = _paragraphe(cv, x, y, larg, [("Cette attestation est délivrée à l'intéressé(e) pour valoir ce que de droit.", False)])
    y -= 14
    y = _paragraphe(cv, x, y, larg, [(f"Fait à Douala, le {att.get('fait_le', formation_cfg['date_texte'])}", False)])

    # bloc signature
    ys = min(y - 30, 300)
    cv.setFont('Att-B', 12); cv.drawString(95, ys, f"POUR {cabinet['nom']}")
    cv.setLineWidth(0.8); cv.setStrokeColor(MARINE); cv.line(95, ys - 3, 95 + pdfmetrics.stringWidth(f"POUR {cabinet['nom']}", 'Att-B', 12), ys - 3)
    cv.setFont('Att-B', 12); cv.drawString(100, ys - 30, cabinet['signataire'])
    cv.setFont('Att', 12)
    for i, l in enumerate(cabinet.get('signataire_lignes', [])):
        cv.drawString(100, ys - 46 - i * 16, l)
    if signature:
        try:
            ir = ImageReader(io.BytesIO(signature))
            iw, ih = ir.getSize(); w_ = min(280, iw * 95 / ih); h_ = w_ * ih / iw
            cv.drawImage(ir, W - 55 - w_, ys - 35 - h_ / 2, w_, h_, mask='auto')
        except Exception:
            pass

    # QR code de vérification
    qr = QrCodeWidget(url_verification); qr.barLevel = 'M'
    b = qr.getBounds(); taille = 56
    d = Drawing(taille, taille, transform=[taille / (b[2] - b[0]), 0, 0, taille / (b[3] - b[1]), 0, 0]); d.add(qr)
    renderPDF.draw(d, cv, W - 50 - taille, H - 172)  # sous le numéro, en haut à droite
    cv.setFont('Att', 7); cv.setFillColor(GRIS)
    cv.drawRightString(W - 50, H - 180, 'Vérifier cette attestation')

    # pied de page
    cv.setStrokeColor(HexColor('#111111')); cv.setLineWidth(1.4)
    p = cv.beginPath(); p.moveTo(48, 100); p.curveTo(52, 86, 70, 84, 110, 84); p.lineTo(W - 40, 84)
    cv.drawPath(p, stroke=1, fill=0)
    cv.setFillColor(MARINE); cv.setFont('Att', 8)
    for i, l in enumerate(cabinet.get('pied_gauche', [])):
        cv.drawString(118, 70 - i * 10, l)
    for i, l in enumerate(cabinet.get('pied_droite', [])):
        cv.drawString(W - 210, 70 - i * 10, l)
    cv.showPage(); cv.save()
    return buf.getvalue()
