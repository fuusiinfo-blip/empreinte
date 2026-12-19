"""Chaîne de reconstruction : images → COLMAP (structure + stéréo dense + maillage) → modèle allégé.

Les traitements passent l'un après l'autre dans une file (un seul GPU).
"""
from __future__ import annotations

import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path

from . import images as img
from . import modele
from .projets import Depot

# étapes COLMAP reconnues dans le journal → (début %, fin %, libellé)
ETAPES = [
    (re.compile(r"Feature extraction", re.I), 10, 20, "Repérage des points dans les images"),
    (re.compile(r"(Exhaustive|Sequential|Vocab|Spatial).*matching|Feature matching", re.I), 20, 32,
     "Mise en correspondance des images"),
    (re.compile(r"mapping|initial image pair|Registering image", re.I), 32, 50,
     "Calcul de la position des photos"),
    (re.compile(r"Image undistortion", re.I), 50, 52, "Préparation du calcul dense"),
    (re.compile(r"Patch ?match", re.I), 52, 85, "Calcul de la profondeur (GPU)"),
    (re.compile(r"Stereo fusion", re.I), 85, 90, "Fusion des profondeurs"),
    (re.compile(r"Poisson|Delaunay", re.I), 90, 93, "Création du maillage"),
]
COMPTEUR = re.compile(r"\[(\d+)/(\d+)\]|view (\d+) ?/ ?(\d+)|Registering image #\d+ \((\d+)\)", re.I)


class Traitements:
    def __init__(self, depot: Depot, config: dict):
        self.depot = depot
        self.config = config
        self.file: queue.Queue = queue.Queue()
        self.proc: subprocess.Popen | None = None
        self.en_cours: str | None = None
        self.annule = False
        self._aide: str | None = None
        threading.Thread(target=self._boucle, daemon=True).start()
        import atexit

        atexit.register(self._arreter)  # ne pas laisser COLMAP tourner seul si le serveur est fermé

    def _arreter(self) -> None:
        if self.proc and self.proc.poll() is None:
            if sys.platform == "win32":
                subprocess.run(["taskkill", "/T", "/F", "/PID", str(self.proc.pid)], capture_output=True)
            else:
                self.proc.kill()

    # ------------------------------------------------------------------ COLMAP
    def colmap(self) -> str | None:
        """Cherche COLMAP : config.json, variable EMPREINTE_COLMAP, PATH, emplacements Windows usuels."""
        candidats = [self.config.get("colmap"), os.environ.get("EMPREINTE_COLMAP"),
                     shutil.which("colmap"), shutil.which("COLMAP.bat")]
        if sys.platform == "win32":
            for base in (Path("C:/COLMAP"), Path.home() / "COLMAP", Path("C:/Program Files/COLMAP"),
                         Path(__file__).resolve().parents[1] / "COLMAP"):
                candidats += [str(base / "COLMAP.bat"), str(base / "bin" / "colmap.exe")]
                candidats += [str(p) for p in base.parent.glob("COLMAP*/COLMAP.bat")] if base.parent.exists() else []
        for c in candidats:
            if c and Path(c).exists():
                return str(c)
        return None

    def aide_colmap(self) -> str:
        if self._aide is None:
            exe = self.colmap()
            if not exe:
                return ""
            try:
                r = subprocess.run([exe, "automatic_reconstructor", "-h"], capture_output=True, text=True,
                                   errors="replace", timeout=60)
                self._aide = r.stdout + r.stderr
            except Exception as e:
                self._aide = f"erreur: {e}"
        return self._aide

    def etat_colmap(self) -> dict:
        exe = self.colmap()
        aide = self.aide_colmap() if exe else ""
        version = re.search(r"COLMAP ([\d.]+[^\s]*)", aide)
        return {
            "trouve": bool(exe), "chemin": exe,
            "version": version.group(1) if version else None,
            "cuda": bool(exe) and "without CUDA" not in aide,
        }

    # ------------------------------------------------------------------ file d'attente
    def demander(self, pid: str, qualite: str, de_zero: bool) -> None:
        self.depot.maj(pid, etat="en_attente", etape="En attente", progression=0,
                       message="Dans la file d'attente…", qualite=qualite)
        self.file.put((pid, qualite, de_zero))

    def annuler(self, pid: str) -> None:
        if self.en_cours == pid:
            self.annule = True
            if self.proc and self.proc.poll() is None:
                if sys.platform == "win32":
                    subprocess.run(["taskkill", "/T", "/F", "/PID", str(self.proc.pid)], capture_output=True)
                else:
                    self.proc.terminate()
        else:
            self.depot.maj(pid, etat="pret", etape="", message="Annulé.")

    def _boucle(self) -> None:
        while True:
            pid, qualite, de_zero = self.file.get()
            try:
                if self.depot.lire(pid)["etat"] != "en_attente":
                    continue  # annulé entre-temps
            except KeyError:
                continue
            self.en_cours, self.annule = pid, False
            try:
                self._traiter(pid, qualite, de_zero)
            except Exception as e:
                traceback.print_exc()
                msg = "Annulé." if self.annule else f"Erreur : {e}"
                self.depot.maj(pid, etat="erreur" if not self.annule else "pret", message=msg)
            finally:
                self.en_cours, self.proc = None, None

    # ------------------------------------------------------------------ le traitement
    def _traiter(self, pid: str, qualite: str, de_zero: bool) -> None:
        d = self.depot.dossier(pid)
        p = self.depot.maj(pid, etat="en_cours", etape="Préparation des images", progression=2,
                           message="", debut=time.time())
        journal = d / "journal.txt"

        # 1. préparer les nouvelles photos et extraire les images nettes des vidéos
        nb_max_video = 300 if p["mode"] == "piece" else 150
        fichiers = p["fichiers"]
        a_faire = [f for f in fichiers if not f["prepare"]]
        for i, f in enumerate(a_faire):
            if self.annule:
                raise RuntimeError("annulé")
            src = d / f["chemin"]
            if f["type"] == "photo":
                dest = d / "images" / f["session"] / (src.stem + ".jpg")
                f["images"] = int(img.preparer_photo(src, dest))
            else:
                dossier = d / "images" / f"{f['session']}_{src.stem}"
                f["images"] = img.extraire_images_video(src, dossier, nb_max=nb_max_video)
            f["prepare"] = True
            self.depot.maj(pid, fichiers=fichiers, progression=2 + int(8 * (i + 1) / len(a_faire)),
                           message=f"Préparation {i + 1}/{len(a_faire)}")
        nb_images = sum(1 for _ in (d / "images").rglob("*.jpg"))
        self.depot.maj(pid, nb_images=nb_images)
        if nb_images < 8:
            raise RuntimeError(f"seulement {nb_images} images : il en faut au moins une vingtaine "
                               "(idéalement 40 à 100) qui se chevauchent.")

        exe = self.colmap()
        if not exe:
            raise RuntimeError("COLMAP est introuvable sur ce PC. Voir le README, étape « Installer COLMAP ».")

        # 2. COLMAP — on garde la base (points déjà repérés) pour ne pas tout refaire quand on complète une pièce
        travail = d / "travail"
        if de_zero:
            shutil.rmtree(travail, ignore_errors=True)
        travail.mkdir(exist_ok=True)
        shutil.rmtree(travail / "sparse", ignore_errors=True)
        shutil.rmtree(travail / "dense", ignore_errors=True)

        aide = self.aide_colmap()
        # sans CUDA, le « GPU » de COLMAP passe par OpenGL, souvent capricieux : on reste alors sur le processeur
        gpu = "1" if self.config.get("gpu", True) and self.etat_colmap()["cuda"] else "0"
        nb_seq = nb_images > (400 if p["mode"] == "piece" else 250)
        cmd = [exe, "automatic_reconstructor",
               "--workspace_path", str(travail), "--image_path", str(d / "images"),
               "--quality", qualite if qualite in ("low", "medium", "high", "extreme") else "medium",
               "--data_type", "video" if nb_seq else "individual",
               "--use_gpu", gpu,
               "--mesher", "delaunay" if p["mode"] == "piece" else "poisson"]
        if "--dense" in aide:
            cmd += ["--dense", "1"]
        # même téléphone, même réglage → une seule « caméra » à calibrer : plus robuste
        dossiers = [x for x in (d / "images").iterdir() if x.is_dir()]
        if len(dossiers) == 1:
            cmd += ["--single_camera", "1"]
        elif "--single_camera_per_folder" in aide:
            cmd += ["--single_camera_per_folder", "1"]
        code = self._lancer(pid, cmd, journal)
        if self.annule:
            raise RuntimeError("annulé")

        # 3. récupérer le meilleur résultat disponible
        self.depot.maj(pid, etape="Allègement et export", progression=94)
        sparse = modele.meilleur_modele(travail / "sparse")
        if sparse is None and code != 0:
            raise RuntimeError(f"COLMAP s'est arrêté (code {code}). Détails dans le journal technique.")
        if sparse is None:
            raise RuntimeError("COLMAP n'a pas réussi à relier les photos entre elles. Il faut plus de "
                               "recouvrement (chaque zone visible sur 3 photos ou plus), moins de flou, "
                               "et éviter les surfaces unies ou brillantes.")
        utilisees = modele.nb_images_modele(sparse)
        poses = modele.lire_poses(sparse / "images.bin")

        source, nature = None, ""
        dense = travail / "dense" / sparse.name
        for nom, nat in (("meshed-poisson.ply", "maillage"), ("meshed-delaunay.ply", "maillage"),
                         ("fused.ply", "nuage dense")):
            if (dense / nom).exists() and (dense / nom).stat().st_size > 1000:
                source, nature = dense / nom, nat
                break
        if source is None:  # pas de CUDA → seulement le nuage de points clairsemé
            source, nature = travail / "points_clairsemes.ply", "nuage clairsemé"
            subprocess.run([exe, "model_converter", "--input_path", str(sparse),
                            "--output_path", str(source), "--output_type", "PLY"],
                           capture_output=True, timeout=600)

        shutil.rmtree(d / "resultat" / "caisse", ignore_errors=True)  # l'ancienne caisse ne correspond plus
        meta = modele.convertir(source, poses, p["mode"], d / "resultat",
                                faces_max=int(self.config.get("faces_max", 300_000)))
        duree = int(time.time() - self.depot.lire(pid).get("debut", time.time()))
        msg = f"{utilisees} images sur {nb_images} utilisées · {nature} · {duree // 60} min {duree % 60} s"
        if nature == "nuage clairsemé":
            msg += " · (pas de calcul dense : COLMAP sans CUDA ?)"
        if code != 0:
            msg += " · COLMAP s'est arrêté avant la fin : résultat partiel (voir le journal)"
        self.depot.maj(pid, etat="termine", etape="Terminé", progression=100, message=msg,
                       resultat={**meta, "nature": nature, "utilisees": utilisees, "cameras": None,
                                 "visees": None},
                       version=self.depot.lire(pid).get("version", 0) + 1)

    def _lancer(self, pid: str, cmd: list[str], journal: Path) -> int:
        env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
        with open(journal, "a", encoding="utf-8") as log:
            log.write(f"\n===== {time.ctime()}\n{' '.join(cmd)}\n")
            self.proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env,
                                         text=True, errors="replace", bufsize=1)
            debut, fin, libelle = 10, 20, "Démarrage de COLMAP"
            dernier = 0.0
            for ligne in self.proc.stdout:
                log.write(ligne)
                for motif, a, b, lib in ETAPES:
                    if motif.search(ligne) and a >= debut:
                        debut, fin, libelle = a, b, lib
                        break
                pct = debut
                m = COMPTEUR.search(ligne)
                if m:
                    g = m.groups()
                    if g[0]:
                        pct = debut + (fin - debut) * int(g[0]) / max(1, int(g[1]))
                    elif g[2]:
                        pct = debut + (fin - debut) * int(g[2]) / max(1, int(g[3]))
                    elif g[4]:
                        total = max(1, self.depot.lire(pid).get("nb_images", 1))
                        pct = debut + (fin - debut) * min(1.0, int(g[4]) / total)
                if time.time() - dernier > 1.0:
                    self.depot.maj(pid, etape=libelle, progression=int(pct))
                    dernier = time.time()
            return self.proc.wait()
