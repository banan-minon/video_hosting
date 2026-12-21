
import os
import re
import uuid
from datetime import datetime
from functools import wraps

from flask import (
    Flask, render_template, request,
    redirect, url_for, flash, abort
)
from flask_sqlalchemy import SQLAlchemy
from flask_wtf.csrf import CSRFProtect
from flask_login import (
    LoginManager, UserMixin,
    login_user, login_required,
    logout_user, current_user
)
from werkzeug.security import (
    generate_password_hash,
    check_password_hash
)
from sqlalchemy import Index, case, event, func, inspect as sqlalchemy_inspect, or_
from sqlalchemy.orm import joinedload




app = Flask(__name__)

app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY") or os.urandom(32)
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE", "0") == "1",
)
csrf = CSRFProtect(app)

app.config["SQLALCHEMY_DATABASE_URI"] = os.environ.get(
    "DATABASE_URL", "sqlite:///video_hosting.db"
)
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False

app.config["UPLOAD_FOLDER"] = os.path.join("static", "uploads")

app.config["MAX_CONTENT_LENGTH"] = 500 * 1024 * 1024

os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)

db = SQLAlchemy(app)

with app.app_context():
    if db.engine.dialect.name == "sqlite":
        @event.listens_for(db.engine, "connect")
        def enable_sqlite_foreign_keys(connection, _record):
            cursor = connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()


login_manager = LoginManager()
login_manager.init_app(app)

login_manager.login_view = "login"
login_manager.login_message = "Сначала войдите в аккаунт."


@login_manager.user_loader
def load_user(user_id):
    return db.session.get(User, int(user_id))




class User(UserMixin, db.Model):

    id = db.Column(db.Integer, primary_key=True)

    nickname = db.Column(
        db.String(50),
        unique=True,
        nullable=False
    )

    email = db.Column(
        db.String(120),
        unique=True,
        nullable=False
    )

    password = db.Column(
        db.String(255),
        nullable=False
    )

    role = db.Column(
        db.String(20),
        default="user",
        nullable=False
    )

    videos = db.relationship(
        "Video",
        backref="author",
        lazy=True
    )




class Category(db.Model):

    id = db.Column(db.Integer, primary_key=True)

    name = db.Column(
        db.String(100),
        unique=True,
        nullable=False
    )

    videos = db.relationship(
        "Video",
        backref="category",
        lazy=True
    )




class Video(db.Model):

    id = db.Column(db.Integer, primary_key=True)

    title = db.Column(
        db.String(150),
        nullable=False
    )

    description = db.Column(
        db.Text,
        nullable=True
    )

    filename = db.Column(
        db.String(255),
        nullable=False
    )

    created_at = db.Column(
        db.DateTime,
        default=datetime.now,
        nullable=False
    )

    restriction = db.Column(
        db.String(20),
        default="none",
        nullable=False
    )

    user_id = db.Column(
        db.Integer,
        db.ForeignKey("user.id"),
        nullable=False
    )

    category_id = db.Column(
        db.Integer,
        db.ForeignKey("category.id"),
        nullable=False
    )

    likes = db.Column(
        db.Integer,
        default=0,
        nullable=False
    )

    dislikes = db.Column(
        db.Integer,
        default=0,
        nullable=False
    )

    __table_args__ = (
        Index("ix_video_public_created", "restriction", "created_at"),
        Index("ix_video_owner_restriction", "user_id", "restriction"),
    )

    @property
    def restriction_label(self):

        labels = {
            "none": "Нет ограничений",
            "violation": "Нарушение",
            "shadowban": "Теневой бан",
            "ban": "Бан"
        }

        return labels.get(
            self.restriction,
            "Нет ограничений"
        )




class Reaction(db.Model):

    id = db.Column(
        db.Integer,
        primary_key=True
    )

    user_id = db.Column(
        db.Integer,
        db.ForeignKey("user.id"),
        nullable=False
    )

    video_id = db.Column(
        db.Integer,
        db.ForeignKey("video.id"),
        nullable=False
    )

    is_like = db.Column(
        db.Boolean,
        nullable=False
    )

    __table_args__ = (
        db.UniqueConstraint(
            "user_id",
            "video_id",
            name="unique_user_video_reaction"
        ),
    )




class Comment(db.Model):

    id = db.Column(
        db.Integer,
        primary_key=True
    )

    text = db.Column(
        db.Text,
        nullable=False
    )

    created_at = db.Column(
        db.DateTime,
        default=datetime.now,
        nullable=False
    )

    user_id = db.Column(
        db.Integer,
        db.ForeignKey("user.id"),
        nullable=False
    )

    video_id = db.Column(
        db.Integer,
        db.ForeignKey("video.id"),
        nullable=False
    )

    author = db.relationship(
        "User",
        backref="comments"
    )

    __table_args__ = (
        Index("ix_comment_video_created", "video_id", "created_at"),
    )




@app.cli.command("init-db")
def init_db():
    """Initialize an empty database; use migrate-sqlite-indexes for existing SQLite data."""
    existing_tables = set(sqlalchemy_inspect(db.engine).get_table_names())
    managed_tables = {"user", "category", "video", "reaction", "comment"}
    if existing_tables.intersection(managed_tables):
        raise SystemExit("Existing application tables detected. Use flask migrate-sqlite-indexes for SQLite; init-db is for a fresh database only.")
    db.create_all()
    if Category.query.count() == 0:
        db.session.add_all([
            Category(name=name)
            for name in ("Игры", "Музыка", "Образование", "Юмор", "Технологии", "Спорт")
        ])
        db.session.commit()
    print("Database initialized; existing records were preserved.")


@app.cli.command("migrate-sqlite-indexes")
def migrate_sqlite_indexes():
    """Back up the SQLite file and safely add the query-supporting indexes."""
    import sqlite3
    from datetime import timezone

    if not db.engine.url.drivername.startswith("sqlite"):
        raise SystemExit("This migration supports SQLite databases only.")
    source = db.engine.raw_connection()
    try:
        cursor = source.cursor()
        database_path = cursor.execute("PRAGMA database_list").fetchone()[2]
        if not database_path:
            raise SystemExit("In-memory SQLite has no file to back up; no migration performed.")
        backup_path = f"{database_path}.backup-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')}"
        backup = sqlite3.connect(backup_path)
        try:
            source.backup(backup)
        finally:
            backup.close()
        required = {"video", "comment"}
        existing_tables = {row[0] for row in cursor.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not required.issubset(existing_tables):
            raise SystemExit("Expected video/comment tables were not found; run flask init-db first.")
        cursor.execute("CREATE INDEX IF NOT EXISTS ix_video_public_created ON video (restriction, created_at)")
        cursor.execute("CREATE INDEX IF NOT EXISTS ix_video_owner_restriction ON video (user_id, restriction)")
        cursor.execute("CREATE INDEX IF NOT EXISTS ix_comment_video_created ON comment (video_id, created_at)")
        source.commit()
        print(f"Indexes applied. Backup: {backup_path}")
    except Exception:
        source.rollback()
        raise
    finally:
        source.close()


@app.cli.command("init-admin")
def init_admin():
    """Create an initial administrator from environment variables once."""
    nickname = os.environ.get("ADMIN_NICKNAME", "").strip()
    email = os.environ.get("ADMIN_EMAIL", "").strip().lower()
    password = os.environ.get("ADMIN_PASSWORD", "")
    if not nickname or not email or not password:
        raise SystemExit("Set ADMIN_NICKNAME, ADMIN_EMAIL and ADMIN_PASSWORD before running init-admin.")
    if len(password) < 12:
        raise SystemExit("ADMIN_PASSWORD must contain at least 12 characters.")
    if User.query.filter(or_(User.nickname == nickname, User.email == email)).first():
        raise SystemExit("An account with that nickname or email already exists; no changes made.")
    db.session.add(User(
        nickname=nickname,
        email=email,
        password=generate_password_hash(password),
        role="admin",
    ))
    db.session.commit()
    print("Administrator account created.")


@app.cli.command("reset-admin-password")
def reset_admin_password():
    """Rotate an existing administrator password without echoing it."""
    email = os.environ.get("ADMIN_EMAIL", "").strip().lower()
    password = os.environ.get("ADMIN_PASSWORD", "")
    if not email or not password:
        raise SystemExit("Set ADMIN_EMAIL and ADMIN_PASSWORD before rotating the admin password.")
    if len(password) < 12:
        raise SystemExit("ADMIN_PASSWORD must contain at least 12 characters.")
    account = User.query.filter_by(email=email).first()
    if account is None or account.role != "admin":
        raise SystemExit("No administrator with that email exists; no changes made.")
    account.password = generate_password_hash(password)
    db.session.commit()
    print("Administrator password updated.")




def admin_required(f):

    @wraps(f)
    def decorated_function(*args, **kwargs):

        if (
            not current_user.is_authenticated
            or current_user.role != "admin"
        ):
            abort(403)

        return f(*args, **kwargs)

    return decorated_function




def can_view_video(video):

    if not current_user.is_authenticated:
        return video.restriction not in (
            "violation",
            "ban"
        )

    is_admin = current_user.role == "admin"
    is_author = current_user.id == video.user_id

    if video.restriction == "ban":
        return is_admin

    if video.restriction == "violation":
        return is_admin or is_author

    return True

@app.route("/")
def home():

    videos = (
        Video.query
        .options(joinedload(Video.author), joinedload(Video.category))
        .filter_by(restriction="none")
        .order_by(Video.created_at.desc())
        .limit(10)
        .all()
    )

    return render_template(
        "home.html",
        videos=videos
    )


@app.route("/my-videos")
@login_required
def my_videos():

    videos = (
        Video.query
        .options(joinedload(Video.category))
        .filter(
            Video.user_id == current_user.id,
            Video.restriction != "ban"
        )
        .order_by((Video.likes + Video.dislikes).desc(), Video.created_at.desc())
        .all()
    )

    return render_template(
        "my_videos.html",
        videos=videos
    )




@app.route("/upload", methods=["GET", "POST"])
@login_required
def upload_video():

    categories = Category.query.all()

    if request.method == "POST":

        title = request.form.get(
            "title", ""
        ).strip()

        description = request.form.get(
            "description", ""
        ).strip()

        category_id = request.form.get(
            "category_id"
        )

        file = request.files.get(
            "video_file"
        )

        errors = []

        if not title:
            errors.append(
                "Введите название ролика."
            )

        elif len(title) > 150:
            errors.append(
                "Название не должно быть длиннее 150 символов."
            )

        category = None

        if category_id:

            try:
                category = db.session.get(
                    Category,
                    int(category_id)
                )

            except (ValueError, TypeError):
                category = None

        if not category:
            errors.append(
                "Выберите категорию из списка."
            )

        if not file or file.filename == "":

            errors.append(
                "Выберите видеофайл."
            )

        else:

            if not file.filename.lower().endswith(".mp4"):

                errors.append(
                    "Видеофайл должен быть в формате mp4."
                )

            elif file.mimetype != "video/mp4":

                errors.append(
                    "Файл должен иметь формат MP4."
                )

            else:
                # MIME и расширение задаются клиентом, поэтому дополнительно
                # проверяем сигнатуру контейнера MP4 (box ftyp в начале файла).
                header = file.stream.read(12)
                file.stream.seek(0)

                if len(header) < 8 or header[4:8] != b"ftyp":
                    errors.append(
                        "Содержимое файла не похоже на корректный MP4."
                    )

        if errors:

            for error in errors:
                flash(error, "error")

            return render_template(
                "upload.html",
                categories=categories,
                title=title,
                description=description,
                selected_category=category_id
            )

        unique_filename = (
            f"{uuid.uuid4().hex}.mp4"
        )

        file_path = os.path.join(
            app.config["UPLOAD_FOLDER"],
            unique_filename
        )

        file.save(file_path)

        video = Video(
            title=title,
            description=description,
            filename=unique_filename,
            category_id=category.id,
            user_id=current_user.id,
            restriction="none"
        )

        db.session.add(video)
        db.session.commit()

        flash(
            "Видеоролик успешно загружен!",
            "success"
        )

        return redirect(
            url_for("my_videos")
        )

    return render_template(
        "upload.html",
        categories=categories
    )




@app.route("/register", methods=["GET", "POST"])
def register():

    if current_user.is_authenticated:
        return redirect(
            url_for("home")
        )

    if request.method == "POST":

        nickname = request.form.get(
            "nickname", ""
        ).strip()

        email = request.form.get(
            "email", ""
        ).strip().lower()

        password = request.form.get(
            "password", ""
        )

        confirm_password = request.form.get(
            "confirm_password", ""
        )

        errors = []

        if not nickname:

            errors.append(
                "Введите никнейм."
            )

        elif len(nickname) > 50:

            errors.append(
                "Никнейм должен быть не длиннее 50 символов."
            )

        if not email:

            errors.append(
                "Введите email."
            )

        elif not re.fullmatch(
            r"[^@\s]+@[^@\s]+\.[^@\s]+",
            email
        ):

            errors.append(
                "Введите корректный email."
            )

        if not password:

            errors.append(
                "Введите пароль."
            )

        elif len(password) < 6:

            errors.append(
                "Пароль должен содержать минимум 6 символов."
            )

        if password != confirm_password:

            errors.append(
                "Пароли не совпадают."
            )

        existing_user = User.query.filter(
            or_(
                User.nickname == nickname,
                User.email == email
            )
        ).first()

        if existing_user:

            if existing_user.nickname == nickname:

                errors.append(
                    "Такой никнейм уже занят."
                )

            if existing_user.email == email:

                errors.append(
                    "Такой email уже зарегистрирован."
                )

        if errors:

            for error in errors:
                flash(error, "error")

            return render_template(
                "register.html",
                nickname=nickname,
                email=email
            )

        user = User(
            nickname=nickname,
            email=email,
            password=generate_password_hash(
                password
            ),
            role="user"
        )

        db.session.add(user)
        db.session.commit()

        flash(
            "Регистрация успешна! Теперь войдите.",
            "success"
        )

        return redirect(
            url_for("login")
        )

    return render_template(
        "register.html"
    )




@app.route("/login", methods=["GET", "POST"])
def login():

    if current_user.is_authenticated:
        return redirect(
            url_for("home")
        )

    if request.method == "POST":

        email = request.form.get(
            "email", ""
        ).strip().lower()

        password = request.form.get(
            "password", ""
        )

        user = User.query.filter(
            or_(
                User.email == email,
                User.nickname == email
            )
        ).first()

        if (
            user
            and check_password_hash(
                user.password,
                password
            )
        ):

            login_user(user)

            flash(
                "Вы успешно вошли!",
                "success"
            )

            if user.role == "admin":

                return redirect(
                    url_for("admin_videos")
                )

            return redirect(
                url_for("home")
            )

        flash(
            "Неверный email или пароль.",
            "error"
        )

    return render_template(
        "login.html"
    )




@app.route(
    "/video/<int:video_id>",
    methods=["GET", "POST"]
)
def video_detail(video_id):

    video = db.session.get(
        Video,
        video_id
    )

    if not video:
        abort(404)

    if not can_view_video(video):
        abort(403)

    if request.method == "POST":

        if not current_user.is_authenticated:

            return redirect(
                url_for("login")
            )

        text = request.form.get(
            "text", ""
        ).strip()

        if not text:

            flash(
                "Комментарий не может быть пустым.",
                "error"
            )

        elif len(text) > 2000:

            flash(
                "Комментарий слишком длинный.",
                "error"
            )

        else:

            comment = Comment(
                text=text,
                user_id=current_user.id,
                video_id=video.id
            )

            db.session.add(comment)
            db.session.commit()

            return redirect(
                url_for(
                    "video_detail",
                    video_id=video.id
                )
            )

    comments = (
        Comment.query
        .options(joinedload(Comment.author))
        .filter_by(video_id=video.id)
        .order_by(Comment.created_at.desc())
        .limit(100)
        .all()
    )

    user_reaction = None

    if current_user.is_authenticated:

        reaction = Reaction.query.filter_by(
            user_id=current_user.id,
            video_id=video.id
        ).first()

        if reaction:

            user_reaction = (
                "like"
                if reaction.is_like
                else "dislike"
            )

    return render_template(
        "video.html",
        video=video,
        comments=comments,
        user_reaction=user_reaction
    )




@app.route(
    "/video/<int:video_id>/react",
    methods=["POST"]
)
@login_required
def react_video(video_id):

    video = db.session.get(
        Video,
        video_id
    )

    if not video:
        abort(404)

    if not can_view_video(video):
        abort(403)

    action = request.form.get(
        "action"
    )

    if action not in (
        "like",
        "dislike"
    ):

        return redirect(
            url_for(
                "video_detail",
                video_id=video.id
            )
        )

    is_like = action == "like"

    existing = Reaction.query.filter_by(
        user_id=current_user.id,
        video_id=video.id
    ).first()

    if existing:

        if existing.is_like == is_like:

            db.session.delete(
                existing
            )

        else:

            existing.is_like = is_like

    else:

        reaction = Reaction(
            user_id=current_user.id,
            video_id=video.id,
            is_like=is_like
        )

        db.session.add(
            reaction
        )

    counts = db.session.query(
        func.coalesce(func.sum(case((Reaction.is_like.is_(True), 1), else_=0)), 0),
        func.coalesce(func.sum(case((Reaction.is_like.is_(False), 1), else_=0)), 0),
    ).filter(Reaction.video_id == video.id).one()
    video.likes, video.dislikes = counts
    db.session.commit()

    return redirect(
        url_for(
            "video_detail",
            video_id=video.id
        )
    )
@app.route("/logout", methods=["POST"])
@login_required
def logout():

    logout_user()

    flash(
        "Вы вышли из аккаунта.",
        "success"
    )

    return redirect(
        url_for("login")
    )
@app.route("/admin")
@admin_required
def admin_videos():

    videos = (
        Video.query
        .order_by(Video.created_at.desc())
        .all()
    )

    return render_template(
        "admin.html",
        videos=videos
    )

@app.route(
    "/admin/video/<int:video_id>/restrict",
    methods=["POST"]
)
@admin_required
def set_restriction(video_id):

    video = db.session.get(
        Video,
        video_id
    )

    if not video:
        abort(404)

    new_status = request.form.get(
        "restriction"
    )

    allowed_statuses = (
        "none",
        "violation",
        "shadowban",
        "ban"
    )

    if new_status in allowed_statuses:

        video.restriction = new_status

        db.session.commit()

        flash(
            "Статус ролика обновлен.",
            "success"
        )

    return redirect(
        url_for("admin_videos")
    )




@app.errorhandler(413)
def file_too_large(error):

    return (
        "Файл слишком большой. Максимальный размер — 500 МБ.",
        413
    )




if __name__ == "__main__":

    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")
