//! One read-only HA subscription. Only display IDs and projected light values leave this module.
use std::{
    collections::{HashMap, HashSet},
    fs::File,
    io::Read,
    os::unix::fs::{MetadataExt, OpenOptionsExt},
    path::Path,
    time::Duration,
};

use anyhow::{Context, Result, bail, ensure};
use futures_util::{SinkExt, StreamExt};
use serde::{Deserialize, Serialize, de::DeserializeOwned};
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use tokio::{
    io::{AsyncRead, AsyncWrite},
    net::UnixStream,
    sync::watch::Sender,
    time::{Instant, sleep, sleep_until, timeout},
};
use tokio_tungstenite::{
    WebSocketStream, client_async_with_config,
    tungstenite::{Message, protocol::WebSocketConfig},
};

const TOKEN: &str = "/run/private/token";
const REPLY_TIMEOUT: Duration = Duration::from_secs(15);
const PING_INTERVAL: Duration = Duration::from_secs(10);
const PING_TIMEOUT: Duration = Duration::from_secs(5);
const SUBSCRIPTION: u8 = 3;

fn read_token(path: &Path) -> Result<String> {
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
            && (1..=4097).contains(&meta.len()),
        "invalid token file"
    );
    let mut token = String::with_capacity(meta.len() as usize + 1);
    ensure!(
        file.take(4098).read_to_string(&mut token)? as u64 == meta.len(),
        "token changed"
    );
    if token.ends_with('\n') {
        token.pop();
    }
    ensure!(
        (1..=4096).contains(&token.len())
            && token
                .bytes()
                .all(|c| c.is_ascii_alphanumeric() || b"_.-".contains(&c)),
        "invalid token"
    );
    Ok(token)
}

pub fn validate_token() -> Result<()> {
    read_token(Path::new(TOKEN)).map(drop)
}

pub(crate) struct Connection<S> {
    socket: WebSocketStream<S>,
    deadline: Instant,
    pending: Option<[u8; 8]>,
}

#[derive(Deserialize)]
struct Reply<T> {
    #[serde(rename = "type")]
    kind: String,
    id: u8,
    success: bool,
    result: Option<T>,
}

impl<S: AsyncRead + AsyncWrite + Unpin> Connection<S> {
    pub(crate) async fn open(stream: impl Future<Output = std::io::Result<S>>) -> Result<Self> {
        let token = tokio::task::spawn_blocking(|| read_token(Path::new(TOKEN))).await??;
        let mut connection = timeout(Duration::from_secs(3), async {
            Self::handshake(stream.await?).await
        })
        .await??;
        connection.expect_auth("auth_required").await?;
        let auth = json!({"type": "auth", "access_token": token}).to_string();
        drop(token);
        connection.send(Message::text(auth)).await?;
        connection.expect_auth("auth_ok").await?;
        Ok(connection)
    }

    async fn handshake(stream: S) -> Result<Self> {
        let config = WebSocketConfig::default()
            .max_message_size(Some(4 << 20))
            .max_frame_size(Some(4 << 20));
        // Only the request target and Host: the caller has already fixed the transport.
        let (socket, _) =
            client_async_with_config("ws://127.0.0.1:8123/api/websocket", stream, Some(config))
                .await?;
        Ok(Self {
            socket,
            deadline: Instant::now() + PING_INTERVAL,
            pending: None,
        })
    }

    pub(crate) async fn send(&mut self, message: Message) -> Result<()> {
        timeout(PING_TIMEOUT, self.socket.send(message)).await??;
        Ok(())
    }

    pub(crate) async fn receive<T: DeserializeOwned>(&mut self) -> Result<T> {
        loop {
            // Only the matching pong proves liveness, even on a busy subscription.
            let frame = tokio::select! {
                biased;
                _ = sleep_until(self.deadline) => {
                    ensure!(self.pending.is_none(), "missing pong");
                    let nonce = getrandom::u64().ok().context("ping nonce")?.to_be_bytes();
                    self.send(Message::Ping(nonce.to_vec().into())).await?;
                    self.pending = Some(nonce);
                    self.deadline = Instant::now() + PING_TIMEOUT;
                    continue;
                }
                frame = self.socket.next() => frame.context("feed closed")??,
            };
            match frame {
                Message::Text(_) | Message::Binary(_) => {
                    return Ok(serde_json::from_slice(&frame.into_data())?);
                }
                Message::Pong(data) if self.pending.is_some_and(|nonce| data[..] == nonce) => {
                    self.pending = None;
                    self.deadline = Instant::now() + PING_INTERVAL;
                }
                Message::Ping(_) | Message::Pong(_) => (), // tungstenite handles incoming pings
                _ => bail!("feed closed"),
            }
        }
    }

    async fn expect_auth(&mut self, kind: &str) -> Result<()> {
        let reply: Value = timeout(REPLY_TIMEOUT, self.receive()).await??;
        ensure!(
            reply["type"] == kind && reply["id"].is_null(),
            "authentication failed"
        );
        Ok(())
    }

    pub(crate) async fn request<T: DeserializeOwned>(
        &mut self,
        request: Value,
    ) -> Result<Option<T>> {
        self.send(Message::text(request.to_string())).await?;
        let reply: Reply<T> = timeout(REPLY_TIMEOUT, self.receive()).await??;
        ensure!(
            reply.kind == "result" && request["id"] == reply.id && reply.success,
            "request failed"
        );
        Ok(reply.result)
    }

    async fn subscribe(
        &mut self,
        ids: &[String],
        bindings: &HashMap<String, String>,
    ) -> Result<HashMap<String, usize>> {
        let devices = self
            .request(json!({"id": 1, "type": "config/device_registry/list"}))
            .await?
            .context("missing devices")?;
        let entities = self
            .request(json!({"id": 2, "type": "config/entity_registry/list"}))
            .await?
            .context("missing entities")?;
        let targets = resolve(ids, bindings, devices, entities)?;
        let names: Vec<_> = targets.iter().map(|(name, _)| name).collect();
        self.request::<()>(
            json!({"id": SUBSCRIPTION, "type": "subscribe_entities", "entity_ids": names}),
        )
        .await?;
        Ok(targets.into_iter().collect())
    }
}

#[derive(Deserialize)]
struct Device {
    id: String,
    disabled_by: Option<String>,
}

#[derive(Deserialize)]
struct Entity {
    entity_id: String,
    id: Option<String>,
    device_id: Option<String>,
    hidden_by: Option<String>,
    disabled_by: Option<String>,
}

fn resolve(
    ids: &[String],
    bindings: &HashMap<String, String>,
    devices: Vec<Device>,
    entities: Vec<Entity>,
) -> Result<Vec<(String, usize)>> {
    let disabled: HashSet<_> = devices
        .into_iter()
        .filter(|d| d.disabled_by.is_some())
        .map(|d| d.id)
        .collect();
    let mut names = HashSet::new();
    for entry in &entities {
        ensure!(names.insert(&entry.entity_id), "ambiguous entity");
    }
    let mut seen = HashSet::new();
    let mut targets = Vec::new();
    for entry in entities {
        let name = entry.entity_id;
        if !name.starts_with("light.") || name == "light." {
            continue;
        }
        if entry.hidden_by.is_some()
            || entry.disabled_by.is_some()
            || entry
                .device_id
                .as_ref()
                .is_some_and(|id| disabled.contains(id))
        {
            continue;
        }
        let id = entry
            .id
            .as_deref()
            .filter(|id| !id.is_empty())
            .context("missing registry ID")?;
        let Some(key) = bindings.get(&crate::hex(&Sha256::digest(id))) else {
            continue;
        };
        ensure!(seen.insert(key), "ambiguous binding");
        let index = ids
            .iter()
            .position(|k| k == key)
            .context("missing display ID")?;
        targets.push((name, index));
    }
    // HA interprets an empty list as a request for *all* states.
    ensure!(!targets.is_empty(), "no eligible lights");
    Ok(targets)
}

#[derive(Default)]
struct Light {
    power: Option<Power>,
    brightness: Option<u8>,
    other_mode: bool,
    kelvin: Option<u64>,
    rgb: Option<[u8; 3]>,
}

enum Power {
    Unknown,
    Unavailable,
    Available(Option<bool>),
}

#[derive(PartialEq, Serialize)]
#[serde(tag = "availability", rename_all = "lowercase")]
enum Reading {
    Unknown,
    Unavailable,
    Available {
        on: Option<bool>,
        brightness: Option<u8>,
        #[serde(skip_serializing_if = "Option::is_none")]
        kelvin: Option<u64>,
        #[serde(skip_serializing_if = "Option::is_none")]
        rgb: Option<[u8; 3]>,
    },
}

impl Light {
    fn attribute(&mut self, name: &str, value: &Value) {
        match name {
            "brightness" => {
                self.brightness = value
                    .as_f64()
                    .filter(|v| (0.0..=255.0).contains(v))
                    .map(|v| (100.0 * v / 255.0).round_ties_even() as u8)
            }
            "color_mode" => self.other_mode = !value.is_null() && value != "color_temp",
            "color_temp_kelvin" => self.kelvin = value.as_u64().filter(|v| *v > 0),
            "rgb_color" => self.rgb = <[u8; 3]>::deserialize(value).ok(),
            _ => (),
        }
    }

    fn patch(&mut self, added: Option<&Value>, removed: Option<&Value>) -> Result<()> {
        if let Some(removed) = removed {
            ensure!(removed.is_object(), "invalid subtraction");
            if let Some(attrs) = removed.get("a") {
                for key in attrs.as_array().context("invalid removals")? {
                    self.attribute(key.as_str().context("invalid attribute")?, &Value::Null);
                }
            }
        }
        if let Some(added) = added {
            ensure!(added.is_object(), "invalid addition");
            if let Some(state) = added.get("s") {
                self.power = Some(match state.as_str().context("invalid state")? {
                    "unknown" => Power::Unknown,
                    "unavailable" => Power::Unavailable,
                    "on" => Power::Available(Some(true)),
                    "off" => Power::Available(Some(false)),
                    _ => Power::Available(None),
                });
            }
            if let Some(attrs) = added.get("a") {
                for (key, value) in attrs.as_object().context("invalid attributes")? {
                    self.attribute(key, value);
                }
            }
        }
        ensure!(self.power.is_some(), "missing state");
        Ok(())
    }

    fn reading(&self) -> Reading {
        match self.power {
            None | Some(Power::Unknown) => Reading::Unknown,
            Some(Power::Unavailable) => Reading::Unavailable,
            Some(Power::Available(on)) => {
                let kelvin = self.kelvin.filter(|_| !self.other_mode);
                Reading::Available {
                    on,
                    brightness: self.brightness,
                    kelvin,
                    rgb: self.rgb.filter(|_| kelvin.is_none()),
                }
            }
        }
    }
}

pub(crate) fn light_reading(snapshot: &Value) -> Result<Value> {
    let mut light = Light::default();
    light.patch(Some(snapshot), None)?;
    Ok(serde_json::to_value(light.reading())?)
}

#[derive(Serialize)]
struct Record<'a> {
    id: &'a str,
    #[serde(flatten)]
    reading: Reading,
    #[serde(skip)]
    light: Light,
}

struct Projection<'a> {
    targets: HashMap<String, usize>,
    records: Vec<Record<'a>>,
    initial: bool,
}

impl<'a> Projection<'a> {
    fn new(ids: &'a [String], targets: HashMap<String, usize>) -> Self {
        let records = ids
            .iter()
            .map(|id| Record {
                id,
                reading: Reading::Unknown,
                light: Light::default(),
            })
            .collect();
        Self {
            targets,
            records,
            initial: true,
        }
    }

    fn apply(&mut self, event: &Value) -> Result<bool> {
        ensure!(
            !self.initial || event.get("a").is_some(),
            "missing snapshot"
        );
        ensure!(
            ["a", "c", "r"].iter().any(|&k| event.get(k).is_some()),
            "empty update"
        );
        // A removed name can be reused for another registry identity. Discard the
        // entire subscription before accepting additions, even in this same event.
        if let Some(removed) = event.get("r") {
            for name in removed.as_array().context("invalid removals")? {
                ensure!(
                    !self
                        .targets
                        .contains_key(name.as_str().context("invalid entity")?),
                    "target removed"
                );
            }
        }
        let mut changed = self.initial;
        for kind in ["a", "c"] {
            let Some(updates) = event.get(kind) else {
                continue;
            };
            for (name, update) in updates.as_object().context("invalid update")? {
                let Some(&index) = self.targets.get(name) else {
                    continue;
                };
                let record = &mut self.records[index];
                if kind == "a" {
                    record.light = Light::default();
                    record.light.patch(Some(update), None)?;
                } else {
                    ensure!(
                        record.light.power.is_some() && update.is_object(),
                        "invalid delta"
                    );
                    record.light.patch(update.get("+"), update.get("-"))?;
                }
                let reading = record.light.reading();
                changed |= record.reading != reading;
                record.reading = reading;
            }
        }
        self.initial = false;
        Ok(changed)
    }
}

async fn session(
    ids: &[String],
    bindings: &HashMap<String, String>,
    tx: &Sender<String>,
) -> Result<()> {
    let mut connection = Connection::open(UnixStream::connect("/run/display-ha/ha.sock")).await?;
    let mut projection = Projection::new(ids, connection.subscribe(ids, bindings).await?);
    loop {
        let next = connection.receive::<Value>();
        let message = if projection.initial {
            timeout(REPLY_TIMEOUT, next).await??
        } else {
            next.await?
        };
        ensure!(
            message["type"] == "event" && message["id"] == SUBSCRIPTION,
            "unexpected event"
        );
        if projection.apply(&message["event"])? {
            tx.send_replace(serde_json::to_string(&projection.records)?);
        }
    }
}

pub async fn watch(ids: Vec<String>, bindings: HashMap<String, String>, tx: Sender<String>) {
    let mut delay = 1;
    loop {
        // Do not log transport errors: they can carry credentials or private frames.
        let _ = session(&ids, &bindings, &tx).await;
        if tx.borrow().as_str() != "null" {
            tx.send_replace("null".into());
            delay = 1;
        }
        sleep(Duration::from_secs(delay)).await;
        delay = (2 * delay).min(4);
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::{
        fs,
        os::unix::fs::{PermissionsExt, symlink},
    };

    #[test]
    fn token_requires_one_private_regular_file() -> Result<()> {
        let dir = tempfile::tempdir()?;
        let path = dir.path().join("token");
        let link = dir.path().join("alias");
        fs::write(&path, "fictional\n")?;
        fs::set_permissions(&path, fs::Permissions::from_mode(0o600))?;
        assert_eq!(read_token(&path)?, "fictional");
        symlink(&path, &link)?;
        assert!(read_token(&link).is_err());
        fs::remove_file(&link)?;
        fs::hard_link(&path, &link)?;
        assert!(read_token(&path).is_err());
        fs::remove_file(&link)?;
        fs::set_permissions(&path, fs::Permissions::from_mode(0o640))?;
        assert!(read_token(&path).is_err());
        fs::set_permissions(&path, fs::Permissions::from_mode(0o600))?;
        for token in ["", "two\nlines", "a/b", &"x".repeat(4097)] {
            fs::write(&path, token)?;
            assert!(read_token(&path).is_err());
        }
        Ok(())
    }

    #[test]
    fn only_full_registry_matches_follow_a_rename() -> Result<()> {
        let digest = crate::hex(&Sha256::digest(b"approved"));
        let key = format!("d{}", &digest[..12]);
        let ids = ["missing".into(), key.clone()];
        let bindings = HashMap::from([(digest.clone(), key.clone())]);
        let entities = json!([
            {"entity_id":"light.original","id":"replacement"},
            {"entity_id":"light.new","id":"approved"}
        ]);
        let selected = resolve(
            &ids,
            &bindings,
            vec![],
            serde_json::from_value(entities.clone())?,
        )?;
        assert_eq!(selected, [("light.new".to_owned(), 1)]);

        let mut wrong = digest;
        wrong.replace_range(12..13, if &wrong[12..13] == "0" { "1" } else { "0" });
        assert!(
            resolve(
                &ids,
                &HashMap::from([(wrong, key)]),
                vec![],
                serde_json::from_value(entities)?
            )
            .is_err()
        );
        for entries in [
            json!([]),
            json!([{"id":"approved","entity_id":"media_player.audio"}]),
            json!([{"id":"approved","entity_id":"light.hidden","hidden_by":"user"}]),
            json!([{"id":"approved","entity_id":"light.off","device_id":"disabled"}]),
            json!([{"id":"approved","entity_id":"light.a"},{"id":"approved","entity_id":"light.b"}]),
            json!([{"id":"approved","entity_id":"light.a"},{"id":"replacement","entity_id":"light.a"}]),
        ] {
            let devices = vec![Device {
                id: "disabled".into(),
                disabled_by: Some("user".into()),
            }];
            assert!(resolve(&ids, &bindings, devices, serde_json::from_value(entries)?).is_err());
        }
        Ok(())
    }

    #[test]
    fn deltas_publish_only_visible_changes_in_roster_order() -> Result<()> {
        let ids = ["missing".into(), "lamp".into()];
        let mut state = Projection::new(&ids, HashMap::from([("light.one".into(), 1)]));
        assert!(state.apply(&json!({"a":{
            "light.other":{"s":"on"},
            "light.one":{"s":"on","a":{"brightness":204,"color_temp_kelvin":3000,"rgb_color":[1,2,3]}}
        }}))?);
        assert_eq!(
            json!(state.records),
            json!([
                {"id":"missing","availability":"unknown"},
                {"id":"lamp","availability":"available","on":true,"brightness":80,"kelvin":3000}
            ])
        );
        assert!(!state.apply(
            &json!({"c":{"light.one":{"+":{"a":{"friendly_name":"private","rgb_color":[4,5,6]}}}}})
        )?);
        assert!(state.apply(&json!({"c":{"light.one":{"-":{"a":["color_temp_kelvin"]},"+":{"a":{"brightness":false}}}}}))?);
        assert_eq!(
            json!(state.records[1]),
            json!({"id":"lamp","availability":"available","on":true,"brightness":null,"rgb":[4,5,6]})
        );
        assert!(state.apply(&json!({"c":{"light.one":{"+":{"s":"unavailable"}}}}))?);
        assert_eq!(
            json!(state.records[1]),
            json!({"id":"lamp","availability":"unavailable"})
        );
        assert!(!state.apply(&json!({"r":["light.other"]}))?);
        assert!(
            state
                .apply(&json!({"r":["light.one"],"a":{"light.one":{"s":"off"}}}))
                .is_err()
        );
        Ok(())
    }

    #[test]
    fn reject_invalid_snapshots_and_deltas_without_a_base() {
        let ids = ["lamp".into()];
        for invalid in [
            json!({"c":{}}),
            json!({"a":{"light.one":{"s":null}}}),
            json!({"a":{"light.one":{"s":"on","a":[]}}}),
            json!({"a":{},"c":{"light.one":{"+":{"s":"on"}}}}),
        ] {
            let mut state = Projection::new(&ids, HashMap::from([("light.one".into(), 0)]));
            assert!(state.apply(&invalid).is_err());
        }
    }
}
