import os
import sys
import tempfile
from pathlib import Path

import pytest

# point all state at a temp dir BEFORE app imports
_TMP = tempfile.mkdtemp(prefix="akh_test_")
os.environ.update({
    "DATABASE_URL": f"sqlite:///{_TMP}/test.db",
    "DATA_DIR": _TMP,
    "KB_DIR": f"{_TMP}/kb",
    "FAQ_FILE": f"{_TMP}/faqs.csv",
    "CENTERS_FILE": f"{_TMP}/kb/centers.json",
    "JWT_SECRET": "test-secret",
    "LOCAL_EMBEDDINGS": "true",
})

# admin password hash must be in env BEFORE app modules cache settings
from passlib.hash import bcrypt  # noqa: E402
os.environ["ADMIN_PASSWORD_HASH"] = bcrypt.hash("testpass")

# stub LLM chat to avoid network
from backend.app.rag import llm  # noqa: E402
REAL_LLM_CHAT = llm.chat
llm.chat = lambda messages, model=None, temperature=0.2, max_tokens=600: \
    "Alkhidmat provides free medical camps and health services. (stub answer)"

# stub embeddings with deterministic hashing vectors (no model download)
import hashlib
import numpy as np

def _embed(texts):
    out = []
    for t in texts:
        v = np.zeros(64, dtype="float32")
        for tok in str(t).lower().split():
            h = int(hashlib.md5(tok.encode()).hexdigest(), 16)
            v[h % 64] += 1.0
        n = np.linalg.norm(v)
        out.append(v / n if n else v)
    return np.asarray(out, dtype="float32")

from backend.app.rag import embeddings, vectorstore, faqs  # noqa: E402
embeddings.embed_texts = _embed
embeddings.embed_one = lambda t: _embed([t])[0]
vectorstore.embed_texts = _embed
faqs.embed_texts = _embed
faqs.embed_one = lambda t: _embed([t])[0]

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


@pytest.fixture(scope="session", autouse=True)
def seeded():
    from backend.app.db.seed import seed
    seed()
    yield


@pytest.fixture()
def client():
    from fastapi.testclient import TestClient
    from backend.app.main import app
    with TestClient(app) as c:
        yield c


@pytest.fixture()
def admin_token(client):
    r = client.post("/api/admin/login", json={"password": "testpass"})
    assert r.status_code == 200, r.text
    return r.json()["token"]
