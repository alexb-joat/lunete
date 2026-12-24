// SPDX-License-Identifier: FSL-1.1-ALv2
// SPDX-FileCopyrightText: 2026 Alex Bubnov
//! A Lunete the app started. It ends when its standard input closes, which also happens when the app crashes.
use crate::{answers, Failure, Setup};
use std::fs::{File, OpenOptions};
use std::path::{Path, PathBuf};
use std::process::{Child, ChildStdin, Stdio};
use std::time::{Duration, Instant};

const LOG: &str = "app.log"; // what Lunete printed, in its data folder; begun again at each start

pub struct Own {
    pub port: u16,
    pub folder: PathBuf,
    child: Child,
    line: Option<ChildStdin>,
}

impl Own {
    pub(crate) fn start(setup: &Setup, folder: &Path, port: u16) -> Result<Self, Failure> {
        let failed = |e: std::io::Error| {
            Failure::new("Lunete couldn't be started.", format!("{}: {e}", Path::new(&setup.python[0]).display()))
        };
        std::fs::create_dir_all(&setup.home).map_err(failed)?;
        let path = setup.home.join(LOG);
        let log = log_file(&path).map_err(failed)?;
        let mut child = setup
            .command()
            .arg("watch")
            .arg(folder)
            .args(["--no-open", "--until-stdin-closes", "--port", &port.to_string()])
            .stdin(Stdio::piped())
            .stdout(log.try_clone().map_err(failed)?)
            .stderr(log)
            .spawn()
            .map_err(failed)?;
        let line = child.stdin.take();
        let mut own = Own { port, folder: folder.to_owned(), child, line };
        let end = Instant::now() + setup.patience;
        loop {
            if own.ended() {
                return Err(Failure::new("Lunete stopped while starting.", tail(&path)));
            }
            if answers(port) {
                return Ok(own);
            }
            if Instant::now() > end {
                let secs = setup.patience.as_secs();
                return Err(Failure::new(format!("Lunete started but didn't answer within {secs} seconds."), tail(&path)));
            }
            std::thread::sleep(Duration::from_millis(50));
        }
    }

    pub fn ended(&mut self) -> bool {
        !matches!(self.child.try_wait(), Ok(None))
    }

    /// Closes Lunete's standard input, which asks it to finish.
    pub fn drop_the_line(mut self) {
        self.line = None;
        std::mem::forget(self);
    }

    pub fn stop(self) {} // see Drop

    /// Asks it to finish, and ends it if it hasn't after five seconds. Its port is free afterwards.
    pub(crate) fn end(&mut self) {
        self.line = None;
        let end = Instant::now() + Duration::from_secs(5);
        while !self.ended() && Instant::now() < end {
            std::thread::sleep(Duration::from_millis(20));
        }
        if !self.ended() {
            let _ = self.child.kill();
            let _ = self.child.wait();
        }
    }
}

impl Drop for Own {
    fn drop(&mut self) {
        self.end();
    }
}

fn log_file(path: &Path) -> std::io::Result<File> {
    let mut o = OpenOptions::new();
    o.write(true).create(true).truncate(true);
    #[cfg(unix)]
    std::os::unix::fs::OpenOptionsExt::mode(&mut o, 0o600); // it names folders
    o.open(path)
}

/// The last lines Lunete printed.
fn tail(path: &Path) -> String {
    let text = std::fs::read(path).map(|b| String::from_utf8_lossy(&b).into_owned()).unwrap_or_default();
    let lines: Vec<&str> = text.lines().collect();
    lines[lines.len().saturating_sub(12)..].join("\n")
}
