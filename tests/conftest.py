import os

os.environ.setdefault("DATABASE_URL", "sqlite://")
os.environ.setdefault("SECRET_KEY", "test-secret-key")

import pytest
from app import app, db, User, Category, Video
from werkzeug.security import generate_password_hash


@pytest.fixture()
def client(tmp_path):
    app.config.update(
        TESTING=True,
        WTF_CSRF_ENABLED=False,
        UPLOAD_FOLDER=str(tmp_path / "uploads"),
        MAX_CONTENT_LENGTH=10 * 1024 * 1024,
    )
    os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)

    with app.app_context():
        db.drop_all()
        db.create_all()
        category = Category(name="Игры")
        user = User(
            nickname="tester",
            email="tester@example.com",
            password=generate_password_hash("secret123"),
            role="user",
        )
        admin = User(
            nickname="admin",
            email="admin@example.com",
            password=generate_password_hash("admin123"),
            role="admin",
        )
        db.session.add_all([category, user, admin])
        db.session.commit()

    with app.test_client() as test_client:
        yield test_client

    with app.app_context():
        db.session.remove()
        db.drop_all()


def login(client, email="tester@example.com", password="secret123"):
    return client.post(
        "/login",
        data={"email": email, "password": password},
        follow_redirects=True,
    )


def create_video(user_id=1, category_id=1, restriction="none", title="Тестовое видео"):
    video = Video(
        title=title,
        description="Описание",
        filename="test.mp4",
        user_id=user_id,
        category_id=category_id,
        restriction=restriction,
    )
    db.session.add(video)
    db.session.commit()
    return video.id


@pytest.fixture()
def helpers():
    return {"login": login, "create_video": create_video}
