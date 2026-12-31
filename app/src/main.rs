// SPDX-License-Identifier: FSL-1.1-ALv2
// SPDX-FileCopyrightText: 2026 Alex Bubnov
//! Lunete in its own window. What to show, start and stop is decided in core/; this file is the window and its dialogs.
//! The page is Lunete's own, from 127.0.0.1, and gets no access to the app: no commands are defined and none are allowed.
#![cfg_attr(windows, windows_subsystem = "windows")]

use lunete_app_core::{asked, data_home, pair, refused, Asked, Failure, Instance, Lunete, Setup, Stops, PORT};
use std::path::PathBuf;
use std::sync::mpsc::{self, Receiver, Sender};
use std::sync::{Arc, Mutex, OnceLock};
use std::time::{Duration, Instant};
use tauri::webview::{DownloadEvent, NewWindowResponse, PermissionKind, PermissionResponse};
use tauri::window::Color;
use tauri::{AppHandle, Manager, RunEvent, Theme, Url, WebviewUrl, WebviewWindow, WebviewWindowBuilder};

type Shown = Arc<Mutex<Option<Lunete>>>;

const HOME: [&str; 3] = ["LUNETE_HOME", "HLIDSKJALV_HOME", "ARCADE_HOME"];

const HELP: &str = "\
Lunete in its own window.

usage: lunete-app [folder]

  folder     the project to watch. Without it: the one Lunete watched last, or a question the first time.
             If the window is open already, it changes to this project.
  --version  the version
  --help     this text";

/// The link behind Settings > This computer > Pick another folder. The window takes it instead of following it, and all it
/// can do is ask the person for a folder.
const PICK: &str = "lunete-app:pick";

/// A wish for another project, from the page or from a later launch.
enum Want {
    Pick,
    Folder(PathBuf),
}

fn main() {
    let folder = match asked(std::env::args_os().skip(1)) {
        Ok(Asked::Open(folder)) => folder,
        Ok(Asked::Help) => return println!("{HELP}"),
        Ok(Asked::Version) => return println!("lunete-app {}", env!("CARGO_PKG_VERSION")),
        Err(why) => {
            eprintln!("lunete-app: {why}");
            std::process::exit(2);
        }
    };
    let (want, wants) = mpsc::channel();
    let typed = want.clone();
    let app_handle: Arc<OnceLock<AppHandle>> = Arc::default();
    let to_show = app_handle.clone();
    let given = first_env(&HOME); // by the same names `python -m lunete` reads
    let named = given.is_some();
    let home = data_home(given, &std::env::home_dir().unwrap_or_default(), &python());
    let token = first_env(&["XDG_ACTIVATION_TOKEN", "DESKTOP_STARTUP_ID"]).and_then(|t| t.into_string().ok());
    let instance = match Instance::first(&home, token.as_deref(), folder.as_deref(), move |token, folder| {
        if let Some(folder) = folder {
            let _ = typed.send(Want::Folder(folder));
        }
        if let Some(app) = to_show.get() {
            come_forward(app, token);
        }
    }) {
        Ok(Some(i)) => Ok(i),
        Ok(None) => return, // the window that is open already has come forward
        Err(f) => Err(f),
    };
    let shown: Shown = Arc::default();
    let ours = shown.clone();
    let app = tauri::Builder::default()
        .setup(move |app| {
            let handle = app.handle().clone();
            let _ = app_handle.set(handle.clone());
            let window = window(app, want)?;
            std::thread::spawn(move || match instance {
                Ok(_held) => run(&handle, &window, setup(home, named, folder), &ours, &wants),
                Err(f) => give_up(&handle, &f),
            });
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("the app's own configuration is valid");
    app.run(move |_, event| {
        if let RunEvent::Exit = event {
            if let Some(l) = shown.lock().unwrap().take() {
                l.quit();
            }
        }
    });
}

/// Opens Lunete's page, then watches over a Lunete the app started for as long as the window is open.
fn run(app: &AppHandle, window: &WebviewWindow, setup: Setup, shown: &Shown, wants: &Receiver<Want>) {
    let waiting = window.url().ok(); // the app's own page, "Starting…"
    let log = setup.home.join("app.log");
    let lunete = match setup.open(|why| pick_folder(app, window, why)) {
        Ok(Some(l)) => l,
        Ok(None) => return app.exit(0),
        Err(f) => return give_up(app, &f),
    };
    let port = lunete.port();
    let kept = setup.folder.as_ref().filter(|f| !lunete.watches(f)).and_then(|_| lunete.cant_change(&setup));
    *shown.lock().unwrap() = Some(lunete);
    open_page(window, &setup, port);
    if let Some(f) = kept {
        tell(app, &f);
    }
    let mut stops = Stops::default();
    loop {
        let mut want = wants.recv_timeout(Duration::from_secs(1)).ok();
        while let Some(w) = want {
            if let Err(f) = change(app, window, &setup, shown, waiting.as_ref(), w) {
                return give_up(app, &f);
            }
            // A second press while the question was open asks nothing new; a folder typed in a terminal meanwhile does.
            want = wants.try_iter().filter(|w| matches!(w, Want::Folder(_))).last();
        }
        let mut shown = shown.lock().unwrap();
        let Some(l) = shown.as_mut() else { return }; // quitting
        if l.died() {
            if stops.keeps_stopping(Instant::now()) {
                drop(shown);
                return give_up(app, &Failure { what: "Lunete keeps stopping.".into(), details: format!("What it printed is in {}.", log.display()) });
            }
            if let Err(f) = l.start_again(&setup) {
                drop(shown);
                return give_up(app, &f);
            }
        }
    }
}

/// Opens Lunete's page, paired. Unpaired, the page still shows everything; only changes need the link, and Settings >
/// Pairing can do it too.
fn open_page(window: &WebviewWindow, setup: &Setup, port: u16) {
    let url = pair(setup, port).unwrap_or_else(|f| {
        eprintln!("lunete-app: {} {}", f.what, f.details);
        format!("http://127.0.0.1:{port}/")
    });
    if let Err(e) = window.navigate(url.parse().expect("a link made from a port number")) {
        eprintln!("lunete-app: the page couldn't be opened: {e}");
    }
}

/// Watches another project, or says why not. An error means that nothing runs any more.
fn change(app: &AppHandle, window: &WebviewWindow, setup: &Setup, shown: &Shown, waiting: Option<&Url>, want: Want) -> Result<(), Failure> {
    // The lock is never held while a question is open: closing the window needs it.
    let ask_lunete = |f: &dyn Fn(&Lunete) -> Option<Failure>| shown.lock().unwrap().as_ref().and_then(f);
    let folder = match want {
        Want::Folder(folder) => folder,
        Want::Pick => {
            if let Some(f) = ask_lunete(&|l| l.cant_change(setup)) {
                tell(app, &f);
                return Ok(());
            }
            let mut answer = ask_folder(app, None);
            while let Some(why) = answer.as_deref().and_then(refused) {
                answer = ask_folder(app, Some(why));
            }
            let Some(folder) = answer else { return Ok(()) };
            folder
        }
    };
    if shown.lock().unwrap().as_ref().is_none_or(|l| l.watches(&folder)) {
        return Ok(()); // watched already, or the window is closing
    }
    if let Some(f) = ask_lunete(&|l| l.cant_change(setup)) {
        tell(app, &f);
        return Ok(());
    }
    if let Some(page) = waiting {
        let _ = window.navigate(page.clone());
    }
    let (done, port) = {
        let mut shown = shown.lock().unwrap();
        let Some(l) = shown.as_mut() else { return Ok(()) };
        let done = l.change(setup, &folder);
        if l.died() {
            return done;
        }
        (done, l.port())
    };
    open_page(window, setup, port);
    if let Err(f) = done {
        tell(app, &f);
    }
    Ok(())
}

fn window(app: &tauri::App, want: Sender<Want>) -> tauri::Result<WebviewWindow> {
    let window = WebviewWindowBuilder::new(app, "main", WebviewUrl::App("index.html".into()))
        .title("Lunete")
        .inner_size(1280.0, 840.0)
        .min_inner_size(360.0, 480.0)
        .initialization_script(format!("window.luneteApp = {{ pick: \"{PICK}\" }};")) // Settings shows its row by this
        .on_navigation(move |url| {
            if url.as_str() == PICK {
                let _ = want.send(Want::Pick);
                return false;
            }
            let inside = url.scheme() == "tauri" || is_lunete(url);
            if !inside {
                open_outside(url);
            }
            inside
        })
        .on_new_window(|url, _| {
            open_outside(&url);
            NewWindowResponse::Deny
        })
        .on_download(|webview, event| {
            if let DownloadEvent::Requested { destination, .. } = event {
                match (webview.path().download_dir().or_else(|_| webview.path().home_dir()), destination.file_name()) {
                    (Ok(dir), Some(name)) => *destination = free_name(dir.join(name)),
                    _ => return false,
                }
            }
            true
        })
        .on_permission_request(|_, kind| match kind {
            PermissionKind::Notifications => PermissionResponse::Allow, // the page asks only after its own switch is on
            _ => PermissionResponse::Deny,
        })
        .visible(false)
        .build()?;
    // The page's own background, before the first page is drawn: no white flash in Dusk.
    let dusk = matches!(window.theme(), Ok(Theme::Dark));
    window.set_background_color(Some(if dusk { Color(0x0D, 0x16, 0x2A, 255) } else { Color(0xF1, 0xF6, 0xFC, 255) }))?;
    window.show()?;
    Ok(window)
}

/// This computer's own addresses only: the page Lunete serves, the Ninshubur page it may frame, and files the page makes
/// for a download (blob:http://127.0.0.1:8788/...).
fn is_lunete(url: &Url) -> bool {
    if url.scheme() == "blob" {
        return url.path().parse().is_ok_and(|made_by: Url| is_lunete(&made_by));
    }
    url.scheme() == "http" && matches!(url.host_str(), Some("127.0.0.1" | "localhost"))
}

/// Web links go to the normal browser; anything else (file:, a program's own scheme) goes nowhere.
fn open_outside(url: &Url) {
    if matches!(url.scheme(), "http" | "https" | "mailto") {
        if let Ok(mut child) = std::process::Command::new("xdg-open").arg(url.as_str()).spawn() {
            std::thread::spawn(move || child.wait());
        }
    }
}

/// `name.json`, or `name (1).json` when that is taken: a download never replaces a file.
fn free_name(path: PathBuf) -> PathBuf {
    let stem = path.file_stem().unwrap_or_default().to_string_lossy().into_owned();
    let ext = path.extension().map(|e| format!(".{}", e.to_string_lossy())).unwrap_or_default();
    std::iter::once(path.clone()).chain((1..).map(|n| path.with_file_name(format!("{stem} ({n}){ext}")))).find(|p| !p.exists()).unwrap_or(path)
}

/// `token` is the later launch's leave from the desktop to put a window in front.
fn come_forward(app: &AppHandle, token: Option<String>) {
    let handle = app.clone();
    let _ = app.run_on_main_thread(move || {
        let Some(w) = handle.get_webview_window("main") else { return };
        let _ = w.unminimize();
        let _ = w.show();
        #[cfg(target_os = "linux")]
        if let (Some(token), Ok(window)) = (token, w.gtk_window()) {
            gtk::prelude::GtkWindowExt::set_startup_id(&window, &token);
        }
        let _ = w.set_focus();
    });
}

/// GTK's dialogs open on the main thread; this waits for the answer on the calling one.
fn ask<T: Send + 'static, F>(app: &AppHandle, dialog: impl FnOnce() -> F + Send + 'static) -> Option<T>
where
    F: std::future::Future<Output = T> + Send + 'static,
{
    let (tx, rx) = mpsc::channel();
    app.run_on_main_thread(move || {
        let answer = dialog();
        std::thread::spawn(move || tx.send(tauri::async_runtime::block_on(answer)));
    })
    .ok()?;
    rx.recv().ok()
}

/// Asks for the project, after saying what was wrong with the last answer. It opens in the home folder: GTK's own start is
/// the list of recent files, which has no folder to pick.
fn pick_folder(app: &AppHandle, window: &WebviewWindow, why: Option<&str>) -> Option<PathBuf> {
    if let Ok(mut page) = window.url() {
        page.set_fragment(Some("pick")); // ui/index.html says what to do instead of "Starting…"
        let _ = window.navigate(page);
    }
    let folder = ask_folder(app, why);
    if let (Some(_), Ok(mut page)) = (&folder, window.url()) {
        page.set_fragment(Some("start"));
        let _ = window.navigate(page);
    }
    folder
}

fn ask_folder(app: &AppHandle, why: Option<&str>) -> Option<PathBuf> {
    if let Some(why) = why.map(str::to_owned) {
        ask(app, move || rfd::AsyncMessageDialog::new().set_level(rfd::MessageLevel::Info).set_title("Pick a project folder").set_description(why).show());
    }
    let start = std::env::home_dir().unwrap_or_default();
    let folder = ask(app, move || rfd::AsyncFileDialog::new().set_title("Which project should Lunete watch?").set_directory(start).pick_folder())?;
    folder.map(|f| f.path().to_owned())
}

/// Says why the project stays as it is; the window goes on.
fn tell(app: &AppHandle, f: &Failure) {
    eprintln!("lunete-app: {}\n{}", f.what, f.details);
    let (title, text) = (f.what.clone(), f.details.clone());
    ask(app, move || rfd::AsyncMessageDialog::new().set_level(rfd::MessageLevel::Info).set_title(title).set_description(text).show());
}

fn give_up(app: &AppHandle, f: &Failure) {
    eprintln!("lunete-app: {}\n{}", f.what, f.details);
    let (title, text) = (f.what.clone(), f.details.clone());
    ask(app, move || {
        rfd::AsyncMessageDialog::new().set_level(rfd::MessageLevel::Error).set_title(title).set_description(text).show()
    });
    app.exit(1);
}

fn first_env(names: &[&str]) -> Option<std::ffi::OsString> {
    names.iter().filter_map(std::env::var_os).find(|v| !v.is_empty())
}

/// LUNETE_APP_PYTHON runs the app from a checkout; an installed one uses the Python it came with.
fn python() -> std::ffi::OsString {
    std::env::var_os("LUNETE_APP_PYTHON").unwrap_or_else(|| {
        let program = std::env::current_exe().and_then(std::fs::canonicalize).unwrap_or_default(); // not the link in /usr/bin
        program.with_file_name("python").join("bin/python3").into()
    })
}

/// `named`: the environment names the data folder, so Lunete gets it as a full path.
fn setup(home: PathBuf, named: bool, folder: Option<PathBuf>) -> Setup {
    let port = first_env(&["LUNETE_PORT", "HLIDSKJALV_PORT", "ARCADE_PORT"]).and_then(|p| p.to_str()?.parse().ok()).unwrap_or(PORT);
    let env = if named { vec![(HOME[0].into(), home.clone().into())] } else { vec![] };
    Setup { home, python: vec![python(), "-m".into(), "lunete".into()], env, port, folder, patience: Duration::from_secs(60) }
}
