package net.mrugesh.homelab.frame;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.ActivityNotFoundException;
import android.content.ComponentName;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.os.Bundle;
import android.provider.Settings;
import android.util.Log;
import android.view.Gravity;
import android.view.View;
import android.view.WindowManager;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.Toast;

import java.io.IOException;

// Keep the boot path independent of the display process, its resources and the network.
public final class RecoveryActivity extends Activity {
  private static final int BOOT_WINDOW_MS = 3000;
  private final Runnable openDisplay = () -> open(new Intent(this, DisplayActivity.class)
      .putExtra(DisplayActivity.NATIVE_ONLY, nativeOnly()));
  private LinearLayout menu;
  private ComponentName home;
  private Button homeButton;
  private Button pauseButton;
  private Button startupButton;
  private Button displayButton;

  @Override
  protected void onCreate(Bundle state) {
    super.onCreate(state);
    getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
    home = new ComponentName(this, getPackageName() + ".Home");
    LinearLayout root = new LinearLayout(this);
    root.setOrientation(LinearLayout.VERTICAL);
    root.setGravity(Gravity.CENTER);
    setContentView(root);

    pauseButton = addButton(root, "Stay in recovery");
    pauseButton.setOnClickListener(view -> cancelStartup());
    pauseButton.setVisibility(View.GONE);
    menu = new LinearLayout(this);
    menu.setOrientation(LinearLayout.VERTICAL);
    root.addView(menu);
    displayButton = button("", openDisplay);
    startupButton = button("", () -> {
      getPreferences(MODE_PRIVATE).edit().putBoolean(DisplayActivity.NATIVE_ONLY, !nativeOnly()).apply();
      openDisplay.run();
    });
    button("Wi-Fi", () -> open(new Intent(Settings.ACTION_WIFI_SETTINGS)));
    button("Home app", () -> open(new Intent(Settings.ACTION_HOME_SETTINGS)));
    button("Android settings", () -> open(new Intent(Settings.ACTION_SETTINGS)));
    button("Open Frameo", () -> open(stockHome()));
    homeButton = button("", this::confirmHomeChange);

    if (getIntent().hasCategory(Intent.CATEGORY_HOME)) {
      new Thread(RecoveryActivity::releaseBootAnimation, "boot-animation").start();
    }
    if (state == null) launch(getIntent());
  }

  // This Rockchip firmware keeps the Frameo splash above every window even after
  // Android sets service.bootanim.exit. The second flag lasts for this boot only.
  private static void releaseBootAnimation() {
    try {
      Process signal = new ProcessBuilder("/system/bin/setprop", "sys.bootanim.exit", "1").start();
      if (signal.waitFor() != 0) {
        Log.w("HomeDisplay", "Boot animation exit rejected");
      }
    } catch (IOException e) {
      Log.w("HomeDisplay", "Boot animation exit unavailable", e);
    } catch (InterruptedException e) {
      Thread.currentThread().interrupt();
    }
  }

  @Override
  protected void onResume() {
    super.onResume();
    // Android can retain separate tasks for the launcher icon and the Home alias.
    updateHomeButton();
    boolean nativeOnly = nativeOnly();
    displayButton.setText(nativeOnly ? "Open Coming soon" : "Open display");
    startupButton.setText(nativeOnly ? "Switch to offline display" : "Switch to Coming soon");
  }

  private boolean nativeOnly() {
    return getPreferences(MODE_PRIVATE).getBoolean(DisplayActivity.NATIVE_ONLY, false);
  }

  @Override
  protected void onNewIntent(Intent intent) {
    super.onNewIntent(intent);
    cancelStartup();
    launch(intent);
  }

  private void launch(Intent intent) {
    if (intent.hasCategory(Intent.CATEGORY_HOME)) {
      // Give the operator a local escape even if the viewer hangs on every launch.
      menu.setVisibility(View.GONE);
      pauseButton.setVisibility(View.VISIBLE);
      pauseButton.postDelayed(openDisplay, BOOT_WINDOW_MS);
    } else if (intent.hasCategory(Intent.CATEGORY_LAUNCHER)) {
      openDisplay.run();
    }
  }

  private Button addButton(LinearLayout parent, String label) {
    float density = getResources().getDisplayMetrics().density;
    Button button = new Button(this);
    button.setText(label);
    button.setTextSize(20);
    button.setAllCaps(false);
    // Keep all seven actions reachable even on a reduced-height display.
    int height = Math.min(Math.round(76 * density), getResources().getDisplayMetrics().heightPixels / 7);
    parent.addView(button, Math.round(400 * density), height);
    return button;
  }

  private Button button(String label, Runnable action) {
    Button button = addButton(menu, label);
    button.setOnClickListener(view -> {
      cancelStartup();
      action.run();
    });
    return button;
  }

  private void cancelStartup() {
    if (pauseButton.getVisibility() == View.VISIBLE) {
      pauseButton.removeCallbacks(openDisplay);
      pauseButton.setVisibility(View.GONE);
      menu.setVisibility(View.VISIBLE);
    }
  }

  @Override
  protected void onPause() {
    cancelStartup();
    super.onPause();
  }

  private Intent stockHome() {
    return new Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_HOME)
        .setPackage("net.frameo.frame").addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
  }

  private void open(Intent intent) {
    try {
      startActivity(intent);
    } catch (ActivityNotFoundException | SecurityException unavailable) {
      Toast.makeText(this, "Unavailable on this frame", Toast.LENGTH_SHORT).show();
    }
  }

  private boolean homeEnabled() {
    return getPackageManager().getComponentEnabledSetting(home)
        == PackageManager.COMPONENT_ENABLED_STATE_ENABLED;
  }

  private void updateHomeButton() {
    homeButton.setText(homeEnabled() ? "Withdraw from Home" : "Allow Home selection");
  }

  private void confirmHomeChange() {
    boolean withdraw = homeEnabled();
    new AlertDialog.Builder(this)
        .setTitle(withdraw ? "Remove Home display from the Home chooser?"
            : "Add Home display to the Home chooser?")
        .setNegativeButton(android.R.string.cancel, null)
        .setPositiveButton(android.R.string.ok, (dialog, which) -> {
          PackageManager packages = getPackageManager();
          if (withdraw && stockHome().resolveActivity(packages) == null) {
            Toast.makeText(this, "Frameo unavailable", Toast.LENGTH_SHORT).show();
            return;
          }
          packages.setComponentEnabledSetting(home, withdraw
              ? PackageManager.COMPONENT_ENABLED_STATE_DISABLED
              : PackageManager.COMPONENT_ENABLED_STATE_ENABLED, PackageManager.DONT_KILL_APP);
          updateHomeButton();
          open(withdraw ? stockHome() : new Intent(Settings.ACTION_HOME_SETTINGS));
        })
        .show();
  }
}
