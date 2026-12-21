"""Scenario for repeatable, low-impact Flask load tests.

Run with VIDEOHOST_EMAIL/VIDEOHOST_PASSWORD for a seeded test account; never
point this at production data or use a real user's credentials.
"""
import os

from locust import HttpUser, between, task


class VideoHostUser(HttpUser):
    wait_time = between(1, 3)

    def on_start(self):
        email = os.getenv("VIDEOHOST_EMAIL", "")
        password = os.getenv("VIDEOHOST_PASSWORD", "")
        if email and password:
            self.client.post("/login", data={"email": email, "password": password}, name="POST /login")

    @task(5)
    def home(self):
        self.client.get("/", name="GET /")

    @task(3)
    def my_videos(self):
        self.client.get("/my-videos", name="GET /my-videos")

    @task(2)
    def upload_form(self):
        self.client.get("/upload", name="GET /upload")

    @task(1)
    def login_page(self):
        self.client.get("/login", name="GET /login")
