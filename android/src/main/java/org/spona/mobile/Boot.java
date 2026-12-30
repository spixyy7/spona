package org.spona.mobile;

import android.content.*;

public class Boot extends BroadcastReceiver {
    public void onReceive(Context context, Intent intent) {
        if (Intent.ACTION_BOOT_COMPLETED.equals(intent.getAction())) Transfers.configure(context);
    }
}
