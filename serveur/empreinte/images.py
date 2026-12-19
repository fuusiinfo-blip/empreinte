"""Préparation des images : photos redressées, et images nettes tirées des vidéos."""
from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageOps

EXT_PHOTOS = {".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif", ".bmp", ".tif", ".tiff"}
EXT_VIDEOS = {".mp4", ".mov", ".m4v", ".3gp", ".mkv", ".webm", ".avi"}

TAILLE_MAX = 2400  # côté le plus long des images envoyées à COLMAP (pixels)


def type_fichier(nom: str) -> str | None:
    ext = Path(nom).suffix.lower()
    if ext in EXT_PHOTOS:
        return "photo"
    if ext in EXT_VIDEOS:
        return "video"
    return None


def preparer_photo(source: Path, dest: Path) -> bool:
    """Redresse la photo (EXIF), la réduit si besoin et la garde en JPEG avec ses métadonnées."""
    try:
        try:
            import pillow_heif  # type: ignore

            pillow_heif.register_heif_opener()
        except ImportError:
            pass
        with Image.open(source) as im:
            im = ImageOps.exif_transpose(im)
            exif = im.getexif()
            im = im.convert("RGB")
            if max(im.size) > TAILLE_MAX:
                im.thumbnail((TAILLE_MAX, TAILLE_MAX), Image.LANCZOS)
            dest.parent.mkdir(parents=True, exist_ok=True)
            im.save(dest, "JPEG", quality=93, exif=exif.tobytes() if exif else b"")
        return True
    except Exception as e:  # photo illisible : on l'ignore
        print(f"[images] photo ignorée {source.name}: {e}")
        return False


def _nettete(gris: np.ndarray) -> float:
    return float(cv2.Laplacian(gris, cv2.CV_64F).var())


def extraire_images_video(video: Path, dossier: Path, nb_max: int = 150, par_seconde: float = 3.0,
                          prefixe: str = "f") -> int:
    """Découpe la vidéo en fenêtres régulières et garde l'image la plus nette de chacune.

    C'est ce qui évite les images floues de bougé, la principale cause d'échec en photogrammétrie.
    """
    cap = cv2.VideoCapture(str(video))
    if not cap.isOpened():
        print(f"[images] vidéo illisible : {video.name}")
        return 0
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    if total <= 0:
        total = 10**9  # inconnu : on lira jusqu'au bout
    duree = total / fps
    nb = int(max(8, min(nb_max, duree * par_seconde)))
    fenetre = max(1, total // nb) if total < 10**9 else int(fps / par_seconde)
    pas_analyse = 2 if fenetre >= 6 else 1  # on n'analyse qu'une image sur deux pour aller plus vite

    dossier.mkdir(parents=True, exist_ok=True)
    gardees = 0
    meilleure = None
    meilleur_score = -1.0
    idx = 0
    while True:
        ok = cap.grab()
        if not ok:
            break
        if idx % pas_analyse == 0:
            ok, img = cap.retrieve()
            if ok:
                petit = cv2.resize(img, None, fx=0.25, fy=0.25, interpolation=cv2.INTER_AREA)
                score = _nettete(cv2.cvtColor(petit, cv2.COLOR_BGR2GRAY))
                if score > meilleur_score:
                    meilleur_score, meilleure = score, img
        idx += 1
        if idx % fenetre == 0 and meilleure is not None:
            gardees += _ecrire(meilleure, dossier / f"{prefixe}{gardees:04d}.jpg")
            meilleure, meilleur_score = None, -1.0
    if meilleure is not None:
        gardees += _ecrire(meilleure, dossier / f"{prefixe}{gardees:04d}.jpg")
    cap.release()
    return gardees


def _ecrire(img: np.ndarray, chemin: Path) -> int:
    h, w = img.shape[:2]
    if max(h, w) > TAILLE_MAX:
        f = TAILLE_MAX / max(h, w)
        img = cv2.resize(img, None, fx=f, fy=f, interpolation=cv2.INTER_AREA)
    return int(cv2.imwrite(str(chemin), img, [cv2.IMWRITE_JPEG_QUALITY, 93]))
