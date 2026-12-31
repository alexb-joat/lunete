// SPDX-License-Identifier: FSL-1.1-ALv2
// SPDX-FileCopyrightText: 2026 Alex Bubnov
//! One window per data folder: a second launch asks the first to come forward, then ends.
use crate::Failure;
use std::ffi::OsStr;
use std::fs::File;
use std::io::{Read, Write};
use std::os::unix::ffi::OsStrExt;
use std::os::unix::net::{UnixListener, UnixStream};
use std::path::{Path, PathBuf};
use std::time::{Duration, Instant};

pub struct Instance {
    _lock: File, // held until the program ends, however it ends
}

impl Instance {
    /// Some for the first launch, whose `show` runs at every later one. None for a later one, which has asked already.
    /// `token` is what the desktop gave this launch to bring a window forward; a later launch hands it to the first, because
    /// without it Wayland leaves the window where it is. `folder` is the project this launch named, as a full path.
    pub fn first(
        home: &Path,
        token: Option<&str>,
        folder: Option<&Path>,
        show: impl Fn(Option<String>, Option<PathBuf>) + Send + 'static,
    ) -> Result<Option<Self>, Failure> {
        let failed = |e: std::io::Error| Failure::new("Lunete's data folder can't be used.", format!("{}: {e}", home.display()));
        std::fs::create_dir_all(home).map_err(failed)?;
        let sock = home.join("app.sock");
        let lock = File::create(home.join("app.lock")).map_err(failed)?;
        // "show", the token, and after a line break the folder. A window from before the folder was sent only comes forward.
        let mut ask = format!("show{}", token.filter(|t| sound(t.as_bytes())).unwrap_or("")).into_bytes();
        if let Some(folder) = folder {
            ask.push(b'\n');
            ask.extend(folder.as_os_str().as_bytes());
        }
        let end = Instant::now() + Duration::from_secs(3);
        // Taken, and nobody replies: the first one is still starting, or just ended. Both pass, so look at both again.
        while let Err(e) = lock.try_lock() {
            if let std::fs::TryLockError::Error(e) = e {
                return Err(failed(e));
            }
            match UnixStream::connect(&sock).and_then(|mut s| s.write_all(&ask)) {
                Ok(()) => return Ok(None),
                Err(e) if Instant::now() > end => {
                    return Err(Failure::new("Lunete is open already, but its window didn't reply.", e));
                }
                Err(_) => std::thread::sleep(Duration::from_millis(50)),
            }
        }
        let _ = std::fs::remove_file(&sock); // from a launch that crashed: we hold the lock, so nobody listens there
        let listener = UnixListener::bind(&sock).map_err(failed)?;
        std::thread::spawn(move || {
            for c in listener.incoming().flatten() {
                let _ = c.set_read_timeout(Some(Duration::from_secs(1)));
                let mut said = vec![];
                if c.take(8192).read_to_end(&mut said).is_ok() {
                    if let Some(said) = said.strip_prefix(b"show") {
                        let mut parts = said.splitn(2, |b| *b == b'\n'); // a folder's own name may have a line break too
                        let token = parts.next().filter(|t| sound(t)).map(|t| String::from_utf8_lossy(t).into_owned());
                        let folder = parts.next().filter(|f| f.starts_with(b"/")).map(|f| OsStr::from_bytes(f).into());
                        show(token, folder);
                    }
                }
            }
        });
        Ok(Some(Instance { _lock: lock }))
    }
}

fn sound(token: &[u8]) -> bool {
    !token.is_empty() && token.iter().all(u8::is_ascii_graphic)
}
