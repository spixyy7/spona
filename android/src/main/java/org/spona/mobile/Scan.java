package org.spona.mobile;

import android.app.Activity;
import android.content.Intent;
import android.graphics.Color;
import android.hardware.Camera;
import android.os.Bundle;
import android.view.*;
import android.widget.*;
import com.google.zxing.*;
import com.google.zxing.common.HybridBinarizer;
import com.google.zxing.qrcode.QRCodeReader;
import java.util.concurrent.Executors;
import java.util.concurrent.ExecutorService;

public class Scan extends Activity implements SurfaceHolder.Callback {
    private Camera camera;
    private final ExecutorService reader = Executors.newSingleThreadExecutor();

    protected void attachBaseContext(android.content.Context base) {
        super.attachBaseContext(Language.localized(base));
    }

    public void onCreate(Bundle state) {
        super.onCreate(state);
        FrameLayout root = new FrameLayout(this);
        SurfaceView surface = new SurfaceView(this);
        surface.getHolder().addCallback(this);
        root.addView(surface);
        TextView title = new TextView(this);
        title.setText(R.string.scanner);
        title.setTextColor(Color.WHITE);
        title.setGravity(Gravity.CENTER);
        title.setTextSize(18);
        title.setPadding(20,55,20,100);
        title.setBackgroundColor(0xaa101723);
        root.addView(title,new FrameLayout.LayoutParams(-1,-2,Gravity.BOTTOM));
        setContentView(root);
    }

    public void surfaceCreated(SurfaceHolder holder) {
        try {
            camera = Camera.open();
            Camera.Parameters settings = camera.getParameters();
            if (settings.getSupportedFocusModes().contains("continuous-picture")) settings.setFocusMode("continuous-picture");
            camera.setParameters(settings);
            camera.setDisplayOrientation(90);
            camera.setPreviewDisplay(holder);
            camera.startPreview();
            next();
        } catch (Exception e) { finish(); }
    }

    private void next() {
        if (camera == null || isFinishing()) return;
        camera.setOneShotPreviewCallback((bytes, cam) -> {
            Camera.Size size = cam.getParameters().getPreviewSize();
            reader.submit(() -> {
                try {
                    PlanarYUVLuminanceSource source = new PlanarYUVLuminanceSource(bytes,size.width,size.height,0,0,size.width,size.height,false);
                    String value = new QRCodeReader().decode(new BinaryBitmap(new HybridBinarizer(source))).getText();
                    if (value.startsWith("spona1|")) {
                        runOnUiThread(() -> {
                            setResult(RESULT_OK,new Intent().putExtra("qr",value));
                            finish();
                        });
                        return;
                    }
                } catch (Exception ignored) {}
                runOnUiThread(this::next);
            });
        });
    }

    public void surfaceChanged(SurfaceHolder h, int format, int w, int height) {}
    public void surfaceDestroyed(SurfaceHolder h) {
        if (camera != null) {
            camera.release();
            camera = null;
        }
    }
    protected void onDestroy() {
        reader.shutdown();
        super.onDestroy();
    }
}
