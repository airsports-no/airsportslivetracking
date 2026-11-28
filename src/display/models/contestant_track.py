from django.core.exceptions import ObjectDoesNotExist
from django.db import models
from django.db.models import F
import logging

from display.utilities.db_retry import retry_on_lock_timeout

logger = logging.getLogger(__name__)


class ContestantTrack(models.Model):
    """
    Has a one-to-one relationship with a contestant. Used to store metadata related to calculator status.

    TODO: Possibly remove and merge with Contestant
    """

    contestant = models.OneToOneField("Contestant", on_delete=models.CASCADE)
    score = models.FloatField(default=0)
    current_state = models.CharField(max_length=200, default="Waiting...")
    current_leg = models.CharField(max_length=100, default="")
    last_gate = models.CharField(max_length=100, default="")
    last_gate_time_offset = models.FloatField(default=0)
    # The last gate that has a time check, and how far from its required time it was passed (seconds, positive is late).
    # Kept apart from last_gate, which every gate updates: the app's training mode only gives feedback on timed gates.
    last_timed_gate = models.CharField(max_length=100, default="")
    last_timed_gate_time_offset = models.FloatField(default=0)
    # The next gate the pilot may count down to in the app's training mode: the next visible gate with a time check (never
    # a secret gate, unknown leg or curve point) and its required time. Empty until the times are known (adaptive start:
    # once the starting point is crossed).
    next_timed_gate = models.CharField(max_length=100, default="")
    next_timed_gate_time = models.DateTimeField(null=True, blank=True)
    passed_starting_gate = models.BooleanField(default=False)
    passed_finish_gate = models.BooleanField(default=False)
    calculator_finished = models.BooleanField(default=False)
    calculator_started = models.BooleanField(default=False)

    # The quality scoring model (display.services.task_scoring): `score` then holds the task score P, derived from
    # the raw quality score Q of every contestant of the task. All of these are rebuilt from the score log and
    # the task type, so they can always be recomputed.
    # Q: the starting quality plus the contributions in the score log (penalties negative, achievements positive).
    raw_quality = models.FloatField(default=0)
    # Where Q starts, and the contestant's theoretical maximum Q; None until they have been computed.
    quality_start = models.FloatField(null=True, blank=True)
    quality_theoretical_maximum = models.FloatField(null=True, blank=True)
    # The sum of the percentage penalties of the score log (50 is 50%), not yet capped at 100.
    percentage_penalty = models.FloatField(default=0)
    # The contributions to Q by score type, for display: {"gate_score": -120.0, "turnpoint_hunt_target_value": 300.0}.
    quality_breakdown = models.JSONField(default=dict, blank=True)

    def reset(self):
        from display.models import TeamTestScore
        from display.services.task_scoring import initial_track_score

        self.score = initial_track_score(self.contestant.navigation_task)
        self.raw_quality = 0
        self.quality_start = None
        self.quality_theoretical_maximum = None
        self.percentage_penalty = 0
        self.quality_breakdown = {}
        self.current_state = "Waiting..."
        self.current_leg = ""
        self.last_gate = ""
        self.last_gate_time_offset = 0
        self.last_timed_gate = ""
        self.last_timed_gate_time_offset = 0
        self.next_timed_gate = ""
        self.next_timed_gate_time = None
        self.passed_starting_gate = False
        self.passed_finish_gate = False
        self.calculator_finished = False
        self.calculator_started = False
        self.save()

        # Also reset the task test score if it exists to avoid double-counting on restarts.
        # Must be update_or_create() (which calls .save()), not a bulk .filter().update() -
        # the latter bypasses TeamTestScore's post_save signal, so the results service
        # (TaskSummary/ContestSummary - see signals.py's auto_summarise_tests/
        # auto_summarise_tasks) would never learn the score changed and would keep showing
        # the pre-reset total on the contest leaderboard indefinitely.
        if hasattr(self.contestant.navigation_task, "tasktest"):
            TeamTestScore.objects.update_or_create(
                team=self.contestant.team,
                task_test=self.contestant.navigation_task.tasktest,
                defaults={"points": self.score},
            )

        self.__push_change()
        # The others' task scores depended on this contestant's Q
        from display.services.task_scoring import recompute_task_scores

        recompute_task_scores(self.contestant.navigation_task)

    @property
    def contest_summary(self):
        from display.models import ContestSummary

        try:
            return ContestSummary.objects.get(
                team=self.contestant.team,
                contest=self.contestant.navigation_task.contest,
            ).points
        except ObjectDoesNotExist:
            return None

    def update_last_gate(self, gate_name, time_difference):
        self.last_gate = gate_name
        self.last_gate_time_offset = time_difference
        self.save(update_fields=["last_gate", "last_gate_time_offset"])
        self.__push_change()

    def update_last_timed_gate(self, gate_name, time_difference):
        self.last_timed_gate = gate_name
        self.last_timed_gate_time_offset = time_difference
        self.save(update_fields=["last_timed_gate", "last_timed_gate_time_offset"])

    def update_next_timed_gate(self, gate_name, expected_time):
        self.next_timed_gate = gate_name
        self.next_timed_gate_time = expected_time
        self.save(update_fields=["next_timed_gate", "next_timed_gate_time"])

    def update_score(self, score, push: bool = True) -> bool:
        """Stores the score (and the task test score) when it changed; returns whether it did."""
        from display.models import TeamTestScore

        if self.score == score:
            return False
        self.score = score
        self.save(update_fields=["score"])
        # Update task test score if it exists
        if hasattr(self.contestant.navigation_task, "tasktest"):
            TeamTestScore.objects.update_or_create(
                team=self.contestant.team,
                task_test=self.contestant.navigation_task.tasktest,
                defaults={"points": score},
            )
        if push:
            self.__push_change()
        return True

    def push_change(self):
        """Sends the track's current state to the front end."""
        self.__push_change()

    def increment_score(self, score_increment):
        if score_increment != 0:
            # Atomic update of ContestantTrack score field in the database.
            # We use .update() to avoid the overhead of retrieving the entire object and to be resilient if it was deleted.
            updated_count = self._atomic_increment_track_score(score_increment)

            if updated_count > 0:
                # TeamTestScore has signals for the leaderboard, so we use .save() with an F
                # expression to keep it atomic while triggering summary updates.
                if hasattr(self.contestant.navigation_task, "tasktest"):
                    self._atomic_increment_team_test_score(
                        self.contestant.team,
                        self.contestant.navigation_task.tasktest,
                        score_increment,
                    )

                # Update the instance score locally so that __push_change() sends the most up-to-date information.
                # Note: This might be slightly different from DB ground truth if there were concurrent updates,
                # but it's close enough for the UI and will be corrected during periodic refreshes.
                if not isinstance(self.score, F):
                    self.score += score_increment
                self.__push_change()

    @retry_on_lock_timeout()
    def _atomic_increment_track_score(self, score_increment) -> int:
        return type(self).objects.filter(pk=self.pk).update(score=F("score") + score_increment)

    @staticmethod
    @retry_on_lock_timeout()
    def _atomic_increment_team_test_score(team, task_test, score_increment) -> None:
        from display.models import TeamTestScore

        tts, _ = TeamTestScore.objects.get_or_create(
            team=team,
            task_test=task_test,
            defaults={"points": 0},
        )
        tts.points = F("points") + score_increment
        tts.save(update_fields=["points"])

    def updates_current_state(self, state: str):
        if self.current_state != state:
            self.current_state = state
            self.save(update_fields=["current_state"])
            self.__push_change()

    def update_current_leg(self, current_leg: str):
        if self.current_leg != current_leg:
            self.current_leg = current_leg
            self.save(update_fields=["current_leg"])
            self.__push_change()

    def set_calculator_finished(self):
        rows_updated = type(self).objects.filter(pk=self.pk).update(
            calculator_finished=True,
            current_state="Finished",
        )
        if rows_updated == 0:
            logger.info(
                "ContestantTrack %s disappeared before set_calculator_finished() could persist state; suppressing expected shutdown race",
                self.pk,
            )
            return
        self.calculator_finished = True
        self.current_state = "Finished"
        self.__push_change()
        self.__notify_managers("finished")
        self.__rescore_quality_task()

    def __rescore_quality_task(self):
        """A flight that ends has its missed gates swept and stops being an upper bound: it counts as a result for the
        best score of a quality task now (task_scoring.QualityEntry.in_progress)."""
        from display.services.task_scoring import is_quality_task, refresh_contestant_quality

        try:
            if is_quality_task(self.contestant.navigation_task):
                refresh_contestant_quality(self.contestant)
        except Exception:
            logger.exception("Could not rescore the task of contestant %s at the end of the flight", self.contestant_id)

    def set_calculator_started(self):
        from django.db import transaction

        from display.models import Contest, ContestUsageLedger
        from display.services.capacity_enforcement import assert_can_start_contestant

        if self.calculator_started:
            self.__push_change()
            return
        contest = self.contestant.navigation_task.contest
        with transaction.atomic():
            # Serialize concurrent calculator starts for this contest across
            # processes - live calculators run as one prefork worker process
            # per contestant, so a mass simultaneous start (many contestants
            # sharing a tracker_start_time) could otherwise have every worker
            # read the same pre-insert ContestUsageLedger count in
            # assert_can_start_contestant and all pass the capacity check
            # before any of them had written their row.
            Contest.objects.select_for_update().get(pk=contest.pk)
            assert_can_start_contestant(self.contestant)
            self.calculator_started = True
            self.save(update_fields=["calculator_started"])
            is_owner_team = False
            if contest.created_by_id:
                try:
                    is_owner_team = self.contestant.team.crew.member1_id == contest.created_by.person.id
                except Exception:
                    is_owner_team = False
            if not is_owner_team and not self.contestant.is_test_flight:
                pilot = self.contestant.team.crew.member1
                ContestUsageLedger.objects.get_or_create(
                    contest=contest,
                    pilot=pilot,
                    kind=ContestUsageLedger.CONTEST_PILOT_STARTED,
                    defaults={
                        "navigation_task": self.contestant.navigation_task,
                        "team": self.contestant.team,
                        "contestant": self.contestant,
                    },
                )
                ContestUsageLedger.objects.get_or_create(
                    contest=contest,
                    navigation_task=self.contestant.navigation_task,
                    pilot=pilot,
                    kind=ContestUsageLedger.TASK_PILOT_STARTED,
                    defaults={
                        "team": self.contestant.team,
                        "contestant": self.contestant,
                    },
                )
        self.__push_change()
        self.__notify_managers("started")

    def __notify_managers(self, kind: str):
        """The e-mail to the contest managers a task can ask for (display/services/manager_notifications.py)."""
        from display.services.manager_notifications import queue_manager_notification

        queue_manager_notification(self.contestant, kind)

    def set_passed_starting_gate(self):
        if not self.passed_starting_gate:
            self.passed_starting_gate = True
            self.save(update_fields=["passed_starting_gate"])
            self.__push_change()

    def set_passed_finish_gate(self):
        self.passed_finish_gate = True
        self.save(update_fields=["passed_finish_gate"])
        self.__push_change()

    def __push_change(self):
        from websocket_channels import WebsocketFacade

        ws = WebsocketFacade()
        ws.transmit_basic_information(self.contestant)
