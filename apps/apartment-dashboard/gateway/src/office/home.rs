//! Only explicit Office commands use this transport. The normal feed remains read-only.
use std::{
    net::Ipv4Addr,
    time::{Duration, SystemTime, UNIX_EPOCH},
};

use anyhow::{Context, Result, ensure};
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use tokio::{
    net::TcpStream,
    sync::watch::Sender,
    time::{Instant, sleep, timeout, timeout_at},
};
use tokio_tungstenite::tungstenite::Message;

use super::{Snapshot, Weather, scope::Target};
use crate::{feed, hex};

type Home = feed::Connection<TcpStream>;
const STATES: u8 = 7;
const CALL: u8 = 9;

#[derive(Deserialize)]
struct User {
    id: String,
    is_owner: bool,
    is_admin: bool,
}

async fn account(home: &mut Home, id: u8) -> Result<String> {
    let user: User = home
        .request(json!({"id":id,"type":"auth/current_user"}))
        .await?
        .context("missing account")?;
    ensure!(
        !user.id.is_empty() && !user.is_owner && !user.is_admin,
        "invalid Office account"
    );
    Ok(user.id)
}

// These nullable fields are present even on HA's partial, non-admin registry rows.
#[derive(Deserialize)]
struct Device {
    id: String,
    area_id: Value,
    parent_device_id: Option<String>,
    disabled_by: Value,
    hidden_by: Option<String>,
}

#[derive(Clone, Deserialize, PartialEq, Serialize)]
struct Entity {
    id: String,
    entity_id: String,
    platform: String,
    device_id: Value,
    area_id: Value,
    disabled_by: Value,
    hidden_by: Value,
    entity_category: Option<String>,
    unique_id: Option<String>,
}

struct Binding {
    index: usize,
    entity: Entity,
    state: Value,
}

fn only<T>(mut rows: impl Iterator<Item = T>) -> Option<T> {
    let first = rows.next()?;
    rows.next().is_none().then_some(first)
}

fn slug(value: &str) -> bool {
    !value.is_empty()
        && value
            .bytes()
            .all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || b == b'_')
}

fn eligible(entry: &Entity, target: &Target, devices: &[Device]) -> bool {
    let domain = if target.audio {
        "media_player."
    } else {
        "light."
    };
    if !entry.entity_id.strip_prefix(domain).is_some_and(slug)
        || entry.entity_id.len() > 255
        || entry.entity_id == "light.all"
        || !slug(&entry.platform)
        || matches!(entry.platform.as_str(), "group" | "scene" | "template")
        || entry.entity_category.is_some()
        || !entry.disabled_by.is_null()
        || !entry.hidden_by.is_null()
    {
        return false;
    }
    let mut area = &entry.area_id;
    if !entry.device_id.is_null() {
        let enabled = |id: &str| {
            only(devices.iter().filter(|d| d.id == id))
                .filter(|d| !id.is_empty() && d.disabled_by.is_null() && d.hidden_by.is_none())
        };
        let Some(device) = entry.device_id.as_str().and_then(enabled) else {
            return false;
        };
        if area.is_null() {
            area = &device.area_id;
        }
        // A child inherits its parent's area only when neither entity nor child sets it.
        if let Some(id) = &device.parent_device_id {
            let Some(parent) = enabled(id).filter(|p| p.parent_device_id.is_none()) else {
                return false;
            };
            if area.is_null() {
                area = &parent.area_id;
            }
        }
    }
    area == &target.area && !target.area.is_empty()
}

fn resolve(targets: &[Target], entities: &[Entity], devices: &[Device]) -> Vec<Binding> {
    let mut bindings = Vec::new();
    for entry in entities {
        if entry.id.is_empty()
            || !(entry.entity_id.starts_with("light.")
                || entry.entity_id.starts_with("media_player."))
        {
            continue;
        }
        let digest = hex(&Sha256::digest(&entry.id));
        let Some((index, target)) = only(
            targets
                .iter()
                .enumerate()
                .filter(|(_, target)| target.registry_sha256 == digest),
        ) else {
            continue;
        };
        if eligible(entry, target, devices)
            && only(
                entities
                    .iter()
                    .filter(|e| e.id == entry.id || e.entity_id == entry.entity_id),
            )
            .is_some()
        {
            bindings.push(Binding {
                index,
                entity: entry.clone(),
                state: Value::Null,
            });
        }
    }
    bindings
}

fn speaker(detail: &Value, entry: &Entity) -> bool {
    let class = if detail["device_class"].is_null() {
        &detail["original_device_class"]
    } else {
        &detail["device_class"]
    };
    class == "speaker" && Entity::deserialize(detail).is_ok_and(|current| current == *entry)
}

fn context(value: &Value) -> Option<&str> {
    value
        .get("id")
        .unwrap_or(value)
        .as_str()
        .filter(|id| !id.is_empty())
}

fn profile(attrs: &Value) -> Option<Value> {
    if ["entity_id", "entity_ids", "group_members"]
        .iter()
        .any(|key| attrs.get(key).is_some())
        || ["is_hue_group", "is_group", "assumed_state", "restored"]
            .iter()
            .any(|key| attrs.get(key).is_some_and(|flag| flag != false))
    {
        return None;
    }
    let modes = attrs["supported_color_modes"].as_array()?;
    let (mut color, mut white, mut channel) = (false, false, false);
    for (index, mode) in modes.iter().enumerate() {
        if modes[..index].contains(mode) {
            return None;
        }
        match mode.as_str()? {
            "brightness" | "onoff" if modes.len() == 1 => (),
            "color_temp" => white = true,
            "hs" | "xy" | "rgb" | "rgbw" | "rgbww" => color = true,
            "white" => channel = true,
            _ => return None,
        }
    }
    if modes.is_empty() || (channel && !color) {
        return None;
    }
    let (min, max) = if white {
        let min = attrs["min_color_temp_kelvin"].as_u64()?;
        let max = attrs["max_color_temp_kelvin"].as_u64()?;
        if !(1000..=10_000).contains(&min) || !(min..=10_000).contains(&max) {
            return None;
        }
        (min, max)
    } else {
        (0, 0)
    };
    Some(
        json!({"brightness":modes[0] != "onoff", "white":white, "color":color,
                "min":min, "max":max}),
    )
}

fn reading(target: &Target, binding: &Binding, user: &str) -> Option<Value> {
    let state = &binding.state;
    let status = state["s"].as_str()?;
    if status == "unknown" {
        return Some(json!({"id":target.id,"availability":"unknown"}));
    }
    let attrs = &state["a"];
    if status == "unavailable" || !attrs.is_object() {
        return None;
    }
    let changed = state["lc"].as_f64()?;
    let updated = state.get("lu").unwrap_or(&state["lc"]).as_f64()?;
    let context = context(&state["c"])?;
    if changed <= 0.0
        || updated < changed
        || updated
            > SystemTime::now()
                .duration_since(UNIX_EPOCH)
                .ok()?
                .as_secs_f64()
    {
        return None;
    }
    let mut record = if target.audio {
        let playback = matches!(status, "playing" | "paused" | "idle" | "off").then_some(status);
        let volume = attrs["volume_level"]
            .as_f64()
            .filter(|v| (0.0..=1.0).contains(v))
            .map(|v| (100.0 * v).round_ties_even() as u8);
        json!({"availability":"available", "playback":playback, "volume":volume,
               "muted":attrs["is_volume_muted"].as_bool()})
    } else {
        if !matches!(status, "on" | "off") {
            return None;
        }
        let mut light = feed::light_reading(state).ok()?;
        light["profile"] = profile(attrs)?;
        light
    };
    record["id"] = json!(target.id);
    // lc/lu are change times, not a sample age. An idle light can be unchanged for days.
    let proof = (user, &binding.entity, context, changed, updated, &record);
    record["revision"] = json!(hex(&Sha256::digest(serde_json::to_vec(&proof).ok()?)));
    Some(record)
}

// Retain only the fields used above, never media titles, artwork, or private labels.
fn observed(field: &str) -> bool {
    matches!(
        field,
        "brightness"
            | "color_mode"
            | "color_temp_kelvin"
            | "rgb_color"
            | "supported_color_modes"
            | "min_color_temp_kelvin"
            | "max_color_temp_kelvin"
            | "entity_id"
            | "entity_ids"
            | "group_members"
            | "is_hue_group"
            | "is_group"
            | "assumed_state"
            | "restored"
            | "volume_level"
            | "is_volume_muted"
    )
}

fn patch(state: &mut Value, delta: &mut Value) -> Result<()> {
    ensure!(state["a"].is_object(), "missing initial attributes");
    if let Some(removed) = delta["-"].get("a") {
        let attrs = state["a"].as_object_mut().context("invalid attributes")?;
        for key in removed.as_array().context("invalid removals")? {
            attrs.remove(key.as_str().context("invalid attribute")?);
        }
    }
    let added = delta
        .get_mut("+")
        .and_then(Value::as_object_mut)
        .context("invalid delta")?;
    if let Some(attrs) = added.get_mut("a") {
        for (key, value) in attrs.as_object_mut().context("invalid addition")? {
            if observed(key) {
                state["a"][key.as_str()] = value.take();
            }
        }
    }
    // HA sends lc instead of lu when the power changes, and may send just context fields.
    if added.contains_key("lc") {
        state.as_object_mut().context("invalid state")?.remove("lu");
    }
    for key in ["s", "lc", "lu", "c"] {
        if let Some(value) = added.remove(key) {
            if key == "c" && value.is_object() && value.get("id").is_none() {
                continue;
            }
            state[key] = value;
        }
    }
    Ok(())
}

// The watch may observe one visible Met source. It is never a command binding.
fn met_source(entities: &[Entity]) -> Option<&str> {
    let entry = only(entities.iter().filter(|e| {
        e.platform == "met"
            && e.entity_id.starts_with("weather.")
            && e.disabled_by.is_null()
            && e.hidden_by.is_null()
    }))?;
    let name = entry.entity_id.as_str();
    only(entities.iter().filter(|e| e.entity_id == name))?;
    (name.len() <= 255 && slug(name.strip_prefix("weather.")?)).then_some(name)
}

#[derive(Default)]
struct Met {
    condition: Option<&'static str>,
    temperature: Option<f64>,
    unit: Option<&'static str>,
}

impl Met {
    fn update(&mut self, full: bool, value: &Value) {
        if full {
            *self = Self::default();
        } else if let Some(removed) = value["-"].get("a") {
            let Some(keys) = removed.as_array() else {
                *self = Self::default();
                return;
            };
            for key in keys {
                match key.as_str() {
                    Some("temperature") => self.temperature = None,
                    Some("temperature_unit") => self.unit = None,
                    _ => (),
                }
            }
            if value.get("+").is_none() {
                return;
            }
        }
        let added = if full { value } else { &value["+"] };
        if !added.is_object() || added.get("a").is_some_and(|attrs| !attrs.is_object()) {
            *self = Self::default();
            return;
        }
        if let Some(state) = added.get("s") {
            self.condition = state.as_str().and_then(|s| {
                Some(match s {
                    "clear-night" => "Clear",
                    "cloudy" => "Cloudy",
                    "exceptional" => "Exceptional",
                    "fog" => "Fog",
                    "hail" => "Hail",
                    "lightning" => "Lightning",
                    "lightning-rainy" => "Thunderstorms",
                    "partlycloudy" => "Partly cloudy",
                    "pouring" => "Heavy rain",
                    "rainy" => "Rain",
                    "snowy" => "Snow",
                    "snowy-rainy" => "Sleet",
                    "sunny" => "Sunny",
                    "windy" => "Windy",
                    "windy-variant" => "Windy and cloudy",
                    _ => return None,
                })
            });
        }
        if let Some(attrs) = added.get("a") {
            if let Some(temp) = attrs.get("temperature") {
                self.temperature = temp.as_f64();
            }
            if let Some(unit) = attrs.get("temperature_unit") {
                self.unit = match unit.as_str() {
                    Some("°C") => Some("°C"),
                    Some("°F") => Some("°F"),
                    _ => None,
                };
            }
        }
    }

    fn reading(&self) -> Option<Weather> {
        Some(Weather {
            condition: self.condition?,
            temperature: self.temperature?,
            unit: self.unit?,
        })
    }
}

struct Subscription {
    home: Home,
    user: String,
    bindings: Vec<Binding>,
    weather: Option<(String, Met)>,
}

impl Subscription {
    async fn open(targets: &[Target], watch: bool) -> Result<Self> {
        let mut home = Home::open(TcpStream::connect((Ipv4Addr::LOCALHOST, 8123))).await?;
        let user = account(&mut home, 1).await?;
        // Listen before resolving. Any registry event invalidates the whole binding set,
        // including one interleaved with a request (request requires its exact reply).
        for (id, event) in [
            (2, "device_registry_updated"),
            (3, "entity_registry_updated"),
        ] {
            home.request::<()>(json!({"id":id,"type":"subscribe_events","event_type":event}))
                .await?;
        }
        let (mut bindings, weather) = {
            let devices: Vec<Device> = home
                .request(json!({"id":4,"type":"config/device_registry/list"}))
                .await?
                .context("missing devices")?;
            let entities: Vec<Entity> = home
                .request(json!({"id":5,"type":"config/entity_registry/list"}))
                .await?
                .context("missing entities")?;
            let weather = if watch {
                met_source(&entities).map(|name| (name.to_owned(), Met::default()))
            } else {
                None
            };
            (resolve(targets, &entities, &devices), weather)
        };
        // Partial registry rows omit the device class. Never subscribe to discover it.
        if let Some(index) = bindings.iter().position(|b| targets[b.index].audio) {
            let entry = &bindings[index].entity;
            let details = home
                .request::<Value>(json!({"id":6,"type":"config/entity_registry/get_entries",
                                         "entity_ids":[entry.entity_id]}))
                .await?;
            if !details.is_some_and(|rows| speaker(&rows[&entry.entity_id], entry)) {
                bindings.remove(index);
            }
        }
        let mut session = Self {
            home,
            user,
            bindings,
            weather,
        };
        // Empty entity_ids means the entire home. With no match wait only for registry events.
        let names: Vec<_> = session
            .bindings
            .iter()
            .map(|b| &b.entity.entity_id)
            .chain(session.weather.iter().map(|(name, _)| name))
            .collect();
        if !names.is_empty() {
            session
                .home
                .request::<()>(json!({"id":STATES,"type":"subscribe_entities",
                                               "entity_ids":names}))
                .await?;
            session.update(true).await?;
        }
        Ok(session)
    }

    async fn update(&mut self, initial: bool) -> Result<()> {
        let mut message = self.home.receive::<Value>().await?;
        ensure!(
            message["type"] == "event" && message["id"] == STATES,
            "binding changed"
        );
        let event = message
            .get_mut("event")
            .and_then(Value::as_object_mut)
            .context("invalid event")?;
        ensure!(event.len() == 1, "invalidated state");
        let full = event.contains_key("a");
        ensure!(!initial || full, "missing initial state");
        // Only a weather-only removal can leave all command bindings intact.
        if let Some(removed) = event.get("r") {
            let (name, met) = self.weather.as_mut().context("invalidated state")?;
            ensure!(
                matches!(removed.as_array().map(Vec::as_slice), Some([id]) if id == name.as_str()),
                "invalidated state"
            );
            *met = Met::default();
            return Ok(());
        }
        let updates = event
            .get_mut(if full { "a" } else { "c" })
            .and_then(Value::as_object_mut)
            .context("invalid update")?;
        for (name, value) in updates {
            if let Some((source, met)) = &mut self.weather
                && source == name
            {
                met.update(full, value);
                continue;
            }
            let binding = self
                .bindings
                .iter_mut()
                .find(|b| b.entity.entity_id == *name)
                .context("out of scope update")?;
            if full {
                value
                    .get_mut("a")
                    .and_then(Value::as_object_mut)
                    .context("missing attributes")?
                    .retain(|key, _| observed(key));
                binding.state = value.take();
            } else {
                patch(&mut binding.state, value)?;
            }
        }
        Ok(())
    }
}

async fn stream(targets: &[Target], tx: &Sender<Option<Snapshot>>) -> Result<()> {
    let mut session = timeout(Duration::from_secs(15), Subscription::open(targets, true)).await??;
    // watch can coalesce a disconnect and recovery into one update.
    let since = Instant::now();
    loop {
        let rows = targets
            .iter()
            .enumerate()
            .map(|(index, target)| {
                session
                    .bindings
                    .iter()
                    .find(|b| b.index == index)
                    .and_then(|b| reading(target, b, &session.user))
                    .unwrap_or_else(|| json!({"id":target.id,"availability":"unavailable"}))
            })
            .collect();
        let weather = session.weather.as_ref().and_then(|(_, met)| met.reading());
        tx.send_replace(Some(Snapshot {
            since,
            rows,
            weather,
        }));
        session.update(false).await?;
    }
}

pub(super) async fn watch(targets: Vec<Target>, tx: Sender<Option<Snapshot>>) {
    let mut delay = 1;
    loop {
        tokio::select! {
            biased;
            _ = tx.closed() => return,
            _ = stream(&targets, &tx) => (), // Never log errors containing upstream frames.
        }
        if tx.borrow().is_some() {
            tx.send_replace(None);
            delay = 1;
        }
        sleep(Duration::from_secs(delay)).await;
        delay = (delay * 2).min(4);
    }
}

#[derive(Deserialize)]
#[serde(rename_all = "lowercase")]
enum Change {
    On(bool),
    Brightness(u8),
    Kelvin(u16),
    Rgb([u8; 3]),
}

fn validated(record: &Value, change: &Value) -> Option<Change> {
    let profile = &record["profile"];
    let on = record["on"].as_bool()?;
    if record["availability"] != "available" || !profile.is_object() {
        return None;
    }
    validate_change(on, profile, change)
}

fn validate_change(on: bool, profile: &Value, change: &Value) -> Option<Change> {
    let command = Change::deserialize(change).ok()?;
    let valid = match command {
        Change::On(desired) => desired != on,
        _ if !on => false,
        Change::Brightness(level) => profile["brightness"] == true && (1..=100).contains(&level),
        Change::Kelvin(k) => {
            profile["white"] == true
                && (profile["min"].as_u64()?..=profile["max"].as_u64()?).contains(&u64::from(k))
        }
        Change::Rgb(_) => profile["color"] == true,
    };
    valid.then_some(command)
}

pub(super) fn allowed(record: &Value, change: &Value) -> bool {
    validated(record, change).is_some()
}

fn service(name: &str, command: Change) -> Message {
    let (service, data) = match command {
        Change::On(false) => ("turn_off", json!({})),
        Change::On(true) => ("turn_on", json!({})),
        Change::Brightness(level) => ("turn_on", json!({"brightness_pct":level})),
        Change::Kelvin(k) => ("turn_on", json!({"color_temp_kelvin":k})),
        Change::Rgb(rgb) => ("turn_on", json!({"rgb_color":rgb})),
    };
    Message::text(
        json!({"id":CALL,"type":"call_service","domain":"light","service":service,
                         "target":{"entity_id":name},"service_data":data})
        .to_string(),
    )
}

async fn acknowledgement(home: &mut Home, before: &str) -> Result<&'static str> {
    loop {
        let reply = home.receive::<Value>().await?;
        if reply["type"] == "event" && reply["id"] == STATES {
            continue; // The independent watch, never the service result, drives displayed state.
        }
        ensure!(
            reply["type"] == "result" && reply["id"] == CALL,
            "unexpected reply"
        );
        if reply["success"] == false && reply["error"].is_object() {
            return Ok("rejected");
        }
        ensure!(
            reply["success"] == true
                && context(&reply["result"]["context"]).is_some_and(|id| id != before),
            "missing acknowledgement"
        );
        return Ok("accepted");
    }
}

pub(super) async fn apply(
    target: &Target,
    revision: &str,
    change: &Value,
    deadline: Instant,
    reauthorize: impl Future<Output = bool> + Send,
) -> &'static str {
    if target.audio || Instant::now() >= deadline {
        return "rejected";
    }
    let mut attempted = false;
    let result = timeout_at(deadline, async {
        let mut session = Subscription::open(std::slice::from_ref(target), false).await?;
        let binding = session.bindings.first().context("missing light")?;
        let record = reading(target, binding, &session.user).context("missing reading")?;
        ensure!(record["revision"] == revision, "stale request");
        let change = validated(&record, change).context("invalid change")?;
        let before = context(&binding.state["c"]).context("missing context")?;
        let message = service(&binding.entity.entity_id, change);
        // A final ordered round-trip also rejects any state or registry delta in flight.
        ensure!(
            account(&mut session.home, 8).await? == session.user,
            "account changed"
        );
        let authorized = tokio::select! {
            biased;
            _ = session.home.receive::<Value>() => false,
            authorized = reauthorize => authorized,
        };
        ensure!(
            authorized && Instant::now() < deadline,
            "expired authorization"
        );
        attempted = true;
        session.home.send(message).await?;
        acknowledgement(&mut session.home, before).await
    })
    .await;
    match result {
        Ok(Ok(status)) => status,
        _ if attempted => "uncertain",
        _ => "rejected",
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn fixture() -> Result<(Target, Binding)> {
        let target = Target {
            id: "desk".into(),
            registry_sha256: hex(&Sha256::digest(b"approved")),
            area: "studio".into(),
            audio: false,
        };
        let binding = Binding {
            index: 0,
            entity: serde_json::from_value(json!({
                "id":"approved", "entity_id":"light.desk", "platform":"demo",
                "disabled_by":null, "hidden_by":null, "device_id":null, "area_id":"studio"
            }))?,
            state: json!({
                "s":"off", "lc":100.0, "lu":110.0, "c":{"id":"first"},
                "a":{"supported_color_modes":["xy","color_temp"],
                     "min_color_temp_kelvin":2200, "max_color_temp_kelvin":6200}
            }),
        };
        Ok((target, binding))
    }

    #[test]
    fn weather_requires_one_visible_met_source() -> Result<()> {
        let (_, mut binding) = fixture()?;
        binding.entity.entity_id = "weather.one".into();
        binding.entity.platform = "met".into();
        let mut entries = [binding.entity.clone(), binding.entity];
        entries[1].entity_id = "weather.two".into();
        assert_eq!(met_source(&entries), None);
        entries[1].hidden_by = json!("user");
        assert_eq!(met_source(&entries), Some("weather.one"));
        entries[0].disabled_by = json!("user");
        assert_eq!(met_source(&entries), None);
        entries[1].hidden_by = Value::Null;
        entries[1].platform = "other".into();
        assert_eq!(met_source(&entries), None);
        Ok(())
    }

    #[test]
    fn weather_keeps_only_public_conditions_and_tracks_attribute_removals() {
        let mut met = Met::default();
        met.update(
            true,
            &json!({"s":"partlycloudy","c":"private","a":{
                "temperature":0,"temperature_unit":"°C","friendly_name":"private",
                "latitude":1,"forecast":[{"condition":"private"}]
            }}),
        );
        assert_eq!(
            json!(met.reading()),
            json!({"condition":"Partly cloudy","temperature":0.0,"unit":"°C"})
        );
        met.update(false, &json!({"+":{"s":"snowy","a":{"temperature":-3.5}}}));
        assert_eq!(
            json!(met.reading()),
            json!({"condition":"Snow","temperature":-3.5,"unit":"°C"})
        );
        met.update(false, &json!({"-":{"a":["temperature"]}}));
        assert!(met.reading().is_none());
        met.update(
            false,
            &json!({"+":{"a":{"temperature":12,"temperature_unit":"°F"}}}),
        );
        assert_eq!(json!(met.reading())["unit"], "°F");
        for state in ["unavailable", "unknown", "private"] {
            met.update(false, &json!({"+":{"s":state}}));
            assert!(met.reading().is_none());
        }
    }

    #[test]
    fn require_exact_unique_registry_identity_and_effective_area() -> Result<()> {
        let (target, mut light) = fixture()?;
        light.entity.device_id = json!("child");
        light.entity.area_id = Value::Null;
        let mut devices: Vec<Device> = serde_json::from_value(json!([
            {"id":"child","area_id":null,"disabled_by":null,"parent_device_id":"parent"},
            {"id":"parent","area_id":"studio","disabled_by":null}
        ]))?;
        let targets = &[target];
        let selected =
            |entries: &[Entity], devices: &[Device]| !resolve(targets, entries, devices).is_empty();
        let mut entries = vec![light.entity];
        assert!(selected(&entries, &devices));
        assert!(!selected(&entries, &devices[..1]));
        devices[1].disabled_by = json!("user");
        assert!(!selected(&entries, &devices));
        devices[1].disabled_by = Value::Null;
        entries[0].area_id = json!("garden");
        assert!(!selected(&entries, &devices));
        entries[0].area_id = json!("studio");
        devices[0].area_id = json!("garden");
        assert!(selected(&entries, &devices));
        entries[0].hidden_by = json!("user");
        assert!(!selected(&entries, &devices));
        entries[0].hidden_by = Value::Null;
        entries.push(entries[0].clone());
        entries[1].id = "replacement".into();
        assert!(!selected(&entries, &devices));
        entries[1].id = "approved".into();
        entries[1].entity_id = "light.other".into();
        assert!(!selected(&entries, &devices));
        entries.remove(0);
        entries[0].id = "replacement".into();
        assert!(!selected(&entries, &devices));
        Ok(())
    }

    #[test]
    fn refuse_virtual_assumed_and_ambiguous_lights() -> Result<()> {
        let (target, mut light) = fixture()?;
        for platform in ["group", "scene", "template"] {
            light.entity.platform = platform.into();
            assert!(!eligible(&light.entity, &target, &[]));
        }
        light.entity.platform = "demo".into();
        for name in ["light.", "light.all", "light.one,light.two", "switch.one"] {
            light.entity.entity_id = name.into();
            assert!(!eligible(&light.entity, &target, &[]));
        }
        for flag in [
            "assumed_state",
            "entity_id",
            "group_members",
            "is_hue_group",
            "restored",
        ] {
            assert!(profile(&json!({"supported_color_modes":["onoff"],(flag):true})).is_none());
        }
        for modes in [
            json!([]),
            json!(["white"]),
            json!(["onoff", "rgb"]),
            json!(["unknown"]),
            json!(["color_temp"]),
        ] {
            assert!(profile(&json!({"supported_color_modes":modes})).is_none());
        }
        Ok(())
    }

    #[test]
    fn deltas_and_fresh_snapshots_have_the_same_revision() -> Result<()> {
        let (target, mut live) = fixture()?;
        let revision =
            |b: &Binding| reading(&target, b, "viewer").map(|mut r| r["revision"].take());
        let before = revision(&live);
        patch(
            &mut live.state,
            &mut json!({"+":{
                "s":"on","lc":125.0,"c":"next","a":{"color_mode":"xy","brightness":255,"rgb_color":[1,2,3]}
            }}),
        )?;
        let after = revision(&live);
        assert!(after.is_some() && after != before);
        let (_, mut fresh) = fixture()?;
        fresh.state = json!({"s":"on","lc":125.0,"c":{"id":"next","user_id":"test"},
            "a":{"supported_color_modes":["xy","color_temp"],"min_color_temp_kelvin":2200,
                 "max_color_temp_kelvin":6200,"color_mode":"xy","brightness":255,"rgb_color":[1,2,3]}});
        assert_eq!(revision(&fresh), after);
        patch(
            &mut live.state,
            &mut json!({"+":{"lu":126.0,"c":{"user_id":null}}}),
        )?;
        assert!(revision(&live).is_some() && revision(&live) != after);
        patch(
            &mut live.state,
            &mut json!({"+":{"lu":127.0},"-":{"a":["min_color_temp_kelvin"]}}),
        )?;
        assert!(revision(&live).is_none());
        fresh.state["c"] = Value::Null;
        assert!(revision(&fresh).is_none());
        Ok(())
    }

    #[test]
    fn only_explicit_power_can_wake_a_light() {
        let access = json!({"brightness":true,"white":true,"min":2200,"max":6200,"color":true});
        assert!(validate_change(false, &access, &json!({"on":true})).is_some());
        assert!(validate_change(true, &access, &json!({"on":false})).is_some());
        for change in [
            json!({"brightness":1}),
            json!({"kelvin":6200}),
            json!({"rgb":[255,0,42]}),
        ] {
            assert!(validate_change(false, &access, &change).is_none());
            assert!(validate_change(true, &access, &change).is_some());
        }
    }

    #[test]
    fn enforce_per_light_commands_and_strict_values() -> Result<()> {
        let (target, light) = fixture()?;
        let mut record = reading(&target, &light, "viewer").context("missing light")?;
        assert!(allowed(&record, &json!({"on":true})));
        assert!(!allowed(&record, &json!({"on":false})));
        for change in [
            json!({"on":1}),
            json!({"brightness":0}),
            json!({"brightness":101}),
            json!({"brightness":2.5}),
            json!({"kelvin":2199}),
            json!({"kelvin":6201}),
            json!({"rgb":[-1,0,255]}),
            json!({"rgb":[0,0,0,0]}),
            json!({"rgb":[false,0,0]}),
            json!({"on":true,"kelvin":3000}),
            json!({"entity_id":"light.other"}),
        ] {
            assert!(validate_change(true, &record["profile"], &change).is_none());
        }
        record["profile"] =
            profile(&json!({"supported_color_modes":["onoff"]})).context("no power profile")?;
        assert!(allowed(&record, &json!({"on":true})));
        assert!(validate_change(true, &record["profile"], &json!({"brightness":50})).is_none());
        record["availability"] = json!("unavailable");
        assert!(!allowed(&record, &json!({"on":true})));
        Ok(())
    }

    #[test]
    fn missing_or_reclassified_speaker_cannot_block_or_control_lights() -> Result<()> {
        let (target, mut audio) = fixture()?;
        let speaker_target = Target {
            id: "music".into(),
            registry_sha256: hex(&Sha256::digest(b"player")),
            audio: true,
            area: "studio".into(),
        };
        let targets = [target, speaker_target];
        assert_eq!(
            resolve(&targets, std::slice::from_ref(&audio.entity), &[]).len(),
            1
        );
        audio.entity.id = "player".into();
        audio.entity.entity_id = "media_player.music".into();
        let mut detail = json!(audio.entity);
        detail["original_device_class"] = json!("speaker");
        assert!(speaker(&detail, &audio.entity));
        detail["device_class"] = json!("tv");
        assert!(!speaker(&detail, &audio.entity));
        audio.state = json!({"s":"playing","lc":22.0,"c":"audio","a":{
            "volume_level":0.45,"is_volume_muted":false,"media_title":"private"
        }});
        let record = reading(&targets[1], &audio, "viewer").context("missing speaker")?;
        assert_eq!(record["volume"], 45);
        assert_eq!(record["playback"], "playing");
        assert!(!record.to_string().contains("private"));
        assert!(!allowed(&record, &json!({"on":false})));
        Ok(())
    }
}
