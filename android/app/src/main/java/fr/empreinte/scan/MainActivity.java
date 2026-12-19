package fr.empreinte.scan;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.Intent;
import android.os.Bundle;
import android.text.InputType;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.RadioButton;
import android.widget.RadioGroup;
import android.widget.TextView;
import android.widget.Toast;

import org.json.JSONArray;
import org.json.JSONObject;

import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/** Écran d'accueil : adresse du PC, liste des projets, création d'un projet. */
public class MainActivity extends Activity {

    private final ExecutorService fond = Executors.newSingleThreadExecutor();
    private EditText champAdresse;
    private TextView etatServeur;
    private LinearLayout liste;

    @Override
    protected void onCreate(Bundle b) {
        super.onCreate(b);
        setTitle("Empreinte — scan 3D");
        LinearLayout col = Ui.page(this);

        LinearLayout carteServeur = Ui.carte(this);
        carteServeur.addView(Ui.texte(this, "Ordinateur de calcul", 17, true));
        carteServeur.addView(Ui.doux(this, "Adresse affichée dans la fenêtre du serveur sur ton PC (même Wi-Fi)."));
        champAdresse = new EditText(this);
        champAdresse.setHint("ex. 192.168.1.20:8000");
        champAdresse.setSingleLine(true);
        champAdresse.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_URI);
        champAdresse.setTextColor(Ui.TEXTE);
        champAdresse.setText(Api.adresse(this));
        carteServeur.addView(champAdresse);
        carteServeur.addView(Ui.bouton(this, "Se connecter", false, v -> {
            Api.enregistrerAdresse(this, champAdresse.getText().toString());
            champAdresse.setText(Api.adresse(this));
            rafraichir();
        }));
        etatServeur = Ui.doux(this, "");
        carteServeur.addView(etatServeur);
        col.addView(carteServeur);

        col.addView(Ui.bouton(this, "＋  Nouveau scan", true, v -> nouveauProjet()));
        col.addView(Ui.texte(this, "Mes scans", 17, true));
        liste = Ui.colonne(this);
        col.addView(liste);
    }

    @Override
    protected void onResume() {
        super.onResume();
        if (!Api.adresse(this).isEmpty()) rafraichir();
        else etatServeur.setText("Saisis l'adresse du serveur puis « Se connecter ».");
    }

    private void rafraichir() {
        etatServeur.setText("Connexion…");
        fond.execute(() -> {
            try {
                JSONObject etat = Api.objet(this, "GET", "/api/etat", null);
                JSONArray projets = Api.liste(this, "/api/projets");
                runOnUiThread(() -> afficher(etat, projets));
            } catch (Exception e) {
                runOnUiThread(() -> {
                    etatServeur.setText("Pas de réponse du PC : " + e.getMessage()
                            + "\nVérifie que le serveur est lancé, que le téléphone est sur le même Wi-Fi, "
                            + "et que le pare-feu Windows autorise Python (réseau privé).");
                    liste.removeAllViews();
                });
            }
        });
    }

    private void afficher(JSONObject etat, JSONArray projets) {
        JSONObject c = etat.optJSONObject("colmap");
        String s = "Connecté ✓";
        if (c != null) {
            if (!c.optBoolean("trouve")) s += " — mais COLMAP n'est pas installé sur le PC (voir le README)";
            else if (!c.optBoolean("cuda")) s += " — COLMAP sans CUDA : nuages de points seulement";
            else s += " — COLMAP " + c.optString("version", "") + " + GPU";
        }
        etatServeur.setText(s);
        liste.removeAllViews();
        if (projets.length() == 0) liste.addView(Ui.doux(this, "Aucun scan pour l'instant."));
        for (int i = 0; i < projets.length(); i++) {
            JSONObject p = projets.optJSONObject(i);
            if (p == null) continue;
            LinearLayout carte = Ui.carte(this);
            carte.addView(Ui.texte(this, p.optString("nom"), 17, true));
            String detail = ("piece".equals(p.optString("mode")) ? "Pièce" : "Objet") + " · "
                    + p.optInt("nb_photos") + " photo(s), " + p.optInt("nb_videos") + " vidéo(s) · "
                    + ProjetActivity.libelleEtat(p.optString("etat"));
            if ("en_cours".equals(p.optString("etat"))) detail += " " + p.optInt("progression") + " %";
            carte.addView(Ui.doux(this, detail));
            String pid = p.optString("id");
            String nom = p.optString("nom");
            carte.setOnClickListener(v -> startActivity(new Intent(this, ProjetActivity.class).putExtra("id", pid)));
            carte.setOnLongClickListener(v -> {
                supprimer(pid, nom);
                return true;
            });
            liste.addView(carte);
        }
        if (projets.length() > 0) liste.addView(Ui.doux(this, "Appui long sur un scan pour le supprimer."));
    }

    private void nouveauProjet() {
        if (Api.adresse(this).isEmpty()) {
            Toast.makeText(this, "Indique d'abord l'adresse du PC", Toast.LENGTH_LONG).show();
            return;
        }
        LinearLayout l = Ui.colonne(this);
        int m = Ui.dp(this, 20);
        l.setPadding(m, m / 2, m, 0);
        EditText nom = new EditText(this);
        nom.setHint("Nom (ex. chaise de l'atelier)");
        nom.setSingleLine(true);
        l.addView(nom);
        RadioGroup rg = new RadioGroup(this);
        RadioButton objet = new RadioButton(this);
        objet.setText("Objet — je tourne autour");
        objet.setId(1);
        RadioButton piece = new RadioButton(this);
        piece.setText("Pièce — je suis dedans (complétable petit à petit)");
        piece.setId(2);
        rg.addView(objet);
        rg.addView(piece);
        rg.check(1);
        l.addView(rg);
        new AlertDialog.Builder(this)
                .setTitle("Nouveau scan")
                .setView(l)
                .setPositiveButton("Créer", (d, w) -> {
                    JSONObject corps = new JSONObject();
                    try {
                        corps.put("nom", nom.getText().toString());
                        corps.put("mode", rg.getCheckedRadioButtonId() == 2 ? "piece" : "objet");
                    } catch (Exception ignore) {
                    }
                    fond.execute(() -> {
                        try {
                            JSONObject p = Api.objet(this, "POST", "/api/projets", corps);
                            runOnUiThread(() -> startActivity(new Intent(this, ProjetActivity.class)
                                    .putExtra("id", p.optString("id"))));
                        } catch (Exception e) {
                            runOnUiThread(() -> Toast.makeText(this, e.getMessage(), Toast.LENGTH_LONG).show());
                        }
                    });
                })
                .setNegativeButton("Annuler", null)
                .show();
    }

    private void supprimer(String pid, String nom) {
        new AlertDialog.Builder(this)
                .setTitle("Supprimer « " + nom + " » ?")
                .setMessage("Les images et le modèle 3D seront effacés du PC. Les photos restent dans ta galerie.")
                .setPositiveButton("Supprimer", (d, w) -> fond.execute(() -> {
                    try {
                        Api.objet(this, "DELETE", "/api/projets/" + pid, null);
                    } catch (Exception e) {
                        runOnUiThread(() -> Toast.makeText(this, e.getMessage(), Toast.LENGTH_LONG).show());
                    }
                    runOnUiThread(this::rafraichir);
                }))
                .setNegativeButton("Annuler", null)
                .show();
    }
}
