// SPDX-License-Identifier: FSL-1.1-ALv2
// SPDX-FileCopyrightText: 2026 Alex Bubnov
//! The app's decisions against a stand-in Lunete (tests/stand_in.py): attach, start, a taken port, a server that dies,
//! quitting, a second launch. Every test has its own data folder, so a real Lunete on this computer is never touched.
use lunete_app_core::{answers, asked, data_folder, data_home, pair, Asked, Failure, Instance, Lunete, Setup, Stops};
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
            folder: None,
            patience: Duration::from_secs(20),
        }
    }
    fn record(&self, port: u16, folder: &Path) {
        self.record_by(1, port, folder);
    }
    fn record_by(&self, pid: u32, port: u16, folder: &Path) {
        let text = format!("{{\"port\": {port}, \"pid\": {pid}, \"folder\": {:?}, \"version\": \"0.8.2\"}}", folder);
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

fn never(_: Option<&str>) -> Option<PathBuf> {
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
    assert!(s.setup(port).open(|_| None).unwrap().is_none());
    assert!(!answers(port));
    let folder = s.project();
    let l = s.setup(port).open(|_| Some(folder.clone())).unwrap().unwrap();
    assert_eq!(l.port(), port);
    l.quit();
}

/// Lunete refuses these two (check_folder in lunete/__main__.py), and the picker opens in the first.
#[test]
fn the_home_folder_or_a_whole_drive_is_asked_again_with_the_reason() {
    let s = Scratch::new();
    let mut answers = vec![s.project(), PathBuf::from("/"), std::env::home_dir().unwrap()];
    let mut said = vec![];
    let l = s.setup(free_port()).open(|why| { said.push(why.map(str::to_owned)); answers.pop() }).unwrap().unwrap();
    l.quit();
    assert_eq!(std::fs::read_to_string(s.home().join("watched")).unwrap(), s.project().to_str().unwrap());
    assert_eq!(said.len(), 3, "{said:?}");
    assert_eq!(said[0], None);
    assert!(said[1].as_ref().unwrap().contains("home folder"), "{said:?}");
    assert!(said[2].as_ref().unwrap().contains("drive"), "{said:?}");
}

#[test]
fn a_second_launch_without_a_token_and_one_that_makes_no_sense() {
    let s = Scratch::new();
    let (tx, rx) = mpsc::channel();
    let _first = Instance::first(&s.home(), None, None, move |token, _| tx.send(token).unwrap()).unwrap().unwrap();
    for bad in [None, Some(""), Some("a\0b"), Some("line\nbreak")] {
        assert!(Instance::first(&s.home(), bad, None, |_, _| {}).unwrap().is_none());
        assert_eq!(rx.recv_timeout(Duration::from_secs(5)).expect("not asked to come forward"), None, "{bad:?}");
    }
}

/// Two people on one computer, or two data folders: both want port 8788, and the record of a stopped Lunete stays.
#[test]
fn a_lunete_from_another_data_folder_on_the_last_port_is_not_shown() {
    let (mine, other) = (Scratch::new(), Scratch::new());
    let port = free_port();
    let mut gone = Command::new("true").spawn().unwrap(); // the Lunete that wrote the record
    gone.wait().unwrap();
    mine.record_by(gone.id(), port, &mine.project());
    let _theirs = Theirs::start(&other, port);
    let l = mine.setup(free_port()).open(never).unwrap().unwrap();
    assert!(matches!(l, Lunete::Ours(_)), "shows the Lunete of another data folder");
    assert_ne!(l.port(), port);
    l.quit();
    assert!(answers(port), "stopped someone else's Lunete");
}

/// Lunete is started inside its data folder, so a relative one would name a second folder in there.
#[test]
fn a_relative_data_folder_is_one_folder() {
    let here = std::env::current_dir().unwrap();
    assert_eq!(data_home(Some("try".into()), Path::new("/nowhere"), "no-python".as_ref()), here.join("try"));
}

#[test]
fn asks_again_when_the_last_folder_is_gone() {
    let s = Scratch::new();
    s.record(free_port(), &s.0.join("deleted"));
    let folder = s.project();
    let mut asked = false;
    let l = s.setup(free_port()).open(|_| { asked = true; Some(folder.clone()) }).unwrap().unwrap();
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
    let Err(Failure { what, details }) = setup.open(|_| Some(folder.clone())) else { panic!("it started") };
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
    let Err(f) = setup.open(|_| Some(folder.clone())) else { panic!("it started") };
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
    let Err(f) = setup.open(|_| Some(folder.clone())) else { panic!("it started") };
    assert!(f.details.contains("/nowhere/python3"), "{}", f.details);
}

#[test]
fn a_server_that_dies_is_noticed_and_starts_again_on_its_port() {
    let s = Scratch::new();
    let setup = s.setup(free_port());
    let folder = s.project();
    let mut l = setup.open(|_| Some(folder.clone())).unwrap().unwrap();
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
fn one_stop_right_after_the_start_is_forgiven_and_two_within_a_minute_are_not() {
    let (start, s) = (Instant::now(), Duration::from_secs);
    let mut stops = Stops::default();
    assert!(!stops.keeps_stopping(start + s(5)), "gave up at the first stop");
    assert!(!stops.keeps_stopping(start + s(70)), "65 s apart");
    assert!(stops.keeps_stopping(start + s(100)), "30 s apart");
}

#[test]
fn an_app_that_crashes_leaves_no_lunete_behind() {
    let s = Scratch::new();
    let folder = s.project();
    let l = s.setup(free_port()).open(|_| Some(folder.clone())).unwrap().unwrap();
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
    let first = Instance::first(&s.home(), None, None, move |token, _| tx.send(token).unwrap()).unwrap();
    assert!(first.is_some());
    assert!(Instance::first(&s.home(), Some("kwin-42"), None, |_, _| panic!("the second one is asked to show itself")).unwrap().is_none());
    let token = rx.recv_timeout(Duration::from_secs(5)).expect("the first window wasn't asked to come forward");
    assert_eq!(token.as_deref(), Some("kwin-42"), "without the token the desktop leaves the first window behind the others");
}

#[test]
fn a_crash_does_not_block_the_next_launch() {
    let s = Scratch::new();
    let sock = s.home().join("app.sock");
    drop(std::os::unix::net::UnixListener::bind(&sock).unwrap());
    assert!(sock.exists(), "nothing was left over, so this tests nothing");
    assert!(Instance::first(&s.home(), None, None, |_, _| {}).unwrap().is_some());
}

#[test]
fn a_folder_from_before_the_name_lunete_is_moved_by_lunete_itself() {
    let s = Scratch::new();
    let (new, old) = (s.0.join(".lunete"), s.0.join(".hlidskjalv"));
    let python = s.0.join("python");
    let answer = |text: &str| {
        std::fs::write(&python, text).unwrap();
        std::fs::set_permissions(&python, std::os::unix::fs::PermissionsExt::from_mode(0o700)).unwrap();
    };
    answer("#!/bin/sh\nexit 9\n");
    assert_eq!(data_folder(new.clone(), python.as_os_str()), new); // nothing old: Lunete isn't asked
    std::fs::create_dir(&old).unwrap();
    assert_eq!(data_folder(new.clone(), python.as_os_str()), new); // it couldn't say
    assert!(!new.exists());
    answer(&format!("#!/bin/sh\necho {}\n", old.display())); // it couldn't move it, so it uses the old one
    assert_eq!(data_folder(new.clone(), python.as_os_str()), old);
    answer(&format!("#!/bin/sh\nmv {} {} && echo {}\n", old.display(), new.display(), new.display()));
    assert_eq!(data_folder(new.clone(), python.as_os_str()), new);
    assert!(new.is_dir());
}

fn watched(s: &Scratch) -> PathBuf {
    std::fs::read_to_string(s.home().join("watched")).unwrap().into()
}

/// A second project beside the first, by its full path without links, as the app keeps it.
fn other(s: &Scratch, name: &str) -> PathBuf {
    std::fs::create_dir_all(s.0.join(name)).unwrap();
    s.0.join(name).canonicalize().unwrap()
}

#[test]
fn a_folder_given_at_the_start_wins_over_the_last_one() {
    let s = Scratch::new();
    s.record(free_port(), &s.project());
    let given = other(&s, "bird atlas");
    let l = Setup { folder: Some(given.clone()), ..s.setup(free_port()) }.open(never).unwrap().unwrap();
    assert_eq!(watched(&s), given);
    l.quit();
}

#[test]
fn changes_the_project_on_the_same_port_and_asks_the_old_one_to_stop() {
    let s = Scratch::new();
    let setup = s.setup(free_port());
    let mut l = setup.open(|_| Some(s.project())).unwrap().unwrap();
    let port = l.port();
    let next = other(&s, "bird-atlas");
    assert!(l.cant_change(&setup).is_none());
    l.change(&setup, &next).unwrap();
    assert_eq!((l.port(), watched(&s)), (port, next.clone()));
    assert!(l.watches(&next) && answers(port));
    assert!(s.home().join("ended-well").exists(), "the old one was killed instead of being asked to stop");
    l.quit();
    assert!(!answers(port));
}

#[test]
fn a_change_that_fails_goes_back_to_the_project_before() {
    let s = Scratch::new();
    let setup = s.setup(free_port());
    let mut l = setup.open(|_| Some(s.project())).unwrap().unwrap();
    let f = l.change(&setup, &other(&s, "refused")).unwrap_err();
    assert!(f.details.contains("Pick a project folder"), "{f:?}");
    assert!(!l.died() && answers(l.port()), "nothing runs after a change that failed");
    assert!(l.watches(&s.project()));
    assert_eq!(watched(&s), s.project());
    l.quit();
}

#[test]
fn a_lunete_the_app_did_not_start_keeps_its_project_and_says_how_to_change_it() {
    let s = Scratch::new();
    let port = free_port();
    let _theirs = Theirs::start(&s, port);
    let next = other(&s, "bird-atlas");
    let setup = Setup { folder: Some(next.clone()), ..s.setup(free_port()) };
    let mut l = setup.open(never).unwrap().unwrap();
    assert!(l.watches(&s.project()) && !l.watches(&next));
    let f = l.change(&setup, &next).unwrap_err();
    assert!(f.details.contains(s.project().to_str().unwrap()) && f.details.contains("autostart enable"), "{f:?}");
    assert!(answers(port), "the app stopped a Lunete it didn't start");
    assert_eq!(watched(&s), s.project());
}

#[test]
fn a_second_launch_hands_over_its_folder() {
    let s = Scratch::new();
    let (tx, rx) = mpsc::channel();
    let _first = Instance::first(&s.home(), None, None, move |token, folder| tx.send((token, folder)).unwrap()).unwrap().unwrap();
    let folder = Path::new("/srv/tea shop\nnew/été");
    for token in [None, Some("kwin-42")] {
        assert!(Instance::first(&s.home(), token, Some(folder), |_, _| {}).unwrap().is_none());
        let (t, f) = rx.recv_timeout(Duration::from_secs(5)).expect("not asked to come forward");
        assert_eq!((t.as_deref(), f.as_deref()), (token, Some(folder)));
    }
}

#[test]
fn what_was_typed_after_the_name() {
    let s = Scratch::new();
    let typed = |args: &[&str]| asked(args.iter().map(Into::into));
    assert!(matches!(typed(&[]), Ok(Asked::Open(None))));
    assert!(matches!(typed(&["--help"]), Ok(Asked::Help)) && matches!(typed(&["-h"]), Ok(Asked::Help)));
    assert!(matches!(typed(&["--version"]), Ok(Asked::Version)));
    let project = other(&s, "project");
    match typed(&[s.0.join("home/../project").to_str().unwrap()]) {
        Ok(Asked::Open(Some(f))) => assert_eq!(f, project),
        other => panic!("{other:?}"),
    }
    std::fs::write(s.0.join("notes.txt"), "").unwrap();
    let home = std::env::home_dir().unwrap();
    for (bad, why) in [
        (vec!["--folder"], "--folder"),
        (vec!["a", "b"], "one folder"),
        (vec![s.0.join("gone").to_str().unwrap()], "gone"),
        (vec![s.0.join("notes.txt").to_str().unwrap()], "file"),
        (vec![home.to_str().unwrap()], "home folder"),
        (vec!["/"], "whole drive"),
    ] {
        let said = typed(&bad).unwrap_err();
        assert!(said.contains(why), "{bad:?}: {said}");
    }
}
