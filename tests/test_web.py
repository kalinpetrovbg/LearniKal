import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from learnikal.api import app
from learnikal.web import get_browser_store
from learnikal.postgres import UserConflictError


class FakeBrowserStore:
    def __init__(self):
        self.users = {}
        self.sessions = {}
        self.allowed = True
        self.counter = 0

    def limit(self, action, ip, identifier=""):
        return self.allowed

    def issue(self, user_id, previous=None):
        self.sessions.pop(previous, None)
        self.counter += 1
        token = str(self.counter).zfill(43)
        self.sessions[token] = user_id
        return token

    def register(self, user, previous=None):
        if user.username in self.users:
            raise UserConflictError
        user_id = len(self.users) + 1
        self.users[user.username] = (user_id, user.first_name, user.password, user.email)
        return self.issue(user_id, previous)

    def login(self, identifier, password, previous=None):
        for username, (user_id, _, stored, email) in self.users.items():
            if identifier in (username, email) and password == stored:
                return self.issue(user_id, previous)
        return None

    def session_user_id(self, token):
        return self.sessions.get(token)

    def dashboard(self, user_id):
        username, user = next((name, user) for name, user in self.users.items() if user[0] == user_id)
        return {"user": {"id": user_id, "username": username, "first_name": user[1]}, "subscriptions": []}

    def learning_overview(self, user_id):
        return {"topics": [], "summary": {"answer_count": user_id}, "recent": []}

    def set_subscription(self, user_id, topic_id, subscribed):
        self.changed = (user_id, topic_id, subscribed)

    def logout(self, token):
        self.sessions.pop(token, None)


class BrowserTests(unittest.TestCase):
    def setUp(self):
        self.store = FakeBrowserStore()
        self.env = patch.dict("os.environ", {"LEARNIKAL_WEB_ORIGIN": "https://learnikal.com", "LEARNIKAL_API_KEY": "trusted-machine-key"})
        self.env.start()
        self.addCleanup(self.env.stop)
        app.dependency_overrides[get_browser_store] = lambda: self.store
        self.addCleanup(app.dependency_overrides.pop, get_browser_store, None)
        self.client = TestClient(app, base_url="https://learnikal.com")
        self.addCleanup(self.client.close)
        self.origin = {"Origin": "https://learnikal.com"}

    def signup(self, username="alice"):
        return self.client.post("/web/register", headers=self.origin, json={
            "username": username, "first_name": username.title(), "last_name": "Example",
            "email": username + "@example.com", "password": "a long password 123",
        })

    def test_public_page_and_assets(self):
        for path in ("/", "/login", "/register", "/app"):
            response = self.client.get(path)
            self.assertEqual(response.status_code, 200)
            self.assertIn("Content-Security-Policy", response.headers)
            self.assertIn("LearniKal", response.text)
        self.assertEqual(self.client.get("/portal-assets/app.js").status_code, 200)

    def test_registration_login_logout_and_revocation(self):
        self.assertEqual(self.client.get("/web/session").status_code, 401)
        response = self.signup()
        self.assertEqual(response.status_code, 201)
        cookie = response.headers["set-cookie"]
        for flag in ("__Host-learnikal_session=", "HttpOnly", "Secure", "SameSite=strict"):
            self.assertIn(flag, cookie)
        self.assertEqual(self.client.get("/web/session").json()["user"]["username"], "alice")
        token = self.client.cookies.get("__Host-learnikal_session")
        self.assertEqual(self.client.post("/web/logout", headers=self.origin, json={}).status_code, 200)
        self.assertNotIn(token, self.store.sessions)
        self.assertEqual(self.client.get("/web/session").status_code, 401)
        bad = self.client.post("/web/login", headers=self.origin, json={"identifier":"alice", "password":"bad"})
        self.assertEqual(bad.status_code, 401)
        good = self.client.post("/web/login", headers=self.origin, json={"identifier":"ALICE", "password":"a long password 123"})
        self.assertEqual(good.status_code, 200)

    def test_session_isolation_and_machine_api(self):
        self.signup()
        alice = self.client.cookies.get("__Host-learnikal_session")
        self.signup("bob")
        response = self.client.get("/web/session?username=alice&user_id=1")
        self.assertEqual(response.json()["user"]["username"], "bob")
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertNotIn(alice, self.store.sessions)
        self.assertEqual(self.client.get("/users/list").status_code, 401)

    def test_origin_json_validation_and_limits(self):
        data = {"identifier":"alice", "password":"bad"}
        for headers in ({}, {"Origin":"https://evil.example"}, {"Origin":"https://learnikal.com", "Sec-Fetch-Site":"cross-site"}):
            self.assertEqual(self.client.post("/web/login", headers=headers, json=data).status_code, 403)
        self.assertEqual(self.client.post("/web/login", headers=self.origin, content="x").status_code, 415)
        self.assertEqual(self.client.post("/web/login", headers=self.origin, json={"identifier":"x", "password":"secret", "role":"admin"}).status_code, 400)
        self.assertEqual(self.client.post("/web/login", headers=self.origin, json={"identifier":"a"*9000, "password":"x"}).status_code, 413)
        self.store.allowed = False
        self.assertEqual(self.client.post("/web/login", headers=self.origin, json=data).status_code, 429)

    def test_learning_routes_are_authenticated_and_scoped(self):
        self.assertEqual(self.client.get("/web/learning").status_code, 401)
        self.assertEqual(self.client.post("/web/topics/1", headers=self.origin, json={"subscribed":True}).status_code, 401)
        self.signup()
        self.signup("bob")
        self.assertEqual(self.client.get("/web/learning?user_id=1").json()["summary"]["answer_count"], 2)
        self.assertEqual(self.client.post("/web/topics/3", json={"subscribed":True}).status_code, 403)
        self.assertEqual(self.client.post("/web/topics/3", headers=self.origin, json={"subscribed":True,"user_id":1}).status_code, 400)
        self.assertEqual(self.client.post("/web/topics/3", headers=self.origin, json={"subscribed":"true"}).status_code, 400)
        self.assertEqual(self.client.post("/web/topics/3", headers=self.origin, json={"subscribed":True}).status_code, 200)
        self.assertEqual(self.store.changed, (2, 3, True))

    def test_duplicate_and_password_policy(self):
        self.signup()
        self.assertEqual(self.signup().status_code, 409)
        response = self.client.post("/web/register", headers=self.origin, json={
            "username":"bob", "first_name":"Bob", "last_name":"Example",
            "email":"bob@example.com", "password":"short",
        })
        self.assertEqual(response.status_code, 400)
        self.assertNotIn("short", response.text)


if __name__ == "__main__":
    unittest.main()
