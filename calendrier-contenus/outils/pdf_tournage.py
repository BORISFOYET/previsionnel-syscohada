"""Génère un PDF « fiche de tournage » pour une liste de dates."""
import html, sys, asyncio
from pathlib import Path
from lire_contenu import lire

JOURS = ["lundi","mardi","mercredi","jeudi","vendredi","samedi","dimanche"]
MOIS = ["janvier","février","mars","avril","mai","juin","juillet","août","septembre","octobre","novembre","décembre"]
PRODUITS = {"previsionnel": "Mention : prévisionnel en ligne (sans prix)", "kit": "Mention : kit de gestion TPE (sans prix)",
            "seminaire": "Mention : séminaire business plan du 12 décembre (sans prix)"}

def date_fr(d):
    import datetime as dt
    x = dt.date.fromisoformat(d)
    return f"{JOURS[x.weekday()]} {x.day} {MOIS[x.month-1]} {x.year}"

def para(t):
    return "".join(f"<p>{html.escape(l)}</p>" for l in t.split("\n"))

def rendu(videos, titre, sous_titre):
    css = """
    @page { size: A4; margin: 16mm 15mm; }
    body { font-family: 'Inter', 'Nunito', Arial, sans-serif; color:#1f1a33; font-size: 11.5pt; line-height:1.45; }
    h1 { font-family: Nunito, Arial; color:#331C77; font-size: 22pt; margin:0 0 4px; }
    .st { color:#6b6680; margin-bottom: 14px; }
    .video { page-break-before: always; }
    .meta { color:#6b6680; font-size: 10pt; margin-bottom: 8px; }
    .tag { display:inline-block; border:1px solid #331C77; color:#331C77; border-radius: 10px; padding: 1px 8px; font-size: 9pt; margin-right:6px; }
    h2 { font-family: Nunito, Arial; color:#331C77; font-size: 16pt; margin: 4px 0 6px; }
    h3 { font-size: 10pt; letter-spacing: .06em; text-transform: uppercase; color:#331C77; margin: 12px 0 2px; }
    .hook { font-size: 14pt; font-weight: 700; border-left: 4px solid #331C77; padding-left: 10px; }
    p { margin: 0 0 4px; }
    .ecran p { color:#4a4560; }
    table { border-collapse: collapse; width:100%; font-size: 10.5pt; }
    td, th { border-bottom: 1px solid #e4e1ee; padding: 5px 4px; text-align:left; vertical-align: top; }
    th { color:#331C77; }
    .pied { position: fixed; bottom: -8mm; right: 0; font-size: 8pt; color:#9a96ab; }
    """
    lignes = "".join(f"<tr><td>{i}</td><td>{date_fr(v['date'])}</td><td>{'Formation' if v['categorie']=='formation' else 'Entrepreneurs'}</td><td>{html.escape(v['titre'])}</td><td>{v['duree_s']//60} min {v['duree_s']%60:02d}</td></tr>" for i, v in enumerate(videos, 1))
    corps = f"<h1>{html.escape(titre)}</h1><div class='st'>{html.escape(sous_titre)}</div><table><tr><th>#</th><th>Publication</th><th>Catégorie</th><th>Sujet</th><th>Durée</th></tr>{lignes}</table>"
    for i, v in enumerate(videos, 1):
        tags = f"<span class='tag'>{'Formation' if v['categorie']=='formation' else 'Entrepreneurs'}</span><span class='tag'>{html.escape(v['pays'])}</span>"
        if v["produit"]:
            tags += f"<span class='tag'>{PRODUITS.get(v['produit'], v['produit'])}</span>"
        corps += f"""<div class='video'><div class='meta'>Vidéo {i} · publication le {date_fr(v['date'])} · {html.escape(v['lieu'])} · environ {v['duree_s']//60} min {v['duree_s']%60:02d}</div>
        <h2>{html.escape(v['titre'])}</h2>{tags}
        <h3>1. Hook</h3><div class='hook'>{para(v['hook'])}</div>
        <h3>2. Présentation</h3>{para(v['presentation'])}
        <h3>3. Problème</h3>{para(v['probleme'])}
        <h3>4. Solution</h3>{para(v['solution'])}
        <h3>5. Appel à l'action</h3>{para(v['cta'])}
        <h3>Textes à l'écran (montage)</h3><div class='ecran'>{para(v['ecran'])}</div></div>"""
    return f"<!doctype html><html><head><meta charset='utf-8'><style>{css}</style></head><body>{corps}</body></html>"

def main(dates, sortie, titre, sous_titre):
    import subprocess, tempfile
    vs = [v for v in lire(Path(__file__).resolve().parent.parent / "contenu") if not dates or v["date"] in dates]
    h = rendu(vs, titre, sous_titre)
    f = Path(tempfile.mkdtemp()) / "t.html"; f.write_text(h, encoding="utf-8")
    js = "const {chromium}=require('playwright');(async()=>{const b=await chromium.launch();const p=await b.newPage();await p.goto('file://%s');await p.pdf({path:'%s',format:'A4',printBackground:true});await b.close();})()" % (f, sortie)
    subprocess.run(["node", "-e", js], check=True)

if __name__ == "__main__":
    sortie, titre, sous_titre, *dates = sys.argv[1:]
    main(set(dates), sortie, titre, sous_titre)
