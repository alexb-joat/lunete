// SPDX-License-Identifier: FSL-1.1-ALv2
// SPDX-FileCopyrightText: 2026 Alex Bubnov
//! What the Lunete app decides, without its window: which Lunete to show, how to start one and stop it, and what a
//! second launch does. The app never stops or restarts a Lunete it didn't start.
mod instance;
mod own;

pub use instance::Instance;
pub use own::Own;

use std::ffi::{OsStr, OsString};
use std::io::{Read, Write};
use std::net::{Ipv4Addr, SocketAddr, TcpListener, TcpStream};
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::time::{Duration, Instant};

pub const PORT: u16 = 8788; // the same default as `lunete watch`

/// What went wrong, for a person: one sentence, then what Lunete or the system said.
#[derive(Debug)]
pub struct Failure {
    pub what: String,
    pub details: String,
}

impl Failure {
    fn new(what: impl Into<String>, details: impl ToString) -> Self {
        Failure { what: what.into(), details: details.to_string() }
    }
}

/// Lunete's data folder: the one `given` in the environment, as a full path, because Lunete runs in this folder and not where
/// the app was started. Else ~/.lunete, see `data_folder`.
pub fn data_home(given: Option<OsString>, user: &Path, python: &OsStr) -> PathBuf {
    match given {
        Some(given) => std::path::absolute(&given).unwrap_or(given.into()),
        None => data_folder(user.join(".lunete"), python),
    }
}

/// How this computer runs Lunete.
pub struct Setup {
    pub home: PathBuf,         // Lunete's data folder
    pub python: Vec<OsString>, // the command that `watch` and `pair` are added to: python3 -m lunete
    pub env: Vec<(OsString, OsString)>,
    pub port: u16,
    pub patience: Duration, // for a start on a slow computer
}

/// The Lunete the window shows.
pub enum Lunete {
    /// It was running already, so it stays running.
    Theirs { port: u16 },
    /// The app started it, so the app stops it.
    Ours(Own),
}

impl Lunete {
    pub fn port(&self) -> u16 {
        match self {
            Lunete::Theirs { port } => *port,
            Lunete::Ours(own) => own.port,
        }
    }

    /// True when a Lunete the app started has ended by itself.
    pub fn died(&mut self) -> bool {
        match self {
            Lunete::Theirs { .. } => false,
            Lunete::Ours(own) => own.ended(),
        }
    }

    /// Starts our own again on the same port, so the open page finds it. Someone else's is left alone.
    pub fn start_again(&mut self, setup: &Setup) -> Result<(), Failure> {
        if let Lunete::Ours(own) = self {
            *own = Own::start(setup, &own.folder.clone(), own.port)?;
        }
        Ok(())
    }

    pub fn quit(self) {
        if let Lunete::Ours(own) = self {
            own.stop();
        }
    }
}

/// When a Lunete the app started ended by itself, to tell one bad moment from one that can't run.
#[derive(Default)]
pub struct Stops {
    last: Option<Instant>,
}

impl Stops {
    /// Notes a stop. True when it is the second within a minute: starting it once more wouldn't help.
    pub fn keeps_stopping(&mut self, now: Instant) -> bool {
        self.last.replace(now).is_some_and(|before| now.duration_since(before) < Duration::from_secs(60))
    }
}

impl Setup {
    /// The Lunete to show: the one that runs, or a new one in the folder it last watched. `pick` asks for a folder when
    /// there is none, and again with the reason when Lunete would refuse the answer; its None means the person closed the
    /// question, and then nothing starts.
    pub fn open(&self, mut pick: impl FnMut(Option<&str>) -> Option<PathBuf>) -> Result<Option<Lunete>, Failure> {
        let last = last(&self.home);
        if let Some(Last { port, pid, .. }) = last {
            if pid.is_none_or(watches) && answers(port) {
                return Ok(Some(Lunete::Theirs { port }));
            }
        }
        let known = last.and_then(|l| l.folder).filter(|f| f.is_dir());
        let mut answer = known.or_else(|| pick(None));
        while let Some(why) = answer.as_deref().and_then(refused) {
            answer = pick(Some(why));
        }
        let Some(folder) = answer else { return Ok(None) };
        let port = free_port(self.port)?;
        Own::start(self, &folder, port).map(|own| Some(Lunete::Ours(own)))
    }

    fn command(&self) -> Command {
        let mut c = Command::new(&self.python[0]);
        // Python looks for modules in its working folder first: from the watched project, a json.py there would run as ours.
        c.args(&self.python[1..]).envs(self.env.iter().map(|(k, v)| (k, v))).current_dir(&self.home);
        c
    }
}

/// Lunete's data folder in the home folder: `new`, unless only one from before the name Lunete is there. Lunete moves that
/// one at its first run, but only while there is no `new`, so ask it before the app makes that folder for its own files.
pub fn data_folder(new: PathBuf, python: &OsStr) -> PathBuf {
    if new.exists() || ![".hlidskjalv", ".arcade"].iter().any(|old| new.with_file_name(old).is_dir()) {
        return new;
    }
    let ask = "from lunete.__main__ import data_home; print(data_home())";
    let said = Command::new(python).args(["-c", ask]).current_dir("/").stdin(Stdio::null()).output();
    let said = said.map(|o| String::from_utf8_lossy(&o.stdout).trim().to_owned()).unwrap_or_default();
    if said.is_empty() { new } else { said.into() }
}

/// The last Lunete that started in this data folder. The record outlives a stopped one: ask `watches` and `answers` too.
struct Last {
    port: u16,
    pid: Option<u32>,
    folder: Option<PathBuf>,
}

fn last(home: &Path) -> Option<Last> {
    let text = std::fs::read_to_string(home.join("server.json")).ok()?;
    let v: serde_json::Value = serde_json::from_str(&text).ok()?;
    let port = u16::try_from(v["port"].as_u64()?).ok()?;
    let pid = v["pid"].as_u64().and_then(|p| u32::try_from(p).ok());
    Some(Last { port, pid, folder: v["folder"].as_str().map(PathBuf::from) })
}

/// True if `pid` is a `lunete watch`. When the one in the record is gone, a Lunete on its port belongs to another data
/// folder or another person on this computer, and the window would show their work.
#[cfg(target_os = "linux")]
fn watches(pid: u32) -> bool {
    std::fs::read(format!("/proc/{pid}/cmdline")).is_ok_and(|line| line.split(|b| *b == 0).any(|arg| arg == b"watch"))
}

#[cfg(not(target_os = "linux"))]
fn watches(_: u32) -> bool {
    true // no /proc to ask
}

/// Why Lunete wouldn't watch this folder, by the same rule as check_folder in lunete/__main__.py; None when it would.
fn refused(folder: &Path) -> Option<&'static str> {
    let Ok(folder) = folder.canonicalize() else { return Some("That folder can't be opened. Pick another one.") };
    if folder.parent().is_none() {
        return Some("That is the whole drive. Lunete watches one project at a time: pick the project's own folder.");
    }
    if std::env::home_dir().and_then(|h| h.canonicalize().ok()).is_some_and(|h| h == folder) {
        return Some("That is your whole home folder. Lunete watches one project at a time: pick the project's own folder.");
    }
    None
}

/// True if a Lunete replies on this computer's `port`. A connection alone proves nothing, and neither does a reply
/// from another program, so its Server header has to say so.
pub fn answers(port: u16) -> bool {
    let limit = Duration::from_secs(2);
    let ask = || -> std::io::Result<Vec<u8>> {
        let mut s = TcpStream::connect_timeout(&SocketAddr::from((Ipv4Addr::LOCALHOST, port)), limit)?;
        s.set_read_timeout(Some(limit))?;
        s.set_write_timeout(Some(limit))?;
        write!(s, "GET /api/sso HTTP/1.0\r\nHost: 127.0.0.1:{port}\r\n\r\n")?;
        let (mut head, mut buf, end) = (Vec::new(), [0; 1024], Instant::now() + limit);
        while head.len() < 8192 && Instant::now() < end {
            match s.read(&mut buf)? {
                0 => break,
                n => head.extend_from_slice(&buf[..n]),
            }
            if head.windows(4).any(|w| w == b"\r\n\r\n") {
                break;
            }
        }
        Ok(head)
    };
    let Ok(head) = ask() else { return false };
    String::from_utf8_lossy(&head)
        .split("\r\n\r\n")
        .next()
        .unwrap_or("")
        .lines()
        .filter_map(|l| l.split_once(':'))
        .any(|(k, v)| k.eq_ignore_ascii_case("server") && v.trim().starts_with("lunete"))
}

/// The wanted port, or the first free one of the nine after it.
fn free_port(wanted: u16) -> Result<u16, Failure> {
    let last = wanted.saturating_add(9);
    (wanted..=last).find(|p| TcpListener::bind((Ipv4Addr::LOCALHOST, *p)).is_ok()).ok_or_else(|| {
        Failure::new(
            format!("Ports {wanted} to {last} are all taken by other programs."),
            "Close one of them, or set LUNETE_PORT to a free port.",
        )
    })
}

/// A one-time link that opens the page on `port` already paired, from Lunete's own `pair` command.
pub fn pair(setup: &Setup, port: u16) -> Result<String, Failure> {
    let failed = |details: String| Failure::new("Lunete runs, but the window couldn't be paired with it.", details);
    let out = setup.command().arg("pair").stdin(Stdio::null()).output().map_err(|e| failed(e.to_string()))?;
    let text = String::from_utf8_lossy(&out.stdout);
    let start = format!("http://127.0.0.1:{port}/#pair=");
    text.lines()
        .map(str::trim)
        .find(|l| l.starts_with(&start))
        .map(str::to_owned)
        .ok_or_else(|| failed(String::from_utf8_lossy(&out.stderr).trim().to_owned()))
}
