package net.mrugesh.homelab.frame;

import android.app.Activity;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.util.DisplayMetrics;
import android.util.TypedValue;
import android.view.MotionEvent;
import android.view.View;
import android.view.WindowManager;
import android.widget.TextView;

import java.time.Instant;
import java.time.ZoneId;
import java.time.ZonedDateTime;

public final class DisplayActivity extends Activity {
  static final String NATIVE_ONLY = "nativeOnly";
  private final Handler handler = new Handler(Looper.getMainLooper());
  private final Runnable deadline = this::refresh;
  private final BroadcastReceiver clockChanges = new BroadcastReceiver() {
    @Override
    public void onReceive(Context context, Intent intent) {
      refresh();
    }
  };
  private View viewer;
  private DisplayControls controls;
  private OfflineDisplay display;
  private boolean resumed;

  @Override
  protected void onCreate(Bundle state) {
    super.onCreate(state);
    getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON
        | WindowManager.LayoutParams.FLAG_SECURE);
    setContentView(R.layout.display);

    DisplayMetrics screen = getResources().getDisplayMetrics();
    TextView title = findViewById(R.id.title);
    title.setTextSize(TypedValue.COMPLEX_UNIT_PX,
        Math.min(screen.widthPixels * 0.06f, screen.heightPixels * 0.12f));
    title.setPadding(0, Math.round(screen.heightPixels * 0.29f), 0, 0);
    if (!getIntent().getBooleanExtra(NATIVE_ONLY, false)) {
      display = new OfflineDisplay(findViewById(R.id.screen), title, findViewById(R.id.status));
    }
    findViewById(R.id.maintenance).setOnClickListener(view -> finish());
    viewer = findViewById(R.id.viewer);
    controls = new DisplayControls(this, this::refresh, this::applyBrightness);
  }

  @Override
  protected void onResume() {
    super.onResume();
    IntentFilter filter = new IntentFilter(Intent.ACTION_TIME_CHANGED);
    filter.addAction(Intent.ACTION_TIMEZONE_CHANGED);
    filter.addAction(Intent.ACTION_DATE_CHANGED);
    registerReceiver(clockChanges, filter);
    resumed = true;
    refresh();
  }

  @Override
  protected void onPause() {
    resumed = false;
    if (display != null) display.hide();
    unregisterReceiver(clockChanges);
    handler.removeCallbacks(deadline);
    controls.policy().endTouch(false, SystemClock.elapsedRealtime());
    controls.close();
    super.onPause();
  }

  private void refresh() {
    handler.removeCallbacks(deadline);
    long wall = System.currentTimeMillis();
    ZonedDateTime local = Instant.ofEpochMilli(wall).atZone(ZoneId.systemDefault());
    // A reset clock predating this Android build cannot establish quiet hours.
    long delay = controls.policy().refresh(local, wall >= Build.TIME, SystemClock.elapsedRealtime());
    if (delay != NightPolicy.NEVER) handler.postDelayed(deadline, delay);

    boolean asleep = controls.policy().light() == NightPolicy.Light.SLEEP;
    viewer.setVisibility(asleep ? View.INVISIBLE : View.VISIBLE);
    if (asleep) controls.close();
    if (display != null && resumed) {
      if (asleep) display.hide();
      else display.show();
    }
    controls.updateShortcut();
    applyBrightness();
  }

  private void applyBrightness() {
    WindowManager.LayoutParams attributes = getWindow().getAttributes();
    float brightness = controls.policy().windowBrightness(controls.percent());
    if (attributes.screenBrightness != brightness) {
      attributes.screenBrightness = brightness;
      getWindow().setAttributes(attributes);
    }
  }

  @Override
  public boolean dispatchTouchEvent(MotionEvent event) {
    NightPolicy policy = controls.policy();
    int action = event.getActionMasked();
    if (action == MotionEvent.ACTION_DOWN) policy.beginTouch();
    // Own the entire wake gesture, including extra pointers, cancellation and UP.
    boolean consume;
    if (action == MotionEvent.ACTION_UP || action == MotionEvent.ACTION_CANCEL) {
      consume = policy.endTouch(action == MotionEvent.ACTION_UP, SystemClock.elapsedRealtime());
      refresh();
    } else {
      consume = policy.consumingTouch();
    }
    if (!consume) super.dispatchTouchEvent(event);
    return true;
  }

  @Override
  public void onWindowFocusChanged(boolean focused) {
    super.onWindowFocusChanged(focused);
    if (focused) {
      getWindow().getDecorView().setSystemUiVisibility(View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY
          | View.SYSTEM_UI_FLAG_FULLSCREEN | View.SYSTEM_UI_FLAG_HIDE_NAVIGATION);
    }
  }
}
