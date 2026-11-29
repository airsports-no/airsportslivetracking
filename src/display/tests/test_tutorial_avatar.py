"""The generated profile pictures of the fictional people of the tutorial videos (display.services.tutorial_avatar)."""

import io
import tempfile
from unittest.mock import patch

from django.core.files.storage import FileSystemStorage
from django.test import TestCase
from PIL import Image

from display.models import Person, Team
from display.services import tutorial_avatar, tutorial_seed

TRACCAR_TARGETS = (
    "display.models.contestant.get_traccar_instance",
    "display.signals.get_traccar_instance",
)


def decode(png: bytes) -> Image.Image:
    return Image.open(io.BytesIO(png)).convert("RGB")


class DrawingTest(TestCase):
    def test_a_picture_is_a_small_square_png(self):
        png = tutorial_avatar.avatar_png(tutorial_avatar.brand_palette())
        image = decode(png)
        self.assertEqual(image.size, (256, 256))
        self.assertLess(len(png), 40_000, "a small file, not a photograph")
        self.assertEqual(decode(tutorial_avatar.avatar_png(tutorial_avatar.palette_for(1), 32)).size, (32, 32))

    def test_every_pilot_has_a_colour_of_their_own(self):
        count = len(tutorial_seed.PILOT_NAMES)
        backgrounds = [tutorial_avatar.palette_for(index)["background"] for index in range(count)]
        self.assertEqual(len(set(backgrounds)), count)
        helmets = {tutorial_avatar.palette_for(index)["helmet"] for index in range(count)}
        self.assertEqual(len(helmets), count)
        # A usual field (ten pilots) is easy to tell apart: the least distance in RGB between two of their backgrounds
        ten = backgrounds[:10]
        distance = min(
            sum((a - b) ** 2 for a, b in zip(first, second)) ** 0.5
            for index, first in enumerate(ten)
            for second in ten[index + 1 :]
        )
        self.assertGreater(distance, 35)

    def test_the_picture_of_a_name_is_always_the_same_and_the_face_is_in_the_middle(self):
        first = tutorial_avatar.pilot_palette("Chuck", "the Pilot", tutorial_seed.PILOT_NAMES)
        again = tutorial_avatar.pilot_palette("Chuck", "the Pilot", tutorial_seed.PILOT_NAMES)
        self.assertEqual(tutorial_avatar.avatar_png(first), tutorial_avatar.avatar_png(again))
        self.assertEqual(first, tutorial_avatar.palette_for(1))
        unknown = tutorial_avatar.pilot_palette("Someone", "Else", tutorial_seed.PILOT_NAMES)
        self.assertEqual(unknown, tutorial_avatar.pilot_palette("Someone", "Else"))
        image = decode(tutorial_avatar.avatar_png(first))
        # The corner is background, the middle is the face (the circle of the top bar and the crop of the follow bar cut the rest)
        self.assertNotEqual(image.getpixel((8, 8)), image.getpixel((128, 128)))
        self.assertEqual(image.getpixel((128, 140)), first["skin"])


class StorageTest(TestCase):
    def setUp(self):
        for target in TRACCAR_TARGETS:
            from utilities.mock_utilities import TraccarMock

            patcher = patch(target, return_value=TraccarMock)
            patcher.start()
            self.addCleanup(patcher.stop)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.storage = FileSystemStorage(location=folder.name, base_url="/media/")
        patcher = patch("display.services.tutorial_avatar.default_storage", self.storage)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_pilots_of_the_same_name_share_one_file_and_it_is_not_added_to_by_running_again(self):
        one = tutorial_seed.new_pilot_team("a@demo.invalid", "Chuck", "the Pilot", "LN-DM1-1", picture=True)
        two = tutorial_seed.new_pilot_team("b@demo.invalid", "Chuck", "the Pilot", "LN-DM1-2", picture=True)
        other = tutorial_seed.new_pilot_team("c@demo.invalid", "Wanda", "Windsock", "LN-DM1-3", picture=True)
        self.assertEqual(sorted(self.storage.listdir("tutorial-avatars")[1]), ["chuck-the-pilot.png", "wanda-windsock.png"])
        for team in (one, two):
            person = Person.objects.get(pk=team.crew.member1_id)
            self.assertEqual(person.picture.name, "tutorial-avatars/chuck-the-pilot.png")
            self.assertEqual(person.picture.url, "/media/tutorial-avatars/chuck-the-pilot.png")
        self.assertEqual(Person.objects.get(pk=other.crew.member1_id).picture.name, "tutorial-avatars/wanda-windsock.png")
        with self.storage.open("tutorial-avatars/wanda-windsock.png") as picture:
            self.assertEqual(decode(picture.read()).size, (256, 256))

    def test_a_pilot_made_without_a_picture_has_none_and_storage_that_fails_does_not_stop_the_seeding(self):
        team = tutorial_seed.new_pilot_team("d@demo.invalid", "Stella", "Stall", "LN-DM1-4")
        self.assertFalse(Person.objects.get(pk=team.crew.member1_id).picture)
        with patch.object(self.storage, "save", side_effect=OSError("disk full")):
            team = tutorial_seed.new_pilot_team("e@demo.invalid", "Polly", "Pitot", "LN-DM1-5", picture=True)
        self.assertTrue(Team.objects.filter(pk=team.pk).exists())
        self.assertFalse(Person.objects.get(pk=team.crew.member1_id).picture)
