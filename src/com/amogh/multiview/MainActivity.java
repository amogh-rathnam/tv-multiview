package com.amogh.multiview;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.Intent;
import android.content.SharedPreferences;
import android.media.MediaPlayer;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.net.Uri;
import android.os.Bundle;
import android.os.Handler;
import android.util.Log;
import android.view.KeyEvent;
import android.view.Gravity;
import android.view.View;
import android.view.SurfaceHolder;
import android.view.SurfaceView;
import android.view.WindowManager;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.Toast;
import android.widget.TextView;
import org.json.JSONArray;
import org.json.JSONObject;
import java.net.HttpURLConnection;
import java.net.URL;
import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/** The TV decodes one composite; source playback and composition run on the host. */
public class MainActivity extends Activity implements SurfaceHolder.Callback {
    private final Handler handler = new Handler();
    private final ExecutorService network = Executors.newSingleThreadExecutor();
    private SharedPreferences prefs;
    private SurfaceView surface;
    private FrameLayout root;
    private PaneHighlight highlight;
    private TextView feedback;
    private AlertDialog activeDialog;
    private MediaPlayer player;
    private JSONArray catalog = new JSONArray(), channels = new JSONArray();
    private String server = "", token = "", playing = "", failed = "";
    private int selected, layout = 4, enlarged = -1, polls;
    private boolean stopped = true, surfaceReady, dialogOpen, welcomed, prepared, centerLong;
    private boolean pollInFlight, configInFlight;
    private JSONObject pendingConfig;
    private int lifecycle;
    private long centerDown;
    private final Runnable hideHighlight = () -> { if (highlight != null) highlight.setVisibility(View.GONE); };
    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        prefs = getSharedPreferences("host", MODE_PRIVATE);
        server = prefs.getString("server", ""); token = prefs.getString("token", "");
        acceptConnection(getIntent());
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        getWindow().getDecorView().setSystemUiVisibility(5894);
        root = new FrameLayout(this); root.setBackgroundColor(0xff000000);
        root.setFocusable(true); root.setFocusableInTouchMode(true);
        surface = new SurfaceView(this); surface.getHolder().addCallback(this);
        surface.setFocusable(false);
        root.addView(surface, new FrameLayout.LayoutParams(-1, -1));
        highlight = new PaneHighlight(); highlight.setVisibility(View.GONE);
        root.addView(highlight, new FrameLayout.LayoutParams(-1, -1));
        feedback = new TextView(this); feedback.setTextColor(0xffffffff); feedback.setTextSize(18);
        feedback.setPadding(dp(16), dp(10), dp(16), dp(10)); feedback.setBackgroundColor(0xdd111111); feedback.setVisibility(View.GONE);
        FrameLayout.LayoutParams feedbackLayout = new FrameLayout.LayoutParams(-2, -2, Gravity.BOTTOM | Gravity.CENTER_HORIZONTAL); feedbackLayout.bottomMargin = dp(24);
        root.addView(feedback, feedbackLayout); setContentView(root); root.requestFocus();
    }
    private int dp(int value) { return Math.round(value * getResources().getDisplayMetrics().density); }
    private class PaneHighlight extends View {
        private final Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG);
        PaneHighlight() { super(MainActivity.this); setFocusable(false); }
        @Override protected void onDraw(Canvas canvas) {
            int count = Math.min(layout, channels.length()); float w = getWidth(), h = getHeight();
            float x = 0, y = 0, width = w, height = h;
            if (enlarged < 0 && count > 1) {
                if (count == 2) { width = w / 2; x = selected * width; }
                else { width = w / 2; height = h / 2; x = (selected % 2) * width; y = (selected / 2) * height;
                    if (count == 3 && selected == 2) { x = 0; width = w; }
                }
            }
            paint.setStyle(Paint.Style.STROKE); paint.setStrokeWidth(dp(3)); paint.setColor(0xff55e8d0);
            canvas.drawRect(x + dp(2), y + dp(2), x + width - dp(2), y + height - dp(2), paint);
            paint.setStyle(Paint.Style.FILL); paint.setColor(0xdd111111);
            canvas.drawRect(x + dp(8), y + dp(8), x + Math.min(width - dp(8), dp(390)), y + dp(47), paint);
            paint.setColor(0xffffffff); paint.setTextSize(dp(15));
            String name = label(selected); if (name.length() > 34) name = name.substring(0, 31) + "…";
            canvas.drawText((selected + 1) + " · " + name + " · OK: controls", x + dp(16), y + dp(33), paint);
        }
    }
    private void showSelection() {
        handler.removeCallbacks(hideHighlight); highlight.invalidate(); highlight.setVisibility(View.VISIBLE);
        handler.postDelayed(hideHighlight, 1800);
    }
    private void busy(String text) { feedback.setText(text); feedback.setVisibility(View.VISIBLE); }
    @Override protected void onNewIntent(Intent intent) { super.onNewIntent(intent); acceptConnection(intent); loadCatalog(); }
    private void acceptConnection(Intent intent) {
        String address = intent.getStringExtra("server"), secret = intent.getStringExtra("token");
        if (address != null && secret != null && validAddress(address)) {
            server = address; token = secret;
            prefs.edit().putString("server", server).putString("token", token).apply();
        }
    }
    private boolean validAddress(String address) {
        Uri uri = Uri.parse(address); String host = uri.getHost();
        return "http".equals(uri.getScheme()) && host != null && host.matches("(?:192\\.168\\.|10\\.|172\\.(?:1[6-9]|2[0-9]|3[01])\\.)[0-9.]+") && uri.getUserInfo() == null;
    }
    private interface Result { void done(JSONObject value); }
    private void api(String path, JSONObject body, Result result) {
        if (server.isEmpty() || token.isEmpty()) { if (!dialogOpen) connection(); return; }
        final String address = server, secret = token;
        final int requestLifecycle = lifecycle;
        network.execute(() -> {
            JSONObject response; HttpURLConnection conn = null;
            try {
                conn = (HttpURLConnection)new URL(address + path).openConnection();
                conn.setConnectTimeout(4000); conn.setReadTimeout(25000);
                conn.setRequestProperty("Authorization", "Bearer " + secret);
                if (body != null) {
                    conn.setRequestMethod("POST"); conn.setDoOutput(true); conn.setRequestProperty("Content-Type", "application/json");
                    try (java.io.OutputStream out = conn.getOutputStream()) { out.write(body.toString().getBytes("UTF-8")); }
                }
                if (conn.getResponseCode() != 200) throw new Exception("Host rejected request");
                try (InputStream in = conn.getInputStream()) {
                    ByteArrayOutputStream bytes = new ByteArrayOutputStream(); byte[] chunk = new byte[8192]; int n;
                    while ((n = in.read(chunk)) != -1) { bytes.write(chunk, 0, n); if (bytes.size() > 1000000) throw new Exception("Response too large"); }
                    response = new JSONObject(bytes.toString("UTF-8"));
                }
            } catch (Exception e) { response = null; }
            finally { if (conn != null) conn.disconnect(); }
            final JSONObject value = response; handler.post(() -> { if (!stopped && lifecycle == requestLifecycle) result.done(value); });
        });
    }
    private void loadCatalog() {
        api("/api/catalog", null, data -> {
            if (data == null) { hostUnavailable(); return; }
            catalog = data.optJSONArray("channels"); api("/api/resume", new JSONObject(), this::update);
        });
    }
    private void poll() {
        if (stopped) return;
        if (!pollInFlight && !configInFlight) {
            pollInFlight = true;
            api("/api/status", null, status -> { pollInFlight = false; if (!configInFlight) update(status); });
        }
        if (prepared && player != null) {
            try { Log.i("MultiviewPlayback", "position=" + player.getCurrentPosition() + " playing=" + player.isPlaying() + " size=" + player.getVideoWidth() + "x" + player.getVideoHeight()); } catch (Exception ignored) { }
        }
        handler.postDelayed(this::poll, 4000);
    }
    private void update(JSONObject status) {
        if (status == null) { if (++polls >= 3) hostUnavailable(); return; } polls = 0;
        if ("host".equals(failed)) failed = "";
        channels = status.optJSONArray("channels"); if (channels == null) channels = new JSONArray();
        layout = status.optInt("layout", 4); enlarged = status.optInt("fullscreen", -1);
        selected = Math.min(selected, layout - 1);
        String playlist = status.optString("playlist");
        if (status.optBoolean("ready")) feedback.setVisibility(View.GONE);
        else if (channels.length() > 0 && status.optBoolean("running")) busy("Opening video…  OK: controls");
        if (status.optBoolean("ready") && surfaceReady && !playlist.equals(playing)) play(playlist);
        String error = status.optString("error");
        if (!error.isEmpty() && !error.equals(failed) && !dialogOpen) { failed = error; notice("Stream unavailable", error); }
        if (channels.length() == 0 && !welcomed && !dialogOpen) { welcomed = true; categories(); }
    }
    private void play(String path) {
        release(); playing = path;
        try {
            player = new MediaPlayer(); player.setDisplay(surface.getHolder()); player.setScreenOnWhilePlaying(true);
            player.setDataSource(this, Uri.parse(server + path));
            player.setOnPreparedListener(p -> { prepared = true; p.start(); Log.i("MultiviewPlayback", "PREPARED single composite " + p.getVideoWidth() + "x" + p.getVideoHeight()); });
            player.setOnInfoListener((p, what, extra) -> { Log.i("MultiviewPlayback", "INFO " + what + " " + extra); return false; });
            player.setOnErrorListener((p, what, extra) -> { Log.e("MultiviewPlayback", "ERROR " + what + " " + extra); playing = ""; prepared = false; return true; });
            player.prepareAsync();
        } catch (Exception e) { playing = ""; Log.e("MultiviewPlayback", "Could not start host video"); }
    }
    private void release() { prepared = false; if (player != null) { player.release(); player = null; } }
    private void hostUnavailable() {
        if (!dialogOpen && !stopped && !"host".equals(failed)) { failed = "host"; notice("Mac not reachable", "Start Multiview on your Mac and keep it on the same Wi-Fi as the TV. Menu lets you retry or update the connection."); }
    }
    private void notice(String title, String message) {
        dialogOpen = true;
        AlertDialog dialog = new AlertDialog.Builder(this).setTitle(title).setMessage(message).setPositiveButton("Menu", (d, n) -> handler.post(this::menu)).setNegativeButton("Dismiss", null).create();
        trackDialog(dialog); dialog.show();
    }
    private void trackDialog(AlertDialog dialog) {
        activeDialog = dialog;
        dialog.setOnDismissListener(d -> {
            if (activeDialog == dialog) { activeDialog = null; dialogOpen = false; if (root != null) root.requestFocus(); }
        });
        dialog.setOnKeyListener((d, key, event) -> {
            if (key == KeyEvent.KEYCODE_MENU && event.getAction() == KeyEvent.ACTION_DOWN) { dialog.dismiss(); return true; }
            return false;
        });
    }
    @Override public void onWindowFocusChanged(boolean focused) {
        super.onWindowFocusChanged(focused);
        if (focused && !dialogOpen && root != null) root.requestFocus();
    }
    private void show(String title, String[] options, android.content.DialogInterface.OnClickListener click) {
        dialogOpen = true;
        AlertDialog dialog = new AlertDialog.Builder(this).setTitle(title).setItems(options, (d, n) -> handler.post(() -> click.onClick(d, n))).setNegativeButton("Cancel", null).create();
        trackDialog(dialog); dialog.show();
    }
    private void categories() {
        if (catalog.length() == 0) { loadCatalog(); return; }
        Map<String, List<JSONObject>> groups = new LinkedHashMap<>();
        for (int i = 0; i < catalog.length(); i++) {
            JSONObject item = catalog.optJSONObject(i); String sport = item.optString("sport", "other");
            groups.computeIfAbsent(sport, k -> new ArrayList<>()).add(item);
        }
        List<String> keys = new ArrayList<>(groups.keySet()); String[] names = new String[keys.size()];
        for (int i = 0; i < names.length; i++) names[i] = keys.get(i).toUpperCase();
        show("Channel " + (selected + 1) + " · Choose sport", names, (d, n) -> {
            List<JSONObject> list = groups.get(keys.get(n)); String[] labels = new String[list.size()];
            for (int i = 0; i < labels.length; i++) labels[i] = list.get(i).optString("label");
            show(names[n], labels, (a, which) -> choose(list.get(which).optInt("id"), -1));
        });
    }
    private void choose(int id, int alt) {
        try {
            channels.put(Math.min(selected, channels.length()), new JSONObject().put("id", id).put("alt", alt));
            configure(layout, -1, selected);
        } catch (Exception ignored) { }
    }
    private void configure(int count, int fullscreen, int audio) {
        try {
            JSONObject config = new JSONObject().put("channels", new JSONArray(channels.toString())).put("layout", count).put("fullscreen", fullscreen).put("audio", Math.min(audio, Math.max(0, channels.length() - 1)));
            boolean changesView = layout != count || enlarged != fullscreen;
            layout = count; enlarged = fullscreen; failed = "";
            if (changesView) busy("Changing view…  OK: controls");
            pendingConfig = config; sendConfiguration();
        } catch (Exception ignored) { }
    }
    private void sendConfiguration() {
        if (configInFlight || pendingConfig == null) return;
        JSONObject request = pendingConfig; pendingConfig = null; configInFlight = true;
        api("/api/config", request, status -> {
            configInFlight = false;
            if (pendingConfig != null) sendConfiguration();
            else if (status != null) update(status);
            else { feedback.setVisibility(View.GONE); Toast.makeText(this, "Change not confirmed. Check the Mac connection in Menu.", Toast.LENGTH_LONG).show(); }
        });
    }
    private String label(int pane) {
        JSONObject choice = channels.optJSONObject(pane); if (choice == null) return "Empty";
        JSONObject item = catalog.optJSONObject(choice.optInt("id", -1)); return item == null ? "Channel" : item.optString("label");
    }
    private void menu() {
        String[] options = {"Choose channel " + (selected + 1) + " · " + label(selected), "Select pane / audio", enlarged < 0 ? "Enlarge selected channel" : "Return to grid", "Layout: 1 / 2 / 4", "Try another source", "Remove selected channel", "Retry playback", "Refresh channel list", "Mac connection", "Remote controls"};
        show("Multiview · Mac processing", options, (d, n) -> {
            if (n == 0) categories();
            if (n == 1) {
                int size = Math.min(4, Math.max(1, channels.length() + 1)); String[] panes = new String[size];
                for (int i = 0; i < size; i++) panes[i] = "Channel " + (i + 1) + " · " + label(i);
                show("Select pane / audio", panes, (a, which) -> { selected = which; if (which < channels.length()) configure(layout, enlarged, which); else categories(); });
            }
            if (n == 2 && channels.length() > 0) configure(layout, enlarged < 0 ? selected : -1, selected);
            if (n == 3) show("Layout", new String[]{"One channel", "Two channels", "Four channels"}, (a, which) -> configure(new int[]{1, 2, 4}[which], -1, 0));
            if (n == 4) alternate();
            if (n == 5 && selected < channels.length()) { channels.remove(selected); selected = Math.max(0, selected - 1); configure(layout, -1, selected); if (channels.length() == 0) { release(); playing = ""; } }
            if (n == 6) { failed = ""; playing = ""; api("/api/restart", new JSONObject(), this::update); }
            if (n == 7) api("/api/refresh", new JSONObject(), data -> loadCatalog());
            if (n == 8) connection();
            if (n == 9) notice("Remote controls", "D-pad selects a pane and its audio.\nOK or Menu opens controls. Use Enlarge selected channel for fullscreen. Back returns to the grid.\nHold OK chooses a channel.\nMenu adds channels or changes layout.\nPlay/Pause pauses the composite.\nAudio changes immediately. Changing channels/layout takes a few seconds.");
        });
    }
    private void alternate() {
        JSONObject choice = channels.optJSONObject(selected); if (choice == null) { categories(); return; }
        JSONObject item = catalog.optJSONObject(choice.optInt("id")); JSONArray alts = item.optJSONArray("alternatives");
        String[] names = new String[1 + (alts == null ? 0 : alts.length())]; names[0] = "Primary source";
        for (int i = 1; i < names.length; i++) names[i] = alts.optString(i - 1);
        show("Source", names, (d, n) -> choose(choice.optInt("id"), n - 1));
    }
    private void connection() {
        dialogOpen = true;
        LinearLayout fields = new LinearLayout(this); fields.setOrientation(LinearLayout.VERTICAL);
        EditText host = new EditText(this); host.setSingleLine(); host.setHint("http://192.168.x.x:8765"); host.setText(server); fields.addView(host);
        EditText key = new EditText(this); key.setSingleLine(); key.setHint("Pairing key"); key.setInputType(129); key.setText(token); fields.addView(key);
        AlertDialog dialog = new AlertDialog.Builder(this).setTitle("Mac connection").setView(fields).setPositiveButton("Connect", (d, n) -> {
            String address = host.getText().toString().trim();
            if (!validAddress(address)) { Toast.makeText(this, "Enter your Mac’s local HTTP address", Toast.LENGTH_LONG).show(); return; }
            server = address; token = key.getText().toString().trim(); prefs.edit().putString("server", server).putString("token", token).apply();
            playing = ""; handler.post(this::loadCatalog);
        }).setNegativeButton("Cancel", null).create();
        trackDialog(dialog); dialog.show();
    }
    @Override public boolean dispatchKeyEvent(KeyEvent event) {
        int key = event.getKeyCode();
        if (event.getAction() == KeyEvent.ACTION_DOWN && event.getRepeatCount() == 0 && ((key >= 19 && key <= 23) || key == 82 || key == 160)) Log.i("MultiviewRemote", "key=" + key + " device=" + event.getDeviceId() + " dialog=" + dialogOpen);
        if (dialogOpen) return super.dispatchKeyEvent(event);
        if (key == KeyEvent.KEYCODE_DPAD_CENTER || key == KeyEvent.KEYCODE_ENTER || key == KeyEvent.KEYCODE_NUMPAD_ENTER || key == KeyEvent.KEYCODE_BUTTON_A) {
            if (event.getAction() == KeyEvent.ACTION_DOWN) {
                if (event.getRepeatCount() == 0) { centerDown = event.getEventTime(); centerLong = false; }
                if (event.isLongPress() || event.getRepeatCount() > 0) centerLong = true;
            }
            if (event.getAction() == KeyEvent.ACTION_UP) {
                if (centerLong || event.getEventTime() - centerDown >= 350 || selected >= channels.length()) categories();
                else menu();
            } return true;
        }
        if (event.getAction() != KeyEvent.ACTION_DOWN) return super.dispatchKeyEvent(event);
        if (key == KeyEvent.KEYCODE_MENU) { if (event.getRepeatCount() == 0) menu(); return true; }
        if (key == KeyEvent.KEYCODE_MEDIA_PLAY_PAUSE) { if (prepared && player != null) { if (player.isPlaying()) player.pause(); else player.start(); } return true; }
        if (key >= KeyEvent.KEYCODE_DPAD_UP && key <= KeyEvent.KEYCODE_DPAD_RIGHT) {
            if (event.getRepeatCount() > 0) return true;
            int next = selected;
            if (key == KeyEvent.KEYCODE_DPAD_LEFT && selected % 2 == 1) next--;
            if (key == KeyEvent.KEYCODE_DPAD_RIGHT && selected % 2 == 0) next++;
            if (key == KeyEvent.KEYCODE_DPAD_UP && selected >= 2) next -= 2;
            if (key == KeyEvent.KEYCODE_DPAD_DOWN && selected < 2 && layout == 4) next += 2;
            next = Math.min(Math.min(3, channels.length()), next);
            if (next != selected) { selected = next; if (selected < channels.length()) configure(layout, enlarged >= 0 || layout == 1 ? selected : -1, selected); else categories(); }
            showSelection();
            return true;
        } return super.dispatchKeyEvent(event);
    }
    @Override public void onBackPressed() { if (enlarged >= 0) configure(layout, -1, selected); else super.onBackPressed(); }
    @Override public void surfaceCreated(SurfaceHolder holder) { surfaceReady = true; }
    @Override public void surfaceChanged(SurfaceHolder holder, int format, int width, int height) { }
    @Override public void surfaceDestroyed(SurfaceHolder holder) { surfaceReady = false; release(); playing = ""; }
    @Override protected void onResume() { super.onResume(); stopped = false; pollInFlight = false; configInFlight = false; pendingConfig = null; loadCatalog(); handler.postDelayed(this::poll, 2000); }
    @Override protected void onStop() { stopped = true; lifecycle++; handler.removeCallbacksAndMessages(null); release(); playing = ""; super.onStop(); }
    @Override protected void onDestroy() { network.shutdownNow(); super.onDestroy(); }
}
