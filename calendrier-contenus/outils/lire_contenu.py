"""Lit les fichiers contenu/*.txt et renvoie la liste des vidéos (dict)."""
import json, re, sys
from pathlib import Path

CLES = {"HOOK": "hook", "PRESENTATION": "presentation", "PROBLEME": "probleme",
        "SOLUTION": "solution", "CTA": "cta", "ECRAN": "ecran"}

def lire(dossier: Path):
    videos = []
    for f in sorted(dossier.glob("*.txt")):
        cur, cle = None, None
        for ligne in f.read_text(encoding="utf-8").splitlines():
            if ligne.startswith("=== "):
                d, cat, titre, pays, lieu, produit = [x.strip() for x in ligne[4:].split("|")]
                cur = {"date": d, "categorie": cat, "titre": titre, "pays": pays, "lieu": lieu,
                       "produit": "" if produit == "-" else produit}
                for v in CLES.values():
                    cur[v] = []
                videos.append(cur); cle = None
            elif ligne.rstrip(":") in CLES and ligne.endswith(":"):
                cle = CLES[ligne.rstrip(":")]
            elif cur is not None and cle and ligne.strip():
                cur[cle].append(ligne.strip())
    for v in videos:
        for k in CLES.values():
            v[k] = "\n".join(v[k])
        mots = sum(len(v[k].split()) for k in ("hook", "presentation", "probleme", "solution", "cta"))
        v["mots"] = mots
        v["duree_s"] = round(mots / 2.6)  # ~155 mots/min
    videos.sort(key=lambda v: v["date"])
    return videos

if __name__ == "__main__":
    vs = lire(Path(__file__).resolve().parent.parent / "contenu")
    if len(sys.argv) > 1:
        Path(sys.argv[1]).write_text(json.dumps(vs, ensure_ascii=False, indent=1), encoding="utf-8")
    for v in vs:
        print(v["date"], v["categorie"][:5], v["duree_s"], "s", v["mots"], "mots", v["titre"])
