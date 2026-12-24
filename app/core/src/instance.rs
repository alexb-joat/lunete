// SPDX-License-Identifier: FSL-1.1-ALv2
// SPDX-FileCopyrightText: 2026 Alex Bubnov
//! One window per data folder: a second launch asks the first to come forward, then ends.
use crate::Failure;
use std::fs::File;
use std::io::{Read, Write};
use std::os::unix::net::{UnixListener, UnixStream};
use std::path::Path;
use std::time::{Duration, Instant};

pub struct Instance {
    _lock: File, // held until the program ends, however it ends
}

impl Instance {
    /// Some for the first launch, whose `show` runs at every later one. None for a later one, which has asked already.
    /// `token` is what the desktop gave this launch to bring a window forward; a later launch hands it to the first, because
    /// without it Wayland leaves the window where it is.
    pub fn first(home: &Path, token: Option<&str>, show: impl Fn(Option<String>) + Send + 'static) -> Result<Option<Self>, Failure> {
        let failed = |e: std::io::Error| Failure::new("Lunete's data folder can't be used.", format!("{}: {e}", home.display()));
        std::fs::create_dir_all(home).map_err(failed)?;
        let sock = home.join("app.sock");
        let lock = File::create(home.join("app.lock")).map_err(failed)?;
        let end = Instant::now() + Duration::from_secs(3);
        // Taken, and nobody replies: the first one is still starting, or just ended. Both pass, so look at both again.
        while let Err(e) = lock.try_lock() {
            if let std::fs::TryLockError::Error(e) = e {
                return Err(failed(e));
            }
            match UnixStream::connect(&sock).and_then(|mut s| s.write_all(format!("show{}", token.unwrap_or("")).as_bytes())) {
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
                let mut said = String::new();
                if c.take(4096).read_to_string(&mut said).is_ok() {
                    if let Some(token) = said.strip_prefix("show") {
                        let sound = !token.is_empty() && token.bytes().all(|b| b.is_ascii_graphic());
                        show(sound.then(|| token.to_owned()));
                    }
                }
            }
        });
        Ok(Some(Instance { _lock: lock }))
    }
}
