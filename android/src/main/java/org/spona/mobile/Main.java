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
        if ("status_key".equals(k) && !busy) status.setText(Status.read(p));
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
                new AlertDialog.Builder(this).setTitle(R.string.auto_title)
                    .setMessage(R.string.auto_detail)
                    .setNegativeButton(R.string.cancel,null).setPositiveButton(R.string.allow,(d,w) -> {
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
        } catch (Exception e) { Status.GALLERY_ERROR.save(prefs); }
    }

    protected void attachBaseContext(Context base) {
        super.attachBaseContext(Language.localized(base));
    }

    private static final class Draft {
        final String text;
        final ArrayList<Uri> photos;
        Draft(String text, ArrayList<Uri> photos) {
            this.text = text;
            this.photos = new ArrayList<>(photos);
        }
    }

    public Object onRetainNonConfigurationInstance() {
        return new Draft(message.getText().toString(),images);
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
        message.setHint(R.string.text_hint);
        message.setTextColor(LIGHT);
        message.setMaxLines(5);
        Draft draft = (Draft)getLastNonConfigurationInstance();
        if (draft == null) receive(getIntent());
        else {
            message.setText(draft.text);
            images.addAll(draft.photos);
            render();
        }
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
        LinearLayout header = new LinearLayout(this);
        header.setGravity(Gravity.CENTER_VERTICAL);
        header.addView(icon,new LinearLayout.LayoutParams(dp(60),dp(60)));
        header.addView(new Space(this),new LinearLayout.LayoutParams(0,1,1));
        Button language = new Button(this);
        language.setText(R.string.language_button);
        language.setAllCaps(false);
        language.setTextColor(MINT);
        language.setTextSize(15);
        language.setContentDescription(getString(R.string.language_label));
        language.setBackgroundColor(0xff243348);
        language.setPadding(dp(16),dp(8),dp(16),dp(8));
        language.setEnabled(!busy);
        language.setOnClickListener(v -> Language.choose(this));
        header.addView(language);
        page.addView(header);

        label("Spona",34,LIGHT).setTypeface(Typeface.DEFAULT_BOLD);
        String id = prefs.getString("id","");
        label(id.isEmpty() ? "WI-FI   /   TAILSCALE" : getString(R.string.phone_id,id),13,MINT);
        status = label(getString(busy ? R.string.connecting : Status.read(prefs)),15,MUTED);
        if (id.isEmpty()) {
            button(getString(R.string.scan),true,() -> {
                if (checkSelfPermission("android.permission.CAMERA") == PackageManager.PERMISSION_GRANTED) camera();
                else requestPermissions(new String[]{"android.permission.CAMERA"},1);
            });
            button(getString(R.string.open_qr),false,() -> startActivityForResult(
                new Intent(Intent.ACTION_OPEN_DOCUMENT).setType("image/*").addCategory(Intent.CATEGORY_OPENABLE),5));
            label(getString(R.string.trust_note),14,MUTED);
            return;
        }
        label(getString(R.string.permissions),12,MINT);
        toggle(getString(R.string.photos),2);
        toggle(getString(R.string.text),3);
        toggle(getString(R.string.screenshots),4);
        if (allowed(4)) label(getString(R.string.auto_on),13,MUTED);
        if (allowed(2)) {
            button(getString(R.string.choose_images),images.isEmpty(),() -> {
                Intent picker = new Intent(Intent.ACTION_OPEN_DOCUMENT).setType("image/*").addCategory(Intent.CATEGORY_OPENABLE);
                picker.putExtra(Intent.EXTRA_ALLOW_MULTIPLE,true);
                startActivityForResult(picker,2);
            });
            if (!images.isEmpty()) {
                button(getString(R.string.send_images,images.size()),true,() -> send(2,null));
                button(getString(R.string.clear_selection),false,() -> { images.clear(); render(); });
            }
        }
        if (allowed(3)) {
            page.addView(message,size(14));
            button(getString(R.string.send_text),false,() -> {
                if (message.length() > 0) send(3,null);
            });
        }
        button(getString(R.string.disconnect),false,() -> {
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
        else Status.PERMISSION_DENIED.save(prefs);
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
                    runOnUiThread(() -> finishSend(Status.NO_QR));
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
            finishSend(Status.INVALID_QR);
            return;
        }
        new AlertDialog.Builder(this).setTitle(R.string.pair_title)
            .setMessage(R.string.pair_detail)
            .setNegativeButton(R.string.cancel,null).setPositiveButton(R.string.pair,(d,w) -> send(1,qr)).show();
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
                    if (kind == 3 && text.length > 65536) throw new Link.Rejected(Status.TOO_LONG);
                    Link.transfer(this,link,kind,text,0);
                }
                runOnUiThread(() -> {
                    if (kind == 2) images.clear();
                    if (kind == 3 && Arrays.equals(text,message.getText().toString().getBytes(StandardCharsets.UTF_8))) message.setText("");
                    finishSend(kind == 1 ? Status.SELECT_PHONE : Status.SENT);
                });
            } catch (Exception e) {
                runOnUiThread(() -> finishSend(e instanceof Link.Rejected ? ((Link.Rejected)e).status : Status.SEND_ERROR));
            }
        });
    }
    void finishSend(Status value) {
        value.save(prefs);
        busy = false;
        render();
    }
}
