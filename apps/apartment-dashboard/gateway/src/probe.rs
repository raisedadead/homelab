//! Exercise the same socket and viewer routes as the TLS terminator, never a TCP endpoint.

use std::{collections::HashSet, path::Path, time::Duration};

use anyhow::{Context, Result, anyhow, bail, ensure};
use axum::http::{HeaderValue, Request, Response, StatusCode, header, request::Builder};
use futures_util::TryStreamExt;
use http_body_util::{BodyExt, Empty, Limited};
use hyper::{
    body::{Bytes, Incoming},
    client::conn::http1,
};
use hyper_util::rt::TokioIo;
use serde::Deserialize;
use tokio::{
    net::UnixStream,
    task::spawn_blocking,
    time::{Instant, timeout, timeout_at},
};
use tokio_tungstenite::{
    client_async_with_config,
    tungstenite::{Message, client::IntoClientRequest, protocol::WebSocketConfig},
};

use crate::{DATABASE, SOCKET, access::Access, authority};

struct Probe<'a> {
    origin: &'a str,
    host: &'a str,
}

#[derive(Deserialize, PartialEq)]
struct Device<'a> {
    id: &'a str,
}

#[derive(Deserialize)]
struct Roster<'a> {
    #[serde(borrow)]
    devices: Vec<Device<'a>>,
}

impl Probe<'_> {
    async fn get(&self, request: Builder, expected: StatusCode) -> Result<Response<Incoming>> {
        let request = request
            .header(header::HOST, self.host)
            .header(header::ORIGIN, self.origin)
            .header(header::CONNECTION, "close")
            .body(Empty::<Bytes>::new())?;
        let socket = UnixStream::connect(SOCKET).await?;
        let (mut client, connection) = http1::handshake(TokioIo::new(socket)).await?;
        tokio::spawn(connection);
        let response = client.send_request(request).await?;
        ensure!(response.status() == expected, "unexpected status");
        ensure!(
            response
                .headers()
                .get_all(header::CACHE_CONTROL)
                .iter()
                .eq(["no-store"]),
            "unsafe caching"
        );
        Ok(response)
    }

    async fn denied(&self, cookie: Option<HeaderValue>) -> Result<()> {
        let mut request = Request::get("/roster.json");
        if let Some(cookie) = cookie {
            request = request.header(header::COOKIE, cookie);
        }
        self.get(request, StatusCode::UNAUTHORIZED).await?;
        Ok(())
    }

    async fn paired(&self, grant: &str) -> Result<HeaderValue> {
        let mut auth = HeaderValue::from_maybe_shared(Bytes::from(format!("Pair {grant}")))?;
        auth.set_sensitive(true);
        let pair = || {
            Request::get("/pair")
                .header("sec-fetch-site", "same-origin")
                .header(header::AUTHORIZATION, auth.clone())
        };
        let response = self.get(pair(), StatusCode::OK).await?;
        let mut cookies = response.headers().get_all(header::SET_COOKIE).iter();
        let session = cookies
            .next()
            .context("missing cookie")?
            .to_str()?
            .strip_suffix("; Secure; HttpOnly; Path=/; SameSite=Strict")
            .context("unsafe cookie")?;
        ensure!(
            cookies.next().is_none() && session.starts_with("__Host-display="),
            "unexpected cookie"
        );
        let mut cookie = HeaderValue::from_str(session)?;
        cookie.set_sensitive(true);
        self.get(pair(), StatusCode::FORBIDDEN).await?;

        let request = Request::get("/roster.json").header(header::COOKIE, cookie.clone());
        let response = self.get(request, StatusCode::OK).await?;
        let body = Limited::new(response.into_body(), 10 * 1024 * 1024)
            .collect()
            .await
            .map_err(|_| anyhow!("invalid roster body"))?
            .to_bytes();
        let roster: Roster<'_> = serde_json::from_slice(&body)?;
        let mut ids = HashSet::with_capacity(roster.devices.len());
        ensure!(
            !roster.devices.is_empty() && roster.devices.iter().all(|d| ids.insert(d.id)),
            "invalid roster"
        );
        self.live(&cookie, &roster.devices).await?;
        Ok(cookie)
    }

    async fn live(&self, cookie: &HeaderValue, devices: &[Device<'_>]) -> Result<()> {
        let mut request = format!("ws://{}/v1", self.host).into_client_request()?;
        request
            .headers_mut()
            .insert(header::ORIGIN, self.origin.parse()?);
        request.headers_mut().insert(header::COOKIE, cookie.clone());
        let config = WebSocketConfig::default()
            .max_message_size(Some(262144))
            .max_frame_size(Some(262144));
        let socket = UnixStream::connect(SOCKET).await?;
        let (mut stream, _) = client_async_with_config(request, socket, Some(config)).await?;
        loop {
            match stream.try_next().await? {
                Some(Message::Text(text)) => {
                    // A recovering feed starts with null. Only a complete live snapshot counts.
                    if let Some(frame) = serde_json::from_str::<Option<Vec<Device<'_>>>>(&text)? {
                        ensure!(frame == devices, "unexpected snapshot");
                        stream.close(None).await?;
                        return Ok(());
                    }
                }
                Some(Message::Ping(_) | Message::Pong(_)) => continue,
                _ => bail!("missing snapshot"),
            }
        }
    }
}

fn issue() -> Result<(Access, String, String)> {
    let mut random = [0; 16];
    getrandom::fill(&mut random).map_err(|_| anyhow!("no entropy"))?;
    let viewer = format!("release-{:032x}", u128::from_be_bytes(random));
    let access = Access::open(Path::new(DATABASE))?;
    let grant = access.issue(&viewer, 60)?;
    Ok((access, viewer, grant))
}

pub async fn check(origin: &str, full: bool) -> Result<()> {
    let probe = Probe {
        origin,
        host: authority(origin)?,
    };
    let deadline = Instant::now() + Duration::from_secs(24);
    timeout(Duration::from_secs(2), probe.denied(None)).await??;
    if !full {
        return Ok(());
    }

    let (access, viewer, grant) = spawn_blocking(issue).await??;
    // Limit the whole exchange, not each frame. Reserve time for cleanup and never
    // cancel a database write or propagate a pairing failure before revocation.
    let paired = timeout_at(deadline - Duration::from_secs(4), probe.paired(&grant)).await;
    spawn_blocking(move || access.revoke(&viewer)).await??;
    // Handshake failures may contain response headers; keep them inside the probe.
    let cookie = paired?.map_err(|_| anyhow!("readiness failed"))?;
    timeout_at(deadline, probe.denied(Some(cookie))).await?
}
