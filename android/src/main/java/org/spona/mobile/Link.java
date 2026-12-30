package org.spona.mobile;

import android.content.*;
import java.io.*;
import java.net.*;
import java.security.*;
import java.security.cert.*;
import javax.net.ssl.*;
import java.util.List;

final class Link {
    static final int LIMIT = 32 * 1024 * 1024;
    static SharedPreferences prefs(Context c) {
        return c.getSharedPreferences("spona", Context.MODE_PRIVATE);
    }

    static String hex(byte[] data) {
        StringBuilder out = new StringBuilder();
        for (byte b : data) out.append(String.format("%02x", b & 255));
        return out.toString();
    }

    static byte[] decode(String s) throws IOException {
        if (!s.matches("[0-9a-f]{64}")) throw new IOException();
        byte[] bytes = new byte[32];
        for (int i = 0; i < 32; i++) bytes[i] = (byte) Integer.parseInt(s.substring(i*2, i*2+2), 16);
        return bytes;
    }

    static boolean valid(String host) {
        if (!host.matches("[0-9]{1,3}(\\.[0-9]{1,3}){3}")) return false;
        String[] parts = host.split("\\.");
        for (String part : parts) if (Integer.parseInt(part) > 255 || !Integer.toString(Integer.parseInt(part)).equals(part)) return false;
        int a = Integer.parseInt(parts[0]), b = Integer.parseInt(parts[1]);
        return a == 10 || a == 172 && b >= 16 && b <= 31 || a == 192 && b == 168 || a == 100 && b >= 64 && b <= 127;
    }

    static final class Rejected extends IOException {
        Rejected(String message) { super(message); }
    }

    static SSLSocketFactory pinned(byte[] pin) throws GeneralSecurityException {
        SSLContext tls = SSLContext.getInstance("TLS");
        X509TrustManager verifier = new X509TrustManager() {
            public X509Certificate[] getAcceptedIssuers() { return new X509Certificate[0]; }
            public void checkClientTrusted(X509Certificate[] chain, String auth) throws CertificateException {
                throw new CertificateException();
            }
            public void checkServerTrusted(X509Certificate[] chain, String auth) throws CertificateException {
                try {
                    if (chain.length == 0 || !MessageDigest.isEqual(pin, MessageDigest.getInstance("SHA-256").digest(chain[0].getEncoded())))
                        throw new CertificateException();
                } catch (NoSuchAlgorithmException e) { throw new CertificateException(e); }
            }
        };
        tls.init(null, new TrustManager[]{verifier}, null);
        return tls.getSocketFactory();
    }

    static void ack(DataInputStream input) throws IOException {
        int code = input.readUnsignedByte();
        if (code == 'N') throw new Rejected("Označi telefon na PC-ju ili ponovi uparivanje.");
        if (code == 'B') throw new Rejected("Format ili veličina nisu podržani.");
        if (code != 'Y') throw new IOException();
    }

    static boolean enabled(SharedPreferences p, int kind, String link, long start) {
        return kind == 1 || link.equals(p.getString("link", "")) && p.getBoolean("allow"+kind, false)
            && (kind != 4 || start == p.getLong("start", 0) && start > 0);
    }

    static void transfer(Context c, String link, int kind, byte[] data, long start) throws Exception {
        SharedPreferences p = prefs(c);
        String[] fields = link.split("\\|", -1);
        if (fields.length != 4 || !fields[0].equals("spona1")) throw new Rejected("Neispravan QR kod.");
        String[] hosts = fields[1].split(",");
        if (hosts.length > 12) throw new Rejected("Previše mreža.");
        for (String host : hosts) if (!valid(host)) throw new Rejected("Adresa nije privatna.");
        SSLSocketFactory factory = pinned(decode(fields[2]));
        byte[] token = decode(fields[3]);
        List<String> routes = Routes.candidates(p, hosts, kind == 1);
        for (int index = 0; index <= routes.size(); index++) {
            String host = index == routes.size() ? Routes.discover(c,fields[2]) : routes.get(index);
            if (host == null) break;
            if (!enabled(p, kind, link, start)) throw new Rejected("Slanje je isključeno.");
            try (SSLSocket socket = (SSLSocket) factory.createSocket()) {
                socket.connect(new InetSocketAddress(host, 47616), 2200);
                socket.setSoTimeout(3200);
                socket.startHandshake();
                socket.setSoTimeout(15000);
                DataOutputStream out = new DataOutputStream(socket.getOutputStream());
                DataInputStream in = new DataInputStream(socket.getInputStream());
                out.writeByte(kind);
                out.write(token);
                out.flush();
                ack(in);
                if (kind == 1) {
                    byte[] key = new byte[32];
                    in.readFully(key);
                    String id = hex(MessageDigest.getInstance("SHA-256").digest(key)).substring(0,8);
                    fields[3] = hex(key);
                    if (!p.edit().clear().putString("link", String.join("|",fields)).putString("id",id).putString("routes",host).commit())
                        throw new Rejected("Veza nije sačuvana.");
                    return;
                }
                out.writeInt(data.length);
                for (int offset = 0; offset < data.length; offset += 65536) {
                    if (!enabled(p,kind,link,start) || kind == 4 && !Transfers.access(c)) throw new Rejected("Slanje je isključeno.");
                    out.write(data, offset, Math.min(65536, data.length-offset));
                }
                out.flush();
                ack(in);
                socket.setSoTimeout(800);
                Routes.remember(p,link,host,in);
                return;
            } catch (Rejected e) { throw e; }
            catch (IOException ignored) {}
        }
        throw new IOException("PC nije dostupan.");
    }
}
