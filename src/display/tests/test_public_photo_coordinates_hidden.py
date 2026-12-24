"""
Where the observation photos were taken follows the task's secrets switch (display.services.hidden_route_data): the photos
are public while the task uses observation registration (the crews need the pictures), but while the task hides secrets
every public response has their pictures and names without their positions. Organisers keep everything in their own view
(?organiser_view=true); once the task shows secrets everything is as before.
"""

from io import BytesIO
from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.test.client import BOUNDARY, MULTIPART_CONTENT, encode_multipart
from django.urls import reverse
from PIL import ExifTags, Image, PngImagePlugin

from display.models import Contest, NavigationTask, Photo
from display.services.hidden_route_data import (
    PHOTO_LOCATION_FIELDS,
    public_compiled_payload,
    public_photos,
)
from display.services.photo_management import PictureNotReadable, picture_without_metadata
from display.tests import test_photo_observation_api as base
from display.utilities.task_types import KNOWN_CIRCUIT

LOCATION = set(PHOTO_LOCATION_FIELDS)


class PublicPhotoCoordinatesHiddenTest(TestCase):
    # The fixtures of the photo observation API tests (observation photo "A" on the first leg, observation registration
    # on), without collecting their tests here again
    setUp = base.PhotoObservationApiTest.setUp
    set_now = base.PhotoObservationApiTest.set_now
    post = base.PhotoObservationApiTest.post

    def set_secrets(self, display_secrets: bool):
        NavigationTask.objects.filter(pk=self.navigation_task.pk).update(display_secrets=display_secrets)
        self.navigation_task.refresh_from_db()
        self.contestant.refresh_from_db()

    def make_public(self):
        Contest.objects.filter(pk=self.contest.pk).update(is_public=True)
        NavigationTask.objects.filter(pk=self.navigation_task.pk).update(is_public=True)

    def task_url(self, suffix=""):
        return f"/api/v1/contests/{self.contest.pk}/navigationtasks/{self.navigation_task.pk}/{suffix}"

    def contestant_url(self, action=""):
        return self.task_url(f"contestants/{self.contestant.pk}/{action + '/' if action else ''}")

    def get(self, url, user=None, **params):
        self.client.logout()
        if user is not None:
            self.client.force_login(user)
        response = self.client.get(url, params)
        self.assertEqual(response.status_code, 200, response.content)
        return response

    def by_name(self, items):
        return {item["name"]: item for item in items}

    def assert_no_location(self, item):
        self.assertFalse(LOCATION & set(item), item)

    def assert_waypoint_photos_located(self, photos):
        """The photos of the route's waypoints are where everybody sees the waypoints anyway."""
        others = [item for name, item in photos.items() if name != "A"]
        self.assertTrue(others)
        for item in others:
            self.assertIsInstance(item.get("latitude"), float, item)

    # The task's photos endpoint (the live map's photo layer)

    def test_photos_endpoint_has_no_observation_photo_positions_while_secrets_are_hidden(self):
        self.make_public()
        self.set_secrets(False)
        for user in (None, self.stranger, self.pilot, self.manager):
            photos = self.by_name(self.get(self.task_url("photos/"), user).json())
            self.assert_no_location(photos["A"])
            self.assertIn("file", photos["A"], "the picture stays")
            self.assertEqual(photos["A"]["id"], self.photo.pk, "the crews register with it")
            self.assert_waypoint_photos_located(photos)
        observation = self.get(self.task_url("photos/"), None, kind="observation").json()
        self.assertEqual([item["name"] for item in observation], ["A"])
        self.assert_no_location(observation[0])

    def test_photos_endpoint_for_a_contestant_has_no_positions_while_secrets_are_hidden(self):
        self.make_public()
        self.set_secrets(False)
        for user in (None, self.pilot):
            photos = self.by_name(self.get(self.task_url("photos/"), user, contestant=self.contestant.pk).json())
            self.assert_no_location(photos["A"])

    def test_photos_endpoint_has_the_positions_while_secrets_are_shown(self):
        self.make_public()
        self.set_secrets(True)
        photo = self.by_name(self.get(self.task_url("photos/"), None, kind="observation").json())["A"]
        self.assertAlmostEqual(photo["latitude"], self.photo_lat)
        self.assertAlmostEqual(photo["compiled_coordinates"][1], self.photo_lat)

    def test_organiser_view_of_the_photos_keeps_the_positions(self):
        self.set_secrets(False)
        response = self.get(self.task_url("photos/"), self.manager, organiser_view="true")
        photo = self.by_name(response.json())["A"]
        self.assertAlmostEqual(photo["latitude"], self.photo_lat)
        self.assertAlmostEqual(photo["longitude"], self.photo_lon)
        self.assertEqual(photo["target_kind"], "observation")
        self.assertIn("private", response["Cache-Control"])
        # Asked for by somebody who may not change the contest it is the public list
        self.make_public()
        photo = self.by_name(self.get(self.task_url("photos/"), self.stranger, organiser_view="true").json())["A"]
        self.assert_no_location(photo)

    # The photos API (/api/v1/photos/)

    def test_photos_api_has_no_observation_photo_positions_for_others_while_secrets_are_hidden(self):
        self.make_public()
        self.set_secrets(False)
        self.get(self.task_url("photos/"), self.manager)  # makes the photos of the photo targets
        listed = self.by_name(self.get("/api/v1/photos/", self.stranger, route=self.route.pk).json())
        self.assert_no_location(listed["A"])
        self.assert_waypoint_photos_located(listed)
        self.assert_no_location(self.get(f"/api/v1/photos/{self.photo.pk}/", self.stranger).json())
        # The organisers' ordinary view is the public one, their own view has everything
        self.assert_no_location(self.get(f"/api/v1/photos/{self.photo.pk}/", self.manager).json())
        organiser = self.get(f"/api/v1/photos/{self.photo.pk}/", self.manager, organiser_view="true").json()
        self.assertAlmostEqual(organiser["latitude"], self.photo_lat)
        listed = self.by_name(
            self.get("/api/v1/photos/", self.manager, route=self.route.pk, organiser_view="true").json()
        )
        self.assertAlmostEqual(listed["A"]["latitude"], self.photo_lat)

    def test_photos_api_has_the_positions_while_secrets_are_shown(self):
        self.make_public()
        self.set_secrets(True)
        self.assertAlmostEqual(
            self.get(f"/api/v1/photos/{self.photo.pk}/", self.stranger).json()["latitude"], self.photo_lat
        )

    def test_a_change_by_the_organisers_answers_with_everything(self):
        self.set_secrets(False)
        self.client.force_login(self.manager)
        response = self.client.patch(f"/api/v1/photos/{self.photo.pk}/", {"name": "A"}, content_type="application/json")
        self.assertEqual(response.status_code, 200, response.content)
        self.assertAlmostEqual(response.json()["latitude"], self.photo_lat)

    # The navigation task's route

    def test_route_photo_set_has_no_observation_photo_positions_while_secrets_are_hidden(self):
        self.make_public()
        self.set_secrets(False)
        self.get(self.task_url("photos/"), self.manager)  # makes the photos of the photo targets
        for user in (None, self.manager):
            photos = self.by_name(self.get(self.task_detail_url(), user).json()["route"]["photo_set"])
            self.assert_no_location(photos["A"])
            self.assert_waypoint_photos_located(photos)
        organiser = self.get(self.task_detail_url(), self.manager, organiser_view="true").json()
        self.assertAlmostEqual(self.by_name(organiser["route"]["photo_set"])["A"]["latitude"], self.photo_lat)

    def test_route_photo_set_has_the_positions_while_secrets_are_shown(self):
        self.make_public()
        self.set_secrets(True)
        photos = self.by_name(self.get(self.task_detail_url()).json()["route"]["photo_set"])
        self.assertAlmostEqual(photos["A"]["latitude"], self.photo_lat)

    def task_detail_url(self):
        return f"/api/v1/contests/{self.contest.pk}/navigationtasks/{self.navigation_task.pk}/"

    # The contestant's compiled route (contestant details, score data)

    def make_known_circuit(self):
        """A task type whose compiled route lists the observation photos, with their positions."""
        self.navigation_task.task_subtype = KNOWN_CIRCUIT
        self.navigation_task.save()
        self.navigation_task.refresh_from_db()
        self.contestant.refresh_from_db()

    def test_compiled_route_has_no_observation_photo_positions_while_secrets_are_hidden(self):
        self.make_known_circuit()
        self.make_public()
        self.set_secrets(False)
        # The score data compiles the contestant's route, the details show the compiled one
        for url in (self.contestant_url("score_data"), self.contestant_url()):
            payload = self.get(url).json()["compiled_effective_route_payload"]
            self.assertIn("observation_photos", payload, (url, payload))
            photos = self.by_name(payload["observation_photos"])
            self.assertIn("A", photos, url)
            self.assert_no_location(photos["A"])
        organiser = self.get(self.contestant_url(), self.manager, organiser_view="true").json()
        self.assertEqual(
            self.by_name(organiser["compiled_effective_route_payload"]["observation_photos"])["A"]["coordinates"],
            [self.photo_lon, self.photo_lat],
        )

    def test_compiled_route_has_the_positions_while_secrets_are_shown(self):
        self.make_known_circuit()
        self.make_public()
        self.set_secrets(True)
        payload = self.get(self.contestant_url("score_data")).json()["compiled_effective_route_payload"]
        self.assertEqual(
            self.by_name(payload["observation_photos"])["A"]["coordinates"], [self.photo_lon, self.photo_lat]
        )

    def test_compiled_payload_leaves_out_the_evidence_positions_of_turnpoint_hunt_targets(self):
        payload = {
            "observation_photos": [{"name": "A", "target_name": "T1", "coordinates": [11, 60]}],
            "free_targets": [
                {"name": "T1", "coordinates": [11.1, 60.1], "evidence": [{"name": "A", "coordinates": [11, 60]}]}
            ],
        }
        self.set_secrets(False)
        hidden = public_compiled_payload(payload, set(), self.navigation_task)
        self.assertEqual(hidden["observation_photos"], [{"name": "A", "target_name": "T1"}])
        self.assertEqual(hidden["free_targets"][0]["evidence"], [{"name": "A"}])
        self.assertEqual(hidden["free_targets"][0]["coordinates"], [11.1, 60.1], "the target itself is public")
        self.assertEqual(payload["free_targets"][0]["evidence"][0]["coordinates"], [11, 60], "not changed in place")
        self.set_secrets(True)
        self.assertEqual(
            public_compiled_payload(payload, set(), self.navigation_task)["free_targets"], payload["free_targets"]
        )

    def test_public_photos_leaves_the_other_photos_alone(self):
        items = [
            {"name": "A", "latitude": 1, "longitude": 2, "_leg": "x"},
            {"name": "TP 1", "latitude": 3, "longitude": 4},
        ]
        self.set_secrets(False)
        self.assertEqual(public_photos(items, self.navigation_task), [{"name": "A"}, items[1]])
        self.set_secrets(True)
        self.assertEqual(public_photos(items, self.navigation_task), items)

    # The crew's registration still works

    def test_the_crew_registers_an_observation_while_the_positions_are_hidden(self):
        self.set_secrets(False)
        self.client.force_login(self.pilot)
        listing = self.client.get(reverse("all-contestants-observation-photos", kwargs={"pk": self.contestant.pk}))
        self.assertEqual(listing.status_code, 200, listing.content)
        photos = listing.json()["photos"]
        self.assertEqual([photo["id"] for photo in photos], [self.photo.pk])
        self.assert_no_location(photos[0])
        response = self.post(self.pilot, photo=photos[0]["id"])
        self.assertIn(response.status_code, (200, 201), response.content)
        self.assertEqual(self.contestant.photo_observations.count(), 1)


def _jpeg_with_position() -> bytes:
    image = Image.new("RGB", (40, 20), (10, 120, 200))
    exif = Image.Exif()
    exif[ExifTags.Base.Make] = "Phone"
    exif[ExifTags.Base.Orientation] = 6
    gps = exif.get_ifd(ExifTags.IFD.GPSInfo)
    gps[ExifTags.GPS.GPSLatitudeRef] = "N"
    gps[ExifTags.GPS.GPSLatitude] = (60.0, 1.0, 30.0)
    gps[ExifTags.GPS.GPSLongitudeRef] = "E"
    gps[ExifTags.GPS.GPSLongitude] = (11.0, 2.0, 15.0)
    output = BytesIO()
    image.save(output, "JPEG", exif=exif, comment=b"taken at the church")
    return output.getvalue()


def _truncated_jpeg_with_position() -> bytes:
    """A JPEG with its position whose picture data is cut off: its header reads, its picture does not decode."""
    image = Image.effect_noise((200, 100), 64).convert("RGB")
    exif = Image.Exif()
    gps = exif.get_ifd(ExifTags.IFD.GPSInfo)
    gps[ExifTags.GPS.GPSLatitudeRef] = "N"
    gps[ExifTags.GPS.GPSLatitude] = (60.0, 1.0, 30.0)
    output = BytesIO()
    image.save(output, "JPEG", exif=exif)
    data = output.getvalue()
    start_of_scan = data.index(b"\xff\xda")
    return data[: start_of_scan + 200]


@patch("display.models.Photo.generate_image", return_value=True)
class UploadedPictureMetadataTest(TestCase):
    """The pictures are served as they are stored, to the crews too: an uploaded one keeps nothing of where it was taken."""

    setUp = base.PhotoObservationApiTest.setUp
    set_now = base.PhotoObservationApiTest.set_now

    def assert_without_metadata(self, data: bytes):
        image = Image.open(BytesIO(data))
        self.assertEqual(len(image.getexif()), 0)
        self.assertNotIn("comment", image.info)
        self.assertEqual(image.size, (20, 40), "turned upright as the camera held it")

    def test_helper_leaves_out_the_position(self, _generate_image):
        cleaned = picture_without_metadata(SimpleUploadedFile("church.jpg", _jpeg_with_position()))
        cleaned.seek(0)
        self.assert_without_metadata(cleaned.read())
        self.assertEqual(cleaned.name, "church.jpg")

    def test_helper_leaves_out_png_text_chunks_whatever_their_name(self, _generate_image):
        info = PngImagePlugin.PngInfo()
        info.add_text("Comment", "taken at the church")
        info.add_text("GPS", "60.025,11.037")
        output = BytesIO()
        Image.new("RGB", (4, 4)).save(output, "PNG", pnginfo=info)
        cleaned = picture_without_metadata(SimpleUploadedFile("plain.png", output.getvalue()))
        cleaned.seek(0)
        image = Image.open(BytesIO(cleaned.read()))
        self.assertEqual(image.format, "PNG")
        self.assertFalse({"Comment", "GPS"} & set(image.info), image.info)

    def test_helper_keeps_the_transparency_of_a_palette_png(self, _generate_image):
        image = Image.new("P", (2, 1))
        image.putpalette([255, 0, 0, 0, 0, 255] + [0] * 762)
        image.putpixel((0, 0), 0)
        image.putpixel((1, 0), 1)
        output = BytesIO()
        image.save(output, "PNG", transparency=0)
        cleaned = picture_without_metadata(SimpleUploadedFile("logo.png", output.getvalue()))
        cleaned.seek(0)
        rgba = Image.open(BytesIO(cleaned.read())).convert("RGBA")
        self.assertEqual(rgba.getpixel((0, 0))[3], 0, "the transparent pixel stays transparent")
        self.assertEqual(rgba.getpixel((1, 0))[3], 255)

    def test_helper_refuses_a_picture_it_cannot_decode(self, _generate_image):
        with self.assertRaises(PictureNotReadable):
            picture_without_metadata(SimpleUploadedFile("church.jpg", _truncated_jpeg_with_position()))

    def test_an_unreadable_picture_is_refused_and_not_stored(self, _generate_image):
        self.client.force_login(self.manager)
        response = self.client.patch(
            f"/api/v1/photos/{self.photo.pk}/",
            encode_multipart(
                BOUNDARY,
                {"file": SimpleUploadedFile("church.jpg", _truncated_jpeg_with_position(), content_type="image/jpeg")},
            ),
            content_type=MULTIPART_CONTENT,
        )
        self.assertEqual(response.status_code, 400, response.content)
        self.assertIn("file", response.json())
        photo = Photo.objects.get(pk=self.photo.pk)
        self.assertFalse(photo.uploaded)
        self.assertFalse(photo.file)

    def test_an_uploaded_picture_is_stored_without_its_position(self, _generate_image):
        self.client.force_login(self.manager)
        response = self.client.patch(
            f"/api/v1/photos/{self.photo.pk}/",
            encode_multipart(
                BOUNDARY, {"file": SimpleUploadedFile("church.jpg", _jpeg_with_position(), content_type="image/jpeg")}
            ),
            content_type=MULTIPART_CONTENT,
        )
        self.assertEqual(response.status_code, 200, response.content)
        photo = Photo.objects.get(pk=self.photo.pk)
        self.assertTrue(photo.uploaded)
        with photo.file.open("rb") as stored:
            self.assert_without_metadata(stored.read())
        photo.file.delete(save=False)
