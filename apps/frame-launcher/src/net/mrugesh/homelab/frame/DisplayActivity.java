package net.mrugesh.homelab.frame;

import android.app.Activity;
import android.os.Bundle;
import android.util.DisplayMetrics;
import android.util.TypedValue;
import android.view.View;
import android.view.WindowManager;
import android.widget.TextView;

public final class DisplayActivity extends Activity {
  @Override
  protected void onCreate(Bundle state) {
    super.onCreate(state);
    getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
    setContentView(R.layout.display);

    DisplayMetrics screen = getResources().getDisplayMetrics();
    TextView title = findViewById(R.id.title);
    title.setTextSize(TypedValue.COMPLEX_UNIT_PX,
        Math.min(screen.widthPixels * 0.06f, screen.heightPixels * 0.12f));
    title.setTranslationY(screen.heightPixels * 0.29f);
    findViewById(R.id.maintenance).setOnClickListener(view -> finish());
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
