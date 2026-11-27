
from flask import Flask, render_template, request, redirect, url_for, flash
from flask_sqlalchemy import SQLAlchemy
from flask_login import (
    LoginManager, UserMixin,
    login_user, login_required,
    logout_user, current_user
)
from werkzeug.security import generate_password_hash, check_password_hash
from sqlalchemy import or_
import re

app = Flask(__name__)

app.config["SECRET_KEY"] = "change-this-secret-key"
app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///video_hosting.db"
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False

db = SQLAlchemy(app)

login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = "login"
login_manager.login_message = "Сначала войдите в аккаунт."


class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)

    nickname = db.Column(db.String(50), unique=True, nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=False)
    password = db.Column(db.String(255), nullable=False)

    role = db.Column(db.String(20), default="user", nullable=False)


@login_manager.user_loader
def load_user(user_id):
    return db.session.get(User, int(user_id))


@app.route("/")
def home():
    return render_template("home.html")


@app.route("/register", methods=["GET", "POST"])
def register():

    if current_user.is_authenticated:
        return redirect(url_for("home"))

    if request.method == "POST":

        nickname = request.form.get("nickname", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        errors = []

        if not nickname:
            errors.append("Введите никнейм.")

        if len(nickname) > 50:
            errors.append("Никнейм должен быть не длиннее 50 символов.")

        if not email:
            errors.append("Введите email.")
        elif not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
            errors.append("Введите корректный email.")

        if not password:
            errors.append("Введите пароль.")
        elif len(password) < 6:
            errors.append("Пароль должен содержать минимум 6 символов.")

        if password != confirm_password:
            errors.append("Пароли не совпадают.")

        existing_user = User.query.filter(
            or_(
                User.nickname == nickname,
                User.email == email
            )
        ).first()

        if existing_user:
            if existing_user.nickname == nickname:
                errors.append("Такой никнейм уже занят.")

            if existing_user.email == email:
                errors.append("Такой email уже зарегистрирован.")

        if errors:
            for error in errors:
                flash(error, "error")

            return render_template(
                "register.html",
                nickname=nickname,
                email=email
            )

        hashed_password = generate_password_hash(password)

        user = User(
            nickname=nickname,
            email=email,
            password=hashed_password,
            role="user"
        )

        db.session.add(user)
        db.session.commit()

        flash("Регистрация успешна! Теперь войдите.", "success")
        return redirect(url_for("login"))

    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():

    if current_user.is_authenticated:
        return redirect(url_for("home"))

    if request.method == "POST":

        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        user = User.query.filter_by(email=email).first()

        if user and check_password_hash(user.password, password):

            login_user(user)

            flash("Вы успешно вошли!", "success")
            return redirect(url_for("home"))

        flash("Неверный email или пароль.", "error")

    return render_template("login.html")


@app.route("/logout", methods=["POST"])
@login_required
def logout():

    logout_user()

    flash("Вы вышли из аккаунта.", "success")
    return redirect(url_for("login"))


@app.route("/profile")
@login_required
def profile():
    return f"Привет, {current_user.nickname}!"


if __name__ == "__main__":

    with app.app_context():
        db.create_all()

    app.run(debug=True)
