package org.spona.mobile;

import android.content.Context;
import android.content.SharedPreferences;
import android.net.nsd.NsdManager;
import android.net.nsd.NsdServiceInfo;
import java.io.DataInputStream;
import java.io.IOException;
import java.net.Inet4Address;
import java.net.InetAddress;
import java.util.ArrayList;
import java.util.Collections;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.concurrent.atomic.AtomicReference;

final class Routes {
    static List<String> candidates(SharedPreferences prefs, String[] hosts, boolean pairing) {
        LinkedHashSet<String> routes = new LinkedHashSet<>();
        if (!pairing) {
            for (String address : prefs.getString("routes", "").split(",")) {
                if (Link.valid(address)) routes.add(address);
            }
        }
        Collections.addAll(routes, hosts);
        return new ArrayList<>(routes);
    }

    static void remember(SharedPreferences prefs, String link, String host, DataInputStream in) {
        LinkedHashSet<String> routes = new LinkedHashSet<>();
        routes.add(host);
        try {
            int count = in.readUnsignedByte();
            if (count <= 12) {
                for (int i = 0; i < count; i++) {
                    byte[] raw = new byte[4];
                    in.readFully(raw);
                    String ip = InetAddress.getByAddress(raw).getHostAddress();
                    if (Link.valid(ip)) routes.add(ip);
                }
            }
        } catch (IOException ignored) {}
        if (link.equals(prefs.getString("link", ""))) {
            prefs.edit().putString("routes", String.join(",", routes)).apply();
        }
    }

    static String discover(Context c, String pin) throws InterruptedException {
        String expected = "spona-" + pin.substring(0,16);
        NsdManager nsd = c.getSystemService(NsdManager.class);
        if (nsd == null) return null;
        CountDownLatch done = new CountDownLatch(1);
        AtomicReference<String> found = new AtomicReference<>();
        AtomicBoolean resolving = new AtomicBoolean();
        NsdManager.DiscoveryListener listener = new NsdManager.DiscoveryListener() {
            public void onDiscoveryStarted(String type) {}
            public void onDiscoveryStopped(String type) {}
            public void onStartDiscoveryFailed(String type, int error) { done.countDown(); }
            public void onStopDiscoveryFailed(String type, int error) {}
            public void onServiceLost(NsdServiceInfo info) {}
            public void onServiceFound(NsdServiceInfo info) {
                if (!expected.equalsIgnoreCase(info.getServiceName()) || !resolving.compareAndSet(false,true)) return;
                try {
                    nsd.resolveService(info,new NsdManager.ResolveListener() {
                        public void onResolveFailed(NsdServiceInfo service,int code) { done.countDown(); }
                        public void onServiceResolved(NsdServiceInfo service) {
                            InetAddress address = service.getHost();
                            if (service.getPort() == 47616 && address instanceof Inet4Address && Link.valid(address.getHostAddress()))
                                found.set(address.getHostAddress());
                            done.countDown();
                        }
                    });
                } catch (RuntimeException e) { done.countDown(); }
            }
        };
        try {
            nsd.discoverServices("_spona._tcp.", NsdManager.PROTOCOL_DNS_SD,listener);
            done.await(2500,TimeUnit.MILLISECONDS);
        } catch (RuntimeException ignored) {
        } finally {
            try { nsd.stopServiceDiscovery(listener); } catch (RuntimeException ignored) {}
        }
        return found.get();
    }
}
