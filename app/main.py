"""Site Account's : génération en ligne d'un prévisionnel financier SYSCOHADA."""
import base64
import json
import os
from pathlib import Path

from fastapi import FastAPI, Form, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from . import licences, participants, seminaire
from .generation import contexte_outil, produire, theme_depuis
from .moteur.formulaire import PAYS, ErreurSaisie, normaliser_societe

ICI = Path(__file__).resolve().parent
BOUTIQUE = os.environ.get('URL_BOUTIQUE', 'https://chariow.com')
COOKIE = 'acc_session'

app = FastAPI(title="Account's — Prévisionnel SYSCOHADA", docs_url=None, redoc_url=None)
app.mount('/static', StaticFiles(directory=ICI / 'static'), name='static')
tpl = Jinja2Templates(directory=ICI / 'templates')
app.include_router(seminaire.router)
app.include_router(participants.router)


def cle_session(request):
    return licences.lire_jeton(request.cookies.get(COOKIE))


@app.get('/', response_class=HTMLResponse)
def accueil(request: Request, erreur: str = ''):
    if cle_session(request):
        return RedirectResponse('/outil', 303)
    return tpl.TemplateResponse(request, 'accueil.html', {'erreur': erreur, 'boutique': BOUTIQUE, 'demo': licences.DEMO})


@app.post('/connexion')
def connexion(request: Request, cle: str = Form('')):
    try:
        licences.verifier(cle)
    except licences.ErreurLicence as e:
        return tpl.TemplateResponse(request, 'accueil.html', {'erreur': str(e), 'boutique': BOUTIQUE, 'demo': licences.DEMO}, status_code=401)
    r = RedirectResponse('/outil', 303)
    r.set_cookie(COOKIE, licences.jeton(cle.strip()), httponly=True, secure=os.environ.get('HTTPS', '1') == '1', samesite='lax', max_age=8 * 3600)
    return r


@app.get('/deconnexion')
def deconnexion():
    r = RedirectResponse('/', 303); r.delete_cookie(COOKIE); return r


@app.get('/outil', response_class=HTMLResponse)
def outil(request: Request):
    cle = cle_session(request)
    if not cle:
        return RedirectResponse('/', 303)
    try:
        info = licences.verifier(cle)
    except licences.ErreurLicence as e:
        return RedirectResponse(f'/?erreur={e}', 303)
    return tpl.TemplateResponse(request, 'outil.html', contexte_outil(info['societe_liee']))


@app.post('/generer')
async def generer(request: Request, donnees: str = Form(...), logo: UploadFile | None = None,
                  primaire: str = Form('#331C77'), secondaire: str = Form('#FF2FED'), police: str = Form('Calibri')):
    cle = cle_session(request)
    if not cle:
        return JSONResponse({'erreur': 'Session expirée : reconnectez-vous avec votre clé.'}, 401)
    try:
        d = json.loads(donnees)
        info = licences.verifier(cle)
        soc = normaliser_societe(d.get('societe'))
        if not soc:
            raise ErreurSaisie('Indiquez la raison sociale.')
        if info['societe_liee'] and info['societe_liee'] != soc[:180]:
            return JSONResponse({'erreur': "Cette licence est liée à une autre société. Une licence permet de produire le prévisionnel d'une seule société."}, 403)
        nom, octets, resume = await produire(d, theme_depuis(primaire, secondaire, police), logo)
        if not info['societe_liee']:
            licences.lier(cle, soc)
    except (ErreurSaisie, licences.ErreurLicence) as e:
        return JSONResponse({'erreur': str(e)}, 400)
    except json.JSONDecodeError:
        return JSONResponse({'erreur': 'Données du formulaire illisibles.'}, 400)
    return Response(octets, media_type='application/zip', headers={
        'Content-Disposition': f'attachment; filename="{nom}"',
        'X-Resume': base64.b64encode(json.dumps(resume).encode()).decode()})


@app.exception_handler(participants.db.NonConfiguree)
def participants_non_configure(request, exc):
    return HTMLResponse("<p style='font-family:sans-serif;padding:40px'>Espace participants en cours de mise en service. "
                        "Réessayez dans quelques minutes.</p>", 503)


@app.get('/sante')
def sante():
    return {'ok': True, 'pays': len(PAYS), 'demo': licences.DEMO}
