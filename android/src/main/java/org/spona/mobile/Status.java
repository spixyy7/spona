package org.spona.mobile;

import android.content.SharedPreferences;

enum Status {
    SELECT_PHONE(R.string.select_phone),
    GALLERY_ERROR(R.string.gallery_error),
    PERMISSION_DENIED(R.string.permission_denied),
    NO_QR(R.string.no_qr),
    INVALID_QR(R.string.invalid_qr),
    TOO_LONG(R.string.too_long),
    SENT(R.string.sent),
    SEND_ERROR(R.string.send_error),
    REJECTED(R.string.rejected),
    UNSUPPORTED(R.string.unsupported),
    TOO_MANY_ROUTES(R.string.too_many_routes),
    PRIVATE_ONLY(R.string.private_only),
    DISABLED(R.string.disabled),
    SAVE_FAILED(R.string.save_failed),
    TOO_LARGE(R.string.too_large),
    SCREENSHOT_SENT(R.string.screenshot_sent),
    RETRY(R.string.retry);

    final int resource;

    Status(int resource) {
        this.resource = resource;
    }

    void save(SharedPreferences prefs) {
        prefs.edit().remove("status").putString("status_key",name()).apply();
    }

    static int read(SharedPreferences prefs) {
        String saved = prefs.getString("status_key","");
        for (Status status : values()) {
            if (status.name().equals(saved)) return status.resource;
        }
        return prefs.contains("link") ? R.string.select_phone : R.string.setup;
    }
}
