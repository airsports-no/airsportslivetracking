from __future__ import annotations

import random
import re
from typing import Any, Sequence

from display.models import Photo
from display.utilities.gate_definitions import DUMMY, SECRETPOINT, UNKNOWN_LEG
from display.utilities.task_types import stored_task_type


def get_observation_photo_names(navigation_task) -> set[str]:
    """Names of the observation photos (the route's observation_photo features), as opposed to the photos of the
    route's waypoints and decoys that are also kept in the Photo table."""
    editable_route = navigation_task.editable_route
    if editable_route is None:
        return set()
    return {
        point["properties"]["name"]
        for point in editable_route.get_observation_photos()
        if point.get("properties", {}).get("name")
    }


def _natural_key(name: str) -> list:
    """Sorts "Obs 2" before "Obs 10"."""
    return [int(part) if part.isdigit() else part.lower() for part in re.split(r"(\d+)", name or "")]


def ordered_observation_photos(contestant, photos: Sequence) -> list:
    """
    The contestant's observation photos in the order the flight order prints them and the app lists them: by name, or,
    when the task's flight order configuration says so, shuffled. The shuffle is seeded by the task, so every contestant
    of the task has the same order, and it is the same every time. The photos are numbered by their place in this list
    (never by name: "Obs 1" to "Obs 6" would give the order of the route away).
    """
    ordered = sorted(photos, key=lambda photo: _natural_key(photo.name))
    configuration = getattr(contestant.navigation_task, "flightorderconfiguration", None)
    if configuration is not None and configuration.randomize_observation_photos:
        random.Random(f"observation-photos-{contestant.navigation_task_id}").shuffle(ordered)
    return ordered


def get_unknown_leg_photo_names(navigation_task) -> set[str]:
    """Names of the unknown-leg waypoints of a 2.A5 task, whose photos the flight order prints for the crews to find."""
    editable_route = navigation_task.editable_route
    if not stored_task_type(navigation_task).has_unknown_legs or editable_route is None:
        return set()
    return {
        point["properties"]["name"]
        for point in editable_route.get_unknown_leg_waypoints()
        if point.get("properties", {}).get("name")
    }


# Route points the flight order has no picture of (as on its turning point pages): the hidden gates, including the
# generated points of a curved leg, the dummy points and the unknown-leg points, whose photos are their own
NOT_PHOTOGRAPHED_POINT_TYPES = {SECRETPOINT, DUMMY, UNKNOWN_LEG}


def get_navigation_task_photo_targets(navigation_task) -> list[dict[str, Any]]:
    """
    What the organisers can give a photo of: the route's waypoints that the flight order shows a picture of, the
    catalogue turnpoints, the unknown-leg waypoints of a 2.A5 task and the observation photo markers. Each target's
    picture is generated from satellite images until the organisers upload their own.
    """
    targets: list[dict[str, Any]] = []
    seen_names: set[str] = set()

    def add(name, latitude, longitude, target_kind):
        if not name or name in seen_names:
            return
        seen_names.add(name)
        targets.append({"name": name, "latitude": latitude, "longitude": longitude, "target_kind": target_kind})

    def add_features(features, target_kind, skip_point_types=frozenset()):
        for point in features:
            properties = point.get("properties", {})
            coordinates = point.get("geometry", {}).get("coordinates", [])
            if len(coordinates) != 2 or properties.get("pointType") in skip_point_types:
                continue
            lon, lat = coordinates
            add(properties.get("name"), lat, lon, target_kind)

    editable_route = navigation_task.editable_route
    if editable_route is not None:
        add_features(editable_route.get_ordered_track_waypoints(), "route_waypoint", NOT_PHOTOGRAPHED_POINT_TYPES)
    # Waypoints the route has without an editable-route feature (routes made before the route editor)
    for waypoint in navigation_task.route.waypoints:
        if getattr(waypoint, "type", None) not in NOT_PHOTOGRAPHED_POINT_TYPES:
            add(getattr(waypoint, "name", None), waypoint.latitude, waypoint.longitude, "route_waypoint")
    if editable_route is None:
        return targets
    add_features(editable_route.get_catalogue_turnpoints(), "catalogue_turnpoint")
    if stored_task_type(navigation_task).has_unknown_legs:
        add_features(editable_route.get_unknown_leg_waypoints(), "unknown_leg")
    add_features(editable_route.get_observation_photos(), "observation")
    return targets


def observation_photo_name_problems(editable_route) -> list[str]:
    """
    What is wrong with the names of the route's observation photos: a photo is its name (a route has one photo of a name,
    which the crew finds by its place in the flight order, and the answer key is by name), so two observation photos
    cannot have one name, and nor can one have the name of another point that has a photo. Nothing then silently
    becomes one photo with the position of only one of them.
    """
    problems = []
    names = [
        (point.get("properties") or {}).get("name")
        for point in editable_route.get_observation_photos()
        if (point.get("properties") or {}).get("name")
    ]
    for name in sorted({name for name in names if names.count(name) > 1}):
        problems.append(f'More than one observation photo is named "{name}". Give each its own name.')
    other_names = set()
    for features, skipped_types in (
        (editable_route.get_ordered_track_waypoints(), NOT_PHOTOGRAPHED_POINT_TYPES),
        (editable_route.get_catalogue_turnpoints(), frozenset()),
        (editable_route.get_unknown_leg_waypoints(), frozenset()),
    ):
        for point in features:
            properties = point.get("properties") or {}
            if properties.get("name") and properties.get("pointType") not in skipped_types:
                other_names.add(properties["name"])
    for name in sorted(set(names) & other_names):
        problems.append(f'An observation photo is named "{name}", like a point of the route. Give the photo another name.')
    return problems


def get_public_photo_names(navigation_task) -> set[str]:
    """
    Names of the photos everyone who may see the task may see: its photo targets, except the unknown-leg photos (they
    give the unknown legs away) and, when the task does not use observation registration, the observation photos (the
    answer key). Decoys are never among them, nor photos of points that are no longer photo targets (the hidden gates
    of older photo lists).
    """
    names = {target["name"] for target in get_navigation_task_photo_targets(navigation_task)}
    names -= get_unknown_leg_photo_names(navigation_task)
    if not navigation_task.allow_observation_registration:
        names -= get_observation_photo_names(navigation_task)
    return names


def photos_visible_to(user, photos) -> list[Photo]:
    """The photos the user may see: all of them on the tasks the user organises, the public ones on others"""
    visible: list[Photo] = []
    public_names_by_route: dict[int, set[str] | None] = {}
    for photo in photos:
        if photo.route_id not in public_names_by_route:
            navigation_task = getattr(photo.route, "navigationtask", None)
            # A route not yet in a task has nothing to give away
            organiser = navigation_task is None or (
                user is not None and user.is_authenticated and navigation_task.user_has_change_permissions(user)
            )
            public_names_by_route[photo.route_id] = None if organiser else get_public_photo_names(navigation_task)
        public_names = public_names_by_route[photo.route_id]
        if public_names is None or photo.name in public_names:
            visible.append(photo)
    return visible


# A photo that has moved less than this (about a metre) is the same place: the satellite picture covers hundreds of metres
PHOTO_MOVED_DEGREES = 1e-5


def sync_navigation_task_photo_targets(navigation_task) -> list[Photo]:
    """
    The route's photos as its photo targets are now: a photo for each target, at the target's position. A new photo gets its
    satellite picture; a photo that has moved gets a new one too (the old one shows the old place), unless the organiser
    uploaded a picture of their own.
    """
    targets = get_navigation_task_photo_targets(navigation_task)
    ordered_photos: list[Photo] = []

    for target in targets:
        photo, created = Photo.objects.get_or_create(
            route=navigation_task.route,
            name=target["name"],
            defaults={
                "latitude": target["latitude"],
                "longitude": target["longitude"],
            },
        )

        fields_to_update: list[str] = []
        moved = (
            abs(photo.latitude - target["latitude"]) > PHOTO_MOVED_DEGREES
            or abs(photo.longitude - target["longitude"]) > PHOTO_MOVED_DEGREES
        )
        if photo.latitude != target["latitude"]:
            photo.latitude = target["latitude"]
            fields_to_update.append("latitude")
        if photo.longitude != target["longitude"]:
            photo.longitude = target["longitude"]
            fields_to_update.append("longitude")
        if fields_to_update:
            photo._leg = None
            fields_to_update.append("_leg")
            photo.save(update_fields=fields_to_update)

        if created or not photo.file:
            photo.generate_image(force=created)
        elif moved and not photo.uploaded:
            _replace_satellite_picture(photo)

        ordered_photos.append(photo)

    return ordered_photos


def _replace_satellite_picture(photo: Photo) -> None:
    """
    Makes the satellite picture of a photo that has moved again. If that fails the old picture is removed: it shows the
    wrong place, which is worse than none, and with none the next request makes a new one.
    """
    old_name = photo.file.name
    if photo.generate_image(force=True):
        # Storage that does not overwrite gives the new picture a name of its own
        if photo.file.name != old_name:
            photo.file.storage.delete(old_name)
    else:
        photo.file.delete(save=True)


# What of a picture's own data is kept when it is written again: the colour profile, the resolution and which colour is
# transparent (a palette PNG's transparent pixels would turn opaque without it). Never EXIF (GPS), XMP or text chunks.
_KEPT_PICTURE_INFO = ("icc_profile", "dpi", "transparency")


class PictureNotReadable(ValueError):
    """An uploaded picture that cannot be decoded, so not cleaned of what it records either: it is not stored."""


def picture_without_metadata(uploaded):
    """
    An uploaded picture without what the camera recorded with it: a phone's picture has where it was taken in it, and
    the pictures are served as they are stored, to the crews too. Always written again (in its own format, turned upright
    first: the orientation is part of what is left out), so that no kind or spelling of metadata gets through. A picture
    that cannot be decoded raises PictureNotReadable: storing it as it is could keep its position.
    """
    from io import BytesIO

    from django.core.files.base import ContentFile
    from PIL import Image, ImageOps, JpegImagePlugin

    try:
        uploaded.seek(0)
        image = Image.open(uploaded)
        image.load()
        image_format = image.format
        if not image_format:
            raise PictureNotReadable("The picture's format is not known.")
        options = {}
        if image_format == "JPEG":
            options["quality"] = 95
            # The original's chroma subsampling, so that colours are not blurred more than they were
            sampling = JpegImagePlugin.get_sampling(image)
            if sampling != -1:
                options["subsampling"] = sampling
        upright = ImageOps.exif_transpose(image)
        if image_format == "JPEG" and upright.mode not in ("RGB", "L", "CMYK"):
            upright = upright.convert("RGB")
        # Some writers take comments, text chunks or XMP from what was read
        upright.info = {key: value for key, value in upright.info.items() if key in _KEPT_PICTURE_INFO}
        output = BytesIO()
        upright.save(output, format=image_format, **options)
    except PictureNotReadable:
        raise
    except Exception as error:
        raise PictureNotReadable("The picture could not be read. Upload a complete JPEG or PNG picture.") from error
    return ContentFile(output.getvalue(), name=uploaded.name)


def revert_photo_to_satellite(photo: Photo) -> Photo:
    if photo.file:
        photo.file.delete(save=False)
        photo.file = None
    photo.uploaded = False
    photo.save(update_fields=["file", "uploaded"])
    photo.generate_image(force=True)
    photo.refresh_from_db()
    return photo


def get_decoy_collision_names(navigation_task) -> set[str]:
    """Names a decoy photo must not reuse: the real photo targets, which include the unknown-leg waypoints."""
    return {target["name"] for target in get_navigation_task_photo_targets(navigation_task)}


def create_decoy_photo(
    navigation_task, *, name: str, latitude: float, longitude: float, decoy_course: float | None = None
) -> Photo:
    """Register an organizer-authored decoy/false photo for 2.A5 unknown legs.

    Decoy photos are not tied to any real route feature - they exist purely
    to add difficulty by mixing false leads in among the genuine unknown-leg
    photos shown in the flight order. The name must not collide with a real
    feature name, since that would make the decoy indistinguishable from a
    genuine target to the rest of the photo-management pipeline.
    """
    name = (name or "").strip()
    if not name:
        raise ValueError("Decoy photo requires a name.")
    if name in get_decoy_collision_names(navigation_task):
        raise ValueError(
            f"'{name}' is already used by a real route feature. Choose a different name for the decoy photo."
        )
    if Photo.objects.filter(route=navigation_task.route, name=name).exists():
        raise ValueError(f"A photo named '{name}' already exists for this task.")

    photo = Photo.objects.create(
        route=navigation_task.route,
        name=name,
        latitude=latitude,
        longitude=longitude,
        is_decoy=True,
        decoy_course=decoy_course,
    )
    photo.generate_image(force=True)
    photo.refresh_from_db()
    return photo


def delete_decoy_photo(photo: Photo) -> None:
    if not photo.is_decoy:
        raise ValueError("Only decoy photos can be deleted through this action.")
    if photo.file:
        photo.file.delete(save=False)
    photo.delete()
