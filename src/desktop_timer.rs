use std::{
    path::{Path, PathBuf},
    process::Stdio,
};

use axum::{Json, http::StatusCode};
use chrono::{DateTime, Utc};
use rustical_store::auth::Principal;
use serde::Deserialize;
use tokio::process::Command;

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct TimerRequest {
    start: DateTime<Utc>,
    message: String,
}

fn timer_seconds(request: &TimerRequest, now: DateTime<Utc>) -> Result<i64, &'static str> {
    if request.message.trim().is_empty()
        || request.message.len() > 4096
        || request.message.contains('\0')
    {
        return Err("The event name is empty or too long.");
    }
    let milliseconds = request.start.signed_duration_since(now).num_milliseconds();
    if milliseconds <= 0 {
        return Err("The event must start in the future.");
    }
    Ok((milliseconds + 999) / 1000)
}

// A user service may have started before the desktop imported DISPLAY and
// XAUTHORITY into the systemd user manager. Read only the desktop variables.
async fn desktop_environment() -> Vec<(String, String)> {
    let Ok(output) = Command::new("systemctl")
        .args(["--user", "show-environment"])
        .stdin(Stdio::null())
        .stderr(Stdio::null())
        .output()
        .await
    else {
        return Vec::new();
    };
    if !output.status.success() {
        return Vec::new();
    }
    let environment = String::from_utf8_lossy(&output.stdout);
    environment
        .lines()
        .filter_map(|line| {
            let (key, value) = line.split_once('=')?;
            matches!(
                key,
                "DISPLAY"
                    | "XAUTHORITY"
                    | "WAYLAND_DISPLAY"
                    | "XDG_RUNTIME_DIR"
                    | "DBUS_SESSION_BUS_ADDRESS"
            )
            .then(|| (key.to_owned(), value.to_owned()))
        })
        .collect()
}

fn timer_command(script: &Path, seconds: i64, message: &str) -> Command {
    let mut command = Command::new(script);
    command.args([
        "--polybar",
        "--seconds",
        &seconds.to_string(),
        &format!("--message={message}"),
    ]);
    command
}

pub async fn start_timer(
    _principal: Principal,
    Json(request): Json<TimerRequest>,
) -> Result<StatusCode, (StatusCode, String)> {
    let environment = desktop_environment().await;
    let seconds = timer_seconds(&request, Utc::now())
        .map_err(|message| (StatusCode::BAD_REQUEST, message.to_owned()))?;
    let script = std::env::var_os("HOME")
        .map(|home| PathBuf::from(home).join("Bin/timer.py"))
        .ok_or((
            StatusCode::SERVICE_UNAVAILABLE,
            "The desktop home directory is unavailable.".to_owned(),
        ))?;
    let mut command = timer_command(&script, seconds, &request.message);
    command
        .envs(environment)
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null());
    let mut child = command.spawn().map_err(|error| {
        tracing::warn!(%error, "could not start desktop timer");
        (
            StatusCode::SERVICE_UNAVAILABLE,
            "Could not start the desktop timer.".to_owned(),
        )
    })?;
    tokio::spawn(async move {
        if let Ok(status) = child.wait().await
            && !status.success()
        {
            tracing::warn!(%status, "desktop timer exited unsuccessfully");
        }
    });
    Ok(StatusCode::ACCEPTED)
}

#[cfg(test)]
mod tests {
    use super::*;
    use chrono::Duration;

    #[cfg(unix)]
    #[tokio::test]
    async fn timer_command_passes_event_title_as_one_literal_argument() {
        use std::{fs, os::unix::fs::PermissionsExt};
        let dir = tempfile::tempdir().unwrap();
        let script = dir.path().join("fake-timer");
        fs::write(&script, "#!/bin/sh\nprintf '%s\\n' \"$@\"\n").unwrap();
        fs::set_permissions(&script, fs::Permissions::from_mode(0o700)).unwrap();
        let title = "--meeting; $(echo unexpected)";
        let output = timer_command(&script, 3600, title).output().await.unwrap();
        assert!(output.status.success());
        assert_eq!(
            String::from_utf8(output.stdout).unwrap(),
            format!("--polybar\n--seconds\n3600\n--message={title}\n")
        );
    }

    #[test]
    fn rounds_up_and_rejects_past_or_invalid_requests() {
        let now = Utc::now();
        let request = TimerRequest {
            start: now + Duration::milliseconds(1001),
            message: "Meeting".into(),
        };
        assert_eq!(timer_seconds(&request, now), Ok(2));
        assert!(
            timer_seconds(
                &TimerRequest {
                    start: now,
                    ..request
                },
                now
            )
            .is_err()
        );
        assert!(
            timer_seconds(
                &TimerRequest {
                    start: now + Duration::days(1),
                    message: " ".into()
                },
                now
            )
            .is_err()
        );
    }
}
