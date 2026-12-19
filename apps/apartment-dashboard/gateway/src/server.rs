use std::{
    collections::VecDeque,
    convert::Infallible,
    fs::{self, File, Permissions},
    io::ErrorKind,
    os::unix::fs::{FileTypeExt, MetadataExt, OpenOptionsExt, PermissionsExt},
    path::Path,
    sync::{
        Arc, Mutex,
        atomic::{AtomicBool, Ordering},
    },
    time::{Duration, SystemTime, UNIX_EPOCH},
};

use anyhow::{Context, Result, bail, ensure};
use axum::{
    body::Bytes,
    extract::{
        FromRequestParts,
        ws::{CloseFrame, Message, WebSocket, WebSocketUpgrade},
    },
    http::{HeaderMap, HeaderValue, Method, Request, StatusCode, Version, request::Parts},
    response::{IntoResponse, Response},
    serve::Listener,
};
use base64::{Engine, engine::general_purpose::STANDARD};
use hyper::{body::Incoming, server::conn::http1, service::service_fn};
use hyper_util::rt::{TokioIo, TokioTimer};
use sha2::{Digest, Sha256};
use tokio::{
    net::{UnixListener, UnixStream},
    signal::unix::{SignalKind, signal},
    sync::{Semaphore, watch},
    task::spawn_blocking,
    time::{Instant, sleep, sleep_until, timeout},
};

use crate::{DATABASE, SOCKET, access::Access, assets, authority, feed, ha_origin, hex, package};

const SECOND: Duration = Duration::from_secs(1);
const SYNC_MARKER: &str = "/run/systemd/timesync/synchronized";
const DENIED: StatusCode = StatusCode::FORBIDDEN;
const UNAVAILABLE: StatusCode = StatusCode::SERVICE_UNAVAILABLE;

#[derive(Default)]
pub(super) struct RateLimit(Mutex<VecDeque<Instant>>);

impl RateLimit {
    pub(super) fn admit(&self, limit: usize, window: Duration) -> Result<(), StatusCode> {
        let mut attempts = self.0.lock().map_err(|_| UNAVAILABLE)?;
        let now = Instant::now();
        while attempts
            .front()
            .is_some_and(|t| now.duration_since(*t) >= window)
        {
            attempts.pop_front();
        }
        if attempts.len() >= limit {
            return Err(StatusCode::TOO_MANY_REQUESTS);
        }
        attempts.push_back(now);
        Ok(())
    }
}

pub(super) struct Clock {
    wall: SystemTime,
    monotonic: Instant,
    blocked: AtomicBool,
}

impl Clock {
    pub(super) async fn start() -> Result<Self> {
        timeout(60 * SECOND, wait_for_sync(Path::new(SYNC_MARKER))).await??;
        Ok(Self::sample())
    }

    pub(super) fn sample() -> Self {
        Self {
            wall: SystemTime::now(),
            monotonic: Instant::now(),
            blocked: AtomicBool::new(false),
        }
    }

    pub(super) fn stable(&self) -> bool {
        if !self
            .wall
            .elapsed()
            .is_ok_and(|elapsed| elapsed.abs_diff(self.monotonic.elapsed()) < 30 * SECOND)
        {
            self.blocked.store(true, Ordering::Relaxed);
        }
        !self.blocked.load(Ordering::Relaxed)
    }

    pub(super) async fn monitor(&self) -> Result<()> {
        loop {
            sleep(15 * SECOND).await;
            ensure!(self.stable(), "gateway clock stepped");
            if let Err(err) = synchronized(Path::new(SYNC_MARKER)) {
                self.blocked.store(true, Ordering::Relaxed);
                return Err(err.context("untrusted clock sync marker"));
            }
        }
    }
}

async fn wait_for_sync(marker: &Path) -> Result<()> {
    // A dangling link is an invalid marker, not a reason to wait for first sync.
    while matches!(marker.symlink_metadata(), Err(e) if e.kind() == ErrorKind::NotFound) {
        sleep(SECOND).await;
    }
    synchronized(marker)
}

fn synchronized(marker: &Path) -> Result<()> {
    ensure!(marker.canonicalize()? == marker);
    let info = marker.symlink_metadata()?;
    // SAFETY: geteuid has no preconditions.
    ensure!(info.is_file() && info.mode() & 0o022 == 0 && info.uid() != unsafe { libc::geteuid() });
    ensure!(info.uid().to_string() == std::env::var("TIMESYNC_UID")?);
    // Allow holdover after a sync this boot, not a marker from a previous boot.
    let uptime = fs::read_to_string("/proc/uptime")?;
    let elapsed = Duration::try_from_secs_f64(
        uptime
            .split_ascii_whitespace()
            .next()
            .context("invalid uptime")?
            .parse()?,
    )?;
    let now = SystemTime::now().duration_since(UNIX_EPOCH)?;
    let modified = info.modified()?.duration_since(UNIX_EPOCH)?;
    ensure!(modified.as_secs() >= 1_735_689_600 && modified <= now && elapsed < now);
    ensure!((now - elapsed).as_secs() <= modified.as_secs());
    Ok(())
}

pub(super) async fn bind(path: &Path) -> Result<(File, UnixListener)> {
    let dir = path.parent().context("missing directory")?;
    ensure!(dir.canonicalize()? == dir);
    let lock = File::options()
        .read(true)
        .custom_flags(libc::O_DIRECTORY | libc::O_NOFOLLOW)
        .open(dir)?;
    let owner = lock.metadata()?;
    // SAFETY: geteuid has no preconditions.
    ensure!(owner.uid() == unsafe { libc::geteuid() } && owner.mode() & 0o7777 == 0o700);
    lock.try_lock()?;
    match path.symlink_metadata() {
        Ok(info) => {
            ensure!(info.file_type().is_socket() && info.uid() == owner.uid());
            // A listener not participating in our lock must also be left alone.
            match timeout(SECOND, UnixStream::connect(path)).await? {
                Err(e) if e.kind() == ErrorKind::ConnectionRefused => fs::remove_file(path)?,
                _ => bail!("socket in use"),
            }
        }
        Err(e) if e.kind() == ErrorKind::NotFound => (),
        Err(e) => return Err(e.into()),
    }
    let listener = UnixListener::bind(path)?;
    fs::set_permissions(path, Permissions::from_mode(0o600))?;
    Ok((lock, listener))
}

fn policy(origin: &str, revision: &str, parent: Option<&str>) -> String {
    let mut hash = Sha256::new()
        .chain_update(origin)
        .chain_update([0])
        .chain_update(revision);
    if let Some(parent) = parent {
        hash.update([0]);
        hash.update(parent);
    }
    hex(&hash.finalize())
}

pub(super) fn csp(host: &str, ancestor: &str, stream: &str) -> Result<HeaderValue> {
    let policy = format!(
        "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; \
         img-src 'self' data:; connect-src 'self' wss://{host}{stream}; \
         frame-ancestors {ancestor}; base-uri 'none'; form-action 'none'; object-src 'none'"
    );
    Ok(policy.parse()?)
}

pub async fn serve(origin: &str, revision: &str) -> Result<()> {
    let host = authority(origin)?;
    let parent = ha_origin(host)?;
    let mut terminate = signal(SignalKind::terminate())?;
    let clock = tokio::select! {
        _ = terminate.recv() => return Ok(()),
        result = Clock::start() => Arc::new(result?),
    };
    let package = package::load(Path::new("/package"), revision)?;
    feed::validate_token()?;
    let (_lock, listener) = bind(Path::new(SOCKET)).await?;
    let access = Access::open(Path::new(DATABASE))?;
    access.bind(&policy(origin, revision, parent.as_deref()))?;
    let (tx, frames) = watch::channel("null".to_owned());
    let gateway = Arc::new(Gateway {
        origin: origin.into(),
        host: host.into(),
        clock,
        csp: csp(host, "'none'", "/v1")?,
        embedded: parent.as_deref().map(|p| csp(host, p, "/v1")).transpose()?,
        roster: package.roster.into(),
        plan: package.plan.into(),
        access: Arc::new(access),
        attempts: RateLimit::default(),
        streams: Arc::new(Semaphore::new(16)),
        frames,
    });
    let worker = tokio::spawn(feed::watch(package.ids, package.bindings, tx));
    let state = gateway.clone();
    tokio::select! {
        _ = worker => bail!("subscription stopped"),
        _ = listen(listener, move |request| state.clone().respond(request)) => bail!("listener stopped"),
        _ = terminate.recv() => Ok(()),
        result = gateway.clock.monitor() => result,
    }
}

struct Gateway {
    origin: String,
    host: String,
    clock: Arc<Clock>,
    csp: HeaderValue,
    embedded: Option<HeaderValue>,
    roster: Bytes,
    plan: Bytes,
    access: Arc<Access>,
    attempts: RateLimit,
    streams: Arc<Semaphore>,
    frames: watch::Receiver<String>,
}

// Bound the initial header read on both transports, not just the handler future.
// One request per connection or upgrade.
pub(super) async fn listen<L, F, Fut>(mut listener: L, respond: F)
where
    L: Listener,
    F: Fn(Request<Incoming>) -> Fut + Clone + Send + 'static,
    Fut: Future<Output = Result<Response, Infallible>> + Send + 'static,
{
    let capacity = Arc::new(Semaphore::new(64));
    loop {
        let permit = capacity.clone().acquire_owned().await.unwrap();
        let (socket, _) = Listener::accept(&mut listener).await;
        let service = service_fn(respond.clone());
        tokio::spawn(async move {
            let _permit = permit;
            let connection = http1::Builder::new()
                .keep_alive(false)
                .max_buf_size(16384)
                .timer(TokioTimer::new())
                .header_read_timeout(5 * SECOND)
                .serve_connection(TokioIo::new(socket), service)
                .with_upgrades();
            let _ = timeout(10 * SECOND, connection).await;
        });
    }
}

fn single<'a>(headers: &'a HeaderMap, name: &str) -> Option<&'a str> {
    let mut values = headers.get_all(name).iter();
    let value = values.next()?.to_str().ok()?;
    values.next().is_none().then_some(value)
}

fn token(value: &str, len: usize) -> bool {
    value.len() == len
        && value
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || b == b'_' || b == b'-')
}

pub(super) fn session(headers: &HeaderMap) -> Option<&str> {
    let mut found = None;
    for line in headers.get_all("cookie") {
        for field in line.to_str().ok()?.split(';') {
            if let Some(secret) = field.trim().strip_prefix("__Host-display=") {
                if found.is_some() || !token(secret, 43) {
                    return None;
                }
                found = Some(secret);
            }
        }
    }
    found
}

pub(super) fn valid_request(request: &Parts, host: &str, origin: &str) -> bool {
    let h = &request.headers;
    request.method == Method::GET
        && request.version == Version::HTTP_11
        && request.uri.scheme().is_none()
        && request.uri.authority().is_none()
        && single(h, "host") == Some(host)
        && (!h.contains_key("origin") || single(h, "origin") == Some(origin))
        && !h.contains_key("transfer-encoding")
        && (!h.contains_key("content-length") || single(h, "content-length") == Some("0"))
}

pub(super) fn valid_upgrade(headers: &HeaderMap, origin: &str) -> bool {
    single(headers, "upgrade") == Some("websocket")
        && single(headers, "origin") == Some(origin)
        && single(headers, "sec-websocket-version") == Some("13")
        && single(headers, "connection").is_some_and(|s| s.eq_ignore_ascii_case("upgrade"))
        && single(headers, "sec-websocket-key").is_some_and(|key| {
            key.len() == 24 && STANDARD.decode_slice(key, &mut [0; 18]) == Ok(16)
        })
}

pub(super) fn protect(response: &mut Response, default_policy: &HeaderValue) {
    let headers = response.headers_mut();
    for (key, value) in [
        ("cache-control", "no-store"),
        ("referrer-policy", "no-referrer"),
        ("cross-origin-resource-policy", "same-origin"),
        ("x-content-type-options", "nosniff"),
        (
            "permissions-policy",
            "camera=(), microphone=(), geolocation=()",
        ),
    ] {
        headers.insert(key, HeaderValue::from_static(value));
    }
    if !headers.contains_key("content-security-policy") {
        headers.insert("x-frame-options", HeaderValue::from_static("DENY"));
        headers.insert("content-security-policy", default_policy.clone());
    }
}

pub(super) async fn identified(access: &Arc<Access>, secret: &Arc<str>) -> bool {
    let access = access.clone();
    let secret = secret.clone();
    matches!(
        spawn_blocking(move || access.identify(&secret)).await,
        Ok(Ok(Some(_)))
    )
}

pub(super) async fn enroll(
    access: &Arc<Access>,
    clock: &Arc<Clock>,
    attempts: &RateLimit,
    headers: &HeaderMap,
) -> Result<Response, StatusCode> {
    let code = single(headers, "authorization")
        .and_then(|s| s.strip_prefix("Pair "))
        .ok_or(DENIED)?;
    if single(headers, "sec-fetch-site") != Some("same-origin") || !token(code, 22) {
        return Err(DENIED);
    }
    attempts.admit(10, 60 * SECOND)?;
    let access = access.clone();
    let gate = clock.clone();
    let code = code.to_owned();
    let (secret, max_age) = spawn_blocking(move || {
        if gate.stable() {
            access.redeem(&code)
        } else {
            Ok(None)
        }
    })
    .await
    .map_err(|_| UNAVAILABLE)?
    .map_err(|_| UNAVAILABLE)?
    .filter(|_| clock.stable())
    .ok_or(DENIED)?;
    let cookie = format!(
        "__Host-display={secret}; Secure; HttpOnly; Path=/; SameSite=Strict; Max-Age={max_age}"
    );
    Ok(([("set-cookie", cookie)], "Paired").into_response())
}

impl Gateway {
    async fn respond(self: Arc<Self>, request: Request<Incoming>) -> Result<Response, Infallible> {
        let (mut parts, _) = request.into_parts();
        let mut response = self
            .route(&mut parts)
            .await
            .unwrap_or_else(IntoResponse::into_response);
        if parts.uri.path() == "/plan.svg" {
            protect(
                &mut response,
                &HeaderValue::from_static(
                    "sandbox; default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'",
                ),
            );
        } else {
            protect(&mut response, &self.csp);
        }
        Ok(response)
    }

    async fn route(self: &Arc<Self>, request: &mut Parts) -> Result<Response, StatusCode> {
        if !self.clock.stable()
            || self.frames.has_changed().is_err()
            || !valid_request(request, &self.host, &self.origin)
        {
            return Err(DENIED);
        }
        let headers = &request.headers;
        let path = request.uri.path_and_query().ok_or(DENIED)?.as_str();
        if headers.contains_key("upgrade") || path == "/v1" {
            if path != "/v1" || !valid_upgrade(headers, &self.origin) {
                return Err(DENIED);
            }
            let secret: Arc<str> = session(headers).ok_or(DENIED)?.into();
            let ws = WebSocketUpgrade::from_request_parts(request, &())
                .await
                .map_err(|_| DENIED)?;
            if !self.authenticated(&secret).await {
                return Err(DENIED);
            }
            let permit = self
                .streams
                .clone()
                .try_acquire_owned()
                .map_err(|_| UNAVAILABLE)?;
            let gateway = self.clone();
            return Ok(ws.max_message_size(256).max_frame_size(256).on_upgrade(
                move |socket| async move {
                    let _permit = permit;
                    gateway.stream(socket, secret).await;
                },
            ));
        }
        if path == "/pair" {
            return enroll(&self.access, &self.clock, &self.attempts, headers).await;
        }
        let paired = match (path, session(headers)) {
            ("/pair.js", _) | (_, None) => false,
            (_, Some(secret)) => self.authenticated(&Arc::from(secret)).await,
        };
        let route = match (path, paired) {
            ("/", false) => "/pair.html",
            ("/pair.js", _) => path,
            (_, false) => return Err(StatusCode::UNAUTHORIZED),
            ("/pair.html", true) => return Err(StatusCode::NOT_FOUND),
            (_, true) => path,
        };
        let (mime, bytes) = match route {
            "/roster.json" => ("application/json", self.roster.clone()),
            "/plan.svg" => ("image/svg+xml", self.plan.clone()),
            _ => {
                let (mime, body) = assets::get(route).ok_or(StatusCode::NOT_FOUND)?;
                (mime, Bytes::from_static(body))
            }
        };
        let content_type = format!("{mime}; charset=utf-8");
        let mut response = ([("content-type", content_type)], bytes).into_response();
        // Anonymous root resolves to /pair.html, never the authenticated shell.
        if route == "/"
            && let Some(policy) = &self.embedded
        {
            response
                .headers_mut()
                .insert("content-security-policy", policy.clone());
        }
        Ok(response)
    }

    async fn authenticated(&self, secret: &Arc<str>) -> bool {
        identified(&self.access, secret).await && self.clock.stable()
    }

    async fn stream(&self, mut socket: WebSocket, secret: Arc<str>) {
        let mut frames = self.frames.clone();
        let mut heartbeat = Instant::now();
        let mut authorize = heartbeat;
        let mut ping = heartbeat + 15 * SECOND;
        let mut awaiting_pong = false;
        let code = loop {
            let now = Instant::now();
            let Ok(changed) = frames.has_changed() else {
                break 4403;
            };
            let send = changed || now >= heartbeat;
            if send || now >= authorize {
                if !self.authenticated(&secret).await {
                    break 4403;
                }
                authorize = now + 2 * SECOND;
            }
            if send {
                let frame = frames.borrow_and_update().clone();
                let message = if frame.len() <= 262144 {
                    frame.into()
                } else {
                    "null".into()
                };
                if !matches!(
                    timeout(5 * SECOND, socket.send(Message::Text(message))).await,
                    Ok(Ok(()))
                ) {
                    return;
                }
                heartbeat = now + 20 * SECOND;
            }
            if now >= ping {
                if awaiting_pong
                    || !matches!(
                        timeout(5 * SECOND, socket.send(Message::Ping(Bytes::new()))).await,
                        Ok(Ok(()))
                    )
                {
                    return;
                }
                awaiting_pong = true;
                ping = now + 10 * SECOND;
            }
            tokio::select! {
                incoming = socket.recv() => match incoming {
                    Some(Ok(Message::Text(_) | Message::Binary(_))) => break 1008,
                    Some(Ok(Message::Pong(data))) if awaiting_pong && data.is_empty() => {
                        awaiting_pong = false;
                        ping = Instant::now() + 15 * SECOND;
                    }
                    Some(Ok(Message::Ping(_) | Message::Pong(_))) => (),
                    _ => return,
                },
                result = frames.changed() => {
                    if result.is_err() { break 4403; }
                    // changed() marks the latest value seen; send it on the next pass.
                    heartbeat = Instant::now();
                }
                _ = sleep_until(authorize.min(heartbeat).min(ping)) => (),
            }
        };
        let _ = timeout(
            SECOND,
            socket.send(Message::Close(Some(CloseFrame {
                code,
                reason: "".into(),
            }))),
        )
        .await;
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::os::unix::fs::symlink;

    #[tokio::test]
    async fn startup_waits_only_for_absence_not_an_invalid_clock_marker() -> Result<()> {
        let temp = tempfile::tempdir()?;
        let marker = temp.path().join("synchronized");
        assert!(synchronized(&marker).is_err());
        let short = Duration::from_millis(20);
        assert!(timeout(short, wait_for_sync(&marker)).await.is_err());
        symlink("absent", &marker)?;
        assert!(timeout(short, wait_for_sync(&marker)).await?.is_err());
        Ok(())
    }

    #[test]
    fn embedding_policy_fences_grants_but_standalone_retains_the_legacy_digest() {
        let origin = "https://display.lan.test";
        let revision = "a".repeat(64);
        let standalone = policy(origin, &revision, None);
        assert_eq!(
            standalone,
            hex(&Sha256::digest(format!("{origin}\0{revision}")))
        );
        let paired = policy(origin, &revision, Some("https://ha.lan.test"));
        assert_ne!(paired, standalone);
        let changed = policy(origin, &revision, Some("https://alt.lan.test"));
        assert_ne!(paired, changed);
    }

    #[tokio::test]
    async fn only_abandoned_sockets_in_an_exclusive_private_directory_are_replaced() -> Result<()> {
        let temp = tempfile::tempdir()?;
        let dir = temp.path().canonicalize()?;
        let path = dir.join("display.sock");
        fs::set_permissions(&dir, Permissions::from_mode(0o750))?;
        assert!(bind(&path).await.is_err());
        fs::set_permissions(&dir, Permissions::from_mode(0o700))?;
        symlink("absent", &path)?;
        assert!(bind(&path).await.is_err());
        assert!(path.is_symlink());
        fs::remove_file(&path)?;
        let other = UnixListener::bind(&path)?;
        assert!(bind(&path).await.is_err());
        drop(other);
        let (lock, listener) = bind(&path).await?;
        assert_eq!(path.metadata()?.mode() & 0o7777, 0o600);
        drop(listener);
        assert!(bind(&path).await.is_err());
        drop(lock);
        let _restarted = bind(&path).await?;
        Ok(())
    }

    #[test]
    fn proxy_headers_do_not_override_ambiguous_credentials_or_authority() {
        let host = "display.test";
        let origin = "https://display.test";
        let secret = "a".repeat(43);
        let cookie = format!("__Host-display={secret}");
        let (mut parts, _) = Request::get("/roster.json")
            .header("host", host)
            .header("origin", origin)
            .header("x-forwarded-host", host)
            .header("cookie", &cookie)
            .body(())
            .unwrap()
            .into_parts();
        assert!(valid_request(&parts, host, origin));
        assert_eq!(session(&parts.headers), Some(secret.as_str()));
        parts.headers.append("cookie", cookie.parse().unwrap());
        assert_eq!(session(&parts.headers), None);
        parts.headers.append("origin", origin.parse().unwrap());
        assert!(!valid_request(&parts, host, origin));
        parts.headers.remove("origin");
        parts.headers.append("host", "other.test".parse().unwrap());
        assert!(!valid_request(&parts, host, origin));
        parts.headers.insert("host", host.parse().unwrap());
        parts.uri = "https://other.test/roster.json".parse().unwrap();
        assert!(!valid_request(&parts, host, origin));
    }

    #[test]
    fn wall_steps_in_either_direction_block_authorization() {
        for wall in [
            SystemTime::now() - 60 * SECOND,
            SystemTime::now() + 60 * SECOND,
        ] {
            let mut clock = Clock {
                wall,
                ..Clock::sample()
            };
            assert!(!clock.stable());
            clock.wall = SystemTime::now();
            clock.monotonic = Instant::now();
            assert!(!clock.stable());
        }
    }
}
