package net.mrugesh.homelab.frame;

import android.content.res.AssetManager;
import android.graphics.Bitmap;
import android.util.AndroidRuntimeException;
import android.view.View;
import android.webkit.ConsoleMessage;
import android.webkit.CookieManager;
import android.webkit.PermissionRequest;
import android.webkit.RenderProcessGoneDetail;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.FrameLayout;
import android.widget.TextView;

import java.io.IOException;
import java.util.HashMap;
import java.util.Map;

// Keep the native cover and controls outside the renderer. No JS bridge or network transport.
final class OfflineDisplay {
  private static final int START_TIMEOUT_MS = 15_000;
  private final FrameLayout screen;
  private final TextView cover;
  private final TextView status;
  private final AssetManager assets;
  private final Runnable timeout = this::fail;
  private WebView current;
  private boolean failed;

  OfflineDisplay(FrameLayout screen, TextView cover, TextView status) {
    this.screen = screen;
    this.cover = cover;
    this.status = status;
    assets = screen.getContext().getAssets();
  }

  void show() {
    // A broken renderer must not restart on every tap or clock tick. Retry via Recovery.
    if (current != null || failed) return;
    cover.setText("Opening display");
    status.setText("Offline · Fictional");
    WebView view;
    try {
      view = new WebView(screen.getContext());
    } catch (AndroidRuntimeException unavailable) {
      fail();
      return;
    }
    current = view;
    configure(view);
    view.setWebViewClient(new Client());
    view.setWebChromeClient(new Chrome());
    view.setDownloadListener((url, agent, disposition, type, size) -> {
      if (current == view) fail();
    });
    screen.addView(view, 0);
    screen.postDelayed(timeout, START_TIMEOUT_MS);
    view.loadUrl(DisplayOrigin.PAGE);
  }

  @SuppressWarnings("deprecation") // Explicitly close file-origin access on Android 8.1.
  private static void configure(WebView view) {
    WebSettings settings = view.getSettings();
    settings.setBlockNetworkLoads(true);
    settings.setAllowFileAccess(false);
    settings.setAllowContentAccess(false);
    settings.setAllowFileAccessFromFileURLs(false);
    settings.setAllowUniversalAccessFromFileURLs(false);
    settings.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);
    settings.setGeolocationEnabled(false);
    settings.setDomStorageEnabled(false);
    settings.setJavaScriptCanOpenWindowsAutomatically(false);
    // WebChromeClient rejects new windows instead of navigating this one in their place.
    settings.setSupportMultipleWindows(true);
    CookieManager.getInstance().setAcceptCookie(false);
    view.setSaveEnabled(false);
    view.setImportantForAutofill(View.IMPORTANT_FOR_AUTOFILL_NO_EXCLUDE_DESCENDANTS);
    view.setOnLongClickListener(pressed -> true);
    settings.setJavaScriptEnabled(true);
  }

  void hide() {
    screen.removeCallbacks(timeout);
    cover.setVisibility(View.VISIBLE);
    WebView view = current;
    if (view != null) {
      current = null;
      screen.removeView(view);
      view.destroy();
    }
  }

  private void fail() {
    failed = true;
    hide();
    cover.setText("Coming soon");
    status.setText("Display unavailable · Retry from Recovery");
  }

  private final class Client extends WebViewClient {
    private boolean started;

    @Override
    public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
      // Native loadUrl starts the document. Links may only change its fragment.
      return !DisplayOrigin.allowNavigation(request.getUrl().toString(), request.getMethod(),
          request.isForMainFrame());
    }

    @Override
    public WebResourceResponse shouldInterceptRequest(WebView view, WebResourceRequest request) {
      // Runs off the UI thread. Never delegate a network, content or file URL.
      switch (DisplayOrigin.resource(request.getUrl().toString(), request.getMethod(),
          request.isForMainFrame())) {
        case IMAGE:
          return null; // The renderer decodes the inline image.
        case PAGE:
          Map<String, String> headers = new HashMap<>();
          headers.put("Cache-Control", "no-store");
          headers.put("X-Content-Type-Options", "nosniff");
          headers.put("Referrer-Policy", "no-referrer");
          headers.put("Permissions-Policy", "camera=(), microphone=(), geolocation=()");
          // Additional restrictions on top of the generated page's script hash policy.
          headers.put("Content-Security-Policy", "connect-src 'none'; img-src data:; base-uri 'none'; "
              + "object-src 'none'; frame-ancestors 'none'; frame-src 'none'; worker-src 'none'; form-action 'none'");
          try {
            return new WebResourceResponse("text/html", "UTF-8", 200, "OK", headers,
                assets.open("display.html"));
          } catch (IOException unavailable) {
            return new WebResourceResponse("text/plain", "UTF-8", 404, "Not found", null, null);
          }
        default:
          return new WebResourceResponse("text/plain", "UTF-8", 403, "Forbidden", null, null);
      }
    }

    @Override
    public void onPageStarted(WebView view, String url, Bitmap favicon) {
      if (current == view && (started || !DisplayOrigin.isPage(url))) fail();
      started = true;
    }

    @Override
    public void onReceivedError(WebView view, WebResourceRequest request, WebResourceError error) {
      if (current == view && request.isForMainFrame()) fail();
    }

    @Override
    public void onReceivedHttpError(WebView view, WebResourceRequest request, WebResourceResponse response) {
      if (current == view && request.isForMainFrame()) fail();
    }

    @Override
    public boolean onRenderProcessGone(WebView view, RenderProcessGoneDetail detail) {
      if (current == view) fail();
      return true;
    }
  }

  private final class Chrome extends WebChromeClient {
    @Override
    public void onPermissionRequest(PermissionRequest request) {
      request.deny();
    }

    @Override
    public boolean onConsoleMessage(ConsoleMessage message) {
      return true; // Keep page content out of Android logs.
    }

    @Override
    public void onReceivedTitle(WebView view, String title) {
      if (current != view || !DisplayOrigin.ready(view.getUrl(), title)) return;
      // Page finish alone does not establish that JS ran or its DOM is ready to draw.
      view.postVisualStateCallback(0, new WebView.VisualStateCallback() {
        @Override
        public void onComplete(long requestId) {
          if (current != view) return;
          screen.removeCallbacks(timeout);
          cover.setVisibility(View.GONE);
        }
      });
    }
  }
}
