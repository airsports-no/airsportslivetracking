import datetime
import logging
import time
from typing import List, Dict, TYPE_CHECKING, Optional, Tuple

import requests
from requests import Session
from dateutil import parser

from live_tracking_map.settings import (
    TRACCAR_PROTOCOL,
    TRACCAR_HOST,
    TRACCAR_PASSWORD,
    TRACCAR_USERNAME,
    TRACCAR_PORT,
)

if TYPE_CHECKING:
    from display.models import Contestant

logger = logging.getLogger(__name__)

SESSION_LIFETIME = 3600
# requests has no default timeout, so a hung/unreachable Traccar (e.g. GH #719/#717/#709) would
# otherwise block indefinitely. Some of these calls run synchronously inside Django signal
# handlers (see display/signals.py's register_personal_tracker, on Person pre_save) that fire
# during ordinary web requests, so a stuck call here can stall the whole ASGI worker's event
# loop until gunicorn's own --timeout kills it. Keep this comfortably below that timeout.
REQUEST_TIMEOUT_SECONDS = 10


class TraccarRequestFailed(Exception):
    """A request to Traccar failed (an error status), as opposed to an answer without data."""


class Traccar:
    def __init__(self, protocol, address, username, password):
        self.protocol = protocol
        self.address = address
        self.username = username
        self.password = password
        self.base = "{}://{}".format(self.protocol, self.address)
        self.last_session_time = None
        self._session = None
        self.device_map = {}
        self.unique_id_map = {}

    @classmethod
    def create_from_configuration(cls) -> "Traccar":
        return cls(
            TRACCAR_PROTOCOL,
            f"{TRACCAR_HOST}:{TRACCAR_PORT}",
            TRACCAR_USERNAME,
            TRACCAR_PASSWORD,
        )

    @property
    def session(self) -> Session:
        if not self._session or time.time() - SESSION_LIFETIME > self.last_session_time:
            if self._session:
                try:
                    self._session.close()
                except:
                    logger.exception(f"Failed closing traccar session {self._session}")
            self._session = self.get_authenticated_session()
        return self._session

    def get_authenticated_session(self) -> Session:
        session = requests.Session()
        response = session.post(
            self.base + "/api/session",
            data={"email": self.username, "password": self.password},
            timeout=REQUEST_TIMEOUT_SECONDS,
        )
        # response = session.get(string)
        if response.status_code != 200:
            raise Exception("Failed authenticating session: {}".format(response.text))
        logger.info("Successfully connected to Traccar")
        self.last_session_time = time.time()
        return session

    def _request(self, method: str, url: str, **kwargs) -> requests.Response:
        """
        Issues a request through self.session, re-authenticating and retrying once if Traccar
        rejects the cached session with 401. self.session's own cache is time-based
        (SESSION_LIFETIME) and has no way to know the session was invalidated server-side
        earlier than that - e.g. Traccar restarting mid-flight, which invalidates every
        in-memory session immediately, not after an hour. Without this, every call using the
        stale session fails with 401 until SESSION_LIFETIME naturally elapses.
        """
        response = getattr(self.session, method)(url, **kwargs)
        if response.status_code == 401:
            logger.warning(f"Traccar session rejected as unauthorized for {url} - re-authenticating and retrying once")
            self._session = None
            response = getattr(self.session, method)(url, **kwargs)
        return response

    def get_positions_for_device_id(
        self,
        device_id: int,
        start_time: datetime.datetime,
        finish_time: datetime.datetime,
        raise_on_failure: bool = False,
    ) -> List[Dict]:
        """
        The device's positions between the times. A failed request is logged and gives no positions, or raises
        TraccarRequestFailed with `raise_on_failure` (to tell a failure from a device without positions).

         {
        "id": 4565767,
        "attributes":
        {
            "batteryLevel": 53.0,
            "distance": 80.05,
            "totalDistance": 355900.28,
            "motion": true
        },
        "deviceId": 11942,
        "type": null,
        "protocol": "osmand",
        "serverTime": "2021-09-17T10:56:54.000+00:00",
        "deviceTime": "2021-09-17T10:55:03.000+00:00",
        "fixTime": "2021-09-17T10:55:03.000+00:00",
        "outdated": false,
        "valid": true,
        "latitude": 52.82202,
        "longitude": 8.7318365,
        "altitude": 455.001,
        "speed": 77.2231,
        "course": 214.099,
        "address": null,
        "accuracy": 5.599999904632568,
        "network": null
        }
        """
        response = self._request(
            "get",
            self.base + "/api/positions",
            params={
                "deviceId": device_id,
                "from": start_time.isoformat(),
                "to": finish_time.isoformat(),
            },
            timeout=REQUEST_TIMEOUT_SECONDS,
        )
        logger.debug(f"Fetching data from traccar: {response.url}")
        if response.status_code == 200:
            return response.json()
        else:
            logger.error(f"Failed fetching positions for device {device_id}, {response.text}")
            if raise_on_failure:
                raise TraccarRequestFailed(
                    f"Traccar answered {response.status_code} for the positions of device {device_id}"
                )
            return []

    def get_device_ids_for_contestant(self, contestant: "Contestant") -> List[int]:
        devices = []
        names = []
        if contestant.accepts_positions_from(False):
            names += contestant.get_tracker_ids()
        if contestant.accepts_positions_from(True):
            names += contestant.get_simulator_tracker_ids()
        for name in names:
            try:
                devices.append(self.unique_id_map[name])
            except KeyError:
                self.get_device_map()
                try:
                    devices.append(self.unique_id_map[name])
                except KeyError:
                    logger.error(f"Failed to find device ID for unique ID {name}")
        return devices

    def update_and_get_devices(self) -> Optional[List]:
        response = self._request("get", self.base + "/api/devices", timeout=REQUEST_TIMEOUT_SECONDS)
        try:
            return response.json()
        except:
            logger.exception(f"Failed fetching device list {response.status_code}: {response.text}")
            return None

    def delete_device(self, device_id):
        response = self._request(
            "delete", self.base + "/api/devices/{}".format(device_id), timeout=REQUEST_TIMEOUT_SECONDS
        )
        # print(response)
        # print(response.text)
        return response.status_code == 204

    def get_groups(self) -> List[Dict]:
        response = self._request("get", self.base + "/api/groups", timeout=REQUEST_TIMEOUT_SECONDS)
        if response.status_code == 200:
            return response.json()

    def create_group(self, group_name) -> Dict:
        response = self._request(
            "post", self.base + "/api/groups", json={"name": group_name}, timeout=REQUEST_TIMEOUT_SECONDS
        )
        if response.status_code == 200:
            return response.json()

    def get_shared_group_id(self):
        groups = self.get_groups()
        for group in groups:
            if group["name"] == "GlobalDevices":
                return group["id"]
        return self.create_group("GlobalDevices")["id"]

    def create_device(self, device_name, identifier):
        response = self._request(
            "post",
            self.base + "/api/devices",
            json={
                "uniqueId": identifier,
                "name": device_name,
                "groupId": self.get_shared_group_id(),
            },
            timeout=REQUEST_TIMEOUT_SECONDS,
        )
        # print(response)
        # print(response.text)
        if response.status_code == 200:
            return response.json()

    def add_device_to_shared_group(self, deviceId):
        response = self._request(
            "put",
            self.base + f"/api/devices/{deviceId}/",
            json={"groupId": self.get_shared_group_id(), "id": deviceId},
            timeout=REQUEST_TIMEOUT_SECONDS,
        )
        if response.status_code == 200:
            return True

    def get_device(self, identifier) -> Optional[Dict]:
        response = self._request(
            "get", self.base + "/api/devices/?uniqueId={}".format(identifier), timeout=REQUEST_TIMEOUT_SECONDS
        )
        if response.status_code == 200:
            devices = response.json()
            try:
                return devices[0]
            except IndexError:
                return None
        return None

    def update_device_name(self, device_name: str, identifier: str) -> bool:
        existing_device = self.get_device(identifier)
        logger.debug(f" Found existing device {existing_device}")
        if existing_device is None:
            logger.warning("Failed fetching assumed to be existing device {}".format(identifier))
            return False
        key = existing_device["id"]
        response = self._request(
            "put",
            self.base + f"/api/devices/{key}/",
            json={"name": device_name, "id": key, "uniqueId": identifier},
            timeout=REQUEST_TIMEOUT_SECONDS,
        )
        if response.status_code != 200:
            logger.error(f"Failed updating device name because of: {response.status_code} {response.text}")
            return False
        logger.debug(f"Updated device name for {identifier} to {device_name}")
        return True

    def get_or_create_device(self, device_name, identifier) -> Tuple[Dict, bool]:
        existing_device = self.get_device(identifier)
        if existing_device is None:
            return self.create_device(device_name, identifier), True
        return existing_device, False

    def delete_all_devices(self):
        if devices := self.update_and_get_devices():
            for item in devices:
                self.delete_device(item["id"])
        return devices

    def get_device_map(self):
        if dmap := self.update_and_get_devices():
            self.device_map = {item["id"]: item["uniqueId"] for item in dmap}
            self.unique_id_map = {value: key for key, value in self.device_map.items()}


def augment_positions_from_traccar(positions):
    """Helper function to convert dates and update the existing objects."""
    from dateutil.parser import isoparse
    for item in positions:
        # Traccar date strings are usually ISO8601
        try:
            item["device_time"] = isoparse(item["deviceTime"])
            item["server_time"] = isoparse(item["serverTime"])
        except ValueError:
            # Fallback to slower parser if not ISO8601
            item["device_time"] = parser.parse(item["deviceTime"])
            item["server_time"] = parser.parse(item["serverTime"])
        item["calculator_received_time"] = datetime.datetime.now(datetime.timezone.utc)
