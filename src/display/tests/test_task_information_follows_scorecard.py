"""
The task information shown to organisers and pilots (display.utilities.task_information) quotes the numbers of the task's
scorecard, not the catalogue's defaults: an organiser who briefs a 30% altitude penalty must not be told 20%.
"""

from display.calculators.tests.test_score_message_kinds import MessageTestCase
from display.models import Contestant, ContestantTaskConfiguration, EditableRoute
from display.utilities.task_information import build_navigation_task_information, build_navigation_task_rules_text
from display.utilities.task_types import (
    ANR_CATALOGUE,
    CIRCLE,
    CONTRACT_NAVIGATION_TIME_CONTROLS,
    LIMITED_FUEL_TURNPOINT_HUNT,
    PRECISION_NAVIGATION,
    TURNPOINT_HUNT,
)


class TestTaskInformationFollowsTheScorecard(MessageTestCase):
    def information(self, subtype, original_scorecard=None, **scorecard_values):
        task = self.make_task(subtype, original_scorecard)
        for field, value in scorecard_values.items():
            setattr(task.scorecard, field, value)
        task.scorecard.save()
        info = build_navigation_task_information(task)
        return "\n".join(info["scoring"] + info["penalties"] + info["overrides"])

    def test_the_circle_altitude_rule_is_the_scorecards(self):
        default = self.information(CIRCLE)
        self.assertIn("A 20% penalty applies if altitude spread exceeds 200 ft / 61 m", default)
        changed = self.information(CIRCLE, circle_altitude_penalty_percent=30, circle_altitude_band_ft=300)
        self.assertIn("A 30% penalty applies if altitude spread exceeds 300 ft / 91 m", changed)
        self.assertNotIn("20%", changed)

    def test_the_circle_radius_band_is_the_scorecards(self):
        self.assertIn(
            "Configured radius band is 300 m to 900 m.",
            self.information(CIRCLE, circle_radius_min_m=300, circle_radius_max_m=900),
        )

    def test_the_backtracking_percentage_is_the_scorecards(self):
        for subtype in (PRECISION_NAVIGATION, CONTRACT_NAVIGATION_TIME_CONTROLS):
            self.assertIn("Backtracking is a 50% penalty.", self.information(subtype))
            self.assertIn(
                "Backtracking is a 25% penalty.", self.information(subtype, backtracking_penalty_percentage=25)
            )

    def test_the_hunt_timing_numbers_are_the_scorecards(self):
        for subtype in (TURNPOINT_HUNT, LIMITED_FUEL_TURNPOINT_HUNT):
            self.assertIn(
                "tolerance of 10 seconds, beyond which each second costs 10 points of the 200 each gate is worth",
                self.information(subtype),
            )
            changed = self.information(
                subtype,
                compulsory_timing_tolerance_seconds=15,
                compulsory_timing_penalty_per_second=5,
                turnpoint_hunt_time_gate_value=150,
            )
            self.assertIn(
                "tolerance of 15 seconds, beyond which each second costs 5 points of the 150 each gate is worth",
                changed,
            )

    def test_the_hunt_maximum_duration_is_the_scorecards(self):
        text = self.information(TURNPOINT_HUNT, maximum_task_duration_minutes=90, maximum_task_duration_penalty=7)
        self.assertIn("maximum task duration is 90 minutes with 7 points/second overtime penalty", text)

    def test_the_2a8_numbers_are_the_scorecards(self):
        # Default scorecard of the task type: the catalogue's values
        default = self.information(ANR_CATALOGUE, self.anr_original)
        self.assertIn("SP and FP each use a 0.6 NM gate", default)
        self.assertIn("scales that 0-2000 total onto the task value (0-1000)", default)
        changed = self.information(ANR_CATALOGUE, self.anr_original, backtracking_penalty=150, task_value=800)
        self.assertIn("gives 150 points each", changed)
        self.assertIn("(0-800)", changed)


class TestTaskInformationNamesOnlyTheRoutePathsTheRouteHas(MessageTestCase):
    """
    2.A8 checks the route to SP and the route from FP only when the route has them, and the route editor cannot draw
    them, so the rules must not tell the pilot to fly them unless the task's route actually has them.
    """

    @staticmethod
    def path(feature_type):
        return {
            "type": "Feature",
            "geometry": {"type": "LineString", "coordinates": [[11.0, 60.0], [11.1, 60.1]]},
            "properties": {"featureType": feature_type},
        }

    def text(self, *feature_types):
        task = self.make_task(ANR_CATALOGUE, self.anr_original)
        if feature_types:
            task.editable_route = EditableRoute.objects.create(
                name="auxiliary", route={"features": [self.path(feature_type) for feature_type in feature_types]}
            )
        info = build_navigation_task_information(task)
        return "\n".join([info["objective"]] + info["summary"] + info["scoring"] + info["penalties"])

    def test_a_route_without_the_paths_does_not_mention_them(self):
        text = self.text()
        self.assertNotIn("route to SP", text)
        self.assertNotIn("from FP", text)
        self.assertNotIn("route-to-SP", text)
        self.assertNotIn("route-from-FP", text)
        self.assertIn("Fly the published ANR corridor at the briefed speed and timing, while avoiding", text)
        self.assertIn("receive the route corridor and SP/FP timings.", text)

    def test_a_route_with_both_paths_names_both(self):
        text = self.text("route_to_sp_path", "route_from_fp_path")
        self.assertIn("including the route to SP and the route from FP", text)
        self.assertIn("the route to SP and from FP back to the airfield", text)
        self.assertIn("route-to-SP / route-from-FP violations", text)

    def test_a_route_with_only_a_route_to_sp_names_only_that(self):
        text = self.text("route_to_sp_path")
        self.assertIn("including the route to SP,", text)
        self.assertIn("route-to-SP violations", text)
        self.assertNotIn("from FP", text)
        self.assertNotIn("route-from-FP", text)

    def test_a_contestant_follows_the_compiled_paths_the_scorer_uses(self):
        # The contestant was compiled while the route had a route to SP; the path has since been removed from the
        # editable route. The scorer still checks the compiled path, so the contestant's rules must still name it.
        task = self.make_task(ANR_CATALOGUE, self.anr_original)
        task.editable_route = EditableRoute.objects.create(name="auxiliary", route={"features": []})
        task.save()
        contestant = self.make_contestant(task)
        ContestantTaskConfiguration.objects.update_or_create(
            contestant=contestant,
            defaults={
                "task_subtype": ANR_CATALOGUE,
                "is_valid": True,
                "compiled_effective_route_payload": {
                    "compiled_auxiliary_paths": {
                        "route_to_sp_path": [[[11.0, 60.0], [11.1, 60.1]]],
                        "route_from_fp_path": [],
                    }
                },
            },
        )
        contestant = Contestant.objects.get(pk=contestant.pk)
        rules = contestant.get_formatted_rules_description()
        self.assertIn("including the route to SP,", rules)
        self.assertIn("route-to-SP violations", rules)
        self.assertNotIn("route-from-FP", rules)
        # The task's own information has only the editable route to go by.
        self.assertNotIn("route to SP", build_navigation_task_rules_text(task))

    def test_a_contestant_without_a_valid_compiled_configuration_falls_back_to_the_editable_route(self):
        task = self.make_task(ANR_CATALOGUE, self.anr_original)
        task.editable_route = EditableRoute.objects.create(
            name="auxiliary", route={"features": [self.path("route_from_fp_path")]}
        )
        task.save()
        contestant = self.make_contestant(task)
        ContestantTaskConfiguration.objects.filter(contestant=contestant).update(is_valid=False)
        contestant = Contestant.objects.get(pk=contestant.pk)
        rules = contestant.get_formatted_rules_description()
        self.assertIn("including the route from FP,", rules)
        self.assertNotIn("route to SP", rules)
