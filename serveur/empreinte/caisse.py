"""Caisse Fraîche : de l'objet scanné à la caisse de transport sur mesure.

1. isoler l'objet (retirer le sol et le décor),
2. le poser debout dans le plus petit rectangle au sol (l'objet reste à l'endroit pendant le transport),
3. passer à l'échelle réelle en millimètres,
4. calculer la caisse avec les réglages de l'atelier,
5. exporter pour Rhino (.3dm avec calques), Shapr3D / SketchUp (.obj, .stl) et l'atelier (fiche de débit .csv).

Repère des fichiers exportés : millimètres, Z vers le haut, origine au centre du dessous de la caisse.
"""
from __future__ import annotations

import csv
import json
import math
from pathlib import Path

import cv2
import numpy as np
import trimesh

# Réglages par défaut (mm). Remplaçables dans config.json (« caisse ») et projet par projet dans la visionneuse.
REGLAGES_DEFAUT = {
    "calage_cotes": 50,      # mousse / calage entre l'objet et chaque paroi latérale
    "calage_dessous": 50,
    "calage_dessus": 50,
    "epaisseur_paroi": 15,   # contreplaqué
    "hauteur_patins": 70,    # patins sous la caisse (0 = sans patins)
    "largeur_patins": 70,
    "arrondi": 10,           # dimensions intérieures arrondies au multiple supérieur
}


# ============================================================================ géométrie de base

def _rot_y(a: float) -> np.ndarray:
    """Rotation autour de Y telle que la direction (cos a, 0, sin a) devienne l'axe X."""
    c, s = math.cos(a), math.sin(a)
    m = np.eye(4)
    m[0, 0], m[0, 2], m[2, 0], m[2, 2] = c, s, -s, c
    return m


def _translation(t) -> np.ndarray:
    m = np.eye(4)
    m[:3, 3] = t
    return m


def _appliquer(m: np.ndarray, p: np.ndarray) -> np.ndarray:
    return p @ m[:3, :3].T + m[:3, 3]


def _alignement(n: np.ndarray) -> np.ndarray:
    """Rotation 4x4 qui envoie le vecteur n sur +Y."""
    a = n / np.linalg.norm(n)
    b = np.array([0.0, 1.0, 0.0])
    v, c = np.cross(a, b), float(np.dot(a, b))
    r = np.eye(3)
    if np.linalg.norm(v) > 1e-9:
        vx = np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])
        r = np.eye(3) + vx + vx @ vx / (1 + c)
    m = np.eye(4)
    m[:3, :3] = r
    return m


# ============================================================================ 1. isoler l'objet

def trouver_sol(v: np.ndarray, taille: float, ecart_max_deg: float = 35.0) -> tuple[np.ndarray, bool, float]:
    """Cherche le plan du sol (le support sur lequel l'objet est posé), par tirages aléatoires (RANSAC).

    Le sol est le plus grand plan à peu près horizontal qui a l'essentiel de la scène au-dessus de lui
    (ce qui écarte un plafond). Renvoie une matrice qui met ce plan à y = 0 et horizontal, et si un sol a été trouvé.
    """
    rng = np.random.default_rng(0)
    ech = v if len(v) <= 60_000 else v[rng.choice(len(v), 60_000, replace=False)]
    tol = taille * 0.006
    cos_min = math.cos(math.radians(ecart_max_deg))
    meilleur, n_max = None, 0
    for _ in range(600):
        a, b, c = ech[rng.choice(len(ech), 3, replace=False)]
        n = np.cross(b - a, c - a)
        if np.linalg.norm(n) < 1e-12:
            continue
        n = n / np.linalg.norm(n)
        if n[1] < 0:
            n = -n
        if n[1] < cos_min:                                  # trop penché pour être un sol
            continue
        dist = (ech - a) @ n
        inl = np.abs(dist) < tol
        k = int(inl.sum())
        if k <= n_max:
            continue
        hors = dist[~inl]
        if len(hors) and (hors > 0).mean() < 0.75:           # la scène doit être au-dessus du sol
            continue
        meilleur, n_max = (a, n), k
    if meilleur is None or n_max < 0.06 * len(ech):
        return _translation([0, -np.percentile(v[:, 1], 1), 0]), False, 0.0
    a, n = meilleur
    pts = v[np.abs((v - a) @ n) < tol]                       # affinage : plan moyen des points retenus
    c = pts.mean(axis=0)
    _, _, vt = np.linalg.svd(pts - c, full_matrices=False)
    n2 = vt[2] if vt[2] @ n > 0 else -vt[2]
    epaisseur = float(np.percentile(np.abs((pts - c) @ n2), 95))   # « épaisseur » du sol reconstruit
    return _alignement(n2) @ _translation(-c), True, epaisseur


def composantes(v: np.ndarray, f: np.ndarray | None, taille: float) -> np.ndarray:
    """Numéro de « morceau » de chaque sommet (morceaux non reliés entre eux)."""
    if f is not None and len(f):
        g = trimesh.graph.face_adjacency(f)
        lab_faces = trimesh.graph.connected_component_labels(g, node_count=len(f))
        lab = np.full(len(v), -1)
        for k in range(3):
            lab[f[:, k]] = lab_faces
        return lab
    # nuage de points : grille de voxels ; on ignore les voxels presque vides (bruit) puis on relie les voisins
    from scipy import ndimage

    pas = taille / 60
    idx = np.floor((v - v.min(axis=0)) / pas).astype(int)
    compte = np.zeros(idx.max(axis=0) + 1, dtype=np.int32)
    np.add.at(compte, tuple(idx.T), 1)
    seuil = max(2, int(np.percentile(compte[compte > 0], 40)))
    etiq, _ = ndimage.label(compte >= seuil, structure=np.ones((3, 3, 3)))
    lab = etiq[tuple(idx.T)]
    return np.where(lab > 0, lab, -1)


def isoler(v, f, couleurs, cameras, taille):
    """Retire le sol et le décor ; garde l'objet au centre de la prise de vue."""
    # pour un maillage, on tire des points uniformément sur la surface (les sommets sont trop inégalement répartis)
    ech = trimesh.Trimesh(v, f, process=False).sample(80_000) if f is not None and len(f) else v
    m_sol, sol, epaisseur = trouver_sol(ech, taille)
    v2 = _appliquer(m_sol, v)
    tol = max(1.5 * epaisseur, taille * 0.002) if sol else -np.inf
    garde = v2[:, 1] > tol

    if f is not None and len(f):
        # on retire les triangles entièrement dans l'épaisseur du sol ; ceux qui touchent l'objet restent
        f2 = f[garde[f].any(axis=1)]
        garde = np.zeros(len(v), bool)
        garde[f2.ravel()] = True
    else:
        f2 = None
    sel = np.where(garde)[0]
    remap = np.full(len(v), -1)
    remap[sel] = np.arange(len(sel))
    vv, cc = v2[sel], couleurs[sel]
    ff = remap[f2] if f2 is not None else None
    if len(vv) < 50:
        raise ValueError("Impossible d'isoler l'objet : modèle trop pauvre.")

    lab = composantes(vv, ff, taille)
    ids, nb = np.unique(lab[lab >= 0], return_counts=True)
    if ff is not None and len(ff):
        # pour un maillage, l'importance d'un morceau = sa surface (pas son nombre de sommets)
        aires = trimesh.Trimesh(vv, ff, process=False).area_faces
        poids = np.bincount(lab[ff[:, 0]], weights=aires, minlength=int(lab.max()) + 1)
        nb = poids[ids]
    ordre = np.argsort(-nb)[:60]                     # les 60 plus gros morceaux suffisent
    ids, nb = ids[ordre], nb[ordre]

    # centre de la prise de vue = centre du cercle des caméras, vu du dessus
    if cameras is not None and len(cameras) >= 3:
        cam = _appliquer(m_sol, cameras)
        centre = np.median(cam[:, [0, 2]], axis=0)
        rayon = np.median(np.linalg.norm(cam[:, [0, 2]] - centre, axis=1))
    else:
        centre, rayon = np.median(vv[:, [0, 2]], axis=0), taille
    infos, meilleur, score_max = {}, None, -1.0
    n_max = float(nb.max())
    for i, n in zip(ids, nb):
        pts = vv[lab == i]
        infos[i] = (n, pts)
        if n < 0.05 * n_max:
            continue
        dist = np.linalg.norm(np.median(pts[:, [0, 2]], axis=0) - centre)
        score = n * math.exp(-(dist / max(rayon, 1e-9)) ** 2)   # gros ET au centre de la prise de vue
        if score > score_max:
            meilleur, score_max = i, score
    score_max = infos[meilleur][0]
    # rattacher les morceaux empilés dans l'emprise de l'objet (socle, couvercle, pieds, poignées détachées…) :
    # vu de dessus, leur emprise recouvre en bonne partie celle de l'objet
    def emprise(p):
        return np.percentile(p[:, [0, 2]], 1, axis=0), np.percentile(p[:, [0, 2]], 99, axis=0)

    gardes = [meilleur]
    lo, hi = emprise(infos[meilleur][1])
    for _ in range(3):
        ajoute = False
        for i, (n, p) in infos.items():
            if i in gardes or n < 0.002 * score_max:
                continue
            a, b = emprise(p)
            inter = np.clip(np.minimum(hi, b) - np.maximum(lo, a), 0, None).prod()
            aire = max(np.prod(b - a), 1e-12)
            if inter / aire > 0.5:
                gardes.append(i)
                lo, hi = np.minimum(lo, a), np.maximum(hi, b)
                ajoute = True
        if not ajoute:
            break
    ok = np.isin(lab, gardes)
    sel2 = np.where(ok)[0]
    remap2 = np.full(len(vv), -1)
    remap2[sel2] = np.arange(len(sel2))
    fo = None
    if ff is not None:
        fo = remap2[ff[ok[ff].all(axis=1)]]
    return vv[sel2], fo, cc[sel2], m_sol, sol


# ============================================================================ 2-4. cotes et caisse

def _arrondir(x: float, pas: float) -> float:
    return math.ceil(x / pas - 1e-9) * pas if pas > 0 else x


def calculer_caisse(dims_objet_mm: dict, r: dict) -> dict:
    L, l, H = dims_objet_mm["longueur"], dims_objet_mm["largeur"], dims_objet_mm["hauteur"]
    e, ar = r["epaisseur_paroi"], r["arrondi"]
    interieur = {
        "longueur": _arrondir(L + 2 * r["calage_cotes"], ar),
        "largeur": _arrondir(l + 2 * r["calage_cotes"], ar),
        "hauteur": _arrondir(H + r["calage_dessous"] + r["calage_dessus"], ar),
    }
    exterieur = {
        "longueur": interieur["longueur"] + 2 * e,
        "largeur": interieur["largeur"] + 2 * e,
        "hauteur": interieur["hauteur"] + 2 * e + r["hauteur_patins"],
    }
    # fiche de débit : fond et couvercle pleine taille, grands côtés entre les deux, petits côtés entre les grands
    nb_patins = 0 if r["hauteur_patins"] <= 0 else (2 if exterieur["largeur"] <= 800 else 3)
    debit = [
        {"piece": "Fond", "qte": 1, "longueur": exterieur["longueur"], "largeur": exterieur["largeur"], "epaisseur": e},
        {"piece": "Couvercle", "qte": 1, "longueur": exterieur["longueur"], "largeur": exterieur["largeur"], "epaisseur": e},
        {"piece": "Grand côté", "qte": 2, "longueur": exterieur["longueur"], "largeur": interieur["hauteur"], "epaisseur": e},
        {"piece": "Petit côté", "qte": 2, "longueur": interieur["largeur"], "largeur": interieur["hauteur"], "epaisseur": e},
    ]
    if nb_patins:
        debit.append({"piece": "Patin", "qte": nb_patins, "longueur": exterieur["longueur"],
                      "largeur": r["largeur_patins"], "epaisseur": r["hauteur_patins"]})
    surface = sum(p["qte"] * p["longueur"] * p["largeur"] for p in debit if p["piece"] != "Patin") / 1e6
    entier = lambda d: {k: int(round(x)) for k, x in d.items()}
    interieur, exterieur = entier(interieur), entier(exterieur)
    debit = [{**p, **{k: int(round(p[k])) for k in ("longueur", "largeur", "epaisseur")}} for p in debit]
    return {
        "interieur": interieur, "exterieur": exterieur, "debit": debit, "nb_patins": nb_patins,
        "surface_panneaux_m2": round(surface, 2),
        "volume_exterieur_m3": round(exterieur["longueur"] * exterieur["largeur"] * exterieur["hauteur"] / 1e9, 3),
    }


def _boites_caisse(c: dict, r: dict) -> dict[str, list[tuple[np.ndarray, np.ndarray]]]:
    """Panneaux et patins sous forme de boîtes (min, max) en mm, repère Z vers le haut."""
    e, hp = r["epaisseur_paroi"], r["hauteur_patins"]
    Le, le = c["exterieur"]["longueur"], c["exterieur"]["largeur"]
    Li, li, hi = c["interieur"]["longueur"], c["interieur"]["largeur"], c["interieur"]["hauteur"]
    z0 = hp
    b = lambda x0, y0, z0_, x1, y1, z1: (np.array([x0, y0, z0_], float), np.array([x1, y1, z1], float))
    panneaux = [
        b(-Le / 2, -le / 2, z0, Le / 2, le / 2, z0 + e),                                  # fond
        b(-Le / 2, -le / 2, z0 + e + hi, Le / 2, le / 2, z0 + 2 * e + hi),                # couvercle
        b(-Le / 2, -le / 2, z0 + e, Le / 2, -li / 2, z0 + e + hi),                        # grand côté
        b(-Le / 2, li / 2, z0 + e, Le / 2, le / 2, z0 + e + hi),                          # grand côté
        b(-Le / 2, -li / 2, z0 + e, -Li / 2, li / 2, z0 + e + hi),                        # petit côté
        b(Li / 2, -li / 2, z0 + e, Le / 2, li / 2, z0 + e + hi),                          # petit côté
    ]
    patins = []
    n, lp = c["nb_patins"], r["largeur_patins"]
    for k in range(n):
        y = -le / 2 + lp / 2 + k * (le - lp) / max(1, n - 1)
        patins.append(b(-Le / 2, y - lp / 2, 0, Le / 2, y + lp / 2, hp))
    volume = [b(-Li / 2, -li / 2, z0 + e, Li / 2, li / 2, z0 + e + hi)]
    return {"panneaux": panneaux, "patins": patins, "volume": volume}


# ============================================================================ programme principal

def preparer(dossier_resultat: Path, nom: str, echelle: float | None, reglages: dict,
             cote_reelle: dict | None = None) -> dict:
    """Calcule tout et écrit les fichiers dans resultat/caisse/. Renvoie le résumé (JSON)."""
    meta = json.loads((dossier_resultat / "meta.json").read_text())
    geo = trimesh.load(dossier_resultat / "modele.ply", process=False)
    v = np.asarray(geo.vertices, float)
    f = np.asarray(geo.faces) if isinstance(geo, trimesh.Trimesh) and len(geo.faces) else None
    try:
        couleurs = np.asarray(geo.visual.vertex_colors)[:, :4] if f is not None else np.asarray(geo.colors)[:, :4]
    except Exception:
        couleurs = np.full((len(v), 4), 200, np.uint8)
    cameras = np.array(meta.get("cameras") or [], float).reshape(-1, 3)
    taille = float(meta.get("taille") or np.linalg.norm(np.ptp(v, axis=0)))

    vo, fo, co, m_sol, sol = isoler(v, f, couleurs, cameras, taille)

    # 2. plus petit rectangle au sol (objet debout), grand côté selon X
    #    on ignore la frange de bruit qui traîne souvent au ras du sol, et les points isolés
    h_brute = float(np.percentile(vo[:, 1], 99.8 if fo is None else 100)) - (0.0 if sol else float(vo[:, 1].min()))
    base = vo[:, 1] > (0.04 * h_brute if sol else vo[:, 1].min() + 0.04 * h_brute)
    emprise = vo[base] if base.sum() > 20 else vo
    if fo is None and len(emprise) > 100:
        # nuage de points : on ne garde que les zones denses (les surfaces de l'objet), pas le bruit épars
        pas = max(h_brute / 40, 1e-9)
        idx = np.floor((emprise - emprise.min(axis=0)) / pas).astype(int)
        _, inv, cpt = np.unique(idx, axis=0, return_inverse=True, return_counts=True)
        dense = cpt[inv.ravel()] >= max(2, np.percentile(cpt, 50))
        if dense.sum() > 50:
            emprise = emprise[dense]
        d = np.linalg.norm(emprise[:, [0, 2]] - np.median(emprise[:, [0, 2]], axis=0), axis=1)
        emprise = emprise[d <= np.percentile(d, 99.5)]
    xz = emprise[:, [0, 2]].astype(np.float32)
    (cx, cz), _, _ = cv2.minAreaRect(xz)
    coins = cv2.boxPoints(cv2.minAreaRect(xz))
    aretes = [coins[(k + 1) % 4] - coins[k] for k in range(2)]
    a = max(aretes, key=lambda e: float(np.hypot(*e)))
    angle = math.atan2(float(a[1]), float(a[0]))
    m_rect = _rot_y(angle) @ _translation([-cx, 0, -cz])
    p = _appliquer(m_rect, emprise)
    lo, hi = p.min(axis=0), p.max(axis=0)
    hi[1] = float(np.percentile(_appliquer(m_rect, vo)[:, 1], 99.8 if fo is None else 100))
    m_rect = _translation([-(lo[0] + hi[0]) / 2, 0, -(lo[2] + hi[2]) / 2]) @ m_rect
    bas = lo[1] if not sol else 0.0     # posé sur le sol trouvé, sinon sur son point le plus bas
    dims_u = {"longueur": float(hi[0] - lo[0]), "largeur": float(hi[2] - lo[2]), "hauteur": float(hi[1] - bas)}

    # 3. échelle : soit l'étalonnage existant, soit une cote réelle donnée maintenant
    if cote_reelle and cote_reelle.get("valeur_mm") and dims_u.get(cote_reelle.get("axe", "")):
        echelle = cote_reelle["valeur_mm"] / 1000 / dims_u[cote_reelle["axe"]]
    resultat = {"sol_trouve": sol, "echelle": echelle, "dims_unites": dims_u, "reglages": reglages}
    if not echelle:
        resultat["a_etalonner"] = True
        return resultat
    s = echelle * 1000
    dims = {k: round(x * s) for k, x in dims_u.items()}
    c = calculer_caisse(dims, reglages)
    resultat.update({"objet_mm": dims, **c})

    # 4. repère de la caisse : mm, Z vers le haut, objet posé sur le calage du fond
    z_objet = reglages["hauteur_patins"] + reglages["epaisseur_paroi"] + reglages["calage_dessous"]
    yup_vers_zup = np.array([[1, 0, 0, 0], [0, 0, -1, 0], [0, 1, 0, 0], [0, 0, 0, 1]], float)
    m_caisse = (_translation([0, 0, z_objet]) @ yup_vers_zup @ np.diag([s, s, s, 1])
                @ _translation([0, -bas, 0]) @ m_rect @ m_sol)
    resultat["caisse_vers_modele"] = np.linalg.inv(m_caisse).T.flatten().round(9).tolist()  # ordre three.js

    sortie = dossier_resultat / "caisse"
    sortie.mkdir(exist_ok=True)
    for ancien in sortie.iterdir():          # on repart propre (le nom du scan a pu changer)
        ancien.unlink()
    # objet seul, dans le repère du modèle, pour la visionneuse
    m_inv_sol = np.linalg.inv(m_sol)
    vo_modele = _appliquer(m_inv_sol, vo)
    (trimesh.Trimesh(vo_modele, fo, vertex_colors=co, process=False) if fo is not None
     else trimesh.PointCloud(vo_modele, colors=co)).export(sortie / "objet.glb")

    v_mm = _appliquer(m_caisse, _appliquer(m_inv_sol, vo))
    boites = _boites_caisse(c, reglages)
    base = _nom_fichier(nom)
    _exporter_3dm(sortie / f"{base}_caisse.3dm", v_mm, fo, co, boites, c, dims, nom)
    _exporter_obj(sortie / f"{base}_caisse.obj", v_mm, fo, boites)
    if fo is not None:
        trimesh.Trimesh(v_mm, fo, process=False).export(sortie / f"{base}_objet.stl")
    _exporter_fiche(sortie / f"{base}_fiche.csv", nom, dims, c, reglages)
    resultat["fichiers"] = sorted(p.name for p in sortie.iterdir() if p.name != "objet.glb" and p.suffix != ".json")
    (sortie / "caisse.json").write_text(json.dumps(resultat, ensure_ascii=False))
    return resultat


def _nom_fichier(nom: str) -> str:
    import re
    import unicodedata

    n = unicodedata.normalize("NFKD", nom).encode("ascii", "ignore").decode()
    return re.sub(r"[^A-Za-z0-9_-]+", "_", n).strip("_")[:40] or "scan"


# ============================================================================ exports

def _exporter_3dm(chemin, v, f, couleurs, boites, c, dims, nom):
    import rhino3dm as r3

    m3 = r3.File3dm()
    m3.Settings.ModelUnitSystem = r3.UnitSystem.Millimeters
    m3.Settings.ModelAbsoluteTolerance = 0.1

    def calque(nom_calque, rgb):
        return m3.Layers.AddLayer(nom_calque, (*rgb, 255))

    i_objet = calque("Objet scanné", (120, 110, 95))
    i_pann = calque("Caisse - panneaux", (184, 134, 43))
    i_pat = calque("Caisse - patins", (120, 85, 30))
    i_vol = calque("Caisse - volume intérieur", (90, 140, 200))
    i_cotes = calque("Cotes", (43, 39, 33))

    def attr(i, nom_obj=""):
        a = r3.ObjectAttributes()
        a.LayerIndex = i
        if nom_obj:
            a.Name = nom_obj
        return a

    if f is not None:
        mesh = r3.Mesh()
        for x, y, z in v:
            mesh.Vertices.Add(float(x), float(y), float(z))
        for a_, b_, c_ in f:
            mesh.Faces.AddFace(int(a_), int(b_), int(c_))
        for col in couleurs:
            mesh.VertexColors.Add(int(col[0]), int(col[1]), int(col[2]))
        mesh.Normals.ComputeNormals()
        m3.Objects.AddMesh(mesh, attr(i_objet, nom))
    else:
        pc = r3.PointCloud()
        for (x, y, z), col in zip(v, couleurs):
            pc.Add(r3.Point3d(float(x), float(y), float(z)), (int(col[0]), int(col[1]), int(col[2]), 255))
        m3.Objects.AddPointCloud(pc, attr(i_objet, nom))

    noms = ["Fond", "Couvercle", "Grand côté", "Grand côté", "Petit côté", "Petit côté"]
    for (lo, hi), n in zip(boites["panneaux"], noms):
        m3.Objects.AddBrep(r3.Brep.CreateFromBox(r3.BoundingBox(*lo, *hi)), attr(i_pann, n))
    for lo, hi in boites["patins"]:
        m3.Objects.AddBrep(r3.Brep.CreateFromBox(r3.BoundingBox(*lo, *hi)), attr(i_pat, "Patin"))
    for lo, hi in boites["volume"]:
        m3.Objects.AddBrep(r3.Brep.CreateFromBox(r3.BoundingBox(*lo, *hi)), attr(i_vol, "Volume intérieur"))

    ext, it = c["exterieur"], c["interieur"]
    texte = (f"{nom}\nObjet {dims['longueur']} x {dims['largeur']} x {dims['hauteur']} mm\n"
             f"Intérieur {it['longueur']:.0f} x {it['largeur']:.0f} x {it['hauteur']:.0f} mm\n"
             f"Extérieur {ext['longueur']:.0f} x {ext['largeur']:.0f} x {ext['hauteur']:.0f} mm")
    m3.Objects.AddTextDot(texte, r3.Point3d(0, -ext["largeur"] / 2 - 150, ext["hauteur"]), attr(i_cotes, "Cotes"))
    m3.Write(str(chemin), 7)  # format Rhino 7 : lisible par Rhino 7 et 8


def _exporter_obj(chemin, v, f, boites):
    """OBJ en mm, Z vers le haut, un groupe par élément (objet, panneaux, patins)."""
    lignes = ["# Caisse Fraîche — export Empreinte — millimètres, Z vers le haut"]
    decal = 1

    def groupe(nom, vv, ff):
        nonlocal decal
        lignes.append(f"o {nom}")
        lignes.extend(f"v {x:.2f} {y:.2f} {z:.2f}" for x, y, z in vv)
        lignes.extend(f"f {a + decal} {b + decal} {c + decal}" for a, b, c in ff)
        decal += len(vv)

    if f is not None:
        groupe("objet_scanne", v, f)
    else:
        lignes.append("o objet_scanne_points")
        lignes.extend(f"v {x:.2f} {y:.2f} {z:.2f}" for x, y, z in v)
        decal += len(v)
    for nom_g, liste in (("caisse_panneau", boites["panneaux"]), ("caisse_patin", boites["patins"])):
        for k, (lo, hi) in enumerate(liste):
            b = trimesh.creation.box(bounds=[lo, hi])
            groupe(f"{nom_g}_{k + 1}", b.vertices, b.faces)
    Path(chemin).write_text("\n".join(lignes) + "\n", encoding="utf-8")


def _exporter_fiche(chemin, nom, dims, c, r):
    """Fiche pour l'atelier et pour le calculateur de devis (CSV point-virgule, s'ouvre dans Excel)."""
    with open(chemin, "w", newline="", encoding="utf-8-sig") as h:
        w = csv.writer(h, delimiter=";")
        w.writerow(["Caisse Fraîche — fiche caisse", nom])
        w.writerow([])
        w.writerow(["", "Longueur (mm)", "Largeur (mm)", "Hauteur (mm)"])
        w.writerow(["Objet (scan)", dims["longueur"], dims["largeur"], dims["hauteur"]])
        w.writerow(["Caisse intérieur", *[int(c["interieur"][k]) for k in ("longueur", "largeur", "hauteur")]])
        w.writerow(["Caisse extérieur", *[int(c["exterieur"][k]) for k in ("longueur", "largeur", "hauteur")]])
        w.writerow([])
        w.writerow(["Volume extérieur (m³)", str(c["volume_exterieur_m3"]).replace(".", ",")])
        w.writerow(["Surface de panneaux (m²)", str(c["surface_panneaux_m2"]).replace(".", ",")])
        w.writerow([])
        w.writerow(["Débit", "Quantité", "Longueur (mm)", "Largeur (mm)", "Épaisseur (mm)"])
        for p in c["debit"]:
            w.writerow([p["piece"], p["qte"], int(p["longueur"]), int(p["largeur"]), int(p["epaisseur"])])
        w.writerow([])
        w.writerow(["Réglages utilisés"])
        for k, val in r.items():
            w.writerow([k, val])
