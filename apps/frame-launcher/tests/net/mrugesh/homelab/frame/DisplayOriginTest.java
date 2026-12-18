package net.mrugesh.homelab.frame;

import net.mrugesh.homelab.frame.DisplayOrigin.Resource;

public final class DisplayOriginTest {
  public static void main(String[] args) {
    String root = "https://display.invalid/";
    String route = root + "#room/demo";
    String image = "data:image/svg+xml;base64,PHN2Zy8+";
    check(DisplayOrigin.resource(root, "GET", true) == Resource.PAGE, "initial document");
    check(DisplayOrigin.ready(route, "Display ready"), "fragment from the trusted page");
    check(DisplayOrigin.allowNavigation(route, "GET", true), "in-page navigation");
    check(!DisplayOrigin.allowNavigation(root, "GET", true), "no document replacement");
    check(!DisplayOrigin.allowNavigation(route, "POST", true), "no form posts to fragments");
    check(!DisplayOrigin.allowNavigation(route, "GET", false), "no framed routes");
    check(!DisplayOrigin.ready(null, "Display ready"), "title before document");
    check(!DisplayOrigin.ready(root, "Display"), "page title before first render");
    check(DisplayOrigin.resource(root, "POST", true) == Resource.BLOCKED, "form submission");
    check(DisplayOrigin.resource(root, "GET", false) == Resource.BLOCKED, "nested page");
    check(DisplayOrigin.resource(image, "GET", false) == Resource.IMAGE, "inline plan");
    check(DisplayOrigin.resource(image, "GET", true) == Resource.BLOCKED, "standalone image");
    for (String url : new String[] {
        "http://display.invalid/", "https://display.invalid.example/", "https://display.invalid@else.invalid/",
        "https://display.invalid:8443/", root + "?next=outside", root + "another.html", root + "%23room",
        "file:///android_asset/display.html", "content://display.invalid/", "intent://display.invalid/",
        "javascript:alert(1)", "data:text/html,hello", "data:image/svg+xml,<svg/>", "about:blank"}) {
      check(DisplayOrigin.resource(url, "GET", true) == Resource.BLOCKED, "top-level " + url);
      check(DisplayOrigin.resource(url, "GET", false) == Resource.BLOCKED, "subresource " + url);
      check(!DisplayOrigin.ready(url, "Display ready"), "spoofed title at " + url);
      check(!DisplayOrigin.allowNavigation(url + "#room", "GET", true), "foreign route " + url);
    }
    System.out.println("Offline display origin passed");
  }

  private static void check(boolean condition, String description) {
    if (!condition) throw new AssertionError(description);
  }
}
