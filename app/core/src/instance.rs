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
    pub fn first(home: &Path, show: impl Fn() + Send + 'static) -> Result<Option<Self>, Failure> {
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
            match UnixStream::connect(&sock).and_then(|mut s| s.write_all(b"show")) {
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
            for mut c in listener.incoming().flatten() {
                let _ = c.set_read_timeout(Some(Duration::from_secs(1)));
                let mut word = [0; 4];
                if c.read_exact(&mut word).is_ok() && &word == b"show" {
                    show();
                }
            }
        });
        Ok(Some(Instance { _lock: lock }))
    }
}
