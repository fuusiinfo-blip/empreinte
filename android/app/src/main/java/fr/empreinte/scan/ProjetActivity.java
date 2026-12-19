package fr.empreinte.scan;

import android.Manifest;
import android.app.Activity;
import android.app.AlertDialog;
import android.content.ActivityNotFoundException;
import android.content.ClipData;
import android.content.ContentValues;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Environment;
import android.os.Handler;
import android.os.Looper;
import android.provider.MediaStore;
import android.view.WindowManager;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.ProgressBar;
import android.widget.TextView;
import android.widget.Toast;

import org.json.JSONObject;

import java.text.SimpleDateFormat;
import java.util.Date;
import java.util.Locale;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/** Un scan : prise de vues, envoi au PC, lancement et suivi du calcul 3D. */
public class ProjetActivity extends Activity {

    private static final int REQ_PHOTO = 1, REQ_VIDEO = 2, REQ_GALERIE = 3, REQ_PERMISSION = 4;

    // File d'envoi commune : elle continue même si on revient à l'accueil.
    private static final ExecutorService ENVOIS = Executors.newSingleThreadExecutor();
    private static volatile int aEnvoyer = 0, envoyes = 0, erreurs = 0;
    private static volatile String envoiEnCours = "";
    private static volatile String derniereErreur = "";

    private final ExecutorService fond = Executors.newSingleThreadExecutor();
    private final Handler minuteur = new Handler(Looper.getMainLooper());
    private String pid, session;
    private JSONObject projet;
    private TextView titre, infos, etat, envoi, conseils;
    private ProgressBar barre;
    private Button bLancer, bVoir, bAnnuler;
    private Uri uriCapture;
    private boolean enRafale = false;
    private int prisesRafale = 0;
    private Runnable actionApresPermission;

    static String libelleEtat(String e) {
        switch (e) {
            case "vide": return "à remplir";
            case "pret": return "prêt à calculer";
            case "en_attente": return "en attente";
            case "en_cours": return "calcul en cours";
            case "termine": return "terminé";
            case "erreur": return "erreur";
            default: return e;
        }
    }

    @Override
    protected void onCreate(Bundle b) {
        super.onCreate(b);
        pid = getIntent().getStringExtra("id");
        session = "tel" + new SimpleDateFormat("yyyyMMdd-HHmm", Locale.FRANCE).format(new Date());
        if (b != null) {
            uriCapture = b.getParcelable("uriCapture");
            enRafale = b.getBoolean("enRafale");
            prisesRafale = b.getInt("prisesRafale");
            session = b.getString("session", session);
        }
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        setTitle("Scan");

        LinearLayout col = Ui.page(this);
        LinearLayout entete = Ui.carte(this);
        titre = Ui.texte(this, "…", 20, true);
        infos = Ui.doux(this, "");
        etat = Ui.texte(this, "", 15, false);
        barre = new ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal);
        barre.setMax(100);
        barre.setVisibility(android.view.View.GONE);
        envoi = Ui.doux(this, "");
        entete.addView(titre);
        entete.addView(infos);
        entete.addView(etat);
        entete.addView(barre);
        entete.addView(envoi);
        col.addView(entete);

        col.addView(Ui.texte(this, "1. Prendre les images", 17, true));
        col.addView(Ui.bouton(this, "🎥  Filmer en tournant lentement", true, v -> avecStockage(this::filmer)));
        col.addView(Ui.bouton(this, "📷  Photo par photo (en rafale)", false, v -> avecStockage(() -> {
            enRafale = true;
            prisesRafale = 0;
            photographier();
        })));
        col.addView(Ui.bouton(this, "🖼  Importer depuis la galerie", false, v -> importer()));
        conseils = Ui.doux(this, "");
        col.addView(conseils);

        col.addView(Ui.texte(this, "2. Calculer la 3D sur le PC", 17, true));
        bLancer = Ui.bouton(this, "▶  Lancer la reconstruction", true, v -> choisirQualite());
        bAnnuler = Ui.bouton(this, "■  Annuler le calcul", false, v -> poster("/annuler", null));
        col.addView(bLancer);
        col.addView(bAnnuler);

        col.addView(Ui.texte(this, "3. Explorer", 17, true));
        bVoir = Ui.bouton(this, "👁  Voir en 3D (autour ou dedans)", true, v -> ouvrir("/voir/" + pid));
        col.addView(bVoir);
        col.addView(Ui.bouton(this, "Journal technique", false, v -> ouvrir("/api/projets/" + pid + "/journal")));
    }

    @Override
    protected void onSaveInstanceState(Bundle b) {
        super.onSaveInstanceState(b);
        b.putParcelable("uriCapture", uriCapture);
        b.putBoolean("enRafale", enRafale);
        b.putInt("prisesRafale", prisesRafale);
        b.putString("session", session);
    }

    @Override
    protected void onResume() {
        super.onResume();
        boucle.run();
    }

    @Override
    protected void onPause() {
        super.onPause();
        minuteur.removeCallbacks(boucle);
    }

    private final Runnable boucle = new Runnable() {
        @Override
        public void run() {
            rafraichir();
            boolean actif = projet != null && ("en_cours".equals(projet.optString("etat"))
                    || "en_attente".equals(projet.optString("etat")));
            minuteur.postDelayed(this, actif || aEnvoyer > envoyes + erreurs ? 2000 : 8000);
        }
    };

    // ------------------------------------------------------------------ état
    private void rafraichir() {
        majEnvoi();
        fond.execute(() -> {
            try {
                JSONObject p = Api.objet(this, "GET", "/api/projets/" + pid, null);
                runOnUiThread(() -> afficher(p));
            } catch (Exception e) {
                runOnUiThread(() -> etat.setText("PC injoignable : " + e.getMessage()));
            }
        });
    }

    private void afficher(JSONObject p) {
        projet = p;
        boolean piece = "piece".equals(p.optString("mode"));
        setTitle(piece ? "Scan de pièce" : "Scan d'objet");
        titre.setText(p.optString("nom"));
        String i = p.optInt("nb_photos") + " photo(s) · " + p.optInt("nb_videos") + " vidéo(s)";
        if (p.optInt("nb_images") > 0) i += " → " + p.optInt("nb_images") + " images exploitables";
        infos.setText(i);
        String e = p.optString("etat");
        String t = "État : " + libelleEtat(e);
        boolean actif = "en_cours".equals(e) || "en_attente".equals(e);
        if (actif) t += " — " + p.optString("etape") + " (" + p.optInt("progression") + " %)";
        String msg = p.optString("message");
        if (!msg.isEmpty()) t += "\n" + msg;
        etat.setText(t);
        barre.setVisibility(actif ? android.view.View.VISIBLE : android.view.View.GONE);
        barre.setProgress(p.optInt("progression"));
        bLancer.setVisibility(actif ? android.view.View.GONE : android.view.View.VISIBLE);
        bAnnuler.setVisibility(actif ? android.view.View.VISIBLE : android.view.View.GONE);
        bVoir.setEnabled(!p.isNull("resultat"));
        bVoir.setAlpha(p.isNull("resultat") ? 0.4f : 1f);
        bLancer.setText(p.isNull("resultat") ? "▶  Lancer la reconstruction" : "▶  Recalculer (avec les nouvelles images)");
        conseils.setText(piece
                ? "Pièce : ne pivote pas sur place — déplace-toi. Longe les murs en visant le mur d'en face, "
                + "fais le tour de la pièce, puis les angles et le plafond. Chaque zone doit apparaître sur au moins "
                + "3 images. Tu peux revenir plus tard compléter : les nouvelles images s'ajoutent au même scan."
                : "Objet : fais 2 à 3 tours à des hauteurs différentes (bas, milieu, au-dessus), lentement, "
                + "40 à 100 photos ou 1 à 2 min de vidéo. Lumière douce, pas de reflets ; pose l'objet sur une "
                + "surface texturée (journal, tapis) plutôt qu'unie.");
    }

    private void majEnvoi() {
        if (aEnvoyer == 0) {
            envoi.setText("");
            return;
        }
        String s = "Envoi vers le PC : " + envoyes + "/" + aEnvoyer;
        if (!envoiEnCours.isEmpty()) s += " — " + envoiEnCours;
        if (erreurs > 0) s += "\n" + erreurs + " échec(s) : " + derniereErreur;
        if (envoyes + erreurs >= aEnvoyer) s = envoyes + " fichier(s) envoyé(s) ✓" + (erreurs > 0 ? " — " + erreurs + " échec(s) : " + derniereErreur : "");
        envoi.setText(s);
    }

    // ------------------------------------------------------------------ prise de vues
    private void avecStockage(Runnable r) {
        if (Build.VERSION.SDK_INT < 29
                && checkSelfPermission(Manifest.permission.WRITE_EXTERNAL_STORAGE) != PackageManager.PERMISSION_GRANTED) {
            actionApresPermission = r;
            requestPermissions(new String[]{Manifest.permission.WRITE_EXTERNAL_STORAGE}, REQ_PERMISSION);
        } else {
            r.run();
        }
    }

    @Override
    public void onRequestPermissionsResult(int code, String[] perms, int[] res) {
        if (code == REQ_PERMISSION && res.length > 0 && res[0] == PackageManager.PERMISSION_GRANTED
                && actionApresPermission != null) {
            actionApresPermission.run();
        }
        actionApresPermission = null;
    }

    private Uri nouvelleEntree(boolean video) {
        String horodatage = new SimpleDateFormat("yyyyMMdd_HHmmss_SSS", Locale.FRANCE).format(new Date());
        ContentValues cv = new ContentValues();
        cv.put(MediaStore.MediaColumns.DISPLAY_NAME, "empreinte_" + horodatage + (video ? ".mp4" : ".jpg"));
        cv.put(MediaStore.MediaColumns.MIME_TYPE, video ? "video/mp4" : "image/jpeg");
        if (Build.VERSION.SDK_INT >= 29) {
            cv.put(MediaStore.MediaColumns.RELATIVE_PATH,
                    (video ? Environment.DIRECTORY_MOVIES : Environment.DIRECTORY_PICTURES) + "/Empreinte");
        }
        Uri collection = video ? MediaStore.Video.Media.EXTERNAL_CONTENT_URI : MediaStore.Images.Media.EXTERNAL_CONTENT_URI;
        return getContentResolver().insert(collection, cv);
    }

    private void photographier() {
        try {
            uriCapture = nouvelleEntree(false);
            Intent i = new Intent(MediaStore.ACTION_IMAGE_CAPTURE);
            i.putExtra(MediaStore.EXTRA_OUTPUT, uriCapture);
            i.addFlags(Intent.FLAG_GRANT_WRITE_URI_PERMISSION | Intent.FLAG_GRANT_READ_URI_PERMISSION);
            startActivityForResult(i, REQ_PHOTO);
        } catch (ActivityNotFoundException e) {
            enRafale = false;
            Toast.makeText(this, "Aucune application appareil photo trouvée", Toast.LENGTH_LONG).show();
        } catch (Exception e) {
            enRafale = false;
            Toast.makeText(this, "Impossible de préparer la photo : " + e.getMessage(), Toast.LENGTH_LONG).show();
        }
    }

    private void filmer() {
        try {
            uriCapture = nouvelleEntree(true);
            Intent i = new Intent(MediaStore.ACTION_VIDEO_CAPTURE);
            i.putExtra(MediaStore.EXTRA_OUTPUT, uriCapture);
            i.putExtra(MediaStore.EXTRA_VIDEO_QUALITY, 1);
            i.addFlags(Intent.FLAG_GRANT_WRITE_URI_PERMISSION | Intent.FLAG_GRANT_READ_URI_PERMISSION);
            startActivityForResult(i, REQ_VIDEO);
        } catch (ActivityNotFoundException e) {
            Toast.makeText(this, "Aucune application caméra trouvée", Toast.LENGTH_LONG).show();
        } catch (Exception e) {
            Toast.makeText(this, "Impossible de préparer la vidéo : " + e.getMessage(), Toast.LENGTH_LONG).show();
        }
    }

    private void importer() {
        Intent i = new Intent(Intent.ACTION_OPEN_DOCUMENT);
        i.addCategory(Intent.CATEGORY_OPENABLE);
        i.setType("*/*");
        i.putExtra(Intent.EXTRA_MIME_TYPES, new String[]{"image/*", "video/*"});
        i.putExtra(Intent.EXTRA_ALLOW_MULTIPLE, true);
        try {
            startActivityForResult(i, REQ_GALERIE);
        } catch (ActivityNotFoundException e) {
            Intent j = new Intent(Intent.ACTION_GET_CONTENT);
            j.setType("*/*");
            j.putExtra(Intent.EXTRA_MIME_TYPES, new String[]{"image/*", "video/*"});
            j.putExtra(Intent.EXTRA_ALLOW_MULTIPLE, true);
            startActivityForResult(j, REQ_GALERIE);
        }
    }

    private void effacer(Uri u) {
        try {
            if (u != null) getContentResolver().delete(u, null, null);
        } catch (Exception ignore) {
        }
    }

    @Override
    protected void onActivityResult(int code, int resultat, Intent data) {
        super.onActivityResult(code, resultat, data);
        if (code == REQ_PHOTO) {
            if (resultat == RESULT_OK) {
                mettreEnFile(uriCapture);
                prisesRafale++;
                if (enRafale) {
                    Toast.makeText(this, prisesRafale + " photo(s) — fais un pas, la suivante !", Toast.LENGTH_SHORT).show();
                    photographier();
                }
            } else {
                effacer(uriCapture);
                if (enRafale && prisesRafale > 0) {
                    Toast.makeText(this, "Rafale terminée : " + prisesRafale + " photo(s)", Toast.LENGTH_LONG).show();
                }
                enRafale = false;
            }
        } else if (code == REQ_VIDEO) {
            if (resultat == RESULT_OK) {
                Uri rendue = data != null ? data.getData() : null;
                if (rendue != null && !rendue.equals(uriCapture)) {
                    effacer(uriCapture); // la caméra a enregistré ailleurs : on retire l'entrée vide
                    mettreEnFile(rendue);
                } else {
                    mettreEnFile(uriCapture);
                }
            } else {
                effacer(uriCapture);
            }
        } else if (code == REQ_GALERIE && resultat == RESULT_OK && data != null) {
            ClipData clip = data.getClipData();
            if (clip != null) {
                for (int k = 0; k < clip.getItemCount(); k++) garderEtEnvoyer(clip.getItemAt(k).getUri());
            } else if (data.getData() != null) {
                garderEtEnvoyer(data.getData());
            }
        }
    }

    private void garderEtEnvoyer(Uri u) {
        try {
            getContentResolver().takePersistableUriPermission(u, Intent.FLAG_GRANT_READ_URI_PERMISSION);
        } catch (Exception ignore) {
        }
        mettreEnFile(u);
    }

    // ------------------------------------------------------------------ envoi
    private void mettreEnFile(Uri u) {
        if (u == null) return;
        if (aEnvoyer == envoyes + erreurs) { // nouvelle série : on remet les compteurs à zéro
            aEnvoyer = 0;
            envoyes = 0;
            erreurs = 0;
        }
        aEnvoyer++;
        majEnvoi();
        final Context app = getApplicationContext();
        final String p = pid, s = session;
        ENVOIS.execute(() -> {
            String nom = Api.nomFichier(app, u);
            for (int essai = 1; essai <= 3; essai++) {
                try {
                    Api.envoyer(app, p, u, s, (fait, total) ->
                            envoiEnCours = nom + (total > 0 ? " " + (100 * fait / total) + " %" : ""));
                    envoyes++;
                    envoiEnCours = "";
                    return;
                } catch (Exception e) {
                    derniereErreur = e.getMessage();
                    try {
                        Thread.sleep(2000L * essai);
                    } catch (InterruptedException ignore) {
                    }
                }
            }
            erreurs++;
            envoiEnCours = "";
        });
    }

    // ------------------------------------------------------------------ calcul
    private void choisirQualite() {
        if (aEnvoyer > envoyes + erreurs) {
            Toast.makeText(this, "Attends la fin de l'envoi des images", Toast.LENGTH_LONG).show();
            return;
        }
        String[] choix = {"Rapide (aperçu, quelques minutes)", "Moyenne — conseillée", "Haute (plus fin, plus long)",
                "Maximale (très long)"};
        String[] valeurs = {"low", "medium", "high", "extreme"};
        final int[] sel = {1};
        new AlertDialog.Builder(this)
                .setTitle("Qualité du calcul")
                .setSingleChoiceItems(choix, 1, (d, w) -> sel[0] = w)
                .setPositiveButton("Lancer", (d, w) -> lancer(valeurs[sel[0]], false))
                .setNeutralButton("Tout recommencer", (d, w) -> lancer(valeurs[sel[0]], true))
                .setNegativeButton("Annuler", null)
                .show();
    }

    private void lancer(String qualite, boolean deZero) {
        JSONObject corps = new JSONObject();
        try {
            corps.put("qualite", qualite);
            corps.put("de_zero", deZero);
        } catch (Exception ignore) {
        }
        poster("/lancer", corps);
    }

    private void poster(String action, JSONObject corps) {
        fond.execute(() -> {
            try {
                JSONObject p = Api.objet(this, "POST", "/api/projets/" + pid + action, corps != null ? corps : new JSONObject());
                runOnUiThread(() -> afficher(p));
            } catch (Exception e) {
                runOnUiThread(() -> Toast.makeText(this, e.getMessage(), Toast.LENGTH_LONG).show());
            }
        });
    }

    private void ouvrir(String chemin) {
        startActivity(new Intent(this, VisionneuseActivity.class).putExtra("url", Api.adresse(this) + chemin));
    }
}
