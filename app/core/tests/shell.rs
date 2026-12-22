// SPDX-License-Identifier: FSL-1.1-ALv2
// SPDX-FileCopyrightText: 2026 Alex Bubnov
//! The app's decisions against a stand-in Lunete (tests/stand_in.py): attach, start, a taken port, a server that dies,
//! quitting, a second launch. Every test has its own data folder, so a real Lunete on this computer is never touched.
use lunete_app_core::{answers, pair, Failure, Instance, Lunete, Setup};
use std::io::{Read, Write};
use std::net::TcpListener;
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::atomic::{AtomicU32, Ordering};
use std::sync::mpsc;
use std::time::{Duration, Instant};

static N: AtomicU32 = AtomicU32::new(0);

struct Scratch(PathBuf);

impl Scratch {
    fn new() -> Self {
        let n = N.fetch_add(1, Ordering::SeqCst);
        let dir = std::env::temp_dir().join(format!("lunete-app-{}-{n}", std::process::id()));
        std::fs::create_dir_all(dir.join("home")).unwrap();
        std::fs::create_dir_all(dir.join("project")).unwrap();
        Scratch(dir)
    }
    fn home(&self) -> PathBuf {
        self.0.join("home")
    }
    fn project(&self) -> PathBuf {
        self.0.join("project")
    }
    fn setup(&self, port: u16) -> Setup {
        let stand_in = Path::new(env!("CARGO_MANIFEST_DIR")).join("tests/stand_in.py");
        Setup {
            home: self.home(),
            python: vec!["python3".into(), stand_in.into()],
            env: vec![("LUNETE_HOME".into(), self.home().into())],
            port,
            patience: Duration::from_secs(20),
        }
    }
    fn record(&self, port: u16, folder: &Path) {
        let text = format!("{{\"port\": {port}, \"pid\": 1, \"folder\": {:?}, \"version\": \"0.8.2\"}}", folder);
        std::fs::write(self.home().join("server.json"), text).unwrap();
    }
}

impl Drop for Scratch {
    fn drop(&mut self) {
        let _ = std::fs::remove_dir_all(&self.0);
    }
}

/// A port nothing listens on now.
fn free_port() -> u16 {
    TcpListener::bind("127.0.0.1:0").unwrap().local_addr().unwrap().port()
}

fn wait_until(what: &str, mut ok: impl FnMut() -> bool) {
    let end = Instant::now() + Duration::from_secs(15);
    while !ok() {
        assert!(Instant::now() < end, "waited 15 s: {what}");
        std::thread::sleep(Duration::from_millis(50));
    }
}

/// Someone else's Lunete: started by the test, not by the app.
struct Theirs(Child);

impl Theirs {
    fn start(s: &Scratch, port: u16) -> Self {
        let setup = s.setup(port);
        let child = Command::new(&setup.python[0])
            .arg(&setup.python[1])
            .arg("watch")
            .arg(s.project())
            .args(["--no-open", "--port", &port.to_string()])
            .env("LUNETE_HOME", s.home())
            .stdin(Stdio::null())
            .stdout(Stdio::null())
            .spawn()
            .unwrap();
        wait_until("the other Lunete answers", || answers(port));
        Theirs(child)
    }
}

impl Drop for Theirs {
    fn drop(&mut self) {
        let _ = self.0.kill();
        let _ = self.0.wait();
    }
}

fn never() -> Option<PathBuf> {
    panic!("asked for a folder it already knows")
}

#[test]
fn attaches_to_a_running_lunete_and_leaves_it_running() {
    let s = Scratch::new();
    let port = free_port();
    let _theirs = Theirs::start(&s, port);
    let l = s.setup(free_port()).open(never).unwrap().unwrap();
    assert!(matches!(l, Lunete::Theirs { .. }));
    assert_eq!(l.port(), port);
    l.quit();
    assert!(answers(port), "quitting stopped a Lunete the app didn't start");
}

#[test]
fn starts_one_in_the_last_folder_and_stops_it_on_quit() {
    let s = Scratch::new();
    let port = free_port();
    s.record(free_port(), &s.project()); // outlives a stopped server
    let l = s.setup(port).open(never).unwrap().unwrap();
    assert!(matches!(l, Lunete::Ours(_)));
    let port = l.port();
    assert!(answers(port));
    let watched = std::fs::read_to_string(s.home().join("watched")).unwrap();
    assert_eq!(watched, s.project().to_str().unwrap());
    l.quit();
    assert!(!answers(port), "still answering after quit");
    assert!(s.home().join("ended-well").exists(), "it was killed instead of being asked to stop");
}

#[test]
fn the_first_run_asks_for_a_folder_and_no_answer_starts_nothing() {
    let s = Scratch::new();
    let port = free_port();
    assert!(s.setup(port).open(|| None).unwrap().is_none());
    assert!(!answers(port));
    let folder = s.project();
    let l = s.setup(port).open(|| Some(folder)).unwrap().unwrap();
    assert_eq!(l.port(), port);
    l.quit();
}

#[test]
fn asks_again_when_the_last_folder_is_gone() {
    let s = Scratch::new();
    s.record(free_port(), &s.0.join("deleted"));
    let folder = s.project();
    let mut asked = false;
    let l = s.setup(free_port()).open(|| { asked = true; Some(folder) }).unwrap().unwrap();
    l.quit();
    assert!(asked);
}

#[test]
fn another_program_on_the_port_is_not_lunete_and_the_next_port_is_used() {
    let s = Scratch::new();
    let other = TcpListener::bind("127.0.0.1:0").unwrap();
    let port = other.local_addr().unwrap().port();
    std::thread::spawn(move || {
        for c in other.incoming() {
            let mut c = c.unwrap();
            let _ = c.read(&mut [0; 1024]);
            let _ = c.write_all(b"HTTP/1.0 200 OK\r\nServer: other\r\nContent-Length: 2\r\n\r\n{}");
        }
    });
    s.record(port, &s.project());
    assert!(!answers(port), "took another program for Lunete");
    let l = s.setup(port).open(never).unwrap().unwrap();
    assert!(matches!(l, Lunete::Ours(_)));
    assert_ne!(l.port(), port);
    l.quit();
}

#[test]
fn a_port_that_accepts_and_never_replies_does_not_hang_the_start() {
    let silent = TcpListener::bind("127.0.0.1:0").unwrap();
    let port = silent.local_addr().unwrap().port();
    let t = Instant::now();
    assert!(!answers(port));
    assert!(t.elapsed() < Duration::from_secs(4), "{:?}", t.elapsed());
}

#[test]
fn a_start_that_fails_says_what_lunete_said() {
    let s = Scratch::new();
    let mut setup = s.setup(free_port());
    setup.env.push(("STAND_IN".into(), "refuse".into()));
    let folder = s.project();
    let Err(Failure { what, details }) = setup.open(|| Some(folder)) else { panic!("it started") };
    assert!(what.contains("Lunete stopped while starting"), "{what}");
    assert!(details.contains("Pick a project folder"), "{details}");
}

#[test]
fn a_start_that_never_answers_ends_and_leaves_nothing_behind() {
    let s = Scratch::new();
    let mut setup = s.setup(free_port());
    setup.env.push(("STAND_IN".into(), "mute".into()));
    setup.patience = Duration::from_secs(2);
    let folder = s.project();
    let Err(f) = setup.open(|| Some(folder)) else { panic!("it started") };
    assert!(f.what.contains("didn't answer"), "{}", f.what);
    let pid = std::fs::read_to_string(s.home().join("pid")).unwrap();
    assert!(!Path::new("/proc").join(pid).exists(), "left a Lunete behind");
}

#[test]
fn a_missing_python_is_named() {
    let s = Scratch::new();
    let mut setup = s.setup(free_port());
    setup.python = vec!["/nowhere/python3".into()];
    let folder = s.project();
    let Err(f) = setup.open(|| Some(folder)) else { panic!("it started") };
    assert!(f.details.contains("/nowhere/python3"), "{}", f.details);
}

#[test]
fn a_server_that_dies_is_noticed_and_starts_again_on_its_port() {
    let s = Scratch::new();
    let setup = s.setup(free_port());
    let folder = s.project();
    let mut l = setup.open(|| Some(folder)).unwrap().unwrap();
    let port = l.port();
    assert!(!l.died());
    let pid = std::fs::read_to_string(s.home().join("pid")).unwrap();
    Command::new("kill").args(["-9", &pid]).status().unwrap();
    wait_until("the app notices", || l.died());
    l.start_again(&setup).unwrap();
    assert_eq!(l.port(), port, "the open page would lose its address");
    assert!(answers(port));
    assert!(!l.died());
    l.quit();
}

#[test]
fn an_app_that_crashes_leaves_no_lunete_behind() {
    let s = Scratch::new();
    let folder = s.project();
    let l = s.setup(free_port()).open(|| Some(folder)).unwrap().unwrap();
    let port = l.port();
    let Lunete::Ours(own) = l else { panic!("not ours") };
    own.drop_the_line(); // what the system does to the pipe of a program that is gone
    wait_until("Lunete stops by itself", || !answers(port));
}

#[test]
fn the_pairing_link_is_for_the_port_in_use() {
    let s = Scratch::new();
    let port = free_port();
    let _theirs = Theirs::start(&s, port);
    let url = pair(&s.setup(port), port).unwrap();
    assert_eq!(url, format!("http://127.0.0.1:{port}/#pair=stand-in-code-0123456789"));
}

#[test]
fn a_second_launch_shows_the_first_window() {
    let s = Scratch::new();
    let (tx, rx) = mpsc::channel();
    let first = Instance::first(&s.home(), move || tx.send(()).unwrap()).unwrap();
    assert!(first.is_some());
    assert!(Instance::first(&s.home(), || panic!("the second one is asked to show itself")).unwrap().is_none());
    rx.recv_timeout(Duration::from_secs(5)).expect("the first window wasn't asked to come forward");
}

#[test]
fn a_crash_does_not_block_the_next_launch() {
    let s = Scratch::new();
    let sock = s.home().join("app.sock");
    drop(std::os::unix::net::UnixListener::bind(&sock).unwrap());
    assert!(sock.exists(), "nothing was left over, so this tests nothing");
    assert!(Instance::first(&s.home(), || {}).unwrap().is_some());
}
