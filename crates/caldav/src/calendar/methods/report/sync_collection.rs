use std::str::FromStr;

use crate::{
    Error,
    calendar::methods::report::CalendarSyncCollectionRequest,
    calendar_object::{CalendarObjectPropWrapper, resource::CalendarObjectResource},
};
use http::{StatusCode, Uri};
use rustical_dav::{
    resource::{PrincipalUri, Resource},
    rfc_3986_percent_encode,
    xml::{MultistatusElement, multistatus::ResponseElement},
};
use rustical_store::{
    CalendarStore,
    auth::Principal,
    synctoken::{format_synctoken, parse_synctoken},
};

pub async fn handle_sync_collection<C: CalendarStore>(
    sync_collection: &CalendarSyncCollectionRequest,
    path: &str,
    puri: &impl PrincipalUri,
    user: &Principal,
    principal: &str,
    cal_id: &str,
    cal_store: &C,
) -> Result<MultistatusElement<CalendarObjectPropWrapper, String>, Error> {
    let initial_prefix = format!("{}/initial/", format_synctoken(0));
    let (old_synctoken, initial_until) = if sync_collection.sync_token.is_empty() {
        let snapshot = cal_store
            .get_calendar(principal, cal_id, false)
            .await?
            .synctoken;
        (0, Some(snapshot))
    } else if let Some(value) = sync_collection.sync_token.strip_prefix(&initial_prefix) {
        let (snapshot, position) = value.split_once('/').ok_or(Error::NotFound)?;
        let snapshot = snapshot.parse::<i64>().map_err(|_| Error::NotFound)?;
        let position = position.parse::<i64>().map_err(|_| Error::NotFound)?;
        (position, Some(snapshot))
    } else {
        (
            parse_synctoken(&sync_collection.sync_token).unwrap_or(0),
            None,
        )
    };
    let page = cal_store
        .sync_changes_page(
            principal,
            cal_id,
            old_synctoken,
            sync_collection.limit.clone().map(u64::from),
            initial_until,
        )
        .await?;

    let mut responses = Vec::new();
    for (object_id, object) in page.updated {
        if sync_collection
            .filter
            .as_ref()
            .is_some_and(|filter| !filter.matches(object.get_inner()))
        {
            continue;
        }
        let path = format!("{path}/{}.ics", rfc_3986_percent_encode(&object_id));
        responses.push(
            CalendarObjectResource {
                object,
                object_id,
                principal: principal.to_owned(),
            }
            .propfind(&path, &sync_collection.prop, None, puri, user)?,
        );
    }

    for object_id in page.deleted {
        let path = format!("{path}/{}.ics", rfc_3986_percent_encode(&object_id));
        responses.push(ResponseElement {
            href: Uri::from_str(&path).unwrap(),
            status: Some(StatusCode::NOT_FOUND),
            propstat: vec![],
        });
    }

    let member_responses = if page.truncated {
        vec![ResponseElement {
            href: Uri::from_str(path).map_err(|_| Error::NotFound)?,
            status: Some(StatusCode::INSUFFICIENT_STORAGE),
            propstat: vec![],
        }]
    } else {
        vec![]
    };

    let sync_token = match (page.truncated, initial_until) {
        (true, Some(snapshot)) => format!("{initial_prefix}{snapshot}/{}", page.sync_token),
        _ => format_synctoken(page.sync_token),
    };
    Ok(MultistatusElement {
        responses,
        member_responses,
        sync_token: Some(sync_token),
        ..Default::default()
    })
}
