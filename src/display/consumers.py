import asyncio
import datetime
import json
import logging
import threading

from asgiref.sync import async_to_sync
from channels.consumer import SyncConsumer
from channels.db import database_sync_to_async
from channels.generic.websocket import WebsocketConsumer
from django.core.exceptions import ObjectDoesNotExist

from display.models import NavigationTask, Contest
from display.services.contest_visibility import can_view_contest, can_view_navigation_task
from websocket_channels import WebsocketFacade

logger = logging.getLogger(__name__)

RECEIVE_BUFFER_SWEEP_DELAY_SECONDS = 30


class ParallelDispatchMixin(SyncConsumer):
    """
    Channels' SyncConsumer.dispatch is wrapped with @database_sync_to_async, which defaults to
    thread_sensitive=True - asgiref then pins ALL sync-consumer dispatch (every event: connect,
    receive, disconnect, every group-handler call) for the WHOLE ASGI process onto one single
    shared thread (asgiref.sync.SyncToAsync.single_thread_executor, a class-level
    ThreadPoolExecutor(max_workers=1); verified against asgiref 3.12.1 sources - Channels never
    establishes a per-connection ThreadSensitiveContext to opt out of this). A slow handler on
    one connection (e.g. ContestResultsConsumer.connect's DB query + full serialization) blocks
    every other connection's message processing on the same pod, including simple ping/pong
    keepalives, which can cascade into a mass-reconnect storm right when a pod rollout already
    closed every socket at once.

    thread_sensitive=False lets asgiref dispatch to its normal (much larger, per asgiref's own
    default sizing) thread pool instead. This is Django/Channels' own documented escape hatch for
    exactly this situation, not a workaround: each dispatch() call is a self-contained unit of
    work that still gets a normal per-thread Django DB connection, the same way a plain
    synchronous view running under gunicorn already works - there's no shared mutable state
    between separate dispatch calls for thread_sensitive=True to protect here (confirmed: all
    three consumers below only touch per-instance `self.` attributes).
    """

    # SyncConsumer.dispatch (attribute access) triggers SyncToAsync's descriptor protocol and
    # returns a bound partial, not the raw function - __dict__ access bypasses that and gets the
    # actual DatabaseSyncToAsync wrapper instance, whose .func is the original undecorated
    # dispatch() Channels defines. Re-wrapped with channels.db.database_sync_to_async (not plain
    # asgiref.sync.sync_to_async - DatabaseSyncToAsync inherits __init__ unchanged, so it accepts
    # thread_sensitive=False identically) so dispatch keeps the close_old_connections() cleanup
    # the original decorator ran before/after every call. Without it, CONN_MAX_AGE=60
    # (settings.py) persistent MySQL connections on the larger asgiref thread pool this now
    # dispatches to are never recycled, and the next query on a long-idle pool thread hits
    # "MySQL server has gone away".
    dispatch = database_sync_to_async(SyncConsumer.__dict__["dispatch"].func, thread_sensitive=False)

    def send(self, *args, **kwargs):
        """
        A group-handler message (tracking_data/contestresults/etc.) can still be queued on the
        thread pool above after its client has already disconnected - by the time the handler
        actually runs and calls send(), the underlying ASGI connection is gone. uvicorn's
        asgi_send then raises RuntimeError ("Unexpected ASGI message 'websocket.send', after
        sending 'websocket.close' or response already completed.") - an ordinary disconnect
        race (Sentry PYTHON-DJANGO-13), not a bug, so log it instead of letting every
        reconnect/tab-close that happens to race a pending message surface as an unhandled
        exception.
        """
        try:
            super().send(*args, **kwargs)
        except RuntimeError as e:
            logger.debug(f"Dropped websocket send after client disconnect: {e}")

    async def __call__(self, scope, receive, send):
        """
        channels_redis reads every message for this process off ONE shared Redis list and files it in
        layer.receive_buffer[<channel name>], a BoundedQueue (capacity 100) per channel, which is only deleted by the
        consumer's own receive() once it has drained it. A consumer that disconnects while messages are still queued
        for it (a handler behind the live message rate, or a message already in flight) leaves that queue behind for
        the lifetime of the process, with up to a hundred already-serialised score/track messages in it. With
        clients that reconnect all the time this is a steady leak. The buffer is dropped here, once the consumer's
        receive tasks are finished (dropping it earlier makes the pending receive() raise KeyError), and once more
        shortly after for messages that were still in flight when the client left.
        """
        try:
            await super().__call__(scope, receive, send)
        finally:
            self._drop_receive_buffer()
            asyncio.get_running_loop().call_later(RECEIVE_BUFFER_SWEEP_DELAY_SECONDS, self._drop_receive_buffer)

    def _drop_receive_buffer(self):
        buffers = getattr(getattr(self, "channel_layer", None), "receive_buffer", None)
        if buffers is not None:
            buffers.pop(self.channel_name, None)


class DateTimeEncoder(json.JSONEncoder):
    """
    Helper class to correctly encode datetime objects to json.
    """

    def default(self, obj):
        if isinstance(obj, datetime.datetime):
            encoded_object = obj.isoformat()
        else:
            encoded_object = json.JSONEncoder.default(self, obj)
        return encoded_object


class TrackingConsumer(ParallelDispatchMixin, WebsocketConsumer):
    def connect(self):
        self.navigation_task_pk = self.scope["url_route"]["kwargs"]["navigation_task"]
        self.navigation_task_group_name = "tracking_{}".format(self.navigation_task_pk)
        user = self.scope.get("user")
        logger.debug(f"Current user {user}")
        try:
            self.navigation_task = NavigationTask.objects.get(pk=self.navigation_task_pk)
        except (ObjectDoesNotExist, ValueError):
            logger.warning(f"NavigationTask with key {self.navigation_task_pk} does not exist or is invalid")
            # Must close rather than just return: returning without either
            # accepting or closing leaves the handshake unanswered, so the
            # client waits on a socket the server has no intention of using.
            self.close()
            return
        # Mirrors the REST equivalent (NavigationTaskPublicPermissions /
        # NavigationTaskContestPermissions): a private task is only open to the contest's
        # audience (see contest_visibility). Previously this consumer only checked the row
        # existed, so any anonymous client could subscribe to live positions, score-log entries,
        # gate scores and full contestant records for a private task by guessing its pk.
        if not can_view_navigation_task(user, self.navigation_task):
            logger.warning(
                f"Rejected websocket connection to navigation task {self.navigation_task_pk}: "
                f"not authorized for user {user}"
            )
            self.close()
            return
        async_to_sync(self.channel_layer.group_add)(self.navigation_task_group_name, self.channel_name)
        self.groups.append(self.navigation_task_group_name)
        self.accept()

    def receive(self, text_data, **kwargs):
        try:
            message = json.loads(text_data)
            if message.get("type") == "ping":
                self.send(text_data=json.dumps({"type": "pong"}))
        except json.JSONDecodeError:
            logger.debug(f"Received non-JSON message: {text_data}")
        # pass
        # message = json.loads(text_data)

    def tracking_data(self, event):
        self.send(text_data=json.dumps(event["data"], cls=DateTimeEncoder))


class AirsportsPositionsConsumer(ParallelDispatchMixin, WebsocketConsumer):
    """
    ws/traffic/airsports/ - the outbound live-traffic feed ASLT provides for
    external partners (SafeSky) to consume, not something ASLT consumes.
    Fed by live_position_transmitter.py's transmit_airsports_position_data:
    only non-simulator positions (Person.simulator_tracking_id help_text:
    "Persons or contestants identified by this field are not sent on the
    partner traffic feed") within EXTERNAL_TRAFFIC_MAX_AGE_SECONDS seconds of "now" are
    forwarded, so an app/simulator-tracked contestant never appears here even
    though it scores normally.
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.groups.append("tracking_airsports")

    def tracking_data(self, event):
        """
        Example:
        {
          "name": "LN-YDB",  // Aircraft registration
          "time": "2021-12-12T18:13:08.091000+00:00",  // Time the position was recorded (device time)
          "latitude": 60.3857576,  // Degrees
          "longitude": 11.2679698,  // Degrees
          "altitude": 771.9816119506836,  // Feet (GPS)
          "speed": 0.024247659386761485,  // Knots
          "course": 285.223388671875,  // Degrees
          "navigation_task_id": null,  // id of navigation negative task where the user is competing
          "traffic_source": "airsports"  // 'airsports' is our app
        }


        :param event:
        :return:
        """
        data = event["data"]
        self.send(text_data=data)


class ContestResultsConsumer(ParallelDispatchMixin, WebsocketConsumer):
    def connect(self):
        self.user = self.scope.get("user")
        self.contest_pk = self.scope["url_route"]["kwargs"]["contest_pk"]
        self.contest_results_group_name = "contestresults_{}".format(self.contest_pk)
        try:
            contest = Contest.objects.get(pk=self.contest_pk)
        except (ObjectDoesNotExist, ValueError):
            logger.warning(f"Contest with key {self.contest_pk} does not exist or is invalid")
            # See TrackingConsumer.connect - an unanswered handshake leaves the client hanging.
            self.close()
            return
        # Mirrors the REST equivalent's visibility rule - see TrackingConsumer.connect. Previously
        # this consumer only checked the contest row existed, so any anonymous client could
        # subscribe to a private contest's results and receive a full team/task/test dump on
        # connect.
        if not can_view_contest(self.user, contest):
            logger.warning(
                f"Rejected websocket connection to contest results {self.contest_pk}: "
                f"not authorized for user {self.user}"
            )
            self.close()
            return
        self.groups.append(self.contest_results_group_name)
        async_to_sync(self.channel_layer.group_add)(self.contest_results_group_name, self.channel_name)
        self.accept()
        ws = WebsocketFacade()
        # channel_name=self.channel_name: unicast the initial dump to just this connection,
        # not group_send to the whole contestresults_<pk> group - every already-connected
        # viewer used to get a redundant full teams/tasks/tests dump whenever *anyone*
        # connected, O(N^2) messages for N viewers, which self-amplifies into a reconnect
        # storm exactly when a pod rollout closes every socket at once during a live contest.
        ws.transmit_teams(contest, channel_name=self.channel_name)
        ws.transmit_tasks(contest, channel_name=self.channel_name)
        ws.transmit_tests(contest, channel_name=self.channel_name)
        # Initial contest results must be retrieved through rest to get the correct user credentials
        # ws.transmit_contest_results(self.user, contest)

    def receive(self, text_data, **kwargs):
        try:
            message = json.loads(text_data)
        except json.JSONDecodeError:
            # An uncaught exception here propagates out of the Channels dispatch loop
            # without ever running websocket_disconnect, so group_discard never runs and
            # the dead channel stays registered in the group until the 24h group_expiry,
            # receiving sends nobody reads - see TrackingConsumer.receive, guarded the
            # same way.
            logger.debug(f"Received non-JSON message: {text_data}")
            return
        logger.debug(message)

    def contestresults(self, event):
        self.send(text_data=json.dumps(event["content"], cls=DateTimeEncoder))


class UnroutedWebsocketConsumer(WebsocketConsumer):
    """
    Catch-all for any websocket path that doesn't match one of the routes above (health-check
    probes, bots/scanners, stray clients hitting "/" with a websocket Upgrade header). Without
    this, URLRouter.__call__ raises ValueError("No route found for path %r") straight out of
    channels/routing.py, which Sentry logs as an unhandled-looking exception for a request that
    was never going to be valid - see PYTHON-DJANGO-4. Rejecting the handshake here closes the
    connection cleanly instead.
    """

    def connect(self):
        self.close()
