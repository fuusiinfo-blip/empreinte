"""Lecture des résultats COLMAP et conversion en fichiers 3D légers pour le téléphone."""
from __future__ import annotations

import json
import struct
from pathlib import Path

import numpy as np
import trimesh


# --------------------------------------------------------------------------- lecture COLMAP

def lire_poses(images_bin: Path) -> list[dict]:
    """Lit sparse/N/images.bin : position et orientation de chaque photo retenue."""
    poses = []
    with open(images_bin, "rb") as f:
        (n,) = struct.unpack("<Q", f.read(8))
        for _ in range(n):
            _id, qw, qx, qy, qz, tx, ty, tz, _cam = struct.unpack("<I7dI", f.read(64))
            nom = b""
            while (c := f.read(1)) != b"\x00":
                nom += c
            (n2d,) = struct.unpack("<Q", f.read(8))
            f.seek(24 * n2d, 1)
            R = _quat_vers_matrice(qw, qx, qy, qz)
            t = np.array([tx, ty, tz])
            poses.append({
                "nom": nom.decode("utf-8", "replace"),
                "centre": (-R.T @ t),
                "haut": -R.T @ np.array([0.0, 1.0, 0.0]),   # l'axe y de l'image pointe vers le bas
                "visee": R.T @ np.array([0.0, 0.0, 1.0]),
            })
    return poses


def _quat_vers_matrice(w, x, y, z) -> np.ndarray:
    return np.array([
        [1 - 2 * y * y - 2 * z * z, 2 * x * y - 2 * w * z, 2 * x * z + 2 * w * y],
        [2 * x * y + 2 * w * z, 1 - 2 * x * x - 2 * z * z, 2 * y * z - 2 * w * x],
        [2 * x * z - 2 * w * y, 2 * y * z + 2 * w * x, 1 - 2 * x * x - 2 * y * y],
    ])


def nb_images_modele(dossier_sparse: Path) -> int:
    f = dossier_sparse / "images.bin"
    if not f.exists():
        return 0
    with open(f, "rb") as h:
        return struct.unpack("<Q", h.read(8))[0]


def meilleur_modele(dossier: Path) -> Path | None:
    """COLMAP peut produire plusieurs morceaux (sparse/0, sparse/1…) : on garde le plus complet."""
    if not dossier.exists():
        return None
    candidats = [d for d in dossier.iterdir() if (d / "images.bin").exists()]
    if not candidats:
        return None
    return max(candidats, key=nb_images_modele)


# --------------------------------------------------------------------------- orientation

def _rotation_vers_y(haut: np.ndarray) -> np.ndarray:
    """Matrice qui envoie le vecteur `haut` sur +Y (formule de Rodrigues)."""
    a = haut / np.linalg.norm(haut)
    b = np.array([0.0, 1.0, 0.0])
    v = np.cross(a, b)
    c = float(np.dot(a, b))
    if np.linalg.norm(v) < 1e-9:
        return np.eye(3) if c > 0 else np.diag([1.0, -1.0, -1.0])
    vx = np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])
    return np.eye(3) + vx + vx @ vx * (1 / (1 + c))


# --------------------------------------------------------------------------- conversion

def convertir(source_ply: Path, poses: list[dict], mode: str, dossier_sortie: Path,
              faces_max: int = 300_000) -> dict:
    """Redresse, recentre, allège et exporte le modèle en GLB (téléphone), PLY et OBJ (Rhino, Blender…)."""
    geo = trimesh.load(source_ply, process=False)
    est_maillage = isinstance(geo, trimesh.Trimesh) and len(geo.faces) > 0

    # 1. redresser : le « haut » moyen des photos devient l'axe vertical
    if poses:
        haut = np.mean([p["haut"] for p in poses], axis=0)
        R = _rotation_vers_y(haut)
        centres = np.array([p["centre"] for p in poses]) @ R.T
    else:
        R = np.eye(3)
        centres = np.zeros((0, 3))
    sommets = np.asarray(geo.vertices) @ R.T

    # 1 bis. si un sol (ou un plancher) est visible, il donne la verticale plus sûrement que les photos
    try:
        from .caisse import trouver_sol

        taille0 = float(np.linalg.norm(np.percentile(sommets, 98, axis=0) - np.percentile(sommets, 2, axis=0)))
        ech = (trimesh.Trimesh(sommets, np.asarray(geo.faces), process=False).sample(80_000)
               if est_maillage else sommets)
        m_sol, ok, _ = trouver_sol(ech, taille0)
        if ok:
            R2 = m_sol[:3, :3]
            R = R2 @ R
            sommets = sommets @ R2.T
            centres = np.array([p["centre"] for p in poses]) @ R.T if poses else centres
    except Exception as e:
        print(f"[modele] redressement par le sol ignoré : {e}")

    # 2. recentrer : objet → au centre du modèle ; pièce → là où on se tenait
    if mode == "piece" and len(centres):
        origine = np.median(centres, axis=0)
    else:
        origine = np.median(sommets, axis=0)
    sommets = sommets - origine
    centres = centres - origine

    couleurs = _couleurs(geo)
    infos = {"type": "maillage" if est_maillage else "points"}

    if est_maillage:
        faces = np.asarray(geo.faces)
        faces = _retirer_grands_triangles(sommets, faces)
        if len(faces) > faces_max:
            sommets, faces, couleurs = _alleger(sommets, faces, couleurs, faces_max)
        m = trimesh.Trimesh(sommets, faces, vertex_colors=couleurs, process=False)
        m.remove_unreferenced_vertices()
        infos["faces"] = int(len(m.faces))
        sortie = m
    else:
        if len(sommets) > 2_000_000:
            sel = np.random.default_rng(0).choice(len(sommets), 2_000_000, replace=False)
            sommets, couleurs = sommets[sel], couleurs[sel]
        sortie = trimesh.PointCloud(sommets, colors=couleurs)
    infos["points"] = int(len(sortie.vertices))

    dossier_sortie.mkdir(parents=True, exist_ok=True)
    sortie.export(dossier_sortie / "modele.glb")
    sortie.export(dossier_sortie / "modele.ply")
    if est_maillage:
        sortie.export(dossier_sortie / "modele.obj")

    taille = float(np.linalg.norm(np.percentile(sortie.vertices, 98, axis=0)
                                  - np.percentile(sortie.vertices, 2, axis=0)))
    meta = {
        **infos,
        "mode": mode,
        "taille": taille,
        "cameras": [[round(float(x), 4) for x in c] for c in centres],
        "visees": [[round(float(x), 4) for x in (R @ p["visee"])] for p in poses],
        "sol_detecte": bool(locals().get("ok", False)),
    }
    (dossier_sortie / "meta.json").write_text(json.dumps(meta))
    return meta


def _couleurs(geo) -> np.ndarray:
    n = len(geo.vertices)
    try:
        c = np.asarray(geo.visual.vertex_colors if hasattr(geo, "visual") else geo.colors)
        if c is not None and len(c) == n:
            return c[:, :4].astype(np.uint8)
    except Exception:
        pass
    try:
        c = np.asarray(geo.colors)
        if len(c) == n:
            return c[:, :4].astype(np.uint8)
    except Exception:
        pass
    return np.full((n, 4), 200, np.uint8)


def _retirer_grands_triangles(sommets: np.ndarray, faces: np.ndarray, facteur: float = 25.0) -> np.ndarray:
    """Supprime les triangles démesurés (« toiles » tendues à travers le vide), fréquents en intérieur."""
    a, b, c = (sommets[faces[:, i]] for i in range(3))
    arete = np.maximum.reduce([np.linalg.norm(a - b, axis=1), np.linalg.norm(b - c, axis=1),
                               np.linalg.norm(c - a, axis=1)])
    seuil = np.median(arete) * facteur
    return faces[arete <= seuil]


def _alleger(sommets, faces, couleurs, faces_max):
    import fast_simplification
    from scipy.spatial import cKDTree

    reduction = 1.0 - faces_max / len(faces)
    s2, f2 = fast_simplification.simplify(sommets.astype(np.float32), faces.astype(np.int64),
                                          target_reduction=reduction)
    _, idx = cKDTree(sommets).query(s2, k=1)
    return s2, f2, couleurs[idx]
