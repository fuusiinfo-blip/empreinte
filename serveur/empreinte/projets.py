"""Projets : dossiers sur disque + fichier projet.json. Un projet « pièce » se complète séance après séance."""
from __future__ import annotations

import json
import re
import threading
import time
import uuid
from pathlib import Path

_verrou = threading.RLock()


def _nom_sur(nom: str) -> str:
    nom = re.sub(r"[^A-Za-z0-9._-]+", "_", nom).strip("._") or "fichier"
    return nom[-80:]


class Depot:
    def __init__(self, racine: Path):
        self.racine = racine / "projets"
        self.racine.mkdir(parents=True, exist_ok=True)
        # un traitement interrompu (serveur arrêté) ne doit pas rester « en cours » pour toujours
        for p in self.lister():
            if p["etat"] in ("en_cours", "en_attente"):
                self.maj(p["id"], etat="erreur", message="Traitement interrompu (serveur redémarré). Relance-le.")

    # ------------------------------------------------------------------ lecture / écriture
    def dossier(self, pid: str) -> Path:
        if not re.fullmatch(r"[a-z0-9]{8,32}", pid):
            raise KeyError(pid)
        return self.racine / pid

    def lire(self, pid: str) -> dict:
        f = self.dossier(pid) / "projet.json"
        if not f.exists():
            raise KeyError(pid)
        with _verrou:
            return json.loads(f.read_text(encoding="utf-8"))

    def _ecrire(self, p: dict) -> None:
        f = self.dossier(p["id"]) / "projet.json"
        tmp = f.with_suffix(".tmp")
        tmp.write_text(json.dumps(p, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(f)

    def maj(self, pid: str, **champs) -> dict:
        with _verrou:
            p = self.lire(pid)
            p.update(champs)
            p["modifie"] = time.time()
            self._ecrire(p)
            return p

    def lister(self) -> list[dict]:
        out = []
        for d in self.racine.iterdir():
            try:
                out.append(self.lire(d.name))
            except (KeyError, json.JSONDecodeError, OSError):
                continue
        return sorted(out, key=lambda p: p.get("modifie", 0), reverse=True)

    # ------------------------------------------------------------------ actions
    def creer(self, nom: str, mode: str) -> dict:
        if mode not in ("objet", "piece"):
            mode = "objet"
        pid = uuid.uuid4().hex[:12]
        d = self.racine / pid
        for sous in ("sources", "images", "travail", "resultat"):
            (d / sous).mkdir(parents=True)
        p = {
            "id": pid, "nom": (nom or "Sans nom").strip()[:80], "mode": mode,
            "cree": time.time(), "modifie": time.time(),
            "fichiers": [], "nb_photos": 0, "nb_videos": 0,
            "etat": "vide", "etape": "", "progression": 0, "message": "",
            "resultat": None, "echelle": None, "version": 0,
        }
        with _verrou:
            self._ecrire(p)
        return p

    def ajouter_fichier(self, pid: str, nom_origine: str, flux, session: str, type_: str) -> dict:
        session = _nom_sur(session or time.strftime("%Y%m%d"))[:40]
        d = self.dossier(pid) / "sources" / session
        d.mkdir(parents=True, exist_ok=True)
        with _verrou:
            p = self.lire(pid)
            num = len(p["fichiers"]) + 1
        dest = d / f"{num:05d}_{_nom_sur(nom_origine)}"
        with open(dest, "wb") as out:
            while bloc := flux.read(1024 * 1024):
                out.write(bloc)
        with _verrou:
            p = self.lire(pid)
            p["fichiers"].append({"chemin": str(dest.relative_to(self.dossier(pid))), "type": type_,
                                  "session": session, "prepare": False, "images": 0})
            p["nb_photos"] += type_ == "photo"
            p["nb_videos"] += type_ == "video"
            if p["etat"] == "vide":
                p["etat"] = "pret"
            if p["resultat"] and p["etat"] not in ("en_cours", "en_attente"):
                p["message"] = "Nouvelles images ajoutées : relance la 3D pour les intégrer."
            p["modifie"] = time.time()
            self._ecrire(p)
            return p

    def supprimer(self, pid: str) -> None:
        import shutil

        shutil.rmtree(self.dossier(pid), ignore_errors=True)
