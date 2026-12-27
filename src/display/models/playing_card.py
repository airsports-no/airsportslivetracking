import datetime
import random
import typing

from display.models.contestant_utility_models import ContestantReceivedPosition
import eval7
from django.db import models
from django.db.models import F

from display.poker.poker_cards import PLAYING_CARDS

if typing.TYPE_CHECKING:
    from display.models import Contestant


class PlayingCard(models.Model):
    """
    Holds the playing cards received by contestant in a poker run navigation task.
    """

    contestant = models.ForeignKey("Contestant", on_delete=models.CASCADE)
    card = models.CharField(max_length=2, choices=PLAYING_CARDS)
    waypoint_name = models.CharField(max_length=50, blank=True, null=True)
    waypoint_index = models.IntegerField(default=0)
    time = models.DateTimeField(
        null=True,
        blank=True,
        help_text="When the card was dealt: the time the gate was crossed, or when the card was dealt by hand. The map's "
        "replay shows the hand as it was at the replay's time. Empty for cards dealt before this was recorded.",
    )

    class Meta:
        # Backs add_contestant_card's application-level get_or_create with a real DB
        # constraint, matching ScoreLogEntry.get_or_create_and_push's pattern - a poker
        # gate awards a contestant at most one card, ever, so a race between two
        # concurrent writers for the same contestant can't both insert one. MySQL treats
        # each NULL as distinct, so this doesn't constrain any waypoint_name=None rows.
        unique_together = ("contestant", "waypoint_name")

    def __str__(self):
        return f"{self.card} for {self.contestant} at {self.waypoint_name} (waypoint {self.waypoint_index})"

    @property
    def rank(self) -> str:
        return self.card[0]

    @property
    def suit(self) -> str:
        return self.card[1]

    @property
    def waypoint(self) -> str:
        return self.waypoint_name

    @classmethod
    def get_random_unique_card(cls, contestant: "Contestant") -> str:
        """
        Returns a random card that has not already been assigned to the contestant.  A card is represented by a two
        letter string the first letter is the card value and the second letter is the card suit, e.g. 5s.
        """
        cards = [item[0] for item in PLAYING_CARDS]
        existing_cards = contestant.playingcard_set.all().values_list("card", flat=True)
        available_cards = set(cards) - set(existing_cards)
        if len(available_cards) == 0:
            raise ValueError(
                f"There are no available cards to choose for the contestant, he/she already has {len(existing_cards)}."
            )
        random_card = random.choice(list(available_cards))
        while contestant.playingcard_set.filter(card=random_card).exists():
            random_card = random.choice([item[0] for item in PLAYING_CARDS])
        return random_card

    @classmethod
    def evaluate_hand(cls, contestant: "Contestant") -> tuple[int, str]:
        """
        Returns the score value of the hand, as well as a string description of the hand (e.g. "pair")
        """
        hand = [eval7.Card(s.card) for s in cls.objects.filter(contestant=contestant)]
        score = eval7.evaluate(hand)
        return score, eval7.handtype(score)

    @classmethod
    def maximum_score(cls) -> int:
        """
        This is the maximum score returned by eval7
        """
        return 135004160

    @classmethod
    def get_relative_score(cls, contestant: "Contestant") -> tuple[float, str]:
        """
        Returns a relative score for the current hand held by the contestant with a resolution of 1/100 percent. The
        reason for this resolution is to avoid decimal places in the score display while maintaining sufficient scoring
        resolution.
        """
        score, hand_type = cls.evaluate_hand(contestant)
        return 1000 * score / cls.maximum_score(), hand_type

    @classmethod
    def clear_cards(cls, contestant: "Contestant"):
        """
        Removes all the cards from the hand of the contestant and resets the score to 0. Pushes the playing card update
        to the front end
        """
        from display.models import ScoreLogEntry, ANOMALY

        previous_hand_score, _ = cls.get_relative_score(contestant)
        contestant.playingcard_set.all().delete()

        new_hand_score, hand_description = cls.get_relative_score(contestant)
        try:
            waypoint = contestant.navigation_task.route.waypoints[-1].name
        except IndexError:
            waypoint = ""
        message = "Removed card all cards"
        ScoreLogEntry.create_and_push(
            contestant=contestant,
            time=datetime.datetime.now(datetime.timezone.utc),
            gate=waypoint,
            message=message,
            points=-previous_hand_score + new_hand_score,
            type=ANOMALY,
            string="{}: {}".format(waypoint, message),
        )

        if hasattr(contestant, "contestanttrack"):
            contestant.contestanttrack.update_score(
                contestant.contestanttrack.score - previous_hand_score + new_hand_score
            )
        
        type(contestant).objects.filter(pk=contestant.pk).update(score_version=F("score_version") + 1)

        from websocket_channels import WebsocketFacade

        ws = WebsocketFacade()
        ws.transmit_playing_cards(contestant)

    @classmethod
    def remove_contestant_card(cls, contestant: "Contestant", card_pk: int):
        """
        Removes a specific playing card from the contestant, updates the score, and pushes the update to the front end
        """
        from display.models import ScoreLogEntry, ANOMALY

        previous_hand_score, _ = cls.get_relative_score(contestant)

        card = contestant.playingcard_set.filter(pk=card_pk).first()
        if card is not None:
            card.delete()
            new_hand_score, hand_description = cls.get_relative_score(contestant)
            waypoint = contestant.navigation_task.route.waypoints[-1].name
            message = "Removed card {}, current hand is {}".format(card.get_card_display(), hand_description)
            ScoreLogEntry.create_and_push(
                contestant=contestant,
                time=datetime.datetime.now(datetime.timezone.utc),
                gate=waypoint,
                message=message,
                points=-previous_hand_score + new_hand_score,
                type=ANOMALY,
                string="{}: {}".format(waypoint, message),
            )

            contestant.contestanttrack.update_score(
                contestant.contestanttrack.score - previous_hand_score + new_hand_score
            )

            type(contestant).objects.filter(pk=contestant.pk).update(score_version=F("score_version") + 1)

            from websocket_channels import WebsocketFacade

            ws = WebsocketFacade()
            ws.transmit_playing_cards(contestant)

    @classmethod
    def add_contestant_card(
        cls,
        contestant: "Contestant",
        card: str,
        waypoint: str,
        waypoint_index: int,
        pos: ContestantReceivedPosition | None = None,
        time: datetime.datetime | None = None,
    ):
        """
        Adds a specific card to the contestant, updates the score, and pushes this to the front end. Requires the
        waypoint index to identify at which waypoint the card was dealt.

        `time` is when the card was dealt: the calculator passes the time the gate was crossed, so that a flight scored
        afterwards (uploaded track, recalculation) has the same dated entries as one scored live, and the map replay
        deals the cards as the aircraft passes the gates. Without it (a card dealt by hand) the card is dated now.

        Idempotent per (contestant, waypoint): a poker gate awards at most one card, ever. This
        is what makes a live-calculator restart mid-flight safe - idempotent-restart replays the
        whole track from the beginning (see contestant_processor.py), and
        PokerCalculator.passed_gates (which would otherwise prevent a duplicate
        PokerGatePassedEvent for an already-passed gate) is in-memory only and rebuilds empty on
        restart. Without this, a restart re-fired every already-passed gate and dealt a second
        (and, since hand evaluation is best-5-of-N, never-worse) card.

        The card row and its score effects (ScoreLogEntry, TrackAnnotation, contestanttrack
        score/version) are persisted in one transaction.atomic() block - without it, a crash
        between the get_or_create() and the score-effects below would leave the card persisted
        but its score effects missing; the idempotent-restart replay above would then hit
        `if not created: return poker_card` and skip them forever, since the card row already
        exists on the next attempt.
        """
        from display.models import ContestantTrack, ScoreLogEntry, ANOMALY, TrackAnnotation
        from django.db import transaction

        if time is None:
            time = datetime.datetime.now(datetime.timezone.utc)
        previous_hand_score, _ = cls.get_relative_score(contestant)

        with transaction.atomic():
            # The contestant's track first, before the card row: Contestant.reset_track_and_score() takes the track
            # locks before it deletes the cards, and the opposite order here could deadlock with it.
            list(
                ContestantTrack.objects.select_for_update()
                .filter(contestant_id=contestant.pk)
                .values_list("pk", flat=True)
            )
            poker_card, created = cls.objects.get_or_create(
                contestant=contestant,
                waypoint_name=waypoint,
                defaults={"card": card, "waypoint_index": waypoint_index, "time": time},
            )
            if not created:
                return poker_card
            new_hand_score, hand_description = cls.get_relative_score(contestant)
            message = "Received card {}, current hand is {}".format(poker_card.get_card_display(), hand_description)
            entry = ScoreLogEntry.create_and_push(
                contestant=contestant,
                time=time,
                gate=waypoint,
                message=message,
                points=-previous_hand_score + new_hand_score,
                type=ANOMALY,
                string="{}: {}".format(waypoint, message),
            )
            if pos is None:
                pos = contestant.get_latest_position()

            longitude = 0
            latitude = 0
            if pos:
                latitude = pos.latitude
                longitude = pos.longitude
            TrackAnnotation.create_and_push(
                contestant=contestant,
                latitude=latitude,
                longitude=longitude,
                message=entry.string,
                type=ANOMALY,
                time=time,
                score_log_entry=entry,
            )
            contestant.contestanttrack.update_score(
                contestant.contestanttrack.score - previous_hand_score + new_hand_score
            )
            type(contestant).objects.filter(pk=contestant.pk).update(score_version=F("score_version") + 1)

            from websocket_channels import WebsocketFacade

            transaction.on_commit(lambda: WebsocketFacade().transmit_playing_cards(contestant))
