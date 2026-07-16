// SwimTunes shell: spawn the frozen Python backend from bundled resources,
// show the window (splash polls the backend and redirects), kill the backend
// on exit. The backend also self-terminates if this process dies (orphan
// watchdog), so no path leaks it.
//
// It also hosts the QQ Music login: `open_qq_login` opens the real QQ Music
// site in a child window; `check_qq_login` reads that window's cookie store
// (including HttpOnly login cookies that JS can't see) and, once the login
// marker cookies appear, returns them as a cookie string for the backend to
// save. This is more robust than reimplementing QQ's QR/OAuth protocol.
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::process::{Child, Command};
use std::sync::Mutex;
use tauri::{Manager, RunEvent, WebviewUrl, WebviewWindowBuilder};

struct Backend(Mutex<Option<Child>>);

const QQ_URL: &str = "https://y.qq.com/";
// Presence of any of these cookie names means a QQ Music session exists.
const LOGIN_MARKERS: [&str; 4] = ["qqmusic_key", "psrf_qqmusickey", "qm_keyst", "psrf_musickey_createtime"];

#[tauri::command]
fn open_qq_login(app: tauri::AppHandle) -> Result<(), String> {
    if app.get_webview_window("qqlogin").is_some() {
        return Ok(());
    }
    let qq_url: tauri::Url = QQ_URL.parse().map_err(|e| format!("{e}"))?;
    let blank_url: tauri::Url = "about:blank".parse().map_err(|e| format!("{e}"))?;
    let win = WebviewWindowBuilder::new(
        &app,
        "qqlogin",
        WebviewUrl::External(blank_url),
    )
    .title("登录 QQ 音乐 — 扫码后可下载完整歌曲")
    .inner_size(1000.0, 720.0)
    .center()
    .build()
    .map_err(|e| e.to_string())?;
    // A revoked server session can leave marker cookies in WebKit. Starting a
    // re-login with those markers would make the poller accept the stale login
    // immediately, before the user has a chance to scan again.
    if let Ok(cookies) = win.cookies_for_url(qq_url.clone()) {
        for cookie in cookies {
            let _ = win.delete_cookie(cookie);
        }
    }
    win.navigate(qq_url).map_err(|e| e.to_string())?;
    Ok(())
}

/// Returns the cookie string once login markers are present, else empty string.
/// An empty string means "still waiting". Errors mean the window is gone.
#[tauri::command]
fn check_qq_login(app: tauri::AppHandle) -> Result<String, String> {
    let win = app
        .get_webview_window("qqlogin")
        .ok_or_else(|| "closed".to_string())?;
    let url: tauri::Url = QQ_URL.parse().map_err(|e| format!("{e}"))?;
    let cookies = win.cookies_for_url(url).map_err(|e| e.to_string())?;
    let logged_in = cookies.iter().any(|c| LOGIN_MARKERS.contains(&c.name()));
    if !logged_in {
        return Ok(String::new());
    }
    let cookie_str = cookies
        .iter()
        .map(|c| format!("{}={}", c.name(), c.value()))
        .collect::<Vec<_>>()
        .join("; ");
    Ok(cookie_str)
}

#[tauri::command]
fn close_qq_login(app: tauri::AppHandle) {
    if let Some(win) = app.get_webview_window("qqlogin") {
        let _ = win.close();
    }
}

fn main() {
    let app = tauri::Builder::default()
        .manage(Backend(Mutex::new(None)))
        .invoke_handler(tauri::generate_handler![
            open_qq_login,
            check_qq_login,
            close_qq_login
        ])
        .setup(|app| {
            let bin = app
                .path()
                .resource_dir()?
                .join("backend")
                .join("swimtunes-backend");
            #[cfg(unix)]
            {
                use std::os::unix::fs::PermissionsExt;
                if let Ok(meta) = std::fs::metadata(&bin) {
                    let mut perm = meta.permissions();
                    perm.set_mode(0o755);
                    let _ = std::fs::set_permissions(&bin, perm);
                }
            }
            let child = Command::new(&bin).spawn()?;
            app.state::<Backend>().0.lock().unwrap().replace(child);
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("error building SwimTunes");

    app.run(|app_handle, event| {
        if let RunEvent::Exit = event {
            if let Some(mut child) = app_handle.state::<Backend>().0.lock().unwrap().take() {
                let _ = child.kill();
                let _ = child.wait();
            }
        }
    });
}
