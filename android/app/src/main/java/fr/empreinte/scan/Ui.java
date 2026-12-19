package fr.empreinte.scan;

import android.app.Activity;
import android.content.Context;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.ColorDrawable;
import android.graphics.drawable.GradientDrawable;
import android.util.TypedValue;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

/** Petite boîte à outils d'interface (sans bibliothèque) : fond ivoire, texte sombre teinté. */
public final class Ui {

    public static final int FOND = Color.parseColor("#F7F3EA");
    public static final int CARTE = Color.parseColor("#FFFDF7");
    public static final int TEXTE = Color.parseColor("#2B2721");
    public static final int DOUX = Color.parseColor("#6F675B");
    public static final int TRAIT = Color.parseColor("#E2DACB");
    public static final int ACCENT = Color.parseColor("#B8862B");

    private Ui() {}

    public static int dp(Context c, float v) {
        return (int) TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_DIP, v, c.getResources().getDisplayMetrics());
    }

    /** Page défilante ; renvoie la colonne dans laquelle ajouter les éléments. */
    public static LinearLayout page(Activity a) {
        ScrollView sv = new ScrollView(a);
        sv.setBackgroundColor(FOND);
        sv.setFillViewport(true);
        // barre de titre et barre d'état : ton sombre teinté plutôt que le gris Android par défaut
        if (a.getActionBar() != null) a.getActionBar().setBackgroundDrawable(new ColorDrawable(TEXTE));
        a.getWindow().setStatusBarColor(TEXTE);
        LinearLayout col = colonne(a);
        int m = dp(a, 16);
        col.setPadding(m, m, m, dp(a, 40));
        sv.addView(col);
        a.setContentView(sv);
        return col;
    }

    public static LinearLayout colonne(Context c) {
        LinearLayout l = new LinearLayout(c);
        l.setOrientation(LinearLayout.VERTICAL);
        return l;
    }

    public static LinearLayout carte(Context c) {
        LinearLayout l = colonne(c);
        int m = dp(c, 14);
        l.setPadding(m, m, m, m);
        l.setBackground(fond(c, CARTE, TRAIT, 14));
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.WRAP_CONTENT);
        lp.setMargins(0, dp(c, 6), 0, dp(c, 6));
        l.setLayoutParams(lp);
        return l;
    }

    public static GradientDrawable fond(Context c, int couleur, int bord, float rayon) {
        GradientDrawable g = new GradientDrawable();
        g.setColor(couleur);
        g.setCornerRadius(dp(c, rayon));
        g.setStroke(dp(c, 1), bord);
        return g;
    }

    public static TextView texte(Context c, String s, float taille, boolean gras) {
        TextView t = new TextView(c);
        t.setText(s);
        t.setTextColor(TEXTE);
        t.setTextSize(taille);
        if (gras) t.setTypeface(Typeface.DEFAULT_BOLD);
        t.setPadding(0, dp(c, 3), 0, dp(c, 3));
        return t;
    }

    public static TextView doux(Context c, String s) {
        TextView t = texte(c, s, 14, false);
        t.setTextColor(DOUX);
        return t;
    }

    public static Button bouton(Context c, String s, boolean principal, View.OnClickListener ecouteur) {
        Button b = new Button(c);
        b.setText(s);
        b.setAllCaps(false);
        b.setTextSize(16);
        b.setGravity(Gravity.CENTER);
        b.setTextColor(principal ? FOND : TEXTE);
        b.setBackground(fond(c, principal ? TEXTE : CARTE, principal ? TEXTE : TRAIT, 12));
        b.setStateListAnimator(null);
        b.setOnClickListener(ecouteur);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, dp(c, 52));
        lp.setMargins(0, dp(c, 5), 0, dp(c, 5));
        b.setLayoutParams(lp);
        return b;
    }
}
