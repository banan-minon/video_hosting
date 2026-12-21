"""Repeatable local load scenarios. Never use production accounts or databases."""
import logging
import os
import re

from locust import HttpUser, between, events, task
from locust.exception import StopUser

logger = logging.getLogger(__name__)
TOKEN_RE = re.compile(r'name="csrf_token" value="([^"]+)"')


@events.init.add_listener
def require_test_credentials(environment, **kwargs):
    """Fail the run immediately rather than silently load-testing redirects."""
    if not os.getenv("VIDEOHOST_EMAIL") or not os.getenv("VIDEOHOST_PASSWORD"):
        raise RuntimeError(
            "Locust setup error: set VIDEOHOST_EMAIL and VIDEOHOST_PASSWORD "
            "to a dedicated test account before starting the run."
        )


def get_csrf_token(response):
    match = TOKEN_RE.search(response.text)
    if not match:
        raise RuntimeError("Could not find CSRF token in login form; check server response.")
    return match.group(1)


class AuthenticatedUser(HttpUser):
    """Authenticated usage. Protected pages are asserted to return 200, not redirects."""
    weight = 3
    wait_time = between(1, 3)

    def on_start(self):
        email = os.getenv("VIDEOHOST_EMAIL", "")
        password = os.getenv("VIDEOHOST_PASSWORD", "")
        try:
            login_form = self.client.get("/login", name="GET /login (auth setup)")
            token = get_csrf_token(login_form)
            response = self.client.post(
                "/login",
                data={"email": email, "password": password, "csrf_token": token},
                name="POST /login",
                allow_redirects=False,
            )
            if response.status_code not in (302, 303) or response.headers.get("Location", "").endswith("/login"):
                raise RuntimeError("Credentials rejected; login did not establish an authenticated session.")
            for path in ("/my-videos", "/upload"):
                check = self.client.get(path, name=f"GET {path} (auth check)", allow_redirects=False)
                if check.status_code != 200:
                    raise RuntimeError(f"Authenticated check {path} returned HTTP {check.status_code}.")
        except Exception as exc:
            logger.error("Locust authenticated-user setup failed: %s", exc)
            self.environment.process_exit_code = 1
            self.environment.runner.quit()
            raise StopUser() from exc

    @task(5)
    def home(self):
        self.client.get("/", name="GET / (authenticated)")

    @task(3)
    def my_videos(self):
        with self.client.get("/my-videos", name="GET /my-videos", catch_response=True) as response:
            if response.status_code != 200:
                response.failure(f"Expected authenticated page, got HTTP {response.status_code}")

    @task(2)
    def upload_form(self):
        with self.client.get("/upload", name="GET /upload", catch_response=True) as response:
            if response.status_code != 200:
                response.failure(f"Expected authenticated page, got HTTP {response.status_code}")


class AnonymousUser(HttpUser):
    """Unauthenticated public traffic, kept separate from authenticated sessions."""
    weight = 2
    wait_time = between(1, 3)

    @task(5)
    def home(self):
        with self.client.get("/", name="GET / (anonymous)", catch_response=True) as response:
            if response.status_code != 200:
                response.failure(f"Public home returned HTTP {response.status_code}")

    @task(2)
    def login_page(self):
        with self.client.get("/login", name="GET /login (anonymous)", catch_response=True) as response:
            if response.status_code != 200:
                response.failure(f"Login page returned HTTP {response.status_code}")

    @task(2)
    def register_page(self):
        with self.client.get("/register", name="GET /register (anonymous)", catch_response=True) as response:
            if response.status_code != 200:
                response.failure(f"Registration page returned HTTP {response.status_code}")
