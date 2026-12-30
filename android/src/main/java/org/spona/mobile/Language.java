package org.spona.mobile;

import android.app.Activity;
import android.app.AlertDialog;
import android.app.LocaleManager;
import android.content.Context;
import android.content.res.Configuration;
import android.os.Build;
import android.os.LocaleList;
import java.util.Locale;

final class Language {
    private static final String[] TAGS = {"", "en", "sr-Latn"};

    private static String selected(Context context) {
        if (Build.VERSION.SDK_INT >= 33) {
            LocaleList locales = context.getSystemService(LocaleManager.class).getApplicationLocales();
            return locales.isEmpty() ? "" : locales.get(0).toLanguageTag();
        }
        return context.getSharedPreferences("display", Context.MODE_PRIVATE).getString("language", "");
    }

    static Context localized(Context base) {
        String tag = selected(base);
        Locale current = tag.isEmpty() ? base.getResources().getConfiguration().getLocales().get(0)
                                       : Locale.forLanguageTag(tag);
        Locale target = "sr".equals(current.getLanguage()) ? Locale.forLanguageTag("sr-Latn") : Locale.ENGLISH;
        Configuration override = new Configuration();
        override.setLocale(target);
        return base.createConfigurationContext(override);
    }

    static void choose(Activity activity) {
        String tag = selected(activity);
        int current = tag.isEmpty() ? 0 : tag.startsWith("sr") ? 2 : 1;
        String[] names = {activity.getString(R.string.system_language), "English", "Srpski"};
        new AlertDialog.Builder(activity)
            .setTitle(R.string.language)
            .setSingleChoiceItems(names, current, (dialog, index) -> {
                dialog.dismiss();
                if (index == current) return;
                if (Build.VERSION.SDK_INT >= 33) {
                    activity.getSystemService(LocaleManager.class).setApplicationLocales(LocaleList.forLanguageTags(TAGS[index]));
                } else {
                    activity.getSharedPreferences("display", Context.MODE_PRIVATE)
                        .edit().putString("language", TAGS[index]).apply();
                    activity.recreate();
                }
            })
            .setNegativeButton(R.string.cancel, null)
            .show();
    }
}
