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
