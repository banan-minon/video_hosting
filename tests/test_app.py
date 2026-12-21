from io import BytesIO

from app import db, User, Video, Reaction, Comment


def test_home_page_loads(client):
    response = client.get("/")
    assert response.status_code == 200


def test_register_success(client):
    response = client.post("/register", data={
        "nickname": "newuser", "email": "new@example.com",
        "password": "password1", "confirm_password": "password1",
    }, follow_redirects=True)
    assert response.status_code == 200
    with client.application.app_context():
        assert User.query.filter_by(email="new@example.com").first() is not None


def test_register_rejects_duplicate_email(client):
    response = client.post("/register", data={
        "nickname": "another", "email": "tester@example.com",
        "password": "password1", "confirm_password": "password1",
    })
    assert response.status_code == 200
    assert "email уже зарегистрирован" in response.get_data(as_text=True)


def test_register_rejects_mismatched_passwords(client):
    response = client.post("/register", data={
        "nickname": "another", "email": "another@example.com",
        "password": "password1", "confirm_password": "different",
    })
    assert response.status_code == 200
    assert "Пароли не совпадают" in response.get_data(as_text=True)


def test_login_success_by_email(client, helpers):
    response = helpers["login"](client)
    assert response.status_code == 200
    assert b"tester" in response.data


def test_login_success_by_nickname(client):
    response = client.post("/login", data={
        "email": "tester", "password": "secret123"
    }, follow_redirects=True)
    assert response.status_code == 200
    assert b"tester" in response.data


def test_login_rejects_wrong_password(client):
    response = client.post("/login", data={
        "email": "tester@example.com", "password": "wrongpass"
    }, follow_redirects=True)
    assert "Неверный email или пароль" in response.get_data(as_text=True)


def test_private_pages_require_login(client):
    assert client.get("/my-videos").status_code in (302, 401)
    assert client.get("/upload").status_code in (302, 401)


def test_admin_page_forbidden_for_regular_user(client, helpers):
    helpers["login"](client)
    assert client.get("/admin").status_code == 403


def test_admin_page_available_for_admin(client):
    client.post("/login", data={
        "email": "admin@example.com", "password": "admin123"
    })
    assert client.get("/admin").status_code == 200


def test_home_shows_only_unrestricted_videos(client, helpers):
    with client.application.app_context():
        helpers["create_video"](restriction="none", title="Visible")
        helpers["create_video"](restriction="shadowban", title="Hidden shadowban")
        helpers["create_video"](restriction="violation", title="Hidden violation")
    response = client.get("/")
    html = response.get_data(as_text=True)
    assert "Visible" in html
    assert "Hidden shadowban" not in html
    assert "Hidden violation" not in html


def test_video_visibility_rules(client, helpers):
    with client.application.app_context():
        violation_id = helpers["create_video"](restriction="violation")
        shadowban_id = helpers["create_video"](restriction="shadowban")
        ban_id = helpers["create_video"](restriction="ban")
    assert client.get(f"/video/{violation_id}").status_code == 403
    assert client.get(f"/video/{shadowban_id}").status_code == 200
    assert client.get(f"/video/{ban_id}").status_code == 403


def test_video_author_can_view_violation(client, helpers):
    with client.application.app_context():
        video_id = helpers["create_video"](user_id=1, restriction="violation")
    helpers["login"](client)
    assert client.get(f"/video/{video_id}").status_code == 200


def test_unknown_video_returns_404(client):
    assert client.get("/video/9999").status_code == 404


def test_comment_requires_login(client, helpers):
    with client.application.app_context():
        video_id = helpers["create_video"]()
    response = client.post(f"/video/{video_id}", data={"text": "Комментарий"})
    assert response.status_code == 302
    assert "/login" in response.location


def test_authenticated_user_can_comment(client, helpers):
    with client.application.app_context():
        video_id = helpers["create_video"]()
    helpers["login"](client)
    response = client.post(f"/video/{video_id}", data={"text": "Мой комментарий"}, follow_redirects=True)
    assert response.status_code == 200
    assert "Мой комментарий" in response.get_data(as_text=True)
    with client.application.app_context():
        assert Comment.query.filter_by(video_id=video_id).count() == 1


def test_reaction_like_and_switch_to_dislike(client, helpers):
    with client.application.app_context():
        video_id = helpers["create_video"]()
    helpers["login"](client)
    client.post(f"/video/{video_id}/react", data={"action": "like"})
    with client.application.app_context():
        video = db.session.get(Video, video_id)
        assert video.likes == 1 and video.dislikes == 0
    client.post(f"/video/{video_id}/react", data={"action": "dislike"})
    with client.application.app_context():
        video = db.session.get(Video, video_id)
        assert video.likes == 0 and video.dislikes == 1
        assert Reaction.query.filter_by(video_id=video_id).count() == 1


def test_reaction_can_be_removed_by_repeating_same_action(client, helpers):
    with client.application.app_context():
        video_id = helpers["create_video"]()
    helpers["login"](client)
    client.post(f"/video/{video_id}/react", data={"action": "like"})
    client.post(f"/video/{video_id}/react", data={"action": "like"})
    with client.application.app_context():
        video = db.session.get(Video, video_id)
        assert video.likes == 0
        assert Reaction.query.filter_by(video_id=video_id).count() == 0


def test_admin_can_change_video_restriction(client, helpers):
    with client.application.app_context():
        video_id = helpers["create_video"]()
    client.post("/login", data={"email": "admin@example.com", "password": "admin123"})
    response = client.post(f"/admin/video/{video_id}/restrict", data={"restriction": "shadowban"})
    assert response.status_code == 302
    with client.application.app_context():
        assert db.session.get(Video, video_id).restriction == "shadowban"


def test_regular_user_cannot_change_video_restriction(client, helpers):
    with client.application.app_context():
        video_id = helpers["create_video"]()
    helpers["login"](client)
    assert client.post(f"/admin/video/{video_id}/restrict", data={"restriction": "ban"}).status_code == 403


def test_upload_rejects_non_mp4_extension(client, helpers):
    helpers["login"](client)
    response = client.post("/upload", data={
        "title": "Bad file", "category_id": "1",
        "video_file": (BytesIO(b"not a video"), "file.txt", "text/plain"),
    }, content_type="multipart/form-data")
    assert response.status_code == 200
    assert "формате mp4" in response.get_data(as_text=True)


def test_upload_rejects_text_disguised_as_mp4(client, helpers):
    helpers["login"](client)
    response = client.post("/upload", data={
        "title": "Fake video", "category_id": "1",
        "video_file": (BytesIO(b"this is only text"), "fake.mp4", "video/mp4"),
    }, content_type="multipart/form-data")
    assert response.status_code == 200
    assert "не похоже на корректный MP4" in response.get_data(as_text=True)


def test_upload_accepts_mp4_named_file_and_saves_record(client, helpers):
    helpers["login"](client)
    response = client.post("/upload", data={
        "title": "Uploaded video", "description": "Description", "category_id": "1",
        "video_file": (BytesIO(b"\x00\x00\x00\x18ftypisom\x00\x00\x02\x00"), "video.mp4", "video/mp4"),
    }, content_type="multipart/form-data", follow_redirects=True)
    assert response.status_code == 200
    with client.application.app_context():
        assert Video.query.filter_by(title="Uploaded video").first() is not None


def test_logout_ends_session(client, helpers):
    helpers["login"](client)
    response = client.post("/logout", follow_redirects=True)
    assert response.status_code == 200
    assert client.get("/my-videos").status_code in (302, 401)


def test_reaction_requires_login(client, helpers):
    with client.application.app_context():
        video_id = helpers["create_video"]()
    response = client.post(f"/video/{video_id}/react", data={"action": "like"})
    assert response.status_code == 302
    assert "/login" in response.location


def test_my_videos_are_sorted_by_engagement_in_database(client, helpers):
    with client.application.app_context():
        lower_id = helpers["create_video"](title="Few reactions")
        higher_id = helpers["create_video"](title="Many reactions")
        db.session.add_all([
            Reaction(user_id=2, video_id=lower_id, is_like=True),
            Reaction(user_id=2, video_id=higher_id, is_like=True),
            Reaction(user_id=1, video_id=higher_id, is_like=False),
        ])
        db.session.commit()
    helpers["login"](client)
    response = client.get("/my-videos")
    html = response.get_data(as_text=True)
    assert html.index("Many reactions") < html.index("Few reactions")


def test_state_changing_post_without_csrf_token_is_rejected(client):
    client.application.config["WTF_CSRF_ENABLED"] = True
    response = client.post("/login", data={"email": "tester@example.com", "password": "secret123"})
    assert response.status_code == 400
    assert "CSRF" in response.get_data(as_text=True)


def test_csrf_token_from_form_allows_valid_post(client):
    import re

    client.application.config["WTF_CSRF_ENABLED"] = True
    form = client.get("/login")
    token = re.search(r'name="csrf_token" value="([^"]+)"', form.get_data(as_text=True))
    assert token is not None
    response = client.post("/login", data={
        "email": "tester@example.com",
        "password": "secret123",
        "csrf_token": token.group(1),
    }, follow_redirects=True)
    assert response.status_code == 200
    assert b"tester" in response.data


def test_csrf_protects_each_state_changing_route(client):
    client.application.config["WTF_CSRF_ENABLED"] = True
    targets = [
        ("/register", {}),
        ("/login", {}),
        ("/logout", {}),
        ("/upload", {}),
        ("/video/1", {"text": "comment"}),
        ("/video/1/react", {"action": "like"}),
        ("/admin/video/1/restrict", {"restriction": "ban"}),
    ]
    for path, data in targets:
        response = client.post(path, data=data)
        assert response.status_code == 400, path


def test_video_and_comment_indexes_match_query_filters():
    video_indexes = {tuple(column.name for column in index.columns) for index in Video.__table__.indexes}
    comment_indexes = {tuple(column.name for column in index.columns) for index in Comment.__table__.indexes}
    assert ("restriction", "created_at") in video_indexes
    assert ("user_id", "restriction") in video_indexes
    assert ("video_id", "created_at") in comment_indexes


def test_logout_does_not_mutate_state_on_get(client, helpers):
    helpers["login"](client)
    assert client.get("/logout").status_code == 405
    assert client.get("/my-videos").status_code == 200


def test_init_admin_uses_environment_and_never_prints_password(client, monkeypatch):
    monkeypatch.setenv("ADMIN_NICKNAME", "bootstrapadmin")
    monkeypatch.setenv("ADMIN_EMAIL", "bootstrap@example.test")
    monkeypatch.setenv("ADMIN_PASSWORD", "private-test-password-123")
    result = client.application.test_cli_runner().invoke(args=["init-admin"])
    assert result.exit_code == 0
    assert "private-test-password-123" not in result.output
    with client.application.app_context():
        created = User.query.filter_by(nickname="bootstrapadmin").one()
        assert created.role == "admin"
        assert created.password != "private-test-password-123"


def test_init_db_refuses_existing_application_database_without_changes(client):
    result = client.application.test_cli_runner().invoke(args=["init-db"])
    assert result.exit_code == 1
    assert "Existing application tables detected" in result.output
    with client.application.app_context():
        assert User.query.filter_by(email="tester@example.com").count() == 1


def test_reset_admin_password_rotates_only_existing_admin_without_echo(client, monkeypatch):
    from werkzeug.security import check_password_hash

    monkeypatch.setenv("ADMIN_EMAIL", "admin@example.com")
    monkeypatch.setenv("ADMIN_PASSWORD", "rotated-admin-test-password")
    result = client.application.test_cli_runner().invoke(args=["reset-admin-password"])
    assert result.exit_code == 0
    assert "rotated-admin-test-password" not in result.output
    with client.application.app_context():
        admin = User.query.filter_by(email="admin@example.com").one()
        assert check_password_hash(admin.password, "rotated-admin-test-password")


def test_sqlite_enforces_declared_foreign_keys(client):
    from sqlalchemy.exc import IntegrityError

    with client.application.app_context():
        db.session.add(Reaction(user_id=99999, video_id=99999, is_like=True))
        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
        else:
            raise AssertionError("SQLite accepted a reaction with missing foreign keys")


def test_video_page_has_mobile_viewport_metadata(client, helpers):
    with client.application.app_context():
        video_id = helpers["create_video"]()
    response = client.get(f"/video/{video_id}")
    assert b'name="viewport" content="width=device-width, initial-scale=1.0"' in response.data
