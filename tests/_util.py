import os, re, secrets, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("SECRET_KEY", "test-" + secrets.token_hex(8))
os.environ["UPLOAD_DIR"] = "/tmp/mm_uploads_test"
from app import create_app
from app.extensions import db

app = create_app({"TESTING": False})
_ctx = [app.app_context()]
_ctx[0].push()


def isolated(fn):
    """Run a request with its own app context so g / login state / DB session never leak between test clients."""
    _ctx[0].pop()
    try:
        return fn()
    finally:
        _ctx[0] = app.app_context()
        _ctx[0].push()

assert app.config["SQLALCHEMY_DATABASE_URI"].split("?")[0].rsplit("/", 1)[-1].startswith("mmplat"), "tests only run against a database named mmplat*"
db.drop_all()
db.create_all()
PASS = FAIL = 0


def check(name, cond, extra=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print("PASS ", name)
    else:
        FAIL += 1
        print("FAIL ", name, extra)


def summary():
    print(f"\n{PASS} passed, {FAIL} failed, {PASS + FAIL} checks")
    sys.exit(1 if FAIL else 0)


class Client:
    def __init__(self):
        self.c = app.test_client()

    def token(self, path="/login"):
        r = isolated(lambda: self.c.get(path))
        m = re.search(r'name="_csrf" value="([^"]+)"', r.get_data(as_text=True))
        return m.group(1) if m else ""

    def get(self, path, **kw):
        follow = kw.pop("follow", False)
        return isolated(lambda: self.c.get(path, follow_redirects=follow, **kw))

    def post(self, path, data=None, page=None, follow=False, **kw):
        data = dict(data or {})
        data.setdefault("_csrf", self.token(page or path))
        return isolated(lambda: self.c.post(path, data=data, follow_redirects=follow, **kw))

    def login(self, email, pw):
        return self.post("/login", {"email": email, "password": pw}, page="/login")

    def text(self, r):
        return r.get_data(as_text=True)


def new_owner():
    c = Client()
    tag = secrets.token_hex(4)
    email = f"owner{tag}@example.com"
    r = c.post("/register", {"name": "Owner " + tag, "org": "Dairy " + tag, "email": email, "password": "Passw0rd!x"}, page="/register")
    assert r.status_code == 302, r.status_code
    return c, email


def add_user(owner, role, name=None, link_id=""):
    tag = secrets.token_hex(4)
    email = f"{role}{tag}@example.com"
    owner.post("/users", {"action": "create", "role": role, "name": name or f"{role.title()} {tag}", "email": email,
                          "password": "Passw0rd!x", "link_id": link_id}, page="/users")
    c = Client()
    r = c.login(email, "Passw0rd!x")
    assert r.status_code == 302, (role, r.status_code)
    return c, email
