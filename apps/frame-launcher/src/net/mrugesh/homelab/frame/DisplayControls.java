package net.mrugesh.homelab.frame;

import android.app.Activity;
import android.content.SharedPreferences;
import android.view.Gravity;
import android.view.View;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.SeekBar;
import android.widget.Switch;
import android.widget.TextView;

import java.util.Locale;

import net.mrugesh.homelab.frame.NightPolicy.Mode;

// All controls live inside the viewer window, including while editing the schedule.
final class DisplayControls {
  private final Activity activity;
  private final SharedPreferences preferences;
  private final Runnable refresh;
  private final View panel;
  private final LinearLayout controls;
  private final Button brightness;
  private final Button normal;
  private final Switch hours;
  private final TextView start;
  private final TextView end;
  private final Switch system;
  private final SeekBar level;
  private final TextView value;
  private NightPolicy policy;
  private boolean tracking;

  DisplayControls(Activity activity, Runnable refresh, Runnable preview) {
    this.activity = activity;
    this.refresh = refresh;
    preferences = activity.getPreferences(Activity.MODE_PRIVATE);
    policy = new NightPolicy(Mode.valueOf(preferences.getString("mode", Mode.AUTOMATIC.name())),
        preferences.getBoolean("hours", true),
        preferences.getInt("start", NightPolicy.DEFAULT_START),
        preferences.getInt("end", NightPolicy.DEFAULT_END));
    panel = activity.findViewById(R.id.panel);
    controls = activity.findViewById(R.id.controls);
    normal = activity.findViewById(R.id.normal);
    normal.setOnClickListener(view -> choose(Mode.NORMAL));
    brightness = activity.findViewById(R.id.brightness);
    brightness.setOnClickListener(view -> {
      if (panel.getVisibility() == View.VISIBLE) close();
      else panel.setVisibility(View.VISIBLE);
      updateShortcut();
    });

    LinearLayout modes = row();
    button(modes, "Auto", () -> choose(Mode.AUTOMATIC));
    button(modes, "Normal", () -> choose(Mode.NORMAL));
    button(modes, "Dim", () -> choose(Mode.DIM));
    button(modes, "Sleep", () -> {
      policy.sleep();
      refresh.run();
    });

    system = toggle("Use system brightness", preferences.getBoolean("system", true));
    system.setOnCheckedChangeListener((button, checked) -> {
      preview.run();
      if (!tracking) saveLevel();
    });
    LinearLayout slider = row();
    value = new TextView(activity);
    slider.addView(value, dp(68), -2);
    level = new SeekBar(activity);
    level.setContentDescription("Custom brightness");
    level.setMin(1);
    level.setMax(100);
    level.setProgress(preferences.getInt("level", 50));
    value.setText(level.getProgress() + "%");
    slider.addView(level, new LinearLayout.LayoutParams(0, dp(52), 1));
    level.setOnSeekBarChangeListener(new SeekBar.OnSeekBarChangeListener() {
      @Override
      public void onProgressChanged(SeekBar bar, int progress, boolean fromUser) {
        if (!fromUser) return;
        value.setText(progress + "%");
        if (system.isChecked()) system.setChecked(false);
        else {
          preview.run();
          if (!tracking) saveLevel(); // Keyboard adjustment.
        }
      }

      @Override
      public void onStartTrackingTouch(SeekBar bar) {
        tracking = true;
      }

      @Override
      public void onStopTrackingTouch(SeekBar bar) {
        tracking = false;
        saveLevel();
      }
    });

    hours = toggle("", policy.enabled);
    hours.setOnCheckedChangeListener((button, checked) ->
        configure(policy.mode, checked, policy.start, policy.end));
    start = timeRow(true);
    end = timeRow(false);
    updateLabels();
  }

  NightPolicy policy() {
    return policy;
  }

  int percent() {
    return system.isChecked() ? 0 : level.getProgress();
  }

  void close() {
    if (tracking) {
      tracking = false;
      saveLevel();
    }
    panel.setVisibility(View.GONE);
    panel.scrollTo(0, 0);
  }

  void updateShortcut() {
    boolean show = policy.light() == NightPolicy.Light.DIM && panel.getVisibility() != View.VISIBLE;
    normal.setVisibility(show ? View.VISIBLE : View.GONE);
  }

  private void saveLevel() {
    preferences.edit().putBoolean("system", system.isChecked()).putInt("level", level.getProgress()).apply();
  }

  private void choose(Mode mode) {
    close();
    configure(mode, policy.enabled, policy.start, policy.end);
  }

  private void configure(Mode mode, boolean enabled, int from, int to) {
    policy = new NightPolicy(mode, enabled, from, to);
    preferences.edit().putString("mode", mode.name()).putBoolean("hours", enabled)
        .putInt("start", from).putInt("end", to).apply();
    updateLabels();
    refresh.run();
  }

  private void updateLabels() {
    String name = policy.mode == Mode.AUTOMATIC ? "Auto" : policy.mode == Mode.DIM ? "Dim" : "Normal";
    brightness.setText("Brightness · " + name);
    hours.setText(policy.start == policy.end ? "Same times · off" : "Auto quiet hours");
    start.setText(time("Start", policy.start));
    end.setText(time("End", policy.end));
  }

  private static String time(String label, int minutes) {
    return String.format(Locale.ROOT, "%s  %02d:%02d", label, minutes / 60, minutes % 60);
  }

  private void shift(boolean from, int amount) {
    int minutes = Math.floorMod((from ? policy.start : policy.end) + amount, 24 * 60);
    configure(policy.mode, policy.enabled, from ? minutes : policy.start, from ? policy.end : minutes);
  }

  private TextView timeRow(boolean from) {
    LinearLayout row = row();
    TextView label = new TextView(activity);
    row.addView(label, new LinearLayout.LayoutParams(0, -2, 1));
    button(row, "−15 min", () -> shift(from, -15));
    button(row, "+15 min", () -> shift(from, 15));
    return label;
  }

  private Switch toggle(String label, boolean checked) {
    Switch toggle = new Switch(activity);
    toggle.setText(label);
    toggle.setChecked(checked);
    controls.addView(toggle, -1, dp(52));
    return toggle;
  }

  private LinearLayout row() {
    LinearLayout row = new LinearLayout(activity);
    row.setGravity(Gravity.CENTER_VERTICAL);
    controls.addView(row, -1, -2);
    return row;
  }

  private void button(LinearLayout row, String label, Runnable action) {
    Button button = new Button(activity);
    button.setAllCaps(false);
    button.setText(label);
    button.setOnClickListener(view -> action.run());
    row.addView(button, -2, dp(52));
  }

  private int dp(int size) {
    return Math.round(size * activity.getResources().getDisplayMetrics().density);
  }
}
