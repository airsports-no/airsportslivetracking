"""The wording of the Hangar Flyer PDF, so that it fits the kind of task (see views.generate_hangar_flyer_pdf)."""

from dataclasses import dataclass

from display.utilities.task_types import find_task_type


@dataclass(frozen=True)
class HangarFlyerText:
    subtitle: str
    welcome: str
    steps: list[str]
    notice: str


def task_type_display_name(navigation_task) -> str:
    """The task's type by its display name, falling back to the name of the scorecard it was made from."""
    definition = find_task_type(navigation_task.effective_task_subtype)
    if definition is not None:
        return definition.display_name
    return navigation_task.original_scorecard.name


def route_has_zones(navigation_task) -> bool:
    """Whether the route has penalty or prohibited zones (information and landing-area zones do not count)."""
    return navigation_task.route.prohibited_set.filter(type__in=("penalty", "prohibited")).exists()


def build_hangar_flyer_text(*, is_poker: bool, task_type_name: str, has_zones: bool) -> HangarFlyerText:
    if is_poker:
        return HangarFlyerText(
            subtitle="Digital Poker Run - Navigation & Strategy Challenge",
            welcome=(
                "Welcome pilots! Today's flight uses Air Sports Live Tracking (ASLT) to automate scoring, "
                "manage your digital card deck, and live-stream our tracks straight to the hangar leaderboard."
            ),
            steps=[
                "1. Scan the QR code above with your smartphone.",
                "2. Enter your Tail Number on the quick web confirmation page.",
                "3. Launch your native ASLT Mobile App normally.",
                "4. Your pre-scheduled Poker Run flight will be active on your app dashboard. Tap 'Start Tracking' and fly!",
            ],
            notice=(
                "Optional Challenge Notice: Watch your navigation boundaries. Virtual Penalty Zones are active on "
                "this course. Brave the 'Extra Card Gate' if you want to gamble for a stronger poker hand, but mind "
                "the obstacles!"
            ),
        )
    notice = "Scoring is automatic from your track. Make sure your tracking is set up before departure."
    if has_zones:
        notice = (
            "Watch your navigation boundaries: this course has zones that cost penalty points or must not be "
            "entered. " + notice
        )
    return HangarFlyerText(
        subtitle=f"Self-Management Signup - {task_type_name}",
        welcome=(
            f"Welcome pilots! Today's flight is a {task_type_name} task. Air Sports Live Tracking (ASLT) scores it "
            "automatically from your track and shows the results on the leaderboard."
        ),
        steps=[
            "1. Scan the QR code above with your smartphone.",
            "2. Complete the self-management signup on the web page.",
            "3. Open the ASLT Mobile App.",
            "4. Your flight is under My flights in the app. Press the play button on the Flight tab before take-off to start tracking, then fly!",
        ],
        notice=notice,
    )
