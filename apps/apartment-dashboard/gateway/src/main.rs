mod access;
mod assets;
mod feed;
mod office;
mod package;
mod probe;
mod server;

use access::Access;
use anyhow::{Context, Result, bail, ensure};
use std::{
    env,
    io::{self, IsTerminal, Write},
    path::Path,
    process::ExitCode,
};

const SOCKET: &str = "/run/lan/display.sock";
const DATABASE: &str = "/state/viewers";

fn hex(bytes: &[u8]) -> String {
    const DIGITS: &[u8] = b"0123456789abcdef";
    let mut text = String::with_capacity(bytes.len() * 2);
    for &byte in bytes {
        text.push(DIGITS[(byte >> 4) as usize] as char);
        text.push(DIGITS[(byte & 15) as usize] as char);
    }
    text
}

fn authority(origin: &str) -> Result<&str> {
    let host = origin.strip_prefix("https://").context("expected HTTPS")?;
    let (_, suffix) = host.rsplit_once('.').context("expected DNS name")?;
    ensure!(host.len() <= 253 && suffix.starts_with(|c: char| c.is_ascii_lowercase()));
    for label in host.split('.') {
        ensure!(
            (1..=63).contains(&label.len())
                && !label.starts_with('-')
                && !label.ends_with('-')
                && label
                    .bytes()
                    .all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || c == b'-')
        );
    }
    Ok(host)
}

fn frame_parent(host: &str, origin: String) -> Result<Option<String>> {
    if origin.is_empty() {
        return Ok(None);
    }
    let sibling = authority(&origin)?;
    let (_, parent) = host.split_once('.').context("missing parent")?;
    ensure!(
        parent.contains('.')
            && sibling != host
            && sibling.split_once('.').is_some_and(|(_, p)| p == parent),
        "expected a distinct sibling origin"
    );
    Ok(Some(origin))
}

fn ha_origin(host: &str) -> Result<Option<String>> {
    let origin = match env::var("DISPLAY_HA_ORIGIN") {
        Ok(value) => value,
        Err(env::VarError::NotPresent) => return Ok(None),
        Err(error) => return Err(error.into()),
    };
    frame_parent(host, origin)
}

async fn run() -> Result<()> {
    let args: Vec<_> = env::args().skip(1).collect();
    let operator = || Access::open(Path::new(DATABASE));
    match args.as_slice() {
        [cmd, origin, revision] if cmd == "serve" => server::serve(origin, revision).await,
        [cmd, revision] if cmd == "office" => office::serve(revision).await,
        [cmd] if cmd == "office-health" => office::health(None).await,
        [cmd, origin, revision] if cmd == "control" => office::control(origin, revision).await,
        [cmd, origin] if cmd == "control-health" => office::health(Some(origin)).await,
        [cmd, origin] if matches!(cmd.as_str(), "health" | "ready") => {
            probe::check(origin, cmd == "ready").await
        }
        [cmd, viewer, seconds] if cmd == "issue" => {
            ensure!(!io::stdout().is_terminal() && seconds.bytes().all(|c| c.is_ascii_digit()));
            let code = operator()?.issue(viewer, seconds.parse()?)?;
            writeln!(io::stdout().lock(), "{code}")?;
            Ok(())
        }
        [cmd, viewer] if cmd == "revoke" => operator()?.revoke(viewer),
        [cmd, rest @ ..] if cmd == "status" && rest.len() <= 1 => {
            let status = operator()?.status(rest.first().map(String::as_str))?;
            writeln!(io::stdout().lock(), "{status}")?;
            Ok(())
        }
        _ => bail!("invalid arguments"),
    }
}

fn main() -> ExitCode {
    // Never let panic payloads or argument parser diagnostics reach container logs.
    std::panic::set_hook(Box::new(|_| eprintln!("Gateway failure")));
    // SAFETY: set the creation mask before starting any threads. These POSIX
    // identity queries have no preconditions and do not change credentials.
    let permitted = unsafe {
        libc::umask(0o077);
        libc::getuid() == 10001
            && libc::geteuid() == 10001
            && libc::getgid() == 10001
            && libc::getegid() == 10001
    };
    if permitted
        && tokio::runtime::Builder::new_multi_thread()
            .enable_all()
            .build()
            .is_ok_and(|runtime| runtime.block_on(run()).is_ok())
    {
        ExitCode::SUCCESS
    } else {
        eprintln!("Gateway operation failed");
        ExitCode::FAILURE
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_an_exact_https_sibling_can_frame_the_viewer() -> Result<()> {
        let host = "display.lan.test";
        assert_eq!(frame_parent(host, String::new())?, None);
        let ha = "https://ha.lan.test";
        assert_eq!(frame_parent(host, ha.into())?.as_deref(), Some(ha));
        assert!(frame_parent("display.test", "https://ha.test".into()).is_err());
        for origin in [
            "https://display.lan.test",
            "https://lan.test",
            "https://ha.test",
            "https://ha.other.test",
            "https://ha.sub.lan.test",
            "https://ha.lan.test.evil.test",
            "https://*.lan.test",
            "https://ha.lan.test:443",
            "https://ha.lan.test/",
            "https://ha.lan.test?x",
            "https://ha.lan.test#x",
            "https://a@ha.lan.test",
            "https://HA.lan.test",
            "http://ha.lan.test",
            " https://ha.lan.test",
            "https://ha.lan.test.",
            "https://-ha.lan.test",
            "https://ha.lan.test https://evil.lan.test",
            "https://ha.lan.test; script-src *",
            "https://ha.lan.test\r\nX-Injected: 1",
        ] {
            assert!(frame_parent(host, origin.into()).is_err());
        }
        Ok(())
    }

    #[test]
    fn only_canonical_https_dns_origins() {
        assert_eq!(
            authority("https://display-2.lan.example.test").unwrap(),
            "display-2.lan.example.test"
        );
        for input in [
            "http://display.test",
            "https://localhost",
            "https://127.0.0.1",
            "https://a.test:443",
            "https://Display.test",
            "https://a.test.",
            "https://a..test",
            "https://-a.test",
            "https://a-.test",
            "https://a.test/",
            "https://user@a.test",
            "https://a.test\r\nHost: b.test",
        ] {
            assert!(authority(input).is_err());
        }
    }
}
