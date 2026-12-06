#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use keyring::Entry;
use reqwest::Client;
use serde::{Deserialize, Serialize};
use std::{
    io::{Read, Write},
    net::TcpListener,
    sync::mpsc,
    thread,
    time::{Duration, Instant},
};
use url::Url;
use uuid::Uuid;

const APP_ORIGIN: &str = "https://ecpc-2027-system.vercel.app";
const DEVICE_EXCHANGE_URL: &str = "https://ecpc-2027-system.vercel.app/api/auth/device/pair_exchange";
const DEVICE_DATA_URL: &str = "https://ecpc-2027-system.vercel.app/api/data/widget_device";
const DEVICE_REVOKE_URL: &str = "https://ecpc-2027-system.vercel.app/api/auth/device_revoke";
const KEYRING_SERVICE: &str = "com.ecpc.trainee-widget";
const KEYRING_ACCOUNT: &str = "device-access-token";

fn http_client() -> Result<Client, String> {
    Client::builder()
        .connect_timeout(Duration::from_secs(10))
        .timeout(Duration::from_secs(25))
        .build()
        .map_err(|error| format!("تعذر تجهيز اتصال ECPC: {error}"))
}

#[derive(Debug, Clone, Serialize, Deserialize)]
struct WidgetUser {
    role: String,
    name: String,
    #[serde(default)]
    handle: String,
}

#[derive(Debug, Deserialize)]
struct DeviceAuthResponse {
    ok: bool,
    access_token: Option<String>,
    user: Option<WidgetUser>,
    error: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
struct WidgetProfile {
    #[serde(default)]
    name: String,
    #[serde(default)]
    handle: String,
    #[serde(default)]
    team_name: Option<String>,
    #[serde(default)]
    solved_today: bool,
    #[serde(default)]
    streak: u32,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
struct WidgetSummary {
    #[serde(default)]
    open: u32,
    #[serde(default)]
    completed: u32,
    #[serde(default)]
    overdue: u32,
    #[serde(default)]
    due_today: u32,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
struct WidgetTask {
    #[serde(default)]
    name: String,
    #[serde(default)]
    category: serde_json::Value,
    #[serde(default)]
    scope: String,
    #[serde(default)]
    deadline: Option<String>,
    #[serde(default)]
    is_overdue: bool,
    #[serde(default)]
    urls: Vec<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
struct WidgetData {
    ok: bool,
    generated_on: Option<String>,
    user: WidgetProfile,
    summary: WidgetSummary,
    #[serde(default)]
    tasks: Vec<WidgetTask>,
}

fn token_entry() -> Result<Entry, String> {
    Entry::new(KEYRING_SERVICE, KEYRING_ACCOUNT)
        .map_err(|error| format!("تعذر الوصول إلى مخزن كلمات المرور الآمن في النظام: {error}"))
}

fn read_token() -> Result<String, String> {
    token_entry()?
        .get_password()
        .map_err(|_| "سجّل الدخول إلى ECPC لربط التطبيق بحسابك.".to_string())
}

fn parse_callback_request(request: &str) -> Option<(String, String)> {
    let first_line = request.lines().next()?;
    let target = first_line.split_whitespace().nth(1)?;
    let parsed = Url::parse(&format!("http://127.0.0.1{target}")).ok()?;
    if parsed.path() != "/callback" { return None; }
    let mut code = None;
    let mut state = None;
    for (key, value) in parsed.query_pairs() {
        match key.as_ref() {
            "code" => code = Some(value.into_owned()),
            "state" => state = Some(value.into_owned()),
            _ => {}
        }
    }
    Some((code?, state?))
}

fn callback_listener(listener: TcpListener, expected_state: String) -> mpsc::Receiver<Result<String, String>> {
    let (sender, receiver) = mpsc::channel();
    thread::spawn(move || {
        let result = (|| -> Result<String, String> {
            listener.set_nonblocking(true).map_err(|error| error.to_string())?;
            let started = Instant::now();
            let (mut stream, _) = loop {
                match listener.accept() {
                    Ok(connection) => break connection,
                    Err(error) if error.kind() == std::io::ErrorKind::WouldBlock => {
                        if started.elapsed() > Duration::from_secs(240) {
                            return Err("انتهت مهلة تسجيل الدخول. حاول مرة أخرى.".to_string());
                        }
                        thread::sleep(Duration::from_millis(100));
                    }
                    Err(error) => return Err(format!("تعذر استقبال تسجيل الدخول: {error}")),
                }
            };
            stream.set_read_timeout(Some(Duration::from_secs(5))).map_err(|error| error.to_string())?;
            stream.set_write_timeout(Some(Duration::from_secs(5))).map_err(|error| error.to_string())?;
            let mut buffer = [0u8; 8192];
            let size = stream.read(&mut buffer).map_err(|error| error.to_string())?;
            let request = String::from_utf8_lossy(&buffer[..size]);
            let (code, state) = match parse_callback_request(&request) {
                Some(values) => values,
                None => {
                    let page = b"Invalid ECPC desktop sign-in callback.";
                    let header = format!("HTTP/1.1 400 Bad Request\r\nContent-Length: {}\r\nConnection: close\r\n\r\n", page.len());
                    let _ = stream.write_all(header.as_bytes());
                    let _ = stream.write_all(page);
                    return Err("وصل رد تسجيل دخول غير صالح.".to_string());
                }
            };
            if state != expected_state {
                let page = b"Invalid sign-in state.";
                let header = format!("HTTP/1.1 400 Bad Request\r\nContent-Length: {}\r\nConnection: close\r\n\r\n", page.len());
                let _ = stream.write_all(header.as_bytes());
                let _ = stream.write_all(page);
                return Err("تعذر التحقق من طلب تسجيل الدخول.".to_string());
            }
            let page = "<!doctype html><meta charset=utf-8><title>ECPC</title><body style='font:16px Segoe UI;text-align:center;padding:48px;background:#1A2238;color:white'><h2>تم ربط تطبيق ECPC بنجاح</h2><p>يمكنك إغلاق هذه الصفحة والعودة إلى التطبيق.</p></body>";
            let header = format!("HTTP/1.1 200 OK\r\nContent-Type: text/html; charset=utf-8\r\nContent-Length: {}\r\nConnection: close\r\n\r\n", page.len());
            stream.write_all(header.as_bytes()).and_then(|_| stream.write_all(page.as_bytes())).map_err(|error| error.to_string())?;
            Ok(code)
        })();
        let _ = sender.send(result);
    });
    receiver
}

#[tauri::command]
async fn login() -> Result<WidgetUser, String> {
    let listener = TcpListener::bind(("127.0.0.1", 0)).map_err(|error| format!("تعذر بدء اتصال تسجيل الدخول المحلي: {error}"))?;
    let port = listener.local_addr().map_err(|error| error.to_string())?.port();
    let state = Uuid::new_v4().simple().to_string();
    let redirect_uri = format!("http://127.0.0.1:{port}/callback");
    let auth_url = format!("{APP_ORIGIN}/desktop-auth.html?redirect_uri={}&state={state}", urlencoding::encode(&redirect_uri));
    let receiver = callback_listener(listener, state);
    tauri_plugin_opener::open_url(auth_url, None::<&str>).map_err(|error| format!("تعذر فتح المتصفح الافتراضي: {error}"))?;

    let pair_code = tauri::async_runtime::spawn_blocking(move || {
        receiver.recv_timeout(Duration::from_secs(240)).map_err(|_| "انتهت مهلة تسجيل الدخول. حاول مرة أخرى.".to_string())?
    }).await.map_err(|error| error.to_string())??;

    let client = http_client()?;
    let response = client.post(DEVICE_EXCHANGE_URL).json(&serde_json::json!({ "pair_code": pair_code })).send().await.map_err(|error| format!("تعذر الاتصال بخدمة ECPC: {error}"))?;
    let status = response.status();
    let payload: DeviceAuthResponse = response.json().await.map_err(|error| format!("استجابة تسجيل الدخول غير صالحة: {error}"))?;
    if !status.is_success() || !payload.ok {
        return Err(payload.error.unwrap_or_else(|| "تعذر إكمال ربط التطبيق.".to_string()));
    }
    let token = payload.access_token.ok_or_else(|| "لم يصل رمز الوصول من ECPC.".to_string())?;
    let user = payload.user.ok_or_else(|| "لم تصل بيانات الحساب من ECPC.".to_string())?;
    token_entry()?.set_password(&token).map_err(|error| format!("تعذر حفظ جلسة الجهاز بأمان: {error}"))?;
    Ok(user)
}

#[tauri::command]
async fn refresh_data() -> Result<WidgetData, String> {
    let token = read_token()?;
    let client = http_client()?;
    let response = client.get(DEVICE_DATA_URL).bearer_auth(token).header("Accept", "application/json").send().await.map_err(|error| format!("تعذر الاتصال بـ ECPC: {error}"))?;
    let status = response.status();
    if status == reqwest::StatusCode::UNAUTHORIZED {
        let _ = token_entry()?.delete_credential();
        return Err("انتهت جلسة الجهاز. سجّل الدخول مرة أخرى.".to_string());
    }
    if !status.is_success() { return Err(format!("تعذر تحميل بياناتك (HTTP {}).", status.as_u16())); }
    let data: WidgetData = response.json().await.map_err(|error| format!("بيانات الـWidget غير صالحة: {error}"))?;
    if !data.ok { return Err("خدمة بيانات الـWidget غير متاحة حاليًا.".to_string()); }
    Ok(data)
}

#[tauri::command]
async fn logout() -> Result<(), String> {
    let token = read_token()?;
    let client = http_client()?;
    let response = client.post(DEVICE_REVOKE_URL).bearer_auth(&token).send().await.map_err(|error| format!("تعذر الاتصال بخدمة تسجيل الخروج: {error}"))?;
    if !response.status().is_success() { return Err("تعذر إنهاء جلسة الجهاز على الخادم. حاول مرة أخرى.".to_string()); }
    token_entry()?.delete_credential().map_err(|error| format!("تم إنهاء الاتصال، لكن تعذر حذف الرمز المحلي: {error}"))?;
    Ok(())
}

#[tauri::command]
fn open_external(url: String) -> Result<(), String> {
    let parsed = Url::parse(&url).map_err(|_| "الرابط غير صالح.".to_string())?;
    if !matches!(parsed.scheme(), "https" | "http") { return Err("نوع الرابط غير مسموح.".to_string()); }
    tauri_plugin_opener::open_url(parsed.as_str(), None::<&str>).map_err(|error| error.to_string())
}

fn main() {
    tauri::Builder::default()
        .plugin(tauri_plugin_opener::init())
        .invoke_handler(tauri::generate_handler![login, refresh_data, logout, open_external])
        .run(tauri::generate_context!())
        .expect("error while running ECPC Desktop Widget");
}
