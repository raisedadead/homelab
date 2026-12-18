const HTML: &str = "text/html";
const JS: &str = "text/javascript";

// Keep the public routes in sync with scripts/display_assets.py. Pairing is
// served separately; no request path is ever used as a filesystem path.
pub fn get(route: &str) -> Option<(&'static str, &'static [u8])> {
    Some(match route {
        "/" => (HTML, include_bytes!("../../display/index.html")),
        "/pair.html" => (HTML, include_bytes!("../../display/pair.html")),
        "/pair.js" => (JS, include_bytes!("../../display/pair.js")),
        "/client.js" => (JS, include_bytes!("../../display/client.js")),
        "/viewer.js" => (JS, include_bytes!("../../display/viewer.js")),
        _ => return common(route),
    })
}

pub fn office(route: &str) -> Option<(&'static str, &'static [u8])> {
    Some(match route {
        "/" => (HTML, include_bytes!("../../display/office.html")),
        "/office.js" => (JS, include_bytes!("../../display/office.js")),
        "/office.css" => ("text/css", include_bytes!("../../display/office.css")),
        "/light-controls.js" => (JS, include_bytes!("../../display/light-controls.js")),
        "/light-controls.css" => (
            "text/css",
            include_bytes!("../../display/light-controls.css"),
        ),
        _ => return common(route),
    })
}

fn common(route: &str) -> Option<(&'static str, &'static [u8])> {
    Some(match route {
        "/view.css" => ("text/css", include_bytes!("../../display/view.css")),
        "/view.js" => (JS, include_bytes!("../../display/view.js")),
        "/pages.js" => (JS, include_bytes!("../../display/pages.js")),
        "/illumination.js" => (JS, include_bytes!("../../display/illumination.js")),
        "/symbols.js" => (JS, include_bytes!("../../display/symbols.js")),
        "/tones.js" => (JS, include_bytes!("../../display/tones.js")),
        "/feed.js" => (JS, include_bytes!("../../display/feed.js")),
        "/shared/ui.js" => (JS, include_bytes!("../../shared/ui.js")),
        "/shared/lake.js" => (JS, include_bytes!("../../shared/lake.js")),
        "/shared/light-color.js" => (JS, include_bytes!("../../shared/light-color.js")),
        "/shared/snapshots.js" => (JS, include_bytes!("../../shared/snapshots.js")),
        _ => return None,
    })
}
