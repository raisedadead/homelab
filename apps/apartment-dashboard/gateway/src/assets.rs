const HTML: &str = "text/html";
const JS: &str = "text/javascript";

// Keep the public routes in sync with scripts/display_assets.py. Pairing is
// served separately; no request path is ever used as a filesystem path.
pub fn get(route: &str) -> Option<(&'static str, &'static [u8])> {
    Some(match route {
        "/" => (HTML, include_bytes!("../../display/index.html")),
        "/pair.html" => (HTML, include_bytes!("../../display/pair.html")),
        "/pair.js" => (JS, include_bytes!("../../display/pair.js")),
        "/view.css" => ("text/css", include_bytes!("../../display/view.css")),
        "/view.js" => (JS, include_bytes!("../../display/view.js")),
        "/pages.js" => (JS, include_bytes!("../../display/pages.js")),
        "/illumination.js" => (JS, include_bytes!("../../display/illumination.js")),
        "/symbols.js" => (JS, include_bytes!("../../display/symbols.js")),
        "/tones.js" => (JS, include_bytes!("../../display/tones.js")),
        "/client.js" => (JS, include_bytes!("../../display/client.js")),
        "/viewer.js" => (JS, include_bytes!("../../display/viewer.js")),
        "/feed.js" => (JS, include_bytes!("../../display/feed.js")),
        "/shared/ui.js" => (JS, include_bytes!("../../shared/ui.js")),
        "/shared/lake.js" => (JS, include_bytes!("../../shared/lake.js")),
        "/shared/light-color.js" => (JS, include_bytes!("../../shared/light-color.js")),
        "/shared/snapshots.js" => (JS, include_bytes!("../../shared/snapshots.js")),
        _ => return None,
    })
}
