"""Optional Firebase REST sync using a user's anonymous ID token, never Admin credentials."""
import time
import threading
from urllib.parse import urlencode

from .models import Point
from .services import request_json, ServiceError


def encode(value, key=""):
    if value is None:
        return {"nullValue": None}
    if isinstance(value, bool):
        return {"booleanValue": value}
    if isinstance(value, int):
        return {"integerValue": str(value)}
    if isinstance(value, float):
        return {"doubleValue": value}
    if isinstance(value, str):
        return {"timestampValue" if key.endswith("At") or key == "ts" else "stringValue": value}
    if isinstance(value, list):
        return {"arrayValue": {"values": [encode(item) for item in value]}}
    if isinstance(value, dict):
        if key == "geo":
            return {"geoPointValue": value}
        return {"mapValue": {"fields": {k: encode(v, k) for k, v in value.items()}}}
    raise TypeError("Unsupported Firestore value")


def decode(value):
    for kind, data in value.items():
        if kind == "integerValue":
            return int(data)
        if kind == "doubleValue":
            return float(data)
        if kind == "arrayValue":
            return [decode(item) for item in data.get("values", [])]
        if kind == "mapValue":
            return {key: decode(item) for key, item in data.get("fields", {}).items()}
        if kind == "nullValue":
            return None
        return data
    return None


class FirebaseSync:
    """Call from one background worker. Pending writes survive errors and process death."""
    def __init__(self, store, api_key, project_id, transport=request_json):
        if not api_key or not project_id:
            raise ValueError("Firebase api_key and project_id are required")
        self.auth_lock = threading.RLock()
        self.store, self.api_key, self.project_id = store, api_key, project_id
        self.transport = transport
        self.token, self.expires = None, 0
        self.root = f"projects/{project_id}/databases/(default)/documents"
        self.url = "https://firestore.googleapis.com/v1/" + self.root
        self.auth_key = "firebase_auth:" + project_id

    def authenticate(self):
        with self.auth_lock:
            self._authenticate()

    def _authenticate(self):
        if self.token and time.monotonic() < self.expires:
            return
        auth = self.store.get(self.auth_key)
        if auth:
            # A transient refresh failure must never create a different identity.
            data = self.transport("https://securetoken.googleapis.com/v1/token?" + urlencode({"key": self.api_key}),
                                  {"grant_type": "refresh_token", "refresh_token": auth["refresh_token"]}, form=True)
            token, refresh, uid = data["id_token"], data["refresh_token"], data["user_id"]
            lifetime = data["expires_in"]
        else:
            data = self.transport("https://identitytoolkit.googleapis.com/v1/accounts:signUp?" + urlencode({"key": self.api_key}),
                                  {"returnSecureToken": True})
            token, refresh, uid = data["idToken"], data["refreshToken"], data["localId"]
            lifetime = data["expiresIn"]
        self.store.set(self.auth_key, {"refresh_token": refresh, "uid": uid})
        self.token, self.uid = token, uid
        self.expires = time.monotonic() + max(0, int(lifetime) - 60)

    def sync(self):
        self.authenticate()
        headers = {"Authorization": "Bearer " + self.token}
        pending = self.store.pending(limit=20)
        if pending:
            writes = []
            for path, body, version in pending:
                body = dict(body, ownerUid=self.uid)
                writes.append({"update": {"name": self.root + "/" + path,
                    "fields": {key: encode(value, key) for key, value in body.items()}}})
            self.transport(self.url + ":commit", {"writes": writes}, headers=headers)
            self.store.acknowledge([(path, version) for path, _, version in pending])
        places, page, pages = [], None, 0
        while True:
            params = {"pageSize": 100}
            if page:
                params["pageToken"] = page
            data = self.transport(self.url + "/places?" + urlencode(params), headers=headers)
            pages += 1
            for document in data.get("documents", []):
                item = {key: decode(value) for key, value in document.get("fields", {}).items()}
                item["id"] = document["name"].rsplit("/", 1)[-1]
                try:
                    Point(item["latitude"], item["longitude"])
                    if not isinstance(item["name"], str) or not item["name"].strip():
                        continue
                except (KeyError, TypeError, ValueError):
                    continue
                places.append(item)
            page = data.get("nextPageToken")
            if not page:
                break
            if pages >= 100:
                raise ServiceError("Too many shared places; narrow the server collection")
        self.store.import_places(places)
        return len(pending)
