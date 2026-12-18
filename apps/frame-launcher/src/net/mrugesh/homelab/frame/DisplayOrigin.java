package net.mrugesh.homelab.frame;

// The only document is an APK asset. Fragments are routes, never file names.
final class DisplayOrigin {
  static final String PAGE = "https://display.invalid/";
  enum Resource { PAGE, IMAGE, BLOCKED }

  private DisplayOrigin() {}

  private static boolean isRoute(String url) {
    return url != null && url.startsWith(PAGE + "#");
  }

  static boolean isPage(String url) {
    return PAGE.equals(url) || isRoute(url);
  }

  static boolean allowNavigation(String url, String method, boolean mainFrame) {
    return mainFrame && "GET".equals(method) && isRoute(url);
  }

  static Resource resource(String url, String method, boolean mainFrame) {
    if (!"GET".equals(method)) return Resource.BLOCKED;
    if (mainFrame) return isPage(url) ? Resource.PAGE : Resource.BLOCKED;
    if (url.startsWith("data:image/svg+xml;base64,")) return Resource.IMAGE;
    return Resource.BLOCKED;
  }

  static boolean ready(String url, String title) {
    return isPage(url) && "Display ready".equals(title);
  }
}
