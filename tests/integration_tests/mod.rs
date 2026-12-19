use axum::extract::Request;
use axum::{body::Body, response::Response};
use rstest::rstest;
use rustical::{app::make_app, config::NextcloudLoginConfig};
use rustical_caldav::CalDavConfig;
use rustical_frontend::FrontendConfig;
use rustical_store_sqlite::tests::{TestStoreContext, test_store_context};
use std::sync::Arc;
use tower::ServiceExt;

pub fn get_app(context: TestStoreContext) -> axum::Router {
    let TestStoreContext {
        addr_store,
        cal_store,
        principal_store,
        dav_push_store,
        ..
    } = context;

    make_app(
        Arc::new(addr_store),
        Arc::new(cal_store),
        Arc::new(dav_push_store),
        Arc::new(principal_store),
        FrontendConfig {
            enabled: true,
            allow_password_login: true,
        },
        None,
        CalDavConfig::default(),
        &NextcloudLoginConfig { enabled: false },
        false,
        true,
        20,
    )
}

pub trait ResponseExtractString {
    #[allow(async_fn_in_trait)]
    async fn extract_string(self) -> String;
}

impl ResponseExtractString for Response {
    async fn extract_string(self) -> String {
        let bytes = axum::body::to_bytes(self.into_body(), usize::MAX)
            .await
            .unwrap();
        String::from_utf8(bytes.to_vec()).unwrap()
    }
}

#[rstest]
#[tokio::test]
async fn test_ping(
    #[from(test_store_context)]
    #[future]
    context: TestStoreContext,
) {
    let app = get_app(context.await);

    let response = app
        .oneshot(Request::builder().uri("/ping").body(Body::empty()).unwrap())
        .await
        .unwrap();
    assert!(response.status().is_success());
}

mod caldav;
mod carddav;

#[rstest]
#[tokio::test]
async fn desktop_timer_requires_authentication_and_rejects_past_events(
    #[from(test_store_context)]
    #[future]
    context: TestStoreContext,
) {
    use headers::{Authorization, HeaderMapExt};
    use http::StatusCode;

    let app = get_app(context.await);
    let body = r#"{"start":"2000-01-01T00:00:00Z","message":"Meeting"}"#;
    let make_request = || {
        Request::builder()
            .method("POST")
            .uri("/api/desktop-timer")
            .header("Content-Type", "application/json")
            .body(Body::from(body))
            .unwrap()
    };
    let response = app.clone().oneshot(make_request()).await.unwrap();
    assert_eq!(response.status(), StatusCode::UNAUTHORIZED);

    let mut request = make_request();
    request
        .headers_mut()
        .typed_insert(Authorization::basic("user", "pass"));
    let response = app.oneshot(request).await.unwrap();
    assert_eq!(response.status(), StatusCode::BAD_REQUEST);
}
