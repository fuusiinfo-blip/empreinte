"""Serveur Empreinte : reçoit photos et vidéos du téléphone, lance la 3D sur le PC, sert la visionneuse."""
from __future__ import annotations

import json
import socket
import sys
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import caisse as cs
from . import images as img
from .projets import Depot
from .traitement import Traitements

RACINE = Path(__file__).resolve().parents[1]
STATIQUE = Path(__file__).resolve().parent / "static"


def charger_config() -> dict:
    conf = {"port": 8000, "dossier_donnees": "donnees", "colmap": "", "gpu": True, "faces_max": 300000,
            "caisse": {}}
    f = RACINE / "config.json"
    if f.exists():
        conf.update(json.loads(f.read_text(encoding="utf-8")))
    return conf


CONFIG = charger_config()
DONNEES = (RACINE / CONFIG["dossier_donnees"]).resolve()
depot = Depot(DONNEES)
traitements = Traitements(depot, CONFIG)

app = FastAPI(title="Empreinte")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
app.mount("/static", StaticFiles(directory=STATIQUE), name="static")


def _projet(pid: str) -> dict:
    try:
        return depot.lire(pid)
    except KeyError:
        raise HTTPException(404, "Projet introuvable")


def _public(p: dict) -> dict:
    q = {k: v for k, v in p.items() if k != "fichiers"}
    q["nb_fichiers"] = len(p.get("fichiers", []))
    return q


# ---------------------------------------------------------------------------- API
@app.get("/api/etat")
def etat():
    return {"nom": "Empreinte", "version": 1, "colmap": traitements.etat_colmap(),
            "en_cours": traitements.en_cours, "adresse": adresse_locale(CONFIG["port"])}


@app.get("/api/projets")
def projets():
    return [_public(p) for p in depot.lister()]


class NouveauProjet(BaseModel):
    nom: str = ""
    mode: str = "objet"


@app.post("/api/projets")
def creer(np_: NouveauProjet):
    return _public(depot.creer(np_.nom, np_.mode))


@app.get("/api/projets/{pid}")
def projet(pid: str):
    return _public(_projet(pid))


@app.delete("/api/projets/{pid}")
def supprimer(pid: str):
    _projet(pid)
    if traitements.en_cours == pid:
        raise HTTPException(409, "Traitement en cours : annule-le d'abord.")
    depot.supprimer(pid)
    return {"ok": True}


@app.post("/api/projets/{pid}/envoi")
def envoi(pid: str, fichier: UploadFile = File(...), session: str = Form("")):
    _projet(pid)
    type_ = img.type_fichier(fichier.filename or "")
    if type_ is None and fichier.content_type:
        type_ = "video" if fichier.content_type.startswith("video") else (
            "photo" if fichier.content_type.startswith("image") else None)
    if type_ is None:
        raise HTTPException(415, f"Type de fichier non pris en charge : {fichier.filename}")
    nom = fichier.filename or ("video.mp4" if type_ == "video" else "photo.jpg")
    if not Path(nom).suffix:
        nom += ".mp4" if type_ == "video" else ".jpg"
    p = depot.ajouter_fichier(pid, nom, fichier.file, session, type_)
    return _public(p)


class Demande(BaseModel):
    qualite: str = "medium"
    de_zero: bool = False


@app.post("/api/projets/{pid}/lancer")
def lancer(pid: str, d: Demande):
    p = _projet(pid)
    if p["etat"] in ("en_cours", "en_attente"):
        raise HTTPException(409, "Déjà en cours.")
    if not p["fichiers"]:
        raise HTTPException(400, "Ajoute d'abord des photos ou une vidéo.")
    traitements.demander(pid, d.qualite, d.de_zero)
    return _public(depot.lire(pid))


@app.post("/api/projets/{pid}/annuler")
def annuler(pid: str):
    _projet(pid)
    traitements.annuler(pid)
    return _public(depot.lire(pid))


class Echelle(BaseModel):
    metres_par_unite: float | None = None


@app.post("/api/projets/{pid}/echelle")
def echelle(pid: str, e: Echelle):
    _projet(pid)
    return _public(depot.maj(pid, echelle=e.metres_par_unite))


class DemandeCaisse(BaseModel):
    reglages: dict = {}
    cote_axe: str | None = None        # "longueur", "largeur" ou "hauteur"
    cote_mm: float | None = None       # sa vraie valeur, mesurée sur l'objet


def reglages_caisse(p: dict, demandes: dict | None = None) -> dict:
    r = {**cs.REGLAGES_DEFAUT, **CONFIG.get("caisse", {}), **(p.get("reglages_caisse") or {})}
    for k, v in (demandes or {}).items():
        if k in cs.REGLAGES_DEFAUT:
            try:
                r[k] = max(0.0, float(v))
            except (TypeError, ValueError):
                pass
    return r


@app.get("/api/projets/{pid}/caisse")
def caisse_lire(pid: str):
    p = _projet(pid)
    f = depot.dossier(pid) / "resultat" / "caisse" / "caisse.json"
    if f.exists():
        return json.loads(f.read_text(encoding="utf-8"))
    return {"reglages": reglages_caisse(p), "vide": True}


@app.post("/api/projets/{pid}/caisse")
def caisse_calculer(pid: str, d: DemandeCaisse):
    p = _projet(pid)
    if not p.get("resultat"):
        raise HTTPException(400, "Il faut d'abord un modèle 3D.")
    r = reglages_caisse(p, d.reglages)
    cote = {"axe": d.cote_axe, "valeur_mm": d.cote_mm} if d.cote_axe and d.cote_mm else None
    try:
        res = cs.preparer(depot.dossier(pid) / "resultat", p["nom"], p.get("echelle"), r, cote)
    except ValueError as e:
        raise HTTPException(422, str(e))
    depot.maj(pid, reglages_caisse=r, echelle=res.get("echelle") or p.get("echelle"))
    return res


@app.get("/api/projets/{pid}/caisse/{nom}")
def caisse_fichier(pid: str, nom: str):
    _projet(pid)
    dossier = (depot.dossier(pid) / "resultat" / "caisse").resolve()
    f = (dossier / nom).resolve()
    if f.parent != dossier or not f.exists() or f.suffix not in (".3dm", ".obj", ".stl", ".csv", ".glb"):
        raise HTTPException(404)
    return FileResponse(f, filename=f.name, headers={"Cache-Control": "no-cache"})


@app.get("/api/projets/{pid}/journal")
def journal(pid: str):
    f = depot.dossier(pid) / "journal.txt"
    if not f.exists():
        return HTMLResponse("(vide)", media_type="text/plain")
    lignes = f.read_text(encoding="utf-8", errors="replace").splitlines()[-300:]
    return HTMLResponse("\n".join(lignes), media_type="text/plain; charset=utf-8")


@app.get("/api/projets/{pid}/fichier/{nom}")
def fichier_resultat(pid: str, nom: str):
    p = _projet(pid)
    if nom not in ("modele.glb", "modele.ply", "modele.obj", "meta.json"):
        raise HTTPException(404)
    f = depot.dossier(pid) / "resultat" / nom
    if not f.exists():
        raise HTTPException(404, "Pas encore de résultat")
    nom_dl = f"{p['nom']}{f.suffix}" if nom != "meta.json" else nom
    return FileResponse(f, filename=nom_dl, headers={"Cache-Control": "no-cache"})


# ---------------------------------------------------------------------------- pages
@app.get("/", response_class=HTMLResponse)
def accueil():
    return (STATIQUE / "index.html").read_text(encoding="utf-8")


@app.get("/voir/{pid}", response_class=HTMLResponse)
def voir(pid: str):
    _projet(pid)
    return (STATIQUE / "visionneuse.html").read_text(encoding="utf-8")


# ---------------------------------------------------------------------------- démarrage
def adresse_locale(port: int) -> str:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        ip = s.getsockname()[0]
        s.close()
    except OSError:
        ip = "127.0.0.1"
    return f"http://{ip}:{port}"


def main() -> None:
    import uvicorn

    port = int(CONFIG["port"])
    c = traitements.etat_colmap()
    print("\n" + "=" * 62)
    print("  EMPREINTE — serveur de reconstruction 3D")
    print(f"  Adresse à saisir dans l'appli :  {adresse_locale(port)}")
    print(f"  Données : {DONNEES}")
    if c["trouve"]:
        print(f"  COLMAP {c['version'] or ''} trouvé{' avec CUDA' if c['cuda'] else ' SANS CUDA (pas de maillage)'}")
    else:
        print("  ATTENTION : COLMAP introuvable — voir le README.")
    print("  (laisse cette fenêtre ouverte ; Ctrl+C pour arrêter)")
    print("=" * 62 + "\n", flush=True)
    uvicorn.run(app, host="0.0.0.0", port=port, log_level="warning")


if __name__ == "__main__":
    sys.exit(main())
