"""Connectors for the real admin APIs, with the same interface as the fake tenants, so the runner
drives either. HTTP errors become `ApiError` with the status and Retry-After, and the runner decides
what to retry. Names in items ("group:eng", "lic:M365_E3") map to tenant ids through `ids`.

Endpoints:
- Microsoft Graph v1.0: users, group members ($ref), assignLicense; Intune managed devices (retire).
- Google Admin SDK Directory API v1: users (suspended flag), group members.
- Slack SCIM v2 (users, active flag) and Web API conversations.invite / conversations.kick for channels.
- Jamf Pro API: OAuth client credentials, computers inventory, MDM commands.

Auth is a callable that returns a bearer token, so token caching and rotation stay outside.
Each connector is tested against httpx.MockTransport; none has been run against a live tenant here.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import httpx

from ila.tenants.fake import ApiError

Token = Callable[[], str]


def _raise(resp: httpx.Response) -> None:
    if resp.status_code < 400:
        return
    ra = resp.headers.get("Retry-After")
    msg = resp.text[:200]
    if resp.status_code == 409 and "licen" in msg.lower():
        msg = "no licence available"
    raise ApiError(resp.status_code, msg, float(ra) if ra else None)


class _Base:
    name = "base"

    def __init__(self, client: httpx.Client, token: Token, ids: dict[str, str] | None = None) -> None:
        self.c, self.token, self.ids = client, token, ids or {}
        self.rev = {v: k for k, v in self.ids.items()}
        self.calls = 0

    def _req(self, method: str, url: str, **kw: Any) -> httpx.Response:
        self.calls += 1
        resp = self.c.request(method, url, headers={"Authorization": f"Bearer {self.token()}"}, **kw)
        _raise(resp)
        return resp

    def _id(self, item: str) -> str:
        if item not in self.ids:
            raise ApiError(400, f"no id configured for {item}")
        return self.ids[item]


class GraphConnector(_Base):
    """Entra ID users, groups and M365 licences."""

    name = "entra"

    def _user(self, upn: str) -> dict[str, Any] | None:
        try:
            return self._req("GET", f"/v1.0/users/{upn}", params={"$select": "id,accountEnabled,assignedLicenses"}).json()
        except ApiError as e:
            if e.status == 404:
                return None
            raise

    def get(self, upn: str, t: float = 0, api: bool = True) -> dict[str, Any] | None:
        u = self._user(upn)
        if u is None:
            return None
        groups = self._req("GET", f"/v1.0/users/{u['id']}/memberOf", params={"$select": "id"}).json()["value"]
        items = {self.rev[g["id"]] for g in groups if g["id"] in self.rev}
        items |= {self.rev[x["skuId"]] for x in u.get("assignedLicenses", []) if x["skuId"] in self.rev}
        return {"enabled": bool(u["accountEnabled"]), "items": items}

    def list_upns(self, t: float = 0, api: bool = True) -> list[str]:
        out, url = [], "/v1.0/users?$select=userPrincipalName&$top=999"
        while url:
            page = self._req("GET", url).json()
            out += [u["userPrincipalName"] for u in page["value"]]
            url = page.get("@odata.nextLink", "")
        return out

    def create(self, upn: str, t: float = 0, api: bool = True) -> None:
        nick = upn.split("@")[0].replace(".", "")
        body = {
            "accountEnabled": True,
            "displayName": upn.split("@")[0].replace(".", " ").title(),
            "mailNickname": nick,
            "userPrincipalName": upn,
            "passwordProfile": {"forceChangePasswordNextSignIn": True, "password": _temp_password()},
        }
        self._req("POST", "/v1.0/users", json=body)

    def set_enabled(self, upn: str, enabled: bool, t: float = 0, api: bool = True) -> None:
        self._req("PATCH", f"/v1.0/users/{upn}", json={"accountEnabled": enabled})
        if not enabled:
            self._req("POST", f"/v1.0/users/{upn}/revokeSignInSessions")

    def add(self, upn: str, item: str, t: float = 0, api: bool = True) -> None:
        if item.startswith("lic:"):
            self._req("POST", f"/v1.0/users/{upn}/assignLicense", json={"addLicenses": [{"skuId": self._id(item)}], "removeLicenses": []})
            return
        u = self._user(upn)
        if u is None:
            raise ApiError(404, "user not found yet")
        try:
            self._req(
                "POST",
                f"/v1.0/groups/{self._id(item)}/members/$ref",
                json={"@odata.id": f"https://graph.microsoft.com/v1.0/directoryObjects/{u['id']}"},
            )
        except ApiError as e:
            if e.status != 400 or "already exist" not in e.message:
                raise

    def remove(self, upn: str, item: str, t: float = 0, api: bool = True) -> None:
        if item.startswith("lic:"):
            self._req("POST", f"/v1.0/users/{upn}/assignLicense", json={"addLicenses": [], "removeLicenses": [self._id(item)]})
            return
        u = self._user(upn)
        if u is None:
            return
        try:
            self._req("DELETE", f"/v1.0/groups/{self._id(item)}/members/{u['id']}/$ref")
        except ApiError as e:
            if e.status != 404:
                raise


class IntuneConnector(_Base):
    """Windows devices in Intune (through Graph). A leaver's devices are retired."""

    name = "intune"

    def _devices(self, upn: str) -> list[dict[str, Any]]:
        return self._req(
            "GET",
            "/v1.0/deviceManagement/managedDevices",
            params={"$filter": f"userPrincipalName eq '{upn}'", "$select": "id,operatingSystem,managementState"},
        ).json()["value"]

    def get(self, upn: str, t: float = 0, api: bool = True) -> dict[str, Any] | None:
        ds = [d for d in self._devices(upn) if d.get("managementState") != "retirePending"]
        if not ds:
            return None
        return {"enabled": True, "items": {"device:windows"}}

    def list_upns(self, t: float = 0, api: bool = True) -> list[str]:
        page = self._req("GET", "/v1.0/deviceManagement/managedDevices", params={"$select": "userPrincipalName"}).json()
        return sorted({d["userPrincipalName"] for d in page["value"] if d.get("userPrincipalName")})

    def create(self, upn: str, t: float = 0, api: bool = True) -> None:
        """Enrolment happens on the device (Autopilot); assigning it is a group membership in Entra."""

    def set_enabled(self, upn: str, enabled: bool, t: float = 0, api: bool = True) -> None:
        if not enabled:
            for d in self._devices(upn):
                self._req("POST", f"/v1.0/deviceManagement/managedDevices/{d['id']}/retire")

    def add(self, upn: str, item: str, t: float = 0, api: bool = True) -> None:
        """The device arrives with the joiner's Autopilot profile; nothing to call."""

    def remove(self, upn: str, item: str, t: float = 0, api: bool = True) -> None:
        self.set_enabled(upn, False)


class GoogleDirectoryConnector(_Base):
    """Google Workspace users (suspended = disabled) and group members."""

    name = "google"

    def get(self, upn: str, t: float = 0, api: bool = True) -> dict[str, Any] | None:
        try:
            u = self._req("GET", f"/admin/directory/v1/users/{upn}").json()
        except ApiError as e:
            if e.status == 404:
                return None
            raise
        groups = self._req("GET", "/admin/directory/v1/groups", params={"userKey": upn}).json().get("groups", [])
        items = {self.rev[g["email"]] for g in groups if g["email"] in self.rev}
        items |= {k for k in self.ids if k.startswith("lic:")}  # licence follows the account in Business editions
        return {"enabled": not u.get("suspended", False), "items": items}

    def list_upns(self, t: float = 0, api: bool = True) -> list[str]:
        out, token = [], None
        while True:
            params = {"customer": "my_customer", "maxResults": 500} | ({"pageToken": token} if token else {})
            page = self._req("GET", "/admin/directory/v1/users", params=params).json()
            out += [u["primaryEmail"] for u in page.get("users", [])]
            token = page.get("nextPageToken")
            if not token:
                return out

    def create(self, upn: str, t: float = 0, api: bool = True) -> None:
        first, _, last = upn.split("@")[0].partition(".")
        self._req(
            "POST",
            "/admin/directory/v1/users",
            json={
                "primaryEmail": upn,
                "name": {"givenName": first.title(), "familyName": last.title() or "-"},
                "password": _temp_password(),
                "changePasswordAtNextLogin": True,
            },
        )

    def set_enabled(self, upn: str, enabled: bool, t: float = 0, api: bool = True) -> None:
        self._req("PUT", f"/admin/directory/v1/users/{upn}", json={"suspended": not enabled})

    def add(self, upn: str, item: str, t: float = 0, api: bool = True) -> None:
        if item.startswith("lic:"):
            return
        try:
            self._req("POST", f"/admin/directory/v1/groups/{self._id(item)}/members", json={"email": upn, "role": "MEMBER"})
        except ApiError as e:
            if e.status != 409:  # already a member
                raise

    def remove(self, upn: str, item: str, t: float = 0, api: bool = True) -> None:
        if item.startswith("lic:"):
            return
        try:
            self._req("DELETE", f"/admin/directory/v1/groups/{self._id(item)}/members/{upn}")
        except ApiError as e:
            if e.status != 404:
                raise


class SlackConnector(_Base):
    """Slack users through SCIM v2; channels through the Web API with a bot token."""

    name = "slack"
    SCIM = "urn:ietf:params:scim:schemas:core:2.0:User"
    PATCH = "urn:ietf:params:scim:api:messages:2.0:PatchOp"

    def _user(self, upn: str) -> dict[str, Any] | None:
        res = self._req("GET", "/scim/v2/Users", params={"filter": f'userName eq "{upn}"'}).json()
        return res["Resources"][0] if res.get("totalResults") else None

    def get(self, upn: str, t: float = 0, api: bool = True) -> dict[str, Any] | None:
        u = self._user(upn)
        if u is None:
            return None
        items = {self.rev[g["value"]] for g in u.get("groups", []) if g["value"] in self.rev}
        items |= {k for k in self.ids if k.startswith("lic:")}
        return {"enabled": bool(u.get("active", True)), "items": items}

    def list_upns(self, t: float = 0, api: bool = True) -> list[str]:
        out, start = [], 1
        while True:
            res = self._req("GET", "/scim/v2/Users", params={"startIndex": start, "count": 1000}).json()
            out += [u["userName"] for u in res.get("Resources", [])]
            start += len(res.get("Resources", []))
            if not res.get("Resources") or start > res.get("totalResults", 0):
                return out

    def create(self, upn: str, t: float = 0, api: bool = True) -> None:
        self._req("POST", "/scim/v2/Users", json={"schemas": [self.SCIM], "userName": upn, "emails": [{"value": upn, "primary": True}]})

    def set_enabled(self, upn: str, enabled: bool, t: float = 0, api: bool = True) -> None:
        u = self._user(upn)
        if u is None:
            raise ApiError(404, "user not found yet")
        self._req(
            "PATCH",
            f"/scim/v2/Users/{u['id']}",
            json={"schemas": [self.PATCH], "Operations": [{"op": "replace", "path": "active", "value": enabled}]},
        )

    def _web(self, method: str, body: dict[str, Any]) -> dict[str, Any]:
        res: dict[str, Any] = self._req("POST", f"/api/{method}", json=body).json()
        if not res.get("ok") and res.get("error") not in ("already_in_channel", "not_in_channel"):
            raise ApiError(429 if res.get("error") == "ratelimited" else 400, str(res.get("error")))
        return res

    def add(self, upn: str, item: str, t: float = 0, api: bool = True) -> None:
        if item.startswith("lic:"):
            return
        u = self._user(upn)
        if u is None:
            raise ApiError(404, "user not found yet")
        self._web("conversations.invite", {"channel": self._id(item), "users": u["id"]})

    def remove(self, upn: str, item: str, t: float = 0, api: bool = True) -> None:
        if item.startswith("lic:"):
            return
        u = self._user(upn)
        if u is not None:
            self._web("conversations.kick", {"channel": self._id(item), "user": u["id"]})


class JamfConnector(_Base):
    """Macs in Jamf Pro. A leaver's Mac gets a lock command; IT wipes it once it is back."""

    name = "jamf"

    def _computers(self, upn: str) -> list[dict[str, Any]]:
        res = self._req(
            "GET",
            "/api/v1/computers-inventory",
            params={"section": "GENERAL,USER_AND_LOCATION", "filter": f'userAndLocation.email=="{upn}"'},
        ).json()
        return res.get("results", [])

    def get(self, upn: str, t: float = 0, api: bool = True) -> dict[str, Any] | None:
        cs = self._computers(upn)
        return {"enabled": True, "items": {"device:mac"}} if cs else None

    def list_upns(self, t: float = 0, api: bool = True) -> list[str]:
        res = self._req("GET", "/api/v1/computers-inventory", params={"section": "USER_AND_LOCATION", "page-size": 2000}).json()
        return sorted({c["userAndLocation"]["email"] for c in res.get("results", []) if c.get("userAndLocation", {}).get("email")})

    def create(self, upn: str, t: float = 0, api: bool = True) -> None:
        """Macs enrol through Automated Device Enrollment; the user is assigned in the prestage."""

    def set_enabled(self, upn: str, enabled: bool, t: float = 0, api: bool = True) -> None:
        if enabled:
            return
        for c in self._computers(upn):
            self._req(
                "POST",
                "/api/v2/mdm/commands",
                json={
                    "clientData": [{"managementId": c["general"]["managementId"]}],
                    "commandData": {"commandType": "DEVICE_LOCK", "message": "Return this Mac to IT"},
                },
            )

    def add(self, upn: str, item: str, t: float = 0, api: bool = True) -> None:
        """Assigned at enrolment."""

    def remove(self, upn: str, item: str, t: float = 0, api: bool = True) -> None:
        self.set_enabled(upn, False)


def _temp_password() -> str:
    import secrets

    return secrets.token_urlsafe(18) + "!a1"


def jamf_token(client: httpx.Client, client_id: str, client_secret: str) -> str:
    resp = client.post(
        "/api/oauth/token", data={"client_id": client_id, "client_secret": client_secret, "grant_type": "client_credentials"}
    )
    _raise(resp)
    return str(resp.json()["access_token"])


def graph_token(client: httpx.Client, tenant: str, client_id: str, client_secret: str) -> str:
    resp = client.post(
        f"https://login.microsoftonline.com/{tenant}/oauth2/v2.0/token",
        data={
            "client_id": client_id,
            "client_secret": client_secret,
            "grant_type": "client_credentials",
            "scope": "https://graph.microsoft.com/.default",
        },
    )
    _raise(resp)
    return str(resp.json()["access_token"])
