# Empreinte — scan 3D par photos ou vidéo (alternative libre à Kiri Engine)

Tu prends des photos ou tu filmes avec ton téléphone, ton PC calcule la 3D, et tu explores le résultat sur le téléphone :
**autour** d'un objet, ou **dedans** pour une pièce, comme si tu y étais.

```
 Téléphone (appli Empreinte)            PC Windows + carte NVIDIA (serveur Empreinte)
 ───────────────────────────            ─────────────────────────────────────────────
 photos / vidéo  ──── Wi-Fi ────►  tri des images nettes → COLMAP (photogrammétrie GPU)
 visionneuse 3D  ◄──────────────  maillage coloré allégé (GLB, PLY, OBJ)
```

Kiri Engine fait la même chose, mais calcule sur ses propres serveurs. Ici, c'est **ton PC** qui fait le calcul :
gratuit, sans limite, et les images restent chez toi.

---

## 1. Mettre le projet sur GitHub et récupérer l'appli

1. Crée un compte sur <https://github.com> si tu n'en as pas, puis **New repository** (nom : `empreinte`, public ou privé).
2. Sur la page du dépôt vide : **uploading an existing file**, puis glisse **tout le contenu** du dossier `empreinte`
   (y compris le dossier `.github`), et valide avec **Commit changes**.
   *(Le plus simple est de le faire depuis un ordinateur ; GitHub Desktop marche aussi.)*
3. Onglet **Actions** : la fabrication de l'appli démarre toute seule (environ 5 minutes).
4. Quand elle est verte, va dans **Releases** (colonne de droite de la page d'accueil du dépôt).
   **Depuis le téléphone**, ouvre la dernière version, touche **Empreinte.apk**, puis ouvre le fichier téléchargé.
   Android demandera d'autoriser l'installation depuis le navigateur : accepte.

Chaque modification envoyée sur GitHub produit une nouvelle version, qui s'installe par-dessus la précédente.

> Si le dépôt est privé, il faut être connecté à GitHub dans le navigateur du téléphone pour voir la page Releases.

## 2. Installer le serveur sur le PC (une seule fois)

1. **Python** : installe Python 3.12 depuis <https://www.python.org/downloads/> en cochant
   **« Add python.exe to PATH »**.
2. **COLMAP** (le moteur de photogrammétrie) : sur <https://github.com/colmap/colmap/releases>, prends la
   dernière version **`…-windows-cuda.zip`**, et décompresse-la dans `C:\COLMAP`
   (il doit y avoir `C:\COLMAP\COLMAP.bat`). La version *cuda* est indispensable pour obtenir un maillage :
   sans elle, tu n'auras qu'un nuage de points.
   Si tu le mets ailleurs, indique le chemin dans `serveur\config.json`, par exemple
   `"colmap": "D:\\Outils\\COLMAP\\COLMAP.bat"`.
3. Pilote NVIDIA à jour (GeForce Experience ou nvidia.com).
4. Dans le dossier `serveur`, double-clique **`installer_windows.bat`**.

## 3. Utilisation

1. Sur le PC, double-clique **`serveur\lancer_windows.bat`**. La fenêtre affiche l'adresse à utiliser, par exemple
   `http://192.168.1.20:8000`. Laisse-la ouverte. La première fois, Windows demande d'autoriser Python sur le
   réseau : coche **réseau privé**.
2. Sur le téléphone (même Wi-Fi), ouvre **Empreinte**, saisis l'adresse, puis **Se connecter**.
3. **Nouveau scan** : choisis **Objet** ou **Pièce**.
4. Prends les images : **filmer** (le plus simple), **photo par photo** (l'appareil photo se rouvre après chaque
   cliché, appuie sur retour pour finir), ou **importer** depuis la galerie. Elles partent aussitôt vers le PC.
5. **Lancer la reconstruction** (qualité « Moyenne » pour commencer). Compte de quelques minutes à une
   demi-heure selon le nombre d'images et la qualité.
6. **Voir en 3D** :
   - **Autour** : un doigt pour tourner, deux doigts pour zoomer ou se décaler.
   - **Dedans** : glisse pour regarder, flèches à l'écran pour avancer, ⇡ ⇣ pour monter ou descendre.
     Sur PC : ZQSD ou les flèches, plus la molette.
   - **📏 Mesurer** : touche deux points. Puis **Étalonner** : donne la vraie longueur d'un segment connu
     (une porte, une règle posée dans la scène) et toutes les mesures suivantes sont en centimètres.
   - **⋯** : positions des prises de vue, et téléchargement en **GLB**, **PLY** (Rhino, Blender) ou **OBJ**.

Tout marche aussi depuis le navigateur du PC : ouvre `http://localhost:8000`.

### Caisse Fraîche : de l'objet scanné à la caisse de transport

Dans la visionneuse, bouton **📦 Caisse** :

1. **Échelle** : la photogrammétrie ne connaît pas les vraies dimensions. Mesure une cote de l'objet au mètre
   (la hauteur, par exemple), choisis l'axe et saisis-la en mm. Tu peux aussi étalonner avec 📏 sur une
   longueur connue de la scène. C'est à faire une seule fois par scan.
2. **Calculer la caisse** : le serveur retire le sol et le décor, garde l'objet au centre de la prise de vue,
   le pose **debout** et trouve le plus petit rectangle au sol qui le contient (l'objet n'est jamais couché).
   Il calcule ensuite la caisse et l'affiche en transparence autour du modèle.
   Coche **objet seul** pour vérifier que le détourage est bon.
3. **Télécharger** (le plus pratique est d'ouvrir la visionneuse sur le PC : `http://localhost:8000`) :
   - **Rhino (.3dm)** : en millimètres, avec les calques *Objet scanné*, *Caisse – panneaux*, *Caisse – patins*,
     *Caisse – volume intérieur* et *Cotes*. Chaque panneau est un solide séparé.
   - **Shapr3D / SketchUp (.obj)** : l'objet et les panneaux, en millimètres. À l'import, choisis
     **millimètres** ; si l'objet arrive couché, change l'option d'axe vertical (Y/Z) de l'import.
   - **Objet seul (.stl)** : le maillage de l'objet, en mm, à la même position que dans la caisse.
   - **Fiche (.csv)** : s'ouvre dans Excel. Elle contient les cotes de l'objet, les cotes intérieures et
     extérieures, le volume, la surface de panneaux et la liste de débit (fond, couvercle, côtés, patins).
     Ces valeurs se recopient dans le calculateur de devis.

Tous les fichiers partagent le même repère : **mm, Z vers le haut, origine au centre du dessous de la caisse**.
L'objet est posé sur le calage du fond.

**Règles de calcul** (réglables dans le panneau, ou une fois pour toutes dans `serveur/config.json`, rubrique `caisse`) :

| Cote | Formule | Réglage par défaut |
|---|---|---|
| Intérieur L et l | objet + 2 × calage des côtés, arrondi au multiple supérieur | calage 50 mm, arrondi 10 mm |
| Intérieur H | objet + calage dessous + calage dessus, arrondi | 50 + 50 mm |
| Extérieur L et l | intérieur + 2 × épaisseur des panneaux | panneaux 15 mm |
| Extérieur H | intérieur + 2 × épaisseur + hauteur des patins | patins 70 × 70 mm (2, ou 3 au-delà de 80 cm de large) |
| Débit | fond et couvercle pleine taille ; grands côtés pleine longueur entre fond et couvercle ; petits côtés entre les grands | |

Ces valeurs sont des valeurs de départ, à remplacer par celles de ton calculateur Calcul_Devis.

Pour un bon détourage : pose l'objet sur un sol bien visible et texturé, et tourne autour en gardant l'objet
au centre. Plus le scan est complet (dessus compris), plus les cotes sont justes. Compte ± 1 à 2 % d'écart
sur les cotes ; le calage l'absorbe largement.

### Réussir ses prises de vue

| | Objet | Pièce |
|---|---|---|
| Mouvement | 2 à 3 tours lents, à des hauteurs différentes | **ne pas pivoter sur place** : se déplacer le long des murs en visant le mur d'en face |
| Quantité | 40 à 100 photos, ou 1 à 2 min de vidéo | 100 à 300 photos, ou plusieurs vidéos |
| Recouvrement | chaque zone sur au moins 3 images | idem, plus les angles, le sol et le plafond |
| À éviter | flou, reflets, surfaces unies ; poser l'objet sur un support texturé | fenêtres en contre-jour, murs blancs unis (y coller quelques repères en papier) |

**Compléter une pièce petit à petit** : reviens dans le même scan, ajoute de nouvelles images (même un autre jour),
puis **Recalculer**. Les points déjà repérés sont réutilisés ; seules les nouvelles images sont analysées en plus.
« Tout recommencer » efface ces calculs intermédiaires (les images, elles, sont gardées).

---

## Ce qui est fait, et ce qui reste à faire

| Fonction | Kiri Engine | Empreinte (version 1) |
|---|---|---|
| Photogrammétrie depuis photos ou vidéo | ✓ (dans leur cloud) | ✓ (sur ton PC, COLMAP + GPU) |
| Tri automatique des images nettes d'une vidéo | ✓ | ✓ |
| Scan de pièce, complétable en plusieurs fois | partiel | ✓ (vue « dedans », recalcul cumulatif) |
| Mesures à l'échelle réelle | LiDAR (iPhone Pro) | par étalonnage sur une longueur connue |
| Texture photo haute définition | ✓ | couleurs par sommet (plus doux qu'une texture) |
| Gaussian splatting (rendu photoréaliste) | ✓ | prochaine étape |
| Détourage automatique de l'objet | ✓ | prochaine étape |
| Calcul sur le téléphone seul | non | non (trop lourd pour un téléphone) |

**Prochaines étapes envisagées**
1. **Gaussian splatting** avec [Brush](https://github.com/ArthurBrussee/brush) (libre, fonctionne sous Windows),
   à partir des positions de photos que COLMAP calcule déjà. C'est le rendu le plus réaliste pour les intérieurs.
2. **Maillage texturé** avec [OpenMVS](https://github.com/cdcseacave/openMVS) (`TextureMesh`), pour des textures nettes.
3. **Détourage** de l'objet (supprimer le sol et le décor automatiquement).

---

## Dépannage

- **« Pas de réponse du PC »** : même Wi-Fi ? fenêtre du serveur ouverte ? pare-feu Windows : *Paramètres →
  Pare-feu → Autoriser une application* → cocher Python (privé). Certaines box isolent les appareils
  (mode « invité ») : utilise le Wi-Fi principal.
- **« COLMAP n'a pas réussi à relier les photos »** : pas assez de recouvrement, images floues ou surfaces trop
  unies. Ajoute des images intermédiaires puis relance.
- **Seulement un nuage de points** : COLMAP installé sans CUDA, ou carte non NVIDIA. Reprends la version
  `windows-cuda`.
- **Détails techniques** : bouton **Journal technique** dans l'appli (ou `serveur\donnees\projets\<id>\journal.txt`).
- **Hors de chez toi** : installe [Tailscale](https://tailscale.com) sur le PC et le téléphone, puis utilise
  l'adresse Tailscale du PC. N'ouvre pas le port 8000 sur Internet : le serveur n'a pas de mot de passe.

## Organisation du code

```
android/                     appli Android (Java, aucune bibliothèque externe)
  app/src/main/java/fr/empreinte/scan/
    MainActivity.java        accueil : adresse du PC, liste des scans
    ProjetActivity.java      prise de vues, envoi, lancement et suivi du calcul
    VisionneuseActivity.java visionneuse 3D plein écran
    Api.java, Ui.java        échanges réseau, mise en forme
serveur/                     serveur Python (FastAPI)
  empreinte/app.py           API et pages web
  empreinte/traitement.py    file de calcul, pilotage de COLMAP, suivi de progression
  empreinte/images.py        photos redressées, images nettes extraites des vidéos
  empreinte/modele.py        lecture COLMAP, redressement, allègement, export GLB/PLY/OBJ
  empreinte/caisse.py        Caisse Fraîche : détourage, cotes, calcul de caisse, exports 3DM/OBJ/STL/CSV
  empreinte/static/          visionneuse three.js (autour / dedans / mesure), page web
.github/workflows/android.yml   fabrique l'APK et la publie dans Releases
```

La clé de signature `android/app/empreinte.keystore` sert seulement à ce que les mises à jour s'installent
par-dessus l'ancienne version. Ce n'est pas un secret, mais n'utilise pas cette clé pour une appli publiée
sur le Play Store.

Licences : COLMAP (BSD), three.js (MIT, copie dans `serveur/empreinte/static/vendor`).
