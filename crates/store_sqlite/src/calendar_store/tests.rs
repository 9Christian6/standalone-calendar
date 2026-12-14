use std::collections::HashSet;

use rstest::rstest;
use rustical_ical::{CalendarObject, CalendarObjectType};
use rustical_store::{Calendar, CalendarMetadata, CalendarReadStore, CalendarWriteStore};

use crate::tests::{TestStoreContext, test_store_context};

#[rstest]
#[tokio::test]
async fn test_sync_pages_preserve_changes(
    #[from(test_store_context)]
    #[future]
    context: TestStoreContext,
) {
    let store = context.await.cal_store;
    let principal = "user";
    let cal_id = "paged";
    store
        .insert_calendar(Calendar {
            id: cal_id.to_string(),
            principal: principal.to_string(),
            timezone_id: None,
            meta: CalendarMetadata {
                description: None,
                order: 0,
                color: None,
                displayname: None,
            },
            deleted_at: None,
            synctoken: 0,
            push_topic: "test".to_string(),
            components: vec![CalendarObjectType::Event],
            subscription_url: None,
        })
        .await
        .unwrap();
    let template = CalendarObject::example_1();
    for id in ["one", "two", "three", "four", "five"] {
        let event =
            CalendarObject::from_ics(template.get_ics().replace(template.get_uid(), id)).unwrap();
        store
            .put_object(principal, cal_id, id, event, true)
            .await
            .unwrap();
    }
    let first = store
        .sync_changes_page(principal, cal_id, 0, Some(2), Some(5))
        .await
        .unwrap();
    assert!(first.truncated);
    assert_eq!(first.updated.len(), 2);
    let mut ids: HashSet<String> = first.updated.into_iter().map(|(id, _)| id).collect();

    // A concurrent edit must still be included on a later page.
    let changed =
        CalendarObject::from_ics(template.get_ics().replace(template.get_uid(), "one")).unwrap();
    store
        .put_object(principal, cal_id, "one", changed, true)
        .await
        .unwrap();
    let mut token = first.sync_token;
    loop {
        let page = store
            .sync_changes_page(principal, cal_id, token, Some(2), Some(5))
            .await
            .unwrap();
        assert!(page.updated.len() + page.deleted.len() <= 2);
        ids.extend(page.updated.into_iter().map(|(id, _)| id));
        token = page.sync_token;
        if !page.truncated {
            break;
        }
    }
    assert_eq!(ids.len(), 5);
    assert_eq!(token, 6);
    store
        .delete_object(principal, cal_id, "three", false)
        .await
        .unwrap();
    let page = store
        .sync_changes_page(principal, cal_id, token, Some(2), None)
        .await
        .unwrap();
    assert_eq!(page.deleted, vec!["three"]);
    assert_eq!(page.sync_token, 7);
    assert!(!page.truncated);
}

#[rstest]
#[tokio::test]
async fn test_repeated_delete_does_not_create_new_sync_changes(
    #[from(test_store_context)]
    #[future]
    context: TestStoreContext,
) {
    let store = context.await.cal_store;
    let principal = "user";
    let cal_id = "idempotent";
    store
        .insert_calendar(Calendar {
            id: cal_id.to_string(),
            principal: principal.to_string(),
            timezone_id: None,
            meta: CalendarMetadata {
                description: None,
                order: 0,
                color: None,
                displayname: None,
            },
            deleted_at: None,
            synctoken: 0,
            push_topic: "test".to_string(),
            components: vec![CalendarObjectType::Event],
            subscription_url: None,
        })
        .await
        .unwrap();
    store
        .put_object(
            principal,
            cal_id,
            "event",
            CalendarObject::example_1(),
            true,
        )
        .await
        .unwrap();
    store
        .delete_object(principal, cal_id, "event", true)
        .await
        .unwrap();
    let token = store
        .get_calendar(principal, cal_id, false)
        .await
        .unwrap()
        .synctoken;
    store
        .delete_object(principal, cal_id, "event", true)
        .await
        .unwrap();
    let (_, changes, next_token) = store.sync_changes(principal, cal_id, token).await.unwrap();
    assert!(changes.is_empty());
    assert_eq!(next_token, token);
}

#[rstest]
#[tokio::test]
async fn test_initial_sync_ignores_repeated_historical_deletions(
    #[from(test_store_context)]
    #[future]
    context: TestStoreContext,
) {
    let context = context.await;
    let store = context.cal_store;
    let principal = "user";
    let cal_id = "historical";
    store
        .insert_calendar(Calendar {
            id: cal_id.to_string(),
            principal: principal.to_string(),
            timezone_id: None,
            meta: CalendarMetadata {
                description: None,
                order: 0,
                color: None,
                displayname: None,
            },
            deleted_at: None,
            synctoken: 0,
            push_topic: "test".to_string(),
            components: vec![CalendarObjectType::Event],
            subscription_url: None,
        })
        .await
        .unwrap();
    store
        .put_object(
            principal,
            cal_id,
            "event",
            CalendarObject::example_1(),
            true,
        )
        .await
        .unwrap();
    store
        .delete_object(principal, cal_id, "event", true)
        .await
        .unwrap();
    let snapshot = store
        .get_calendar(principal, cal_id, false)
        .await
        .unwrap()
        .synctoken;

    // Reproduce duplicate deletion records produced by the previous server version.
    sqlx::query("INSERT INTO calendarobjectchangelog (principal, cal_id, object_id, operation, synctoken) VALUES (?, ?, ?, 'Delete', ?)")
        .bind(principal).bind(cal_id).bind("event").bind(snapshot + 1)
        .execute(&context.db).await.unwrap();
    sqlx::query("UPDATE calendars SET synctoken = ? WHERE principal = ? AND id = ?")
        .bind(snapshot + 1)
        .bind(principal)
        .bind(cal_id)
        .execute(&context.db)
        .await
        .unwrap();

    let page = store
        .sync_changes_page(principal, cal_id, 0, Some(100), Some(snapshot))
        .await
        .unwrap();
    assert!(page.deleted.is_empty());
    assert_eq!(page.sync_token, snapshot + 1);

    // A real restore and subsequent deletion after the snapshot remains visible.
    store
        .restore_object(principal, cal_id, "event")
        .await
        .unwrap();
    store
        .delete_object(principal, cal_id, "event", true)
        .await
        .unwrap();
    let page = store
        .sync_changes_page(principal, cal_id, 0, Some(100), Some(snapshot))
        .await
        .unwrap();
    assert_eq!(page.deleted, vec!["event"]);
}

#[rstest]
#[tokio::test]
async fn test_sync_full(
    #[from(test_store_context)]
    #[future]
    context: TestStoreContext,
) {
    let cal_store = context.await.cal_store;

    let principal = "user".to_string();
    let cal_id = "cal".to_string();

    let calendar = Calendar {
        id: cal_id.clone(),
        principal: principal.clone(),
        timezone_id: None,
        meta: CalendarMetadata {
            description: None,
            order: 0,
            color: None,
            displayname: None,
        },
        deleted_at: None,
        synctoken: 0,
        push_topic: "alskdj".to_string(),
        components: vec![CalendarObjectType::Event],
        subscription_url: None,
    };
    cal_store.insert_calendar(calendar).await.unwrap();

    let object = CalendarObject::example_1();
    let id1 = "53fe5a9f-df12-478c-9ed2-1a01d83e4975";
    let id2 = "d3008843-1204-4b7e-98b8-f038328431fe";
    let id3 = "688a2ebf-fe3b-40f1-a67b-1a137552a831";
    let id4 = "61022a0d-b478-4116-98bc-a06da19dc568";

    // A list of operations where objects get removed that never existed and objects get recreated
    // https://github.com/lennart-k/rustical/issues/251
    let operations = [
        (true, id1, 1),
        (true, id2, 2),
        (false, id1, 3),
        (true, id1, 4),
        (true, id3, 5),
        (false, id4, 5),
    ];

    for (add, id, synctoken_after) in operations {
        if add {
            // every resource has its own UID: two live objects cannot share one
            let object =
                CalendarObject::from_ics(object.get_ics().replace(object.get_uid(), id)).unwrap();
            cal_store
                .put_object(&principal, &cal_id, id, object, true)
                .await
                .unwrap();
        } else {
            cal_store
                .delete_object(&principal, &cal_id, id, false)
                .await
                .unwrap();
        }

        // Check that sync token gets incremented after every operation
        assert_eq!(
            cal_store
                .get_calendar(&principal, &cal_id, false)
                .await
                .unwrap()
                .synctoken,
            synctoken_after
        );

        for synctoken in 0..=synctoken_after {
            let (added, removed, newtoken) = cal_store
                .sync_changes(&principal, &cal_id, synctoken)
                .await
                .unwrap();

            let total_ids: Vec<&str> = added
                .iter()
                .map(|(id, _)| id.as_str())
                .chain(removed.iter().map(String::as_str))
                .collect();
            let unique_ids: HashSet<&str> = total_ids.clone().into_iter().collect();
            assert_eq!(
                total_ids.len(),
                unique_ids.len(),
                "Entries must all be unique"
            );
            assert_eq!(
                newtoken, synctoken_after,
                "since we're not doing syncs in batches the new synctoken must match the collection's synctoken"
            );
        }
    }
}

#[rstest]
#[tokio::test]
async fn test_sync_squash_operations(
    #[from(test_store_context)]
    #[future]
    context: TestStoreContext,
) {
    let cal_store = context.await.cal_store;

    let principal = "user".to_string();
    let cal_id = "cal".to_string();

    let calendar = Calendar {
        id: cal_id.clone(),
        principal: principal.clone(),
        timezone_id: None,
        meta: CalendarMetadata {
            description: None,
            order: 0,
            color: None,
            displayname: None,
        },
        deleted_at: None,
        synctoken: 0,
        push_topic: "alskdj".to_string(),
        components: vec![CalendarObjectType::Event],
        subscription_url: None,
    };
    cal_store.insert_calendar(calendar).await.unwrap();

    let object = CalendarObject::example_1();
    let id = "53fe5a9f-df12-478c-9ed2-1a01d83e4975".to_string();

    assert_eq!(
        (vec![], vec![], 0),
        cal_store
            .sync_changes(&principal, &cal_id, 0)
            .await
            .map(|(added, deleted, token)| (
                added.into_iter().map(|(id, _)| id).collect(),
                deleted,
                token
            ))
            .unwrap(),
    );

    cal_store
        .put_object(&principal, &cal_id, &id, object.clone(), true)
        .await
        .unwrap();

    assert_eq!(
        (vec![id.clone()], vec![], 1),
        cal_store
            .sync_changes(&principal, &cal_id, 0)
            .await
            .map(|(added, deleted, token)| (
                added.into_iter().map(|(id, _)| id).collect(),
                deleted,
                token
            ))
            .unwrap(),
    );

    cal_store
        .delete_object(&principal, &cal_id, &id, true)
        .await
        .unwrap();

    assert_eq!(
        (vec![], vec![id.clone()], 2),
        cal_store
            .sync_changes(&principal, &cal_id, 0)
            .await
            .map(|(added, deleted, token)| (
                added.into_iter().map(|(id, _)| id).collect(),
                deleted,
                token
            ))
            .unwrap(),
    );

    cal_store
        .put_object(&principal, &cal_id, &id, object.clone(), true)
        .await
        .unwrap();

    assert_eq!(
        (vec![id.clone()], vec![], 3),
        cal_store
            .sync_changes(&principal, &cal_id, 0)
            .await
            .map(|(added, deleted, token)| (
                added.into_iter().map(|(id, _)| id).collect(),
                deleted,
                token
            ))
            .unwrap(),
    );
}

#[rstest]
#[tokio::test]
async fn test_sync_no_changes_token(
    #[from(test_store_context)]
    #[future]
    context: TestStoreContext,
) {
    let cal_store = context.await.cal_store;

    let principal = "user".to_string();
    let cal_id = "cal".to_string();

    let calendar = Calendar {
        id: cal_id.clone(),
        principal: principal.clone(),
        timezone_id: None,
        meta: CalendarMetadata {
            description: None,
            order: 0,
            color: None,
            displayname: None,
        },
        deleted_at: None,
        synctoken: 0,
        push_topic: "alskdj".to_string(),
        components: vec![CalendarObjectType::Event],
        subscription_url: None,
    };
    cal_store.insert_calendar(calendar).await.unwrap();

    let object = CalendarObject::example_1();
    let id = "53fe5a9f-df12-478c-9ed2-1a01d83e4975".to_string();

    assert_eq!(
        (vec![], vec![], 0),
        cal_store
            .sync_changes(&principal, &cal_id, 0)
            .await
            .map(|(added, deleted, token)| (
                added.into_iter().map(|(id, _)| id).collect(),
                deleted,
                token
            ))
            .unwrap(),
    );

    cal_store
        .put_object(&principal, &cal_id, &id, object.clone(), true)
        .await
        .unwrap();

    assert_eq!(
        (vec![id.clone()], vec![], 1),
        cal_store
            .sync_changes(&principal, &cal_id, 0)
            .await
            .map(|(added, deleted, token)| (
                added.into_iter().map(|(id, _)| id).collect(),
                deleted,
                token
            ))
            .unwrap(),
    );

    assert_eq!(
        (vec![], vec![], 1),
        cal_store
            .sync_changes(&principal, &cal_id, 1)
            .await
            .map(|(added, deleted, token)| (
                added.into_iter().map(|(id, _)| id).collect(),
                deleted,
                token
            ))
            .unwrap(),
    );
}
