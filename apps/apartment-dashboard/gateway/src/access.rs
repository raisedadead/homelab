use std::{
    fs::{File, Metadata},
    io::ErrorKind,
    os::unix::fs::{FileExt, MetadataExt, OpenOptionsExt},
    path::{Path, PathBuf},
    sync::{Mutex, TryLockError},
    thread,
    time::{Duration, Instant, SystemTime, UNIX_EPOCH},
};

use anyhow::{Context, Result, bail, ensure};
use base64::{Engine, engine::general_purpose::URL_SAFE_NO_PAD};
use redb::{
    ConcurrencyMode, Database, ReadableTable, TableDefinition, TransactionError, WriteTransaction,
    backends::FileBackend,
};
use sha2::{Digest, Sha256};

// Unix nanoseconds. Keep subsecond clock steps visible between authorizations.
const SECOND: u128 = 1_000_000_000;
const MIN_CLOCK: u128 = 1_735_689_600 * SECOND; // 2025-01-01 UTC
const CHECKPOINT: u128 = 60 * SECOND;
const IDLE_LIMIT: u128 = 12 * 3600 * SECOND;
const CODE_LIFETIME: u128 = 300 * SECOND;
const MAX_LIFETIME: u64 = 30 * 86400;

const POLICY: TableDefinition<(), (&str, u128)> = TableDefinition::new("policy");
const LATEST: TableDefinition<(), u128> = TableDefinition::new("latest");
const VIEWERS: TableDefinition<&str, ()> = TableDefinition::new("viewers");
// Digest -> (viewer, deadline, requested lifetime for codes / last activity for sessions).
const CODES: TableDefinition<&[u8; 32], (&str, u128, u128)> = TableDefinition::new("codes");
const SESSIONS: TableDefinition<&[u8; 32], (&str, u128, u128)> = TableDefinition::new("sessions");
const REVOCATIONS: TableDefinition<u64, (&str, Option<u128>)> = TableDefinition::new("revocations");

pub struct Access {
    path: PathBuf,
    store: Mutex<Option<Store>>,
    #[cfg(test)]
    time: Option<u128>,
}

struct Store {
    db: Database,
    identity: (u64, u64),
    epoch: Option<u128>,
    latest: u128,
}

enum Actor {
    Operator,
    Gateway,
    Superseded,
}

fn check_directory(path: &Path) -> Result<u32> {
    let dir = path
        .parent()
        .context("missing state directory")?
        .symlink_metadata()?;
    // SAFETY: POSIX identity queries take no arguments and have no preconditions.
    let (uid, effective) = unsafe { (libc::getuid(), libc::geteuid()) };
    ensure!(
        dir.is_dir() && dir.mode() & 0o7777 == 0o700 && dir.uid() == uid && uid == effective,
        "unsafe state directory"
    );
    Ok(uid)
}

fn identity(info: Metadata, uid: u32) -> Result<(u64, u64)> {
    ensure!(
        info.is_file() && info.nlink() == 1 && info.mode() & 0o7777 == 0o600 && info.uid() == uid,
        "unsafe viewer database"
    );
    Ok((info.dev(), info.ino()))
}

impl Store {
    fn open(path: &Path, create: bool) -> Result<Option<Self>> {
        let uid = check_directory(path)?;
        let file = match File::options()
            .read(true)
            .write(true)
            .create_new(create)
            .mode(0o600)
            .custom_flags(libc::O_NOFOLLOW | libc::O_NONBLOCK)
            .open(path)
        {
            Ok(file) => file,
            Err(e) if !create && e.kind() == ErrorKind::NotFound => return Ok(None),
            Err(e) => return Err(e.into()),
        };
        let identity = identity(file.metadata()?, uid)?;
        if !create {
            // create_with_backend initializes empty files. Never offer it an existing
            // empty, SQLite or otherwise unrelated file, even during a new bind.
            let mut prefix = [0; 4];
            file.read_exact_at(&mut prefix, 0)?;
            ensure!(&prefix == b"redb", "unsupported viewer database");
        }
        let db = Database::builder()
            .set_concurrency_mode(ConcurrencyMode::MultiWriter)
            .set_check_integrity_on_open(true)
            .set_cache_size(4 * 1024 * 1024)
            .create_with_backend(FileBackend::new(file))?;
        Ok(Some(Self {
            db,
            identity,
            epoch: None,
            latest: MIN_CLOCK,
        }))
    }
}

fn url_safe(byte: u8) -> bool {
    byte.is_ascii_alphanumeric() || matches!(byte, b'_' | b'-')
}

fn validate(viewer: &str) -> Result<()> {
    ensure!(
        (1..=64).contains(&viewer.len())
            && viewer.as_bytes()[0].is_ascii_alphanumeric()
            && viewer.bytes().all(url_safe),
        "invalid viewer"
    );
    Ok(())
}

fn random<const N: usize>() -> Result<[u8; N]> {
    let mut bytes = [0; N];
    getrandom::fill(&mut bytes)?;
    Ok(bytes)
}

fn digest(value: &str) -> [u8; 32] {
    Sha256::digest(value.as_bytes()).into()
}

fn active(now: u128, expires: u128, seen: u128) -> bool {
    now < expires && now < seen + IDLE_LIMIT
}

fn clear_grants(tx: &WriteTransaction) -> Result<bool> {
    let codes = tx.delete_table(CODES)?;
    let sessions = tx.delete_table(SESSIONS)?;
    Ok(codes || sessions)
}

impl Access {
    pub fn open(path: &Path) -> Result<Self> {
        Ok(Self {
            path: path.to_owned(),
            store: Mutex::new(Store::open(path, false)?),
            #[cfg(test)]
            time: None,
        })
    }

    // A single contention budget for this handle's state and redb's interprocess
    // writer lock. No transaction lives beyond one synchronous operation.
    fn write<T>(
        &self,
        create: bool,
        f: impl FnOnce(&mut Store, WriteTransaction, bool) -> Result<T>,
    ) -> Result<T> {
        let start = Instant::now();
        let pause = || -> Result<()> {
            ensure!(
                start.elapsed() < Duration::from_secs(1),
                "viewer database busy"
            );
            thread::sleep(Duration::from_millis(2));
            Ok(())
        };
        let mut slot = loop {
            match self.store.try_lock() {
                Ok(slot) => break slot,
                Err(TryLockError::WouldBlock) => pause()?,
                Err(TryLockError::Poisoned(_)) => bail!("viewer state unavailable"),
            }
        };
        let fresh = slot.is_none() && create;
        if slot.is_none() {
            *slot = Store::open(&self.path, create)?;
        }
        let store = slot
            .as_mut()
            .context("start gateway before managing viewers")?;
        let tx = loop {
            match store.db.try_begin_write() {
                Ok(tx) => break tx,
                Err(TransactionError::WouldBlock) => pause()?,
                Err(e) => return Err(e.into()),
            }
        };
        let uid = check_directory(&self.path)?;
        ensure!(
            identity(self.path.symlink_metadata()?, uid)? == store.identity,
            "viewer database replaced"
        );
        f(store, tx, fresh)
    }

    pub fn bind(&self, policy: &str) -> Result<()> {
        ensure!(
            policy.len() == 64
                && policy
                    .bytes()
                    .all(|c| matches!(c, b'0'..=b'9' | b'a'..=b'f')),
            "invalid policy"
        );
        self.write(true, |store, tx, fresh| {
            let mut policies = tx.open_table(POLICY)?;
            if fresh {
                tx.open_table(LATEST)?.insert((), MIN_CLOCK)?;
            } else {
                let current = policies.get(())?.context("uninitialized viewer database")?;
                let (previous, epoch) = current.value();
                if previous == policy {
                    store.epoch = Some(epoch);
                    return Ok(());
                }
                clear_grants(&tx)?;
                tx.delete_table(VIEWERS)?;
            }
            // Reverting to an earlier digest must not re-admit the old process.
            let epoch = u128::from_le_bytes(random()?);
            policies.insert((), (policy, epoch))?;
            drop(policies);
            tx.commit()?;
            store.epoch = Some(epoch);
            Ok(())
        })
    }

    // Return (result, changed) so reauthorizing a stream needn't commit every poll.
    fn transaction<T>(
        &self,
        f: impl FnOnce(&WriteTransaction, Option<u128>, Actor) -> Result<(T, bool)>,
    ) -> Result<T> {
        self.write(false, |store, tx, _| {
            let epoch = tx
                .open_table(POLICY)?
                .get(())?
                .context("gateway not bound")?
                .value()
                .1;
            let checkpoint = tx
                .open_table(LATEST)?
                .get(())?
                .context("missing clock")?
                .value();
            let actor = match store.epoch {
                None => Actor::Operator,
                Some(bound) if bound == epoch => Actor::Gateway,
                Some(_) => Actor::Superseded,
            };
            // Sample only after taking the writer lock, never in request-arrival order.
            let now = SystemTime::now()
                .duration_since(UNIX_EPOCH)
                .unwrap_or_default()
                .as_nanos();
            #[cfg(test)]
            let now = self.time.unwrap_or(now);
            store.latest = store.latest.max(checkpoint).max(now);
            let blocked = now < store.latest;
            let invalidated = blocked && clear_grants(&tx)?;
            let (result, changed) = f(&tx, (!blocked).then_some(now), actor)?;
            if invalidated || changed || store.latest >= checkpoint + CHECKPOINT {
                tx.open_table(LATEST)?.insert((), store.latest)?;
                tx.commit()?;
            } else {
                tx.abort()?;
            }
            Ok(result)
        })
    }

    pub fn issue(&self, viewer: &str, lifetime: u64) -> Result<String> {
        validate(viewer)?;
        ensure!((1..=MAX_LIFETIME).contains(&lifetime), "invalid lifetime");
        self.transaction(|tx, now, actor| {
            let (Some(now), Actor::Operator | Actor::Gateway) = (now, actor) else {
                return Ok((None, false));
            };
            let code = URL_SAFE_NO_PAD.encode(random::<16>()?);
            tx.open_table(VIEWERS)?.insert(viewer, ())?;
            let mut codes = tx.open_table(CODES)?;
            codes.retain(|_, (name, _, _)| name != viewer)?;
            ensure!(
                codes
                    .insert(
                        &digest(&code),
                        (viewer, now + CODE_LIFETIME, u128::from(lifetime) * SECOND)
                    )?
                    .is_none(),
                "duplicate code"
            );
            Ok((Some(code), true))
        })?
        .context("pairing unavailable")
    }

    // Return the same absolute lifetime (in seconds) used for the session deadline.
    pub fn redeem(&self, code: &str) -> Result<Option<(String, u128)>> {
        if code.len() != 22 || !code.bytes().all(url_safe) {
            return Ok(None);
        }
        self.transaction(|tx, now, actor| {
            let (Some(now), Actor::Gateway) = (now, actor) else {
                return Ok((None, false));
            };
            let mut codes = tx.open_table(CODES)?;
            let Some(grant) = codes.remove(&digest(code))? else {
                return Ok((None, false));
            };
            let (viewer, until, lifetime) = grant.value();
            if now >= until {
                return Ok((None, true));
            }
            let secret = URL_SAFE_NO_PAD.encode(random::<32>()?);
            let mut sessions = tx.open_table(SESSIONS)?;
            sessions.retain(|_, (name, _, _)| name != viewer)?;
            ensure!(
                sessions
                    .insert(&digest(&secret), (viewer, now + lifetime, now))?
                    .is_none(),
                "duplicate session"
            );
            Ok((Some((secret, lifetime / SECOND)), true))
        })
    }

    pub fn identify(&self, secret: &str) -> Result<Option<String>> {
        if secret.len() != 43 || !secret.bytes().all(url_safe) {
            return Ok(None);
        }
        self.transaction(|tx, now, actor| {
            let (Some(now), Actor::Gateway) = (now, actor) else {
                return Ok((None, false));
            };
            let hash = digest(secret);
            let mut sessions = tx.open_table(SESSIONS)?;
            let Some(session) = sessions.get(&hash)? else {
                return Ok((None, false));
            };
            let (viewer, expires, seen) = session.value();
            if !active(now, expires, seen) {
                drop(session);
                sessions.remove(&hash)?;
                return Ok((None, true));
            }
            let viewer = viewer.to_owned();
            drop(session);
            let refresh = now >= seen + CHECKPOINT;
            if refresh {
                sessions.insert(&hash, (viewer.as_str(), expires, now))?;
            }
            Ok((Some(viewer), refresh))
        })
    }

    pub fn revoke(&self, viewer: &str) -> Result<()> {
        validate(viewer)?;
        self.transaction(|tx, now, _| {
            if tx.open_table(VIEWERS)?.get(viewer)?.is_none() {
                return Ok((None, false));
            }
            tx.open_table(CODES)?
                .retain(|_, (name, _, _)| name != viewer)?;
            tx.open_table(SESSIONS)?
                .retain(|_, (name, _, _)| name != viewer)?;
            let mut log = tx.open_table(REVOCATIONS)?;
            let next = log.last()?.map_or(1, |(key, _)| key.value() + 1);
            log.insert(next, (viewer, now))?;
            Ok((Some(()), true))
        })?
        .context("unknown viewer")
    }

    pub fn status(&self, viewer: Option<&str>) -> Result<String> {
        if let Some(name) = viewer {
            validate(name)?;
        }
        self.transaction(|tx, now, _| {
            let selected = |name: &str| viewer.is_none_or(|v| v == name);
            let (mut pending, mut active_count, mut count, mut last) = (0, 0, 0, None);
            if let Some(now) = now {
                for row in tx.open_table(CODES)?.iter()? {
                    let (_, grant) = row?;
                    let (name, until, _) = grant.value();
                    if selected(name) && now < until { pending += 1; }
                }
                for row in tx.open_table(SESSIONS)?.iter()? {
                    let (_, session) = row?;
                    let (name, expires, seen) = session.value();
                    if selected(name) && active(now, expires, seen) { active_count += 1; }
                }
            }
            for row in tx.open_table(REVOCATIONS)?.iter()? {
                let (_, event) = row?;
                let (name, revoked) = event.value();
                if selected(name) {
                    count += 1;
                    last = last.max(revoked);
                }
            }
            let clock = if now.is_some() { "ok" } else { "blocked" };
            let last = last.map_or_else(|| "-".to_owned(), |time| (time / SECOND).to_string());
            Ok((format!("clock={clock} bound=1 pending={pending} active={active_count} revocations={count} last_revoked_unix={last}"), false))
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::{
        fs,
        os::unix::fs::{PermissionsExt, symlink},
        sync::Barrier,
    };
    use tempfile::TempDir;

    const START: u128 = 1_800_000_000 * SECOND;

    fn directory() -> Result<TempDir> {
        let dir = tempfile::tempdir()?;
        fs::set_permissions(dir.path(), fs::Permissions::from_mode(0o700))?;
        Ok(dir)
    }

    fn gateway(path: &Path, time: u128) -> Result<Access> {
        let mut access = Access::open(path)?;
        access.time = Some(time);
        access.bind(&"a".repeat(64))?;
        Ok(access)
    }

    #[test]
    fn one_redeemer_across_independent_handles() -> Result<()> {
        let dir = directory()?;
        let path = dir.path().join("viewers");
        let first = gateway(&path, START)?;
        let second = gateway(&path, START)?;
        let code = first.issue("wall", 60)?;
        let gate = Barrier::new(2);
        let redeem = |access: &Access| {
            gate.wait();
            access.redeem(&code)
        };
        let (a, b) = thread::scope(|scope| {
            let a = scope.spawn(|| redeem(&first));
            let b = redeem(&second);
            (a.join().unwrap(), b)
        });
        let (a, b) = (a?, b?);
        assert_ne!(a.is_some(), b.is_some());
        let (secret, lifetime) = a.or(b).unwrap();
        assert_eq!(lifetime, 60);
        assert_eq!(first.identify(&secret)?.as_deref(), Some("wall"));
        Ok(())
    }

    #[test]
    fn replacement_is_per_viewer_and_only_rotates_the_session_on_redemption() -> Result<()> {
        let dir = directory()?;
        let path = dir.path().join("viewers");
        let access = gateway(&path, START)?;
        let stale = access.issue("wall", 60)?;
        let current = access.issue("wall", 60)?;
        assert!(access.redeem(&stale)?.is_none());
        let (session, _) = access.redeem(&current)?.unwrap();
        let (second, _) = access.redeem(&access.issue("desk", 60)?)?.unwrap();
        let renewal = access.issue("wall", 60)?;
        for name in ["", "-wall", "two words", "../other", &"x".repeat(65)] {
            assert!(access.issue(name, 60).is_err());
        }
        for lifetime in [0, MAX_LIFETIME + 1] {
            assert!(access.issue("wall", lifetime).is_err());
        }
        assert_eq!(access.identify(&session)?.as_deref(), Some("wall"));
        let (replacement, _) = access.redeem(&renewal)?.unwrap();
        assert!(access.identify(&session)?.is_none());
        let pending = access.issue("wall", 60)?;
        assert!(access.status(Some("wall"))?.contains("pending=1 active=1"));
        access.revoke("wall")?;
        assert!(access.identify(&replacement)?.is_none());
        assert!(access.redeem(&pending)?.is_none());
        assert_eq!(access.identify(&second)?.as_deref(), Some("desk"));
        assert_eq!(
            access.status(None)?,
            "clock=ok bound=1 pending=0 active=1 revocations=1 last_revoked_unix=1800000000"
        );
        let bytes = fs::read(path)?;
        for value in [
            stale,
            current,
            session,
            second,
            renewal,
            replacement,
            pending,
        ] {
            assert!(
                !bytes
                    .windows(value.len())
                    .any(|part| part == value.as_bytes())
            );
        }
        Ok(())
    }

    #[test]
    fn policy_rollback_fences_old_processes_but_keeps_revocation_history() -> Result<()> {
        let dir = directory()?;
        let path = dir.path().join("viewers");
        let old = gateway(&path, START)?;
        let mut operator = Access::open(&path)?;
        operator.time = Some(START);
        let grant = operator.issue("wall", 300)?;
        assert!(operator.redeem(&grant)?.is_none());
        let (session, _) = old.redeem(&grant)?.unwrap();
        let pending = operator.issue("desk", 300)?;
        operator.issue("retired", 300)?;
        operator.revoke("retired")?;
        let current = gateway(&path, START)?;
        assert_eq!(current.identify(&session)?.as_deref(), Some("wall"));
        assert!(current.bind(&"A".repeat(64)).is_err());
        for revision in ["b", "a"] {
            current.bind(&revision.repeat(64))?;
            assert!(current.identify(&session)?.is_none());
            assert!(current.redeem(&pending)?.is_none());
            let code = operator.issue("wall", 300)?;
            assert!(old.issue("wall", 300).is_err());
            assert!(old.redeem(&code)?.is_none());
            let (fresh, _) = current.redeem(&code)?.unwrap();
            assert!(old.identify(&fresh)?.is_none());
            assert_eq!(current.identify(&fresh)?.as_deref(), Some("wall"));
            assert!(operator.status(Some("retired"))?.contains("revocations=1 "));
        }
        Ok(())
    }

    #[test]
    fn absolute_and_idle_deadlines_survive_reopen() -> Result<()> {
        let dir = directory()?;
        let path = dir.path().join("viewers");
        let mut access = gateway(&path, START)?;
        let expired = access.issue("late", 30)?;
        let brief = access.issue("brief", 30)?;
        let redeemed = START + CODE_LIFETIME - SECOND;
        access.time = Some(redeemed);
        let (secret, lifetime) = access.redeem(&brief)?.unwrap();
        assert_eq!(lifetime, 30);
        access.time = Some(START + CODE_LIFETIME);
        assert!(access.redeem(&expired)?.is_none());
        access.time = Some(redeemed + 30 * SECOND - 1);
        assert_eq!(access.identify(&secret)?.as_deref(), Some("brief"));
        let start = redeemed + 30 * SECOND;
        let mut access = gateway(&path, start)?;
        assert!(access.identify(&secret)?.is_none());
        let (idle, lifetime) = access
            .redeem(&access.issue("idle", MAX_LIFETIME)?)?
            .unwrap();
        assert_eq!(lifetime, u128::from(MAX_LIFETIME));
        let (busy, _) = access
            .redeem(&access.issue("busy", MAX_LIFETIME)?)?
            .unwrap();
        access.time = Some(start + IDLE_LIMIT - 1);
        assert_eq!(access.identify(&busy)?.as_deref(), Some("busy"));
        let access = gateway(&path, start + IDLE_LIMIT)?;
        assert!(access.identify(&idle)?.is_none());
        assert_eq!(access.identify(&busy)?.as_deref(), Some("busy"));
        Ok(())
    }

    #[test]
    fn clock_rollback_burns_grants_even_when_issue_is_denied() -> Result<()> {
        let dir = directory()?;
        let path = dir.path().join("viewers");
        let mut access = gateway(&path, 0)?;
        assert!(access.issue("wall", 300).is_err());
        access.time = Some(START);
        let (secret, _) = access.redeem(&access.issue("wall", 300)?)?.unwrap();
        let pending = access.issue("desk", 300)?;
        access.time = Some(START + CHECKPOINT);
        assert_eq!(access.identify(&secret)?.as_deref(), Some("wall"));
        let blocked = gateway(&path, START + CHECKPOINT - 1)?;
        assert!(blocked.issue("other", 300).is_err());
        assert!(access.identify(&secret)?.is_none());
        assert!(access.redeem(&pending)?.is_none());
        blocked.revoke("wall")?;
        assert_eq!(
            blocked.status(None)?,
            "clock=blocked bound=1 pending=0 active=0 revocations=1 last_revoked_unix=-"
        );
        let (secret, _) = access.redeem(&access.issue("wall", 300)?)?.unwrap();
        access.time = Some(START + CHECKPOINT + 10 * SECOND);
        assert_eq!(access.identify(&secret)?.as_deref(), Some("wall"));
        access.time = Some(START + CHECKPOINT + 9 * SECOND);
        assert!(access.identify(&secret)?.is_none());
        assert!(
            gateway(&path, START + CHECKPOINT + 11 * SECOND)?
                .identify(&secret)?
                .is_none()
        );
        Ok(())
    }

    #[test]
    fn only_bind_can_create_and_never_over_an_existing_file() -> Result<()> {
        let dir = directory()?;
        let path = dir.path().join("viewers");
        let operator = Access::open(&path)?;
        assert!(operator.issue("wall", 60).is_err());
        assert!(operator.status(None).is_err());
        assert!(operator.revoke("wall").is_err());
        assert!(!path.exists());
        for contents in [&b""[..], b"SQLite format 3\0legacy"] {
            fs::write(&path, contents)?;
            fs::set_permissions(&path, fs::Permissions::from_mode(0o600))?;
            assert!(gateway(&path, START).is_err());
            assert!(operator.bind(&"a".repeat(64)).is_err());
            assert_eq!(fs::read(&path)?, contents);
        }
        Ok(())
    }

    #[test]
    fn weakened_permissions_aliases_and_replacement_fail_closed() -> Result<()> {
        let dir = directory()?;
        let path = dir.path().join("viewers");
        let alias = dir.path().join("alias");
        let access = gateway(&path, START)?;
        let code = access.issue("wall", 60)?;
        fs::set_permissions(&path, fs::Permissions::from_mode(0o644))?;
        assert!(access.redeem(&code).is_err());
        fs::set_permissions(&path, fs::Permissions::from_mode(0o600))?;
        symlink(&path, &alias)?;
        assert!(Access::open(&alias).is_err());
        fs::remove_file(&alias)?;
        fs::hard_link(&path, &alias)?;
        assert!(Access::open(&alias).is_err());
        assert!(access.redeem(&code).is_err());
        fs::remove_file(&alias)?;
        fs::set_permissions(dir.path(), fs::Permissions::from_mode(0o750))?;
        assert!(access.redeem(&code).is_err());
        fs::set_permissions(dir.path(), fs::Permissions::from_mode(0o700))?;
        fs::rename(&path, &alias)?;
        let _replacement = gateway(&path, START)?;
        assert!(access.redeem(&code).is_err());
        Ok(())
    }
}
