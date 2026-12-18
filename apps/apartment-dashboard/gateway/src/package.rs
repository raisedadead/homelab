//! Verify the private, read-only v1 package before publishing any browser assets.
use std::collections::{HashMap, HashSet};
use std::fs::{Metadata, OpenOptions};
use std::io::Read;
use std::marker::PhantomData;
use std::os::unix::fs::{MetadataExt, OpenOptionsExt};
use std::path::Path;

use anyhow::{Context, Result, anyhow, ensure};
use serde::de::{Error, MapAccess, Visitor, value::MapAccessDeserializer};
use serde::{Deserialize, Deserializer, Serialize};
use sha2::{Digest, Sha256};

pub struct Package {
    pub roster: Vec<u8>,
    pub plan: Vec<u8>,
    pub ids: Vec<String>,
    pub bindings: HashMap<String, String>,
}

fn digest(data: &[u8]) -> String {
    crate::hex(&Sha256::digest(data))
}

pub(crate) fn valid_digest(value: &str) -> bool {
    value.len() == 64
        && value
            .bytes()
            .all(|c| c.is_ascii_digit() || matches!(c, b'a'..=b'f'))
}

fn private(info: &Metadata) -> bool {
    // SAFETY: getuid has no arguments or preconditions.
    let uid = unsafe { libc::getuid() };
    info.uid() == uid && info.mode() & 0o077 == 0
}

fn read(path: &Path) -> Result<Vec<u8>> {
    let file = OpenOptions::new()
        .read(true)
        .custom_flags(libc::O_NOFOLLOW | libc::O_NONBLOCK)
        .open(path)?;
    let info = file.metadata()?;
    let size = info.len();
    ensure!(info.is_file() && private(&info) && info.nlink() == 1 && size <= 10 * 1024 * 1024);
    let mut bytes = Vec::with_capacity(size as usize + 1);
    file.take(size + 1).read_to_end(&mut bytes)?;
    ensure!(bytes.len() as u64 == size);
    Ok(bytes)
}

// Serde structs reject duplicate named fields, but also accept positional arrays.
// Require a map at every object boundary, including nested array elements.
#[derive(Default, Serialize)]
pub(crate) struct Object<T>(pub(crate) T);

impl<'de, T: Deserialize<'de>> Deserialize<'de> for Object<T> {
    fn deserialize<D: Deserializer<'de>>(de: D) -> Result<Self, D::Error> {
        struct MapOnly<T>(PhantomData<T>);
        impl<'de, T: Deserialize<'de>> Visitor<'de> for MapOnly<T> {
            type Value = Object<T>;
            fn expecting(&self, f: &mut std::fmt::Formatter) -> std::fmt::Result {
                f.write_str("an object")
            }
            fn visit_map<A: MapAccess<'de>>(self, map: A) -> Result<Self::Value, A::Error> {
                T::deserialize(MapAccessDeserializer::new(map)).map(Object)
            }
        }
        de.deserialize_map(MapOnly(PhantomData))
    }
}

// Keep keys in ASCII order for display_package.py's compact, newline-terminated
// revision input. Only these fixed keys, live mode and lowercase hashes enter it.
#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct Manifest {
    files: Object<Files>,
    mode: String,
    preferences_sha256: String,
    source_sha256: String,
    version: u8,
    #[serde(skip_serializing)]
    revision: String,
}

#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct Files {
    #[serde(rename = "bindings.json")]
    bindings: String,
    #[serde(rename = "plan.svg")]
    plan: String,
    #[serde(rename = "report.json")]
    report: String,
    #[serde(rename = "roster.json")]
    roster: String,
}

pub fn load(dir: &Path, revision: &str) -> Result<Package> {
    // Parse errors can contain private keys, values and artwork.
    load_checked(dir, revision).map_err(|_| anyhow!("invalid private display package"))
}

fn load_checked(dir: &Path, revision: &str) -> Result<Package> {
    ensure!(dir.canonicalize()? == std::path::absolute(dir)?);
    let info = dir.symlink_metadata()?;
    ensure!(info.is_dir() && private(&info));
    for entry in dir.read_dir()? {
        ensure!(matches!(
            entry?.file_name().to_str(),
            Some("manifest.json" | "bindings.json" | "plan.svg" | "report.json" | "roster.json")
        ));
    }
    let Object(manifest): Object<Manifest> =
        serde_json::from_slice(&read(&dir.join("manifest.json"))?)?;
    ensure!(manifest.version == 1 && manifest.mode == "live" && manifest.revision == revision);
    ensure!(valid_digest(&manifest.preferences_sha256) && valid_digest(&manifest.source_sha256));
    let mut canonical = serde_json::to_vec(&manifest)?;
    canonical.push(b'\n');
    ensure!(digest(&canonical) == revision);

    let checked = |name: &str, hash: &str| -> Result<Vec<u8>> {
        let bytes = read(&dir.join(name))?;
        ensure!(digest(&bytes) == hash);
        Ok(bytes)
    };
    let files = manifest.files.0;
    let plan = checked("plan.svg", &files.plan)?;
    validate_svg(std::str::from_utf8(&plan)?)?;
    let roster = checked("roster.json", &files.roster)?;
    let Object(data): Object<Roster> = serde_json::from_slice(&roster)?;
    let Object(report) = serde_json::from_slice(&checked("report.json", &files.report)?)?;
    let ids = data.validate(report)?;
    let entries: Vec<Object<Binding>> =
        serde_json::from_slice(&checked("bindings.json", &files.bindings)?)?;
    let mut missing: HashSet<_> = ids.iter().map(String::as_str).collect();
    ensure!(missing.len() == ids.len());
    let mut bindings = HashMap::with_capacity(ids.len());
    for Object(entry) in entries {
        let hash = entry.registry_sha256;
        ensure!(entry.verified && !entry.audio && valid_digest(&hash));
        ensure!(
            entry.id.strip_prefix('d') == Some(&hash[..12]) && missing.remove(entry.id.as_str())
        );
        bindings.insert(hash, entry.id);
    }
    ensure!(missing.is_empty());
    Ok(Package {
        roster,
        plan,
        ids,
        bindings,
    })
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Binding {
    id: String,
    registry_sha256: String,
    verified: bool,
    audio: bool,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Report {
    ambiguous: Vec<String>,
    unplaced: Vec<String>,
    unverified: Vec<String>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Roster {
    version: u8,
    rooms: Vec<Object<Room>>,
    devices: Vec<Object<Light>>,
    plan: Object<Plan>,
}

// Omitted icons are valid; explicit nulls are not.
fn icon<'de, D: Deserializer<'de>>(de: D) -> Result<Option<String>, D::Error> {
    String::deserialize(de).map(Some)
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Room {
    id: String,
    name: String,
    #[serde(default, deserialize_with = "icon")]
    icon: Option<String>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Light {
    id: String,
    name: String,
    room: String,
    audio: bool,
    #[serde(default, deserialize_with = "icon")]
    icon: Option<String>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Plan {
    pins: Vec<Object<Pin>>,
    #[serde(default)]
    layers: Object<Layers>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Pin {
    id: String,
    x: f64,
    y: f64,
}

#[derive(Default, Deserialize)]
#[serde(deny_unknown_fields)]
struct Layers {
    regions: Areas,
    spill: Areas,
}

#[derive(Default)]
struct Areas(HashSet<String>);

// Layer keys are dynamic room IDs. Validate a room at a time and reject repeats
// rather than deserializing to a map that silently keeps the last polygon list.
impl<'de> Deserialize<'de> for Areas {
    fn deserialize<D: Deserializer<'de>>(de: D) -> Result<Self, D::Error> {
        struct Rooms;
        impl<'de> Visitor<'de> for Rooms {
            type Value = Areas;
            fn expecting(&self, f: &mut std::fmt::Formatter) -> std::fmt::Result {
                f.write_str("room polygons")
            }
            fn visit_map<A: MapAccess<'de>>(self, mut map: A) -> Result<Areas, A::Error> {
                let mut rooms = HashSet::new();
                while let Some((room, parts)) = map.next_entry::<String, Vec<Vec<[f64; 2]>>>()? {
                    if !rooms.insert(room)
                        || !(1..=32).contains(&parts.len())
                        || !parts.iter().all(|polygon| {
                            (3..=256).contains(&polygon.len())
                                && polygon.iter().all(|&[x, y]| normalized(x, y))
                        })
                    {
                        return Err(A::Error::custom("invalid drawing layer"));
                    }
                }
                Ok(Areas(rooms))
            }
        }
        de.deserialize_map(Rooms)
    }
}

fn normalized(x: f64, y: f64) -> bool {
    (0.0..=1.0).contains(&x) && (0.0..=1.0).contains(&y)
}

pub(crate) fn label(name: &str) -> bool {
    // Debug escaping marks non-printing Unicode, plus these three printable delimiters.
    !name.trim().is_empty()
        && name.chars().count() <= 256
        && name
            .split(['\'', '"', '\\'])
            .all(|s| s.escape_debug().eq(s.chars()))
}

impl Roster {
    fn validate(self, report: Report) -> Result<Vec<String>> {
        ensure!(self.version == 1 && !self.rooms.is_empty() && !self.devices.is_empty());
        let mut rooms = HashSet::new();
        for Object(room) in self.rooms {
            ensure!(
                label(&room.name)
                    && matches!(
                        room.icon.as_deref(),
                        None | Some("bed" | "dining" | "sofa" | "desk" | "diya" | "room")
                    )
            );
            ensure!(
                (1..=64).contains(&room.id.len())
                    && room
                        .id
                        .bytes()
                        .all(|b| b.is_ascii_alphanumeric() || b == b'-' || b == b'_')
            );
            ensure!(rooms.insert(room.id));
        }
        let plan = self.plan.0;
        let layers = plan.layers.0;
        ensure!(layers.regions.0.is_subset(&rooms) && layers.spill.0.is_subset(&layers.regions.0));

        // Pins must be a subsequence of display order. Signed zero is a single position.
        let mut pins = plan.pins.into_iter().peekable();
        let mut positions = HashSet::new();
        let mut absent = HashSet::new();
        for Object(light) in &self.devices {
            ensure!(!light.audio && rooms.contains(&light.room) && label(&light.name));
            ensure!(matches!(
                light.icon.as_deref(),
                None | Some("floorLamp" | "bedside" | "ceiling" | "wall" | "panelLight" | "bulb")
            ));
            if let Some(Object(pin)) = pins.next_if(|Object(p)| p.id == light.id) {
                ensure!(
                    normalized(pin.x, pin.y)
                        && positions.insert((pin.x.abs().to_bits(), pin.y.abs().to_bits()))
                );
            } else {
                absent.insert(light.id.as_str());
            }
        }
        ensure!(pins.next().is_none() && report.unverified.is_empty());
        for id in report.unplaced.iter().chain(&report.ambiguous) {
            ensure!(absent.remove(id.as_str()));
        }
        ensure!(absent.is_empty());
        Ok(self
            .devices
            .into_iter()
            .map(|Object(light)| light.id)
            .collect())
    }
}

const SVG: &str = "http://www.w3.org/2000/svg";
const TAGS: &[&str] = &[
    "svg",
    "title",
    "desc",
    "defs",
    "g",
    "linearGradient",
    "radialGradient",
    "stop",
    "pattern",
    "clipPath",
    "filter",
    "feDropShadow",
    "path",
    "rect",
    "line",
    "polyline",
    "polygon",
    "circle",
    "ellipse",
    "text",
    "use",
];
const ATTRIBUTES: &[&str] = &[
    "id",
    "class",
    "role",
    "aria-hidden",
    "aria-label",
    "viewBox",
    "width",
    "height",
    "x",
    "x1",
    "x2",
    "y",
    "y1",
    "y2",
    "cx",
    "cy",
    "r",
    "rx",
    "ry",
    "dx",
    "dy",
    "transform",
    "d",
    "points",
    "opacity",
    "display",
    "offset",
    "patternUnits",
    "gradientUnits",
    "gradientTransform",
    "stdDeviation",
    "stop-opacity",
    "flood-opacity",
    "stroke-opacity",
    "stroke-width",
    "stroke-linecap",
    "stroke-linejoin",
    "stroke-dasharray",
    "fill-opacity",
    "fill-rule",
    "text-anchor",
    "font-size",
    "font-family",
    "font-weight",
    "preserveAspectRatio",
];

fn fragment(value: &str) -> bool {
    value.strip_prefix('#').is_some_and(|id| {
        !id.is_empty()
            && id
                .chars()
                .all(|c| c.is_alphanumeric() || matches!(c, '-' | '_'))
    })
}

fn color(value: &str) -> bool {
    value
        .strip_prefix('#')
        .is_some_and(|s| (3..=8).contains(&s.len()) && s.bytes().all(|c| c.is_ascii_hexdigit()))
}

fn variable(value: &str) -> bool {
    value
        .strip_prefix("--")
        .is_some_and(|s| !s.is_empty() && s.bytes().all(|c| c.is_ascii_lowercase() || c == b'-'))
}

fn attribute(tag: &str, name: &str, value: &str) -> bool {
    match name {
        "href" => tag == "use" && fragment(value),
        "style" => value.trim_end_matches([' ', ';']).split(';').all(|item| {
            item.split_once(':')
                .is_some_and(|(k, v)| variable(k.trim()) && color(v.trim()))
        }),
        "fill" | "stroke" | "filter" | "clip-path" | "color" | "stop-color" | "flood-color" => {
            color(value)
                || (!value.is_empty() && value.bytes().all(|b| b.is_ascii_alphabetic()))
                || value.strip_suffix(')').is_some_and(|s| {
                    s.strip_prefix("url(").is_some_and(fragment)
                        || s.strip_prefix("var(").is_some_and(variable)
                })
        }
        _ => {
            ATTRIBUTES.contains(&name)
                || name.strip_prefix("data-").is_some_and(|key| {
                    !key.is_empty()
                        && key
                            .bytes()
                            .all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || b == b'-')
                })
        }
    }
}

fn validate_svg(text: &str) -> Result<()> {
    ensure!(!text.contains('\0') && !text.contains("<!") && !text.contains("<?"));
    let doc = roxmltree::Document::parse(text)?;
    let root = doc.root_element();
    ensure!(root.has_tag_name((SVG, "svg")));
    let mut coords = root
        .attribute("viewBox")
        .context("missing viewBox")?
        .split(|c: char| c == ',' || c.is_whitespace())
        .filter(|s| !s.is_empty());
    for index in 0..4 {
        let n: f64 = coords.next().context("short viewBox")?.parse()?;
        ensure!(n.is_finite() && (index < 2 || n > 0.0));
    }
    ensure!(coords.next().is_none());
    for node in doc.descendants().filter(|n| n.is_element()) {
        let tag = node.tag_name();
        ensure!(tag.namespace() == Some(SVG) && TAGS.contains(&tag.name()));
        for attr in node.attributes() {
            ensure!(attr.namespace().is_none() && attribute(tag.name(), attr.name(), attr.value()));
        }
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;
    use std::fs;
    use std::io::Write;
    use std::os::unix::fs::{PermissionsExt, symlink};

    #[test]
    fn only_local_paint_and_references() {
        let plan = |body: &str| {
            validate_svg(&format!(
                r#"<svg xmlns="{SVG}" viewBox="0 0 800 500">{body}</svg>"#
            ))
        };
        plan(r##"<g style="--trim:#aac"><rect fill="url(#oak)" stroke="var(--trim)"/><use href="#oak"/></g>"##).unwrap();
        for body in [
            r#"<rect onclick="run()"/>"#,
            r#"<rect fill="url(&#x68;ttps://example.org/x)"/>"#,
            r#"<g style="--trim:#abc;fill:url(//example.org/x)"/>"#,
            r##"<g xml:base="https://example.org"><use href="#oak"/></g>"##,
            r#"<use href="data:text/html,abc"/>"#,
            r#"<path xmlns="urn:foreign"/>"#,
            "<script/>",
            "<?xml-stylesheet href='remote'?>",
        ] {
            assert!(plan(body).is_err());
        }
    }

    const ROSTER: &str = r#"{"version":1,"rooms":[{"id":"r","name":"Gallery"}],
        "devices":[{"id":"daaaaaaaaaaaa","room":"r","name":"Arc","audio":false}],
        "plan":{"pins":[{"id":"daaaaaaaaaaaa","x":0.2400,"y":0.31}],
        "layers":{"regions":{"r":[[[0,0],[1,1],[0,1]]]},"spill":{}}}}"#;

    fn seal(dir: &Path, roster: &str, audio: bool, hash: &str) -> Result<String> {
        let save = |name: &str, data: &str| {
            fs::File::options()
                .write(true)
                .create(true)
                .truncate(true)
                .mode(0o600)
                .open(dir.join(name))?
                .write_all(data.as_bytes())
        };
        let mut manifest = json!({"version":1,"mode":"live","source_sha256":"0".repeat(64),
            "preferences_sha256":"1".repeat(64),"files":{}});
        let binding =
            json!([{"id":"daaaaaaaaaaaa","audio":audio,"registry_sha256":hash,"verified":true}])
                .to_string();
        for (name, data) in [
            (
                "plan.svg",
                r#"<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 800 500"/>"#,
            ),
            ("roster.json", roster),
            ("bindings.json", &binding),
            (
                "report.json",
                r#"{"ambiguous":[],"unplaced":[],"unverified":[]}"#,
            ),
        ] {
            save(name, data)?;
            manifest["files"][name] = json!(digest(data.as_bytes()));
        }
        let revision = digest(format!("{manifest}\n").as_bytes());
        manifest["revision"] = json!(revision);
        save("manifest.json", &manifest.to_string())?;
        Ok(revision)
    }

    #[test]
    fn checks_more_than_the_seal() -> Result<()> {
        let tmp = tempfile::tempdir()?;
        let dir = tmp.path().canonicalize()?;
        fs::set_permissions(&dir, fs::Permissions::from_mode(0o700))?;
        let hash = "a".repeat(64);
        let revision = seal(&dir, ROSTER, false, &hash)?;
        let package = load(&dir, &revision)?;
        assert_eq!(package.roster, ROSTER.as_bytes());
        assert_eq!(package.bindings[&hash], package.ids[0]);
        assert!(load(&dir, &"0".repeat(64)).is_err());
        for bad in [
            ROSTER.replace(r#""x":0.2400"#, r#""x":2,"\u0078":0.2400"#),
            ROSTER.replace(r#""regions":{"#, r#""regions":{"r":[[[0,0],[1,1],[0,1]]],"#),
            ROSTER.replace("[0,1]", "[0,1.1]"),
            ROSTER.replace(r#"{"id":"r","name":"Gallery"}"#, r#"["r","Gallery"]"#),
            ROSTER.replace(r#""y":0.31"#, r#""y":true"#),
            // Removing the only pin without updating the unplaced report.
            ROSTER.replace(r#"{"id":"daaaaaaaaaaaa","x":0.2400,"y":0.31}"#, ""),
        ] {
            assert!(load(&dir, &seal(&dir, &bad, false, &hash)?).is_err());
        }
        assert!(
            load(
                &dir,
                &seal(&dir, &ROSTER.replace("false", "true"), true, &hash)?
            )
            .is_err()
        );
        assert!(load(&dir, &seal(&dir, ROSTER, false, &"b".repeat(64))?).is_err());
        Ok(())
    }

    #[test]
    fn refuses_public_or_linked_private_files() -> Result<()> {
        let tmp = tempfile::tempdir()?;
        let root = tmp.path().canonicalize()?;
        let dir = root.join("package");
        fs::create_dir(&dir)?;
        fs::set_permissions(&dir, fs::Permissions::from_mode(0o700))?;
        let revision = seal(&dir, ROSTER, false, &"a".repeat(64))?;
        let path = dir.join("bindings.json");
        fs::set_permissions(&path, fs::Permissions::from_mode(0o640))?;
        assert!(load(&dir, &revision).is_err());
        fs::set_permissions(&path, fs::Permissions::from_mode(0o600))?;
        let copy = root.join("copy");
        fs::hard_link(&path, &copy)?;
        assert!(load(&dir, &revision).is_err());
        fs::remove_file(&path)?;
        symlink(copy, path)?;
        assert!(load(&dir, &revision).is_err());
        Ok(())
    }
}
