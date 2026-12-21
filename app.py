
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
from flask_login import (
    LoginManager, UserMixin,
    login_user, login_required,
    logout_user, current_user
)
from werkzeug.security import (
    generate_password_hash,
    check_password_hash
)
from sqlalchemy import case, func, or_
from sqlalchemy.orm import joinedload




app = Flask(__name__)

app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY") or os.urandom(32)

app.config["SQLALCHEMY_DATABASE_URI"] = os.environ.get(
    "DATABASE_URL", "sqlite:///video_hosting.db"
)
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False

app.config["UPLOAD_FOLDER"] = os.path.join("static", "uploads")

app.config["MAX_CONTENT_LENGTH"] = 500 * 1024 * 1024

os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)

db = SQLAlchemy(app)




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
        nullable=False,
        index=True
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
        nullable=False,
        index=True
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




with app.app_context():

    db.create_all()

    admin_user = User.query.filter_by(
        nickname="admin"
    ).first()

    if not admin_user:

        admin_user = User(
            nickname="admin",
            email="admin@wsr.ru",
            password=generate_password_hash(
                "oiSD$83s4Fda23d_S23"
            ),
            role="admin"
        )

        db.session.add(admin_user)

    else:
        admin_user.role = "admin"

    if Category.query.count() == 0:

        categories = [
            "Игры",
            "Музыка",
            "Образование",
            "Юмор",
            "Технологии",
            "Спорт"
        ]

        for category_name in categories:

            category = Category(
                name=category_name
            )

            db.session.add(category)

    db.session.commit()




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
@app.route(
    "/logout",
    methods=["GET", "POST"]
)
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
