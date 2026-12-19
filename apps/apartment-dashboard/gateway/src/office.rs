//! Loopback Office and paired LAN control share a stream, not credentials.
mod home;
mod scope;

use std::{convert::Infallible, future::pending, path::Path, sync::Arc, time::Duration};

use anyhow::{Result, bail, ensure};
use axum::{
    body::Bytes,
    extract::{
        FromRequestParts,
        ws::{CloseFrame, Message, WebSocket, WebSocketUpgrade},
    },
    http::{HeaderValue, Request, StatusCode, request::Parts},
    response::{IntoResponse, Response},
    serve::Listener,
};
use base64::{Engine, engine::general_purpose::STANDARD};
use futures_util::{StreamExt, stream::FuturesUnordered};
use http_body_util::Empty;
use hyper::{body::Incoming, client::conn::http1};
use hyper_util::rt::TokioIo;
use serde::{Deserialize, Serialize};
use serde_json::Value;
use tokio::{
    io::{AsyncRead, AsyncWrite},
    net::{TcpListener, TcpStream, UnixStream},
    signal::unix::{Signal, SignalKind, signal},
    sync::{Semaphore, SemaphorePermit, watch},
    task::spawn_blocking,
    time::{Instant, MissedTickBehavior, interval, timeout},
};

use crate::{
    DATABASE, SOCKET,
    access::Access,
    assets, authority, feed, ha_origin,
    package::{Object, valid_digest},
    server::{self, Clock, RateLimit, identified},
};
use scope::Target;

const HOST: &str = "127.0.0.1:47821";
const ORIGIN: &str = "http://127.0.0.1:47821";
const CONTROL: &str = "/control";
const SECOND: Duration = Duration::from_secs(1);
const LEASE_MS: u64 = 5_000;
const MAX_SAFE_INTEGER: u64 = 9_007_199_254_740_991;
const DENIED: StatusCode = StatusCode::FORBIDDEN;
static CSP: HeaderValue = HeaderValue::from_static(
    "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; \
     img-src 'self' data:; connect-src ws://127.0.0.1:47821/office; \
     frame-ancestors 'none'; base-uri 'none'; form-action 'none'; object-src 'none'",
);

#[derive(Serialize)]
struct Weather {
    condition: &'static str,
    temperature: f64,
    unit: &'static str,
}

struct Snapshot {
    since: Instant,
    rows: Vec<Value>,
    weather: Option<Weather>,
}

type Records = watch::Receiver<Option<Snapshot>>;

struct Embedded {
    target: String,
    csp: HeaderValue,
}

struct Lan {
    host: String,
    origin: String,
    csp: HeaderValue,
    embedded: Option<Embedded>,
    clock: Arc<Clock>,
}

impl Lan {
    fn new(origin: &str, host: &str, parent: Option<&str>, clock: Arc<Clock>) -> Result<Self> {
        let embedded = if let Some(parent) = parent {
            Some(Embedded {
                target: format!("{CONTROL}?embedded={}", authority(parent)?),
                csp: server::csp(host, parent, CONTROL)?,
            })
        } else {
            None
        };
        Ok(Self {
            host: host.into(),
            origin: origin.into(),
            csp: server::csp(host, "'none'", CONTROL)?,
            embedded,
            clock,
        })
    }
}

enum Route<'a> {
    Stream(Option<&'a str>),
    Health,
    Pair(&'a Lan),
    Asset(&'a str),
}

fn classify<'a>(request: &'a Parts, lan: Option<&'a Lan>) -> Result<Route<'a>, StatusCode> {
    let (host, origin, stream) = match lan {
        Some(lan) => (lan.host.as_str(), lan.origin.as_str(), CONTROL),
        None => (HOST, ORIGIN, "/office"),
    };
    if !server::valid_request(request, host, origin) {
        return Err(DENIED);
    }
    let path = request.uri.path_and_query().ok_or(DENIED)?.as_str();
    let stream = path == stream
        || lan
            .and_then(|lan| lan.embedded.as_ref())
            .is_some_and(|embedded| path == embedded.target.as_str());
    if stream || request.headers.contains_key("upgrade") {
        if !stream || !server::valid_upgrade(&request.headers, origin) {
            return Err(DENIED);
        }
        let cookie = lan.and_then(|_| server::session(&request.headers));
        return Ok(Route::Stream(cookie));
    }
    Ok(match (path, lan) {
        ("/health", _) => Route::Health,
        ("/pair", Some(lan)) => Route::Pair(lan),
        _ => Route::Asset(path),
    })
}

async fn asset(
    path: &str,
    request: &Parts,
    lan: Option<&Lan>,
    access: &Arc<Access>,
) -> Result<Response, StatusCode> {
    let mut embedded = None;
    let asset = match (lan, path) {
        (None, _) => assets::office(path),
        (Some(_), "/pair.js") => assets::get(path),
        (Some(lan), _) => match server::session(&request.headers) {
            Some(secret) if identified(access, &Arc::from(secret)).await => {
                if path == "/" {
                    embedded = lan.embedded.as_ref().map(|embedded| &embedded.csp);
                }
                assets::office(path)
            }
            _ if path == "/" => assets::get("/pair.html"),
            _ => return Err(StatusCode::UNAUTHORIZED),
        },
    };
    let (mime, body) = asset.ok_or(StatusCode::NOT_FOUND)?;
    let content_type = format!("{mime}; charset=utf-8");
    let mut response = ([("content-type", content_type)], Bytes::from_static(body)).into_response();
    if let Some(policy) = embedded {
        response
            .headers_mut()
            .insert("content-security-policy", policy.clone());
    }
    Ok(response)
}

struct Office {
    lan: Option<Lan>,
    access: Arc<Access>,
    roster: Value,
    plan: String,
    targets: Vec<(Target, Semaphore)>,
    sockets: Arc<Semaphore>,
    writes: Semaphore,
    logins: RateLimit,
    commands: RateLimit,
}

pub(super) async fn serve(revision: &str) -> Result<()> {
    let scope = scope::load(revision)?;
    feed::validate_token()?;
    listen(
        TcpListener::bind(HOST).await?,
        scope,
        None,
        signal(SignalKind::terminate())?,
    )
    .await
}

pub(super) async fn control(origin: &str, revision: &str) -> Result<()> {
    let host = authority(origin)?;
    let parent = ha_origin(host)?;
    // Framing does not change the existing control grant scope.
    let scope = scope::load_control(revision, origin)?;
    feed::validate_token()?;
    let mut terminate = signal(SignalKind::terminate())?;
    let clock = tokio::select! {
        _ = terminate.recv() => return Ok(()),
        result = Clock::start() => Arc::new(result?),
    };
    let lan = Lan::new(origin, host, parent.as_deref(), clock)?;
    let (_lock, listener) = server::bind(Path::new(SOCKET)).await?;
    listen(listener, scope, Some(lan), terminate).await
}

async fn listen(
    listener: impl Listener,
    scope: scope::Scope,
    lan: Option<Lan>,
    mut terminate: Signal,
) -> Result<()> {
    let access = Access::open(Path::new(DATABASE))?;
    access.bind(&scope.policy)?;
    let mut plan = String::from("data:image/svg+xml;base64,");
    STANDARD.encode_string(scope.plan, &mut plan);
    let office = Arc::new(Office {
        lan,
        access: Arc::new(access),
        roster: scope.roster,
        plan,
        targets: scope
            .targets
            .into_iter()
            .map(|target| (target, Semaphore::new(1)))
            .collect(),
        sockets: Arc::new(Semaphore::new(8)),
        writes: Semaphore::new(8),
        logins: RateLimit::default(),
        commands: RateLimit::default(),
    });
    let state = office.clone();
    tokio::select! {
        _ = server::listen(listener, move |request| state.clone().respond(request)) => bail!("listener stopped"),
        _ = terminate.recv() => Ok(()),
        result = async {
            match &office.lan {
                Some(lan) => lan.clock.monitor().await,
                None => pending().await,
            }
        } => result,
    }
}

// An anonymous liveness check, not a viewer, a subscription or a device probe.
pub(super) async fn health(origin: Option<&str>) -> Result<()> {
    timeout(2 * SECOND, async {
        if let Some(origin) = origin {
            let host = authority(origin)?;
            check(UnixStream::connect(SOCKET).await?, host).await
        } else {
            check(TcpStream::connect(HOST).await?, HOST).await
        }
    })
    .await?
}

async fn check(
    socket: impl AsyncRead + AsyncWrite + Unpin + Send + 'static,
    host: &str,
) -> Result<()> {
    let (mut client, connection) = http1::handshake(TokioIo::new(socket)).await?;
    tokio::spawn(connection);
    let request = Request::get("/health")
        .header("host", host)
        .body(Empty::<Bytes>::new())?;
    let response = client.send_request(request).await?;
    ensure!(response.status() == StatusCode::NO_CONTENT);
    Ok(())
}

#[derive(Deserialize)]
#[serde(rename_all = "lowercase")]
enum Login {
    Pair(String),
    Session(String),
}

#[derive(Deserialize, Serialize)]
#[serde(rename_all = "lowercase")]
enum Change {
    On(bool),
    Brightness(u8),
    Kelvin(u32),
    Rgb([u8; 3]),
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
struct Command {
    request_id: u64,
    id: String,
    revision: String,
    expires: u64,
    change: Change,
}

impl Command {
    fn current_subscription(&self, records: &Records, change: &Value) -> Option<Instant> {
        records.has_changed().ok()?;
        let latest = records.borrow();
        let snapshot = latest.as_ref()?;
        snapshot
            .rows
            .iter()
            .any(|row| {
                row["id"] == self.id
                    && row["revision"] == self.revision
                    && home::allowed(row, change)
            })
            .then_some(snapshot.since)
    }
}

#[derive(Serialize)]
#[serde(tag = "type", rename_all = "lowercase")]
enum Packet<'a> {
    Init {
        #[serde(skip_serializing_if = "Option::is_none")]
        session: Option<&'a str>,
        roster: &'a Value,
        plan: &'a str,
    },
    State {
        records: Option<&'a [Value]>,
        #[serde(skip_serializing_if = "Option::is_none")]
        weather: Option<&'a Weather>,
        expires: Option<u64>,
    },
    Result {
        #[serde(rename = "requestId")]
        request_id: u64,
        status: &'static str,
    },
}

impl Packet<'_> {
    fn message(self) -> Result<Message> {
        Ok(Message::Text(serde_json::to_string(&self)?.into()))
    }
}

// Stamps are milliseconds from this socket's monotonic origin, not wall time.
// A command already in flight can echo an earlier, still valid stamp.
struct Lease {
    start: Instant,
    issued: Option<u64>,
}

impl Lease {
    fn state(&mut self, snapshot: &Option<Snapshot>) -> Result<Message> {
        self.issued = if snapshot.is_some() {
            let elapsed = u64::try_from(self.start.elapsed().as_millis())?;
            ensure!(elapsed <= MAX_SAFE_INTEGER - LEASE_MS);
            Some(elapsed + LEASE_MS)
        } else {
            None
        };
        Packet::State {
            records: snapshot.as_ref().map(|s| s.rows.as_slice()),
            weather: snapshot.as_ref().and_then(|s| s.weather.as_ref()),
            expires: self.issued,
        }
        .message()
    }

    fn deadline(&self, expires: u64, since: Instant, now: Instant) -> Option<Instant> {
        // Compare both issuance and subscription start in the stamp's whole
        // milliseconds. Reconnection waits at least a second between streams.
        let issued_ms = expires.checked_sub(LEASE_MS)?;
        if expires > self.issued?
            || u128::from(issued_ms) < since.duration_since(self.start).as_millis()
        {
            return None;
        }
        let deadline = self.start.checked_add(Duration::from_millis(expires))?;
        let remaining = deadline.checked_duration_since(now)?;
        (!remaining.is_zero() && remaining <= Duration::from_millis(LEASE_MS)).then_some(deadline)
    }
}

async fn send(socket: &mut WebSocket, message: Message) -> Result<()> {
    timeout(3 * SECOND, socket.send(message)).await??;
    Ok(())
}

// Reservations are global across tabs. Never await a slot, and never detach a
// write from the socket that requested it. A room action can fan out only to
// distinct, currently eligible lights.
struct Pending<'a> {
    target: &'a Target,
    _light: SemaphorePermit<'a>,
    _capacity: SemaphorePermit<'a>,
    command: Command,
    change: Value,
    deadline: Instant,
    since: Instant,
    records: Records,
}

impl Pending<'_> {
    async fn run(self, office: &Office, secret: &Arc<str>) -> (u64, &'static str) {
        let command = &self.command;
        let mut lost = self.records.clone();
        let mut may_have_sent = false;
        let reauthorize = async {
            may_have_sent = office.authenticated(secret).await
                && command.current_subscription(&self.records, &self.change) == Some(self.since);
            may_have_sent
        };
        let write = home::apply(
            self.target,
            &command.revision,
            &self.change,
            self.deadline,
            reauthorize,
        );
        // A subscription loss cancels the attempt, even if HA might reconnect
        // with an unchanged revision. Never claim a dispatched write failed.
        let status = tokio::select! {
            biased;
            _ = lost.wait_for(|s| s.as_ref().is_none_or(|s| s.since != self.since)) => None,
            result = write => Some(result),
        };
        let interrupted = if may_have_sent {
            "uncertain"
        } else {
            "rejected"
        };
        (command.request_id, status.unwrap_or(interrupted))
    }
}

impl Office {
    async fn respond(self: Arc<Self>, request: Request<Incoming>) -> Result<Response, Infallible> {
        let (mut parts, _) = request.into_parts();
        let mut response = self
            .route(&mut parts)
            .await
            .unwrap_or_else(IntoResponse::into_response);
        let csp = self.lan.as_ref().map_or(&CSP, |lan| &lan.csp);
        server::protect(&mut response, csp);
        Ok(response)
    }

    async fn route(self: &Arc<Self>, request: &mut Parts) -> Result<Response, StatusCode> {
        let lan = self.lan.as_ref();
        if !self.clock_stable() {
            return Err(DENIED);
        }
        let cookie = match classify(request, lan)? {
            Route::Health => return Ok(StatusCode::NO_CONTENT.into_response()),
            Route::Pair(lan) => {
                return server::enroll(&self.access, &lan.clock, &self.logins, &request.headers)
                    .await;
            }
            Route::Asset(path) => return asset(path, request, lan, &self.access).await,
            Route::Stream(cookie) => cookie.map(Arc::from),
        };
        let ws = WebSocketUpgrade::from_request_parts(request, &())
            .await
            .map_err(|_| DENIED)?;
        let permit = self
            .sockets
            .clone()
            .try_acquire_owned()
            .map_err(|_| StatusCode::SERVICE_UNAVAILABLE)?;
        let office = self.clone();
        Ok(ws.max_message_size(1024).max_frame_size(1024).on_upgrade(
            move |mut socket| async move {
                let _permit = permit;
                if let Ok(code) = office.session(&mut socket, cookie).await {
                    let close = CloseFrame {
                        code,
                        reason: "".into(),
                    };
                    let _ = send(&mut socket, Message::Close(Some(close))).await;
                }
            },
        ))
    }

    async fn login(&self, socket: &mut WebSocket) -> Option<Arc<str>> {
        let Ok(Some(Ok(Message::Text(text)))) = timeout(5 * SECOND, socket.recv()).await else {
            return None;
        };
        self.logins.admit(20, 60 * SECOND).ok()?;
        let secret = match serde_json::from_str(&text).ok()? {
            Login::Session(secret) => secret,
            Login::Pair(code) => {
                let access = self.access.clone();
                let (secret, _) = spawn_blocking(move || access.redeem(&code))
                    .await
                    .ok()?
                    .ok()??;
                secret
            }
        };
        Some(Arc::from(secret))
    }

    fn clock_stable(&self) -> bool {
        self.lan.as_ref().is_none_or(|lan| lan.clock.stable())
    }

    async fn authenticated(&self, secret: &Arc<str>) -> bool {
        identified(&self.access, secret).await && self.clock_stable()
    }

    async fn session(&self, socket: &mut WebSocket, cookie: Option<Arc<str>>) -> Result<u16> {
        // An expired LAN cookie must produce a visible close code, not an
        // opaque handshake failure or a fallback to the loopback login.
        let candidate = match self.lan {
            Some(_) => cookie,
            None => self.login(socket).await,
        };
        let Some(secret) = candidate else {
            return Ok(4403);
        };
        if !self.authenticated(&secret).await {
            return Ok(4403);
        }
        let init = Packet::Init {
            session: self.lan.is_none().then_some(&secret),
            roster: &self.roster,
            plan: &self.plan,
        };
        send(socket, init.message()?).await?;
        // No background HA activity for anonymous clients or the health check.
        // A newly paired tab always starts from a new subscription, never a cache.
        let targets = self.targets.iter().map(|(t, _)| t.clone()).collect();
        let (tx, records) = watch::channel(None);
        tokio::select! {
            _ = home::watch(targets, tx) => bail!("subscription stopped"),
            result = self.stream(socket, &secret, records) => result,
        }
    }

    fn reserve(&self, command: Command, records: &Records, lease: &Lease) -> Option<Pending<'_>> {
        if !valid_digest(&command.revision) {
            return None;
        }
        let (target, slot) = self
            .targets
            .iter()
            .find(|(t, _)| !t.audio && t.id == command.id)?;
        let change = serde_json::to_value(&command.change).ok()?;
        let since = command.current_subscription(records, &change)?;
        let deadline = lease.deadline(command.expires, since, Instant::now())?;
        Some(Pending {
            target,
            _light: slot.try_acquire().ok()?,
            _capacity: self.writes.try_acquire().ok()?,
            command,
            change,
            deadline,
            since,
            records: records.clone(),
        })
    }

    async fn stream(
        &self,
        socket: &mut WebSocket,
        secret: &Arc<str>,
        mut records: Records,
    ) -> Result<u16> {
        let mut pending = FuturesUnordered::new();
        let mut last = 0;
        let mut authorize = interval(2 * SECOND);
        authorize.set_missed_tick_behavior(MissedTickBehavior::Skip);
        let mut lease = Lease {
            start: Instant::now(),
            issued: None,
        };
        let mut heartbeat = lease.start;
        let mut awaiting_pong = false;
        loop {
            let packet = tokio::select! {
                biased;
                _ = authorize.tick() => {
                    if !self.authenticated(secret).await {
                        return Ok(4403);
                    }
                    if Instant::now() >= heartbeat {
                        ensure!(!awaiting_pong);
                        send(socket, Message::Ping(Bytes::new())).await?;
                        awaiting_pong = true;
                        heartbeat = Instant::now() + 5 * SECOND;
                    }
                    lease.state(&records.borrow_and_update())?
                }
                incoming = socket.recv() => {
                    let text = match incoming {
                        Some(Ok(Message::Text(text))) => text,
                        Some(Ok(Message::Pong(data))) if data.is_empty() => {
                            awaiting_pong = false;
                            continue;
                        }
                        Some(Ok(Message::Ping(_) | Message::Pong(_))) => continue,
                        _ => return Ok(1008),
                    };
                    if self.commands.admit(24, SECOND).is_err() {
                        return Ok(1008);
                    }
                    let Ok(Object(command)) = serde_json::from_str::<Object<Command>>(&text) else {
                        return Ok(1008);
                    };
                    let request_id = command.request_id;
                    if !(1..=MAX_SAFE_INTEGER).contains(&request_id) {
                        return Ok(1008);
                    }
                    if !self.authenticated(secret).await {
                        return Ok(4403);
                    }
                    if request_id > last {
                        last = request_id;
                        if let Some(write) = self.reserve(command, &records, &lease) {
                            pending.push(write.run(self, secret));
                            continue;
                        }
                    }
                    Packet::Result { request_id, status: "rejected" }.message()?
                }
                changed = records.changed() => {
                    changed?;
                    if !self.authenticated(secret).await {
                        return Ok(4403);
                    }
                    lease.state(&records.borrow_and_update())?
                }
                Some((request_id, status)) = pending.next(), if !pending.is_empty() => {
                    if !self.authenticated(secret).await {
                        return Ok(4403);
                    }
                    Packet::Result { request_id, status }.message()?
                }
            };
            send(socket, packet).await?;
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use http_body_util::BodyExt;
    use std::{fs, os::unix::fs::PermissionsExt};

    const CONTROL_ORIGIN: &str = "https://control.lan.test";
    const HA_ORIGIN: &str = "https://ha.lan.test";

    fn test_lan(parent: Option<&str>) -> Result<Lan> {
        Lan::new(
            CONTROL_ORIGIN,
            authority(CONTROL_ORIGIN)?,
            parent,
            Arc::new(Clock::sample()),
        )
    }

    #[test]
    fn stream_requires_its_own_host_origin_and_exact_path() -> Result<()> {
        let lan = test_lan(None)?;
        let framed = test_lan(Some(HA_ORIGIN))?;
        let rotated = test_lan(Some("https://ha-next.lan.test"))?;
        let upgrade = |path: &str, host: &str, origin: &str| {
            Request::get(path)
                .header("host", host)
                .header("origin", origin)
                .header("upgrade", "websocket")
                .header("connection", "Upgrade")
                .header("sec-websocket-version", "13")
                .header("sec-websocket-key", STANDARD.encode([0u8; 16]))
                .header("cookie", format!("__Host-display={}", "a".repeat(43)))
                .body(())
                .unwrap()
                .into_parts()
                .0
        };
        let local = upgrade("/office", HOST, ORIGIN);
        let control = upgrade("/control", &lan.host, &lan.origin);
        assert!(matches!(classify(&local, None), Ok(Route::Stream(None))));
        assert!(classify(&control, None).is_err());
        let embedded = upgrade("/control?embedded=ha.lan.test", &lan.host, &lan.origin);
        let next = upgrade("/control?embedded=ha-next.lan.test", &lan.host, &lan.origin);
        assert!(classify(&embedded, None).is_err());
        assert!(classify(&embedded, Some(&lan)).is_err());
        assert!(classify(&embedded, Some(&rotated)).is_err());
        assert!(classify(&next, Some(&framed)).is_err());
        for (request, lan) in [
            (&control, &lan),
            (&control, &framed),
            (&control, &rotated),
            (&embedded, &framed),
            (&next, &rotated),
        ] {
            assert!(matches!(
                classify(request, Some(lan)),
                Ok(Route::Stream(Some(_)))
            ));
        }
        let mut no_cookie = embedded;
        no_cookie.headers.remove("cookie");
        assert!(matches!(
            classify(&no_cookie, Some(&framed)),
            Ok(Route::Stream(None))
        ));
        for request in [
            local,
            upgrade("/office", &lan.host, &lan.origin),
            upgrade("/v1", &lan.host, &lan.origin),
            upgrade("/control?x", &lan.host, &lan.origin),
            upgrade("/control?embedded=1", &lan.host, &lan.origin),
            upgrade("/control?embedded=%68a.lan.test", &lan.host, &lan.origin),
            upgrade("/control?embedded=HA.lan.test", &lan.host, &lan.origin),
            upgrade("/control?embedded=ha.lan.test&x=1", &lan.host, &lan.origin),
            upgrade("/control?embedded=ha.lan.test", &lan.host, HA_ORIGIN),
            upgrade("/control?embedded=ha.lan.test", "ha.lan.test", &lan.origin),
            upgrade("/control", HOST, &lan.origin),
            upgrade("/control", &lan.host, ORIGIN),
            upgrade("/pair", &lan.host, &lan.origin),
        ] {
            assert!(classify(&request, Some(&lan)).is_err());
            assert!(classify(&request, Some(&framed)).is_err());
        }
        Ok(())
    }

    #[tokio::test]
    async fn only_the_authenticated_control_shell_can_be_framed() -> Result<()> {
        let dir = tempfile::tempdir()?;
        fs::set_permissions(dir.path(), fs::Permissions::from_mode(0o700))?;
        let access = Arc::new(Access::open(&dir.path().join("viewers"))?);
        access.bind(&"a".repeat(64))?;
        let lan = test_lan(None)?;
        let framed = test_lan(Some(HA_ORIGIN))?;
        let code = access.issue("desk", 60)?;
        let (secret, _) = access.redeem(&code)?.unwrap();
        let (paired, _) = Request::get("/")
            .header("host", &lan.host)
            .header("cookie", format!("__Host-display={secret}"))
            .body(())?
            .into_parts();
        let (anonymous, _) = Request::get("/")
            .header("host", &lan.host)
            .body(())?
            .into_parts();
        let mut root = asset("/", &paired, Some(&framed), &access).await.unwrap();
        server::protect(&mut root, &framed.csp);
        let expected = lan.csp.to_str()?.replace(
            "frame-ancestors 'none'",
            &format!("frame-ancestors {HA_ORIGIN}"),
        );
        assert_eq!(
            root.headers()["content-security-policy"].to_str()?,
            expected
        );
        assert!(!root.headers().contains_key("x-frame-options"));
        assert_eq!(root.headers()["cache-control"], "no-store");
        assert_eq!(
            root.into_body().collect().await?.to_bytes(),
            assets::office("/").unwrap().1
        );

        for (path, request, lan, body) in [
            ("/", &paired, &lan, assets::office("/").unwrap().1),
            (
                "/",
                &anonymous,
                &framed,
                assets::get("/pair.html").unwrap().1,
            ),
            (
                "/office.js",
                &paired,
                &framed,
                assets::office("/office.js").unwrap().1,
            ),
        ] {
            let mut response = asset(path, request, Some(lan), &access).await.unwrap();
            server::protect(&mut response, &lan.csp);
            assert_eq!(response.headers()["x-frame-options"], "DENY");
            assert_eq!(response.headers()["content-security-policy"], lan.csp);
            assert_eq!(response.into_body().collect().await?.to_bytes(), body);
        }

        access.revoke("desk")?;
        let mut revoked = asset("/", &paired, Some(&framed), &access).await.unwrap();
        server::protect(&mut revoked, &framed.csp);
        assert_eq!(revoked.headers()["x-frame-options"], "DENY");
        assert_eq!(
            revoked.into_body().collect().await?.to_bytes(),
            assets::get("/pair.html").unwrap().1
        );
        assert!(matches!(
            asset("/office.js", &paired, Some(&framed), &access).await,
            Err(StatusCode::UNAUTHORIZED)
        ));
        Ok(())
    }

    #[test]
    fn weather_disappears_from_state_on_disconnect() -> Result<()> {
        let start = Instant::now();
        let mut lease = Lease {
            start,
            issued: None,
        };
        let snapshot = Some(Snapshot {
            since: start,
            rows: vec![],
            weather: Some(Weather {
                condition: "Cloudy",
                temperature: 0.0,
                unit: "°C",
            }),
        });
        let state: Value = serde_json::from_str(lease.state(&snapshot)?.to_text()?)?;
        assert_eq!(state["weather"]["condition"], "Cloudy");
        let offline: Value = serde_json::from_str(lease.state(&None)?.to_text()?)?;
        assert!(offline.get("weather").is_none());
        Ok(())
    }

    #[test]
    fn lease_ends_at_the_original_monotonic_deadline() {
        let start = Instant::now();
        let mut lease = Lease {
            start,
            issued: None,
        };
        assert_eq!(lease.deadline(5000, start, start), None);
        lease.issued = Some(5000);
        assert_eq!(lease.deadline(5000, start, start), Some(start + 5 * SECOND));
        assert_eq!(lease.deadline(5001, start, start + SECOND), None);
        lease.issued = Some(7000);
        let now = start + 2 * SECOND;
        assert_eq!(lease.deadline(5000, start, now), Some(start + 5 * SECOND));
        assert_eq!(lease.deadline(5000, start, start + 5 * SECOND), None);
        assert_eq!(lease.deadline(7000, start, now), Some(start + 7 * SECOND));
        assert_eq!(lease.deadline(u64::MAX, start, now), None);
    }

    #[test]
    fn recovery_invalidates_unexpired_leases_even_if_loss_was_skipped() {
        let start = Instant::now();
        let recovered = start + Duration::from_micros(1_000_900);
        let mut lease = Lease {
            start,
            issued: Some(5000),
        };
        // The new subscription is visible before the browser gets a new frame.
        assert_eq!(lease.deadline(5000, recovered, recovered), None);
        lease.issued = Some(6000);
        assert_eq!(lease.deadline(5000, recovered, recovered), None);
        assert_eq!(
            lease.deadline(6000, recovered, recovered),
            Some(start + 6 * SECOND)
        );
        lease.issued = Some(8000);
        let now = recovered + 2 * SECOND;
        assert_eq!(
            lease.deadline(6000, recovered, now),
            Some(start + 6 * SECOND)
        );
    }

    #[test]
    fn pairing_and_actions_must_be_unambiguous() {
        for input in [
            r#"{"pair":"x","session":"y"}"#,
            r#"{"session":"x","session":"y"}"#,
        ] {
            assert!(serde_json::from_str::<Login>(input).is_err());
        }
        for input in [
            r#"{"on":true,"brightness":5}"#,
            r#"{"on":true,"on":false}"#,
            r#"{"on":1}"#,
            r#"{"brightness":2.3}"#,
            r#"{"rgb":[0,0,256]}"#,
            r#"{"rgb":[0,0,0,0]}"#,
        ] {
            assert!(serde_json::from_str::<Change>(input).is_err());
        }
        let positional = r#"[1,"lamp","revision",123,{"on":true}]"#;
        assert!(serde_json::from_str::<Object<Command>>(positional).is_err());
    }

    #[test]
    fn read_only_routes_never_deliver_controls() {
        for path in [
            "/office.js",
            "/office.css",
            "/light-controls.js",
            "/light-controls.css",
        ] {
            assert!(assets::get(path).is_none());
        }
        for path in ["/pair.js", "/viewer.js", "/plan.svg", "/roster.json"] {
            assert!(assets::office(path).is_none());
        }
    }
}
