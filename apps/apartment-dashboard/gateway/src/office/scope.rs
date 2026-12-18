//! Project a verified lights package onto one explicitly selected room.
use std::{
    collections::{HashMap, HashSet},
    fs::File,
    io::Read,
    os::unix::fs::{MetadataExt, OpenOptionsExt},
    path::Path,
};

use anyhow::{Context, Result, anyhow, ensure};
use serde::{Deserialize, Deserializer};
use serde_json::{Value, json};
use sha2::{Digest, Sha256};

use crate::package::{self, Object, Package};

pub(super) struct Scope {
    pub roster: Value,
    pub plan: Vec<u8>,
    pub policy: String,
    pub targets: Vec<Target>,
}

#[derive(Clone)]
pub(super) struct Target {
    pub id: String,
    pub registry_sha256: String,
    pub audio: bool,
    pub area: String,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Config {
    room: String,
    area: String,
    #[serde(default, deserialize_with = "speaker")]
    speaker: Option<Speaker>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Speaker {
    registry_sha256: String,
    name: String,
}

// Omission is valid; null and positional arrays are not.
fn speaker<'de, D: Deserializer<'de>>(de: D) -> Result<Option<Speaker>, D::Error> {
    Object::<Speaker>::deserialize(de).map(|Object(value)| Some(value))
}

fn read_config(path: &Path) -> Result<Vec<u8>> {
    let file = File::options()
        .read(true)
        .custom_flags(libc::O_NOFOLLOW | libc::O_NONBLOCK | libc::O_NOCTTY)
        .open(path)?;
    let meta = file.metadata()?;
    // SAFETY: geteuid takes no arguments and has no preconditions.
    let owner = unsafe { libc::geteuid() };
    ensure!(
        meta.is_file()
            && meta.uid() == owner
            && meta.nlink() == 1
            && matches!(meta.mode() & 0o7777, 0o400 | 0o600)
            && (1..=4096).contains(&meta.len())
    );
    let mut bytes = Vec::with_capacity(meta.len() as usize + 1);
    ensure!(file.take(meta.len() + 1).read_to_end(&mut bytes)? as u64 == meta.len());
    Ok(bytes)
}

pub(super) fn load(revision: &str) -> Result<Scope> {
    let package = package::load(Path::new("/package"), revision)?;
    read_config(Path::new("/run/private/office.json"))
        .and_then(|bytes| project(package, revision, &bytes))
        .map_err(|_| anyhow!("invalid private Office scope"))
}

fn project(package: Package, revision: &str, bytes: &[u8]) -> Result<Scope> {
    let Object(config): Object<Config> = serde_json::from_slice(bytes)?;
    ensure!(
        (1..=128).contains(&config.area.len())
            && config
                .area
                .bytes()
                .all(|b| b.is_ascii_alphanumeric() || b == b'-' || b == b'_')
    );
    let mut roster: Value = serde_json::from_slice(&package.roster)?;
    let rooms = roster["rooms"].as_array_mut().context("rooms")?;
    rooms.retain(|room| room["id"] == config.room);
    ensure!(rooms.len() == 1);
    let devices = roster["devices"].as_array_mut().context("devices")?;
    devices.retain(|device| device["room"] == config.room);
    ensure!(!devices.is_empty());

    // Preserve reviewed device order, including lights with no pin. Bind by ID, not position.
    let mut hashes: HashMap<_, _> = package
        .bindings
        .into_iter()
        .map(|(digest, id)| (id, digest))
        .collect();
    let mut targets = Vec::with_capacity(devices.len() + usize::from(config.speaker.is_some()));
    for device in devices.iter() {
        let key = device["id"].as_str().context("display key")?;
        let (id, registry_sha256) = hashes.remove_entry(key).context("binding")?;
        targets.push(Target {
            id,
            registry_sha256,
            audio: false,
            area: config.area.clone(),
        });
    }
    if let Some(speaker) = config.speaker {
        ensure!(package::label(&speaker.name) && package::valid_digest(&speaker.registry_sha256));
        let id = format!("d{}", &speaker.registry_sha256[..12]);
        ensure!(!package.ids.contains(&id));
        devices.push(json!({"id": id, "room": config.room, "name": speaker.name,
            "audio": true, "icon": "speaker"}));
        targets.push(Target {
            id,
            registry_sha256: speaker.registry_sha256,
            audio: true,
            area: config.area,
        });
    }
    let ids: HashSet<_> = targets.iter().map(|target| target.id.as_str()).collect();
    let plan = &mut roster["plan"];
    plan["pins"]
        .as_array_mut()
        .context("pins")?
        .retain(|pin| pin["id"].as_str().is_some_and(|id| ids.contains(id)));
    if let Some(layers) = plan.get_mut("layers") {
        for name in ["regions", "spill"] {
            layers[name]
                .as_object_mut()
                .context("room layer")?
                .retain(|id, _| id == &config.room);
        }
    }
    // The verified revision is fixed-width. Even a policy-only change invalidates pairing.
    let policy = Sha256::new()
        .chain_update(b"apartment-gateway:office:v1\0")
        .chain_update(revision)
        .chain_update(bytes)
        .finalize();
    Ok(Scope {
        roster,
        plan: package.plan,
        policy: crate::hex(&policy),
        targets,
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::{fs, os::unix::fs::PermissionsExt};

    fn package() -> Package {
        let triangle = json!([[[0, 0], [0, 1], [1, 1]]]);
        let layers = json!({"a": triangle, "b": triangle});
        let roster = json!({
            "version": 1,
            "rooms": [{"id":"a","name":"Gallery"},{"id":"b","name":"Deck"}],
            "devices": [
                {"id":"daaaaaaaaaaaa","room":"a","name":"Arc","audio":false},
                {"id":"dbbbbbbbbbbbb","room":"b","name":"Arc","audio":false},
                {"id":"dcccccccccccc","room":"a","name":"Disc","audio":false}
            ],
            "plan": {"pins": [{"id":"daaaaaaaaaaaa","x":0.2,"y":0.3},
                             {"id":"dbbbbbbbbbbbb","x":0.7,"y":0.8}],
                     "layers":{"regions":layers,"spill":layers}}
        });
        let mut package = Package {
            roster: roster.to_string().into_bytes(),
            plan: b"<svg/>".to_vec(),
            ids: Vec::new(),
            bindings: HashMap::new(),
        };
        for hex in ["a", "b", "c"] {
            let id = format!("d{}", hex.repeat(12));
            package.ids.push(id.clone());
            package.bindings.insert(hex.repeat(64), id);
        }
        package
    }

    #[test]
    fn restricts_metadata_and_targets_but_keeps_list_only_lights() -> Result<()> {
        let config = json!({"room":"a","area":"floor_2",
            "speaker":{"registry_sha256":"e".repeat(64),"name":"Radio"}});
        let scope = project(package(), &"1".repeat(64), config.to_string().as_bytes())?;
        assert_eq!(scope.plan, b"<svg/>");
        assert_eq!(scope.roster["rooms"], json!([{"id":"a","name":"Gallery"}]));
        assert_eq!(scope.roster["devices"].as_array().unwrap().len(), 3);
        assert_eq!(scope.roster["devices"][2]["audio"], true);
        assert_eq!(scope.roster["devices"][2]["name"], "Radio");
        assert_eq!(scope.targets.len(), 3);
        for (i, hex) in ["a", "c", "e"].into_iter().enumerate() {
            let target = &scope.targets[i];
            assert_eq!(target.registry_sha256, hex.repeat(64));
            assert_eq!(target.id, scope.roster["devices"][i]["id"]);
            assert_eq!(target.area, "floor_2");
            assert_eq!(target.audio, i == 2);
        }
        assert_eq!(
            scope.roster["plan"]["pins"],
            json!([{"id":"daaaaaaaaaaaa","x":0.2,"y":0.3}])
        );
        for layer in ["regions", "spill"] {
            assert_eq!(
                scope.roster["plan"]["layers"][layer],
                json!({"a":[[[0,0],[0,1],[1,1]]]})
            );
        }
        Ok(())
    }

    #[test]
    fn refuses_ambiguous_or_unreviewed_scope() {
        for invalid in [
            r#"["a","floor_2"]"#,
            r#"{"room":"a","area":"floor_2","room":"b"}"#,
            r#"{"room":"Gallery","area":"floor_2"}"#,
            r#"{"room":"a"}"#,
            r#"{"room":"a","area":" "}"#,
            r#"{"room":"a","area":"floor_2","devices":[]}"#,
            r#"{"room":"a","area":"floor_2","speaker":null}"#,
            r#"{"room":"a","area":"floor_2","speaker":{"name":"Radio"}}"#,
        ] {
            assert!(project(package(), &"1".repeat(64), invalid.as_bytes()).is_err());
        }
        for hash in [
            "b".repeat(64),
            "b".repeat(12) + &"a".repeat(52),
            "Z".repeat(64),
        ] {
            let config = json!({"room":"a","area":"floor_2",
                "speaker":{"registry_sha256":hash,"name":"Radio"}});
            assert!(project(package(), &"1".repeat(64), config.to_string().as_bytes()).is_err());
        }
    }

    #[test]
    fn pairing_depends_on_revision_and_exact_private_bytes() -> Result<()> {
        let config = br#"{"room":"a","area":"floor_2"}"#;
        let policy = project(package(), &"1".repeat(64), config)?.policy;
        assert_ne!(policy, project(package(), &"2".repeat(64), config)?.policy);
        let mut changed = config.to_vec();
        changed.push(b'\n');
        assert_ne!(
            policy,
            project(package(), &"1".repeat(64), &changed)?.policy
        );
        Ok(())
    }

    #[test]
    fn requires_private_single_link_config() -> Result<()> {
        let temp = tempfile::tempdir()?;
        let path = temp.path().join("policy");
        let alias = temp.path().join("link");
        fs::write(&path, b"{}")?;
        fs::set_permissions(&path, fs::Permissions::from_mode(0o644))?;
        assert!(read_config(&path).is_err());
        fs::set_permissions(&path, fs::Permissions::from_mode(0o400))?;
        assert_eq!(read_config(&path)?, b"{}");
        std::os::unix::fs::symlink(&path, &alias)?;
        assert!(read_config(&alias).is_err());
        fs::remove_file(&alias)?;
        fs::hard_link(&path, &alias)?;
        assert!(read_config(&path).is_err());
        Ok(())
    }
}
