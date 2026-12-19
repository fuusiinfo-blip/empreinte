package fr.empreinte.scan;

import android.content.ContentResolver;
import android.content.Context;
import android.content.SharedPreferences;
import android.database.Cursor;
import android.net.Uri;
import android.provider.OpenableColumns;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;

/** Échanges avec le serveur Empreinte qui tourne sur le PC (même Wi-Fi). */
public final class Api {

    private Api() {}

    public interface Progression {
        void maj(long envoye, long total);
    }

    // ------------------------------------------------------------------ adresse du serveur
    private static SharedPreferences prefs(Context c) {
        return c.getSharedPreferences("empreinte", Context.MODE_PRIVATE);
    }

    public static String adresse(Context c) {
        return prefs(c).getString("serveur", "");
    }

    public static void enregistrerAdresse(Context c, String adresse) {
        String a = adresse.trim();
        if (!a.isEmpty() && !a.startsWith("http://") && !a.startsWith("https://")) a = "http://" + a;
        while (a.endsWith("/")) a = a.substring(0, a.length() - 1);
        // si l'utilisateur n'a mis que l'IP, on ajoute le port par défaut
        if (!a.isEmpty() && a.lastIndexOf(':') < a.indexOf("//") + 2) a = a + ":8000";
        prefs(c).edit().putString("serveur", a).apply();
    }

    // ------------------------------------------------------------------ requêtes JSON
    public static JSONObject objet(Context c, String methode, String chemin, JSONObject corps) throws Exception {
        String r = requete(c, methode, chemin, corps);
        return r.isEmpty() ? new JSONObject() : new JSONObject(r);
    }

    public static JSONArray liste(Context c, String chemin) throws Exception {
        return new JSONArray(requete(c, "GET", chemin, null));
    }

    private static String requete(Context c, String methode, String chemin, JSONObject corps) throws Exception {
        HttpURLConnection h = (HttpURLConnection) new URL(adresse(c) + chemin).openConnection();
        h.setConnectTimeout(6000);
        h.setReadTimeout(30000);
        h.setRequestMethod(methode);
        if (corps != null) {
            h.setDoOutput(true);
            h.setRequestProperty("Content-Type", "application/json; charset=utf-8");
            try (OutputStream o = h.getOutputStream()) {
                o.write(corps.toString().getBytes(StandardCharsets.UTF_8));
            }
        }
        return lireReponse(h);
    }

    private static String lireReponse(HttpURLConnection h) throws Exception {
        int code = h.getResponseCode();
        InputStream in = code < 400 ? h.getInputStream() : h.getErrorStream();
        String texte = "";
        if (in != null) {
            ByteArrayOutputStream b = new ByteArrayOutputStream();
            byte[] tampon = new byte[16384];
            int n;
            while ((n = in.read(tampon)) > 0) b.write(tampon, 0, n);
            in.close();
            texte = b.toString("UTF-8");
        }
        h.disconnect();
        if (code >= 400) {
            String detail = texte;
            try {
                detail = new JSONObject(texte).optString("detail", texte);
            } catch (Exception ignore) {
            }
            throw new Exception(detail.isEmpty() ? ("Erreur " + code) : detail);
        }
        return texte;
    }

    // ------------------------------------------------------------------ envoi d'un fichier
    public static String nomFichier(Context c, Uri uri) {
        String nom = null;
        try (Cursor cur = c.getContentResolver().query(uri, new String[]{OpenableColumns.DISPLAY_NAME}, null, null, null)) {
            if (cur != null && cur.moveToFirst()) nom = cur.getString(0);
        } catch (Exception ignore) {
        }
        if (nom == null || nom.isEmpty()) {
            String type = c.getContentResolver().getType(uri);
            nom = "fichier_" + System.currentTimeMillis() + (type != null && type.startsWith("video") ? ".mp4" : ".jpg");
        }
        return nom;
    }

    private static long taille(Context c, Uri uri) {
        try (Cursor cur = c.getContentResolver().query(uri, new String[]{OpenableColumns.SIZE}, null, null, null)) {
            if (cur != null && cur.moveToFirst() && !cur.isNull(0)) return cur.getLong(0);
        } catch (Exception ignore) {
        }
        return -1;
    }

    /** Envoi en flux (sans tout charger en mémoire) : les vidéos peuvent peser plusieurs centaines de Mo. */
    public static void envoyer(Context c, String pid, Uri uri, String session, Progression p) throws Exception {
        ContentResolver cr = c.getContentResolver();
        String nom = nomFichier(c, uri).replace("\"", "_");
        String type = cr.getType(uri);
        if (type == null) type = "application/octet-stream";
        long total = taille(c, uri);
        String limite = "----empreinte" + System.currentTimeMillis();

        HttpURLConnection h = (HttpURLConnection) new URL(adresse(c) + "/api/projets/" + pid + "/envoi").openConnection();
        h.setConnectTimeout(8000);
        h.setReadTimeout(120000);
        h.setRequestMethod("POST");
        h.setDoOutput(true);
        h.setChunkedStreamingMode(256 * 1024);
        h.setRequestProperty("Content-Type", "multipart/form-data; boundary=" + limite);

        try (OutputStream o = h.getOutputStream(); InputStream in = cr.openInputStream(uri)) {
            if (in == null) throw new Exception("Impossible de lire " + nom);
            String debut = "--" + limite + "\r\n"
                    + "Content-Disposition: form-data; name=\"session\"\r\n\r\n" + session + "\r\n"
                    + "--" + limite + "\r\n"
                    + "Content-Disposition: form-data; name=\"fichier\"; filename=\"" + nom + "\"\r\n"
                    + "Content-Type: " + type + "\r\n\r\n";
            o.write(debut.getBytes(StandardCharsets.UTF_8));
            byte[] tampon = new byte[256 * 1024];
            long envoye = 0;
            int n;
            while ((n = in.read(tampon)) > 0) {
                o.write(tampon, 0, n);
                envoye += n;
                if (p != null) p.maj(envoye, total);
            }
            o.write(("\r\n--" + limite + "--\r\n").getBytes(StandardCharsets.UTF_8));
        }
        lireReponse(h);
    }
}
