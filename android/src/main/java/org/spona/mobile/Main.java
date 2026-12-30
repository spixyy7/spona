package org.spona.mobile;

import android.app.*;
import android.content.*;
import android.content.pm.PackageManager;
import android.graphics.*;
import com.google.zxing.BinaryBitmap;
import com.google.zxing.RGBLuminanceSource;
import com.google.zxing.common.HybridBinarizer;
import com.google.zxing.qrcode.QRCodeReader;
import android.graphics.drawable.GradientDrawable;
import android.net.Uri;
import android.os.Bundle;
import android.view.*;
import android.widget.*;
import java.nio.charset.StandardCharsets;
import java.util.*;

public class Main extends Activity {
    private SharedPreferences prefs;
    private LinearLayout page;
    private TextView status;
    private EditText message;
    private boolean busy;
    private final ArrayList<Uri> images = new ArrayList<>();
    private final SharedPreferences.OnSharedPreferenceChangeListener listener = (p,k) -> {
        if ("status".equals(k)) status.setText(p.getString(k,""));
    };
    static final int MINT = 0xff65ebc4, LIGHT = 0xfff4f8ff, MUTED = 0xffadbed2, BG = 0xff101723;

    int dp(int n) { return Math.round(n*getResources().getDisplayMetrics().density); }
    LinearLayout.LayoutParams size(int margin) {
        LinearLayout.LayoutParams p = new LinearLayout.LayoutParams(-1,-2);
        p.setMargins(0,dp(margin),0,0);
        return p;
    }
    TextView label(String value,int sp,int color) {
        TextView t = new TextView(this);
        t.setText(value);
        t.setTextColor(color);
        t.setTextSize(sp);
        t.setLineSpacing(dp(2),1);
        page.addView(t,size(9));
        return t;
    }
    void button(String title,boolean primary,Runnable action) {
        Button b = new Button(this);
        b.setText(title);
        b.setAllCaps(false);
        b.setTextSize(16);
        b.setTextColor(primary ? BG : LIGHT);
        b.setTypeface(Typeface.DEFAULT_BOLD);
        GradientDrawable shape = new GradientDrawable();
        shape.setCornerRadius(dp(15));
        shape.setColor(primary ? MINT : 0xff243348);
        b.setBackground(shape);
        b.setPadding(dp(12),dp(14),dp(12),dp(14));
        b.setOnClickListener(v -> { if (!busy) action.run(); });
        page.addView(b,size(12));
    }
    boolean allowed(int kind) { return prefs.getBoolean("allow"+kind,false); }
    void toggle(String title,int kind) {
        Switch view = new Switch(this);
        view.setText(title);
        view.setTextSize(16);
        view.setTextColor(LIGHT);
        view.setMinHeight(dp(46));
        view.setChecked(allowed(kind));
        view.setOnCheckedChangeListener((v,on) -> {
            if (kind == 4 && on) {
                v.setChecked(false);
                new AlertDialog.Builder(this).setTitle("Automatsko slanje")
                    .setMessage("Novi snimci ekrana, uključujući privatne podatke na njima, šalju se izabranom računaru. Za prepoznavanje je potreban pristup svim slikama. Ostale slike se ne šalju automatski.")
                    .setNegativeButton("Otkaži",null).setPositiveButton("Dozvoli",(d,w) -> {
                        if (Transfers.access(this)) enableAuto();
                        else requestPermissions(new String[]{Transfers.permission()},4);
                    }).show();
                return;
            }
            prefs.edit().putBoolean("allow"+kind,on).apply();
            if (kind == 4) Transfers.configure(this);
            if (kind == 3 && !on) message.setText("");
            render();
        });
        page.addView(view,size(2));
    }

    void enableAuto() {
        try {
            Transfers.enable(this);
            render();
        } catch (Exception e) { status.setText("Nije moguće pročitati galeriju."); }
    }

    public void onCreate(Bundle state) {
        super.onCreate(state);
        prefs = Link.prefs(this);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);
        ScrollView scroll = new ScrollView(this);
        scroll.setBackgroundColor(BG);
        scroll.setOnApplyWindowInsetsListener((v,i) -> {
            v.setPadding(0,i.getSystemWindowInsetTop(),0,i.getSystemWindowInsetBottom());
            return i;
        });
        page = new LinearLayout(this);
        page.setOrientation(LinearLayout.VERTICAL);
        page.setPadding(dp(24),dp(18),dp(24),dp(40));
        scroll.addView(page);
        setContentView(scroll);
        message = new EditText(this);
        message.setHint("Unesi ili nalepi tekst");
        message.setTextColor(LIGHT);
        message.setMaxLines(5);
        receive(getIntent());
        prefs.registerOnSharedPreferenceChangeListener(listener);
    }

    protected void onResume() {
        super.onResume();
        if (allowed(4) && !Transfers.access(this)) prefs.edit().putBoolean("allow4",false).apply();
        Transfers.configure(this);
        render();
    }
    protected void onDestroy() {
        prefs.unregisterOnSharedPreferenceChangeListener(listener);
        super.onDestroy();
    }
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        if (!busy) receive(intent);
    }
    void receive(Intent intent) {
        if (Intent.ACTION_SEND.equals(intent.getAction()) || Intent.ACTION_SEND_MULTIPLE.equals(intent.getAction())) {
            images.clear();
            message.setText("");
            if ("text/plain".equals(intent.getType())) {
                String text = intent.getStringExtra(Intent.EXTRA_TEXT);
                if (text != null) message.setText(text);
            } else collect(intent);
        }
        render();
    }
    void collect(Intent intent) {
        ClipData clip = intent.getClipData();
        if (clip != null) {
            for (int i=0;i<Math.min(clip.getItemCount(),25);i++) add(clip.getItemAt(i).getUri());
        } else if (intent.getData() != null) add(intent.getData());
        else if (intent.getParcelableExtra(Intent.EXTRA_STREAM) instanceof Uri)
            add((Uri)intent.getParcelableExtra(Intent.EXTRA_STREAM));
    }
    void add(Uri u) {
        if (u != null && "content".equals(u.getScheme()) && !images.contains(u)) images.add(u);
    }
    void render() {
        page.removeAllViews();
        ImageView icon = new ImageView(this);
        icon.setImageResource(R.drawable.spona);
        page.addView(icon,new LinearLayout.LayoutParams(dp(60),dp(60)));
        label("Spona",34,LIGHT).setTypeface(Typeface.DEFAULT_BOLD);
        String id = prefs.getString("id","");
        label(id.isEmpty() ? "WI-FI   /   TAILSCALE" : "TELEFON    "+id,13,MINT);
        status = label(busy ? "Povezivanje…" : prefs.getString("status",id.isEmpty() ?
            "Na računaru otvori prijemnik i prikaži jednokratni QR kod." : "Označi isti broj telefona na računaru."),15,MUTED);
        if (id.isEmpty()) {
            button("Skeniraj QR kod",true,() -> {
                if (checkSelfPermission("android.permission.CAMERA") == PackageManager.PERMISSION_GRANTED) camera();
                else requestPermissions(new String[]{"android.permission.CAMERA"},1);
            });
            button("Otvori sliku QR koda",false,() -> startActivityForResult(
                new Intent(Intent.ACTION_OPEN_DOCUMENT).setType("image/*").addCategory(Intent.CATEGORY_OPENABLE),5));
            label("Skeniraj samo kod sa svog računara. Posle povezivanja biraš šta želiš da šalješ.",14,MUTED);
            return;
        }
        label("DOZVOLE ZA OVAJ RAČUNAR",12,MINT);
        toggle("Odabrane slike",2);
        toggle("Tekst",3);
        toggle("Novi snimci ekrana",4);
        if (allowed(4)) label("Automatsko slanje je uključeno. Android može odložiti prenos zbog štednje baterije.",13,MUTED);
        if (allowed(2)) {
            button("Izaberi slike",images.isEmpty(),() -> {
                Intent picker = new Intent(Intent.ACTION_OPEN_DOCUMENT).setType("image/*").addCategory(Intent.CATEGORY_OPENABLE);
                picker.putExtra(Intent.EXTRA_ALLOW_MULTIPLE,true);
                startActivityForResult(picker,2);
            });
            if (!images.isEmpty()) {
                button("Pošalji odabrane slike ("+images.size()+")",true,() -> send(2,null));
                button("Poništi izbor",false,() -> { images.clear(); render(); });
            }
        }
        if (allowed(3)) {
            page.addView(message,size(14));
            button("Pošalji tekst",false,() -> {
                if (message.length() > 0) send(3,null);
            });
        }
        button("Prekini vezu",false,() -> {
            prefs.edit().clear().apply();
            Transfers.configure(this);
            images.clear();
            message.setText("");
            render();
        });
    }
    void camera() { startActivityForResult(new Intent(this,Scan.class),1); }
    public void onRequestPermissionsResult(int code,String[] names,int[] grants) {
        super.onRequestPermissionsResult(code,names,grants);
        if (code == 4 && Transfers.access(this)) enableAuto();
        else if (code == 1 && grants.length > 0 && grants[0] == 0) camera();
        else prefs.edit().putString("status","Dozvola nije odobrena.").apply();
    }
    protected void onActivityResult(int code,int result,Intent data) {
        super.onActivityResult(code,result,data);
        if (result != RESULT_OK || data == null) return;
        if (code == 1) confirm(data.getStringExtra("qr"));
        if (code == 5 && data.getData() != null) {
            busy = true;
            Transfers.worker.submit(() -> {
                try {
                    ImageDecoder.Source source = ImageDecoder.createSource(getContentResolver(),data.getData());
                    Bitmap b = ImageDecoder.decodeBitmap(source,(decoder,info,src) -> {
                        decoder.setAllocator(ImageDecoder.ALLOCATOR_SOFTWARE);
                        decoder.setTargetSampleSize(Math.max(1,Math.max(info.getSize().getWidth(),info.getSize().getHeight()) / 1400));
                    });
                    int w = b.getWidth(), h = b.getHeight();
                    int[] pixels = new int[w*h];
                    b.getPixels(pixels,0,w,0,0,w,h);
                    RGBLuminanceSource rgb = new RGBLuminanceSource(w,h,pixels);
                    String value = new QRCodeReader().decode(new BinaryBitmap(new HybridBinarizer(rgb))).getText();
                    runOnUiThread(() -> { busy = false; confirm(value); });
                } catch (Exception e) {
                    runOnUiThread(() -> finishSend("QR kod nije prepoznat."));
                }
            });
        }
        if (code == 2) {
            images.clear();
            collect(data);
            render();
        }
    }

    void confirm(String qr) {
        if (qr == null || !qr.startsWith("spona1|") || prefs.contains("link")) {
            finishSend("Neispravan QR kod.");
            return;
        }
        new AlertDialog.Builder(this).setTitle("Povezivanje sa PC-jem")
            .setMessage("Nastavi samo ako je ovaj kod prikazan na tvom računaru. Sve dozvole su isključene dok ih ne uključiš.")
            .setNegativeButton("Otkaži",null).setPositiveButton("Poveži",(d,w) -> send(1,qr)).show();
    }

    void send(int kind,String qr) {
        String link = kind == 1 ? qr : prefs.getString("link","");
        byte[] text = message.getText().toString().getBytes(StandardCharsets.UTF_8);
        ArrayList<Uri> selected = new ArrayList<>(images);
        busy = true;
        render();
        Transfers.worker.submit(() -> {
            try {
                if (kind == 2) {
                    for (Uri uri : selected) Link.transfer(this,link,2,Transfers.read(this,uri),0);
                } else {
                    if (kind == 3 && text.length > 65536) throw new Link.Rejected("Tekst je predugačak.");
                    Link.transfer(this,link,kind,text,0);
                }
                runOnUiThread(() -> {
                    if (kind == 2) images.clear();
                    if (kind == 3 && Arrays.equals(text,message.getText().toString().getBytes(StandardCharsets.UTF_8))) message.setText("");
                    finishSend(kind == 1 ? "Označi isti broj telefona na računaru." : "Poslato na PC.");
                });
            } catch (Exception e) {
                runOnUiThread(() -> finishSend(e instanceof Link.Rejected ? e.getMessage() : "Proveri mrežu, prijemnik i izabrani fajl."));
            }
        });
    }
    void finishSend(String value) {
        prefs.edit().putString("status",value).apply();
        busy = false;
        render();
    }
}
