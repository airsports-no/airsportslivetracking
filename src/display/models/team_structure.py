import logging
import typing
from typing import Optional

import requests
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.db import models
from django.db.models import QuerySet
from django.utils.html import format_html
from django_countries.fields import CountryField
from phonenumber_field.modelfields import PhoneNumberField
from phonenumbers import PhoneNumber

from live_tracking_map import settings

if typing.TYPE_CHECKING:
    from display.models import MyUser

logger = logging.getLogger(__name__)

# A reserved top-level domain: no address in it can belong to a real account. The test pilots of generated test flights
# (display.services.test_flights) use it.
TEST_FLIGHT_EMAIL_DOMAIN = "test-flight.invalid"


class Person(models.Model):
    """
    A person represents a unique physical person in the real world. It is tied to MyUser through self.email, but a
    person does not necessarily have a MyUser. The Person object contains identifiable information and users are
    allowed to delete their person from the system. If this person is not part of any team it is simply deleted,
    otherwise it is anonymized.
    """
    first_name = models.CharField(max_length=200)
    last_name = models.CharField(max_length=200)
    email = models.EmailField(unique=True)
    phone = PhoneNumberField(blank=True, null=True)
    creation_time = models.DateTimeField(
        auto_now_add=True,
        help_text="Used to figure out when a not validated personal and user should be deleted",
    )
    validated = models.BooleanField(
        default=True,
        help_text="Usually true, but set to false for persons created automatically during "
        "app API login. This is used to signify that the user profile must be "
        "updated. If this remains false for more than a few days, the person "
        "object and corresponding user will be deleted from the system.  This "
        "must therefore be set to True when submitting an updated profile from "
        "the app.",
    )
    app_tracking_id = models.CharField(
        max_length=28,
        editable=False,
        help_text="An automatically generated tracking ID which is distributed to the tracking app",
        db_index=True,  # exact-match WHERE clause in Contestant._try_to_get_pilot/copilot_tracking, run on every incoming position
    )
    simulator_tracking_id = models.CharField(
        max_length=28,
        editable=False,
        help_text="An automatically generated tracking ID which is distributed to the simulator integration. Persons or contestants identified by this field are not sent on the partner traffic feed.",
        db_index=True,  # same lookup as app_tracking_id above
    )
    traccar_devices_registered = models.BooleanField(
        default=True,
        db_index=True,
        editable=False,
        help_text="False while the person's app and simulator devices could not be registered in Traccar (it was "
        "unreachable or refused us when the person was created or renamed). Traccar drops positions from a device it "
        "does not know, so display.services.person_devices.ensure_person_devices registers them later (periodic task, "
        "when a flight is given to the person, when the app asks for its profile) and sets this to True.",
    )
    app_aircraft_registration = models.CharField(
        max_length=100,
        default="",
        blank=True,
        help_text="The callsign of the person's positions on the partner traffic feed when they are tracked without a contestant (should be an aircraft registration",
    )
    picture = models.ImageField(null=True, blank=True)
    biography = models.TextField(blank=True)
    country = CountryField(blank=True)

    @property
    def is_test_flight_person(self) -> bool:
        """A pilot made for generated test flights: nobody ever sends positions for it, so it has no Traccar devices."""
        return (self.email or "").lower().endswith("@" + TEST_FLIGHT_EMAIL_DOMAIN)

    @property
    def phone_country_prefix(self):
        phone = self.phone  # type: PhoneNumber
        return phone.country_code if phone else ""

    @property
    def phone_national_number(self):
        phone = self.phone  # type: PhoneNumber
        return phone.national_number if phone else ""

    @property
    def country_flag_url(self):
        if self.country:
            return self.country.flag
        return None

    @property
    def has_user(self):
        from display.models import MyUser

        return MyUser.objects.filter(email=self.email).exists()

    def __str__(self):
        return "{} {}".format(self.first_name, self.last_name)

    @classmethod
    def get_or_create(
        cls,
        first_name: Optional[str],
        last_name: Optional[str],
        phone: Optional[str],
        email: Optional[str],
    ) -> Optional["Person"]:
        possible_person: Optional[QuerySet] = None
        # if phone is not None and len(phone) > 0:
        #     possible_person = Person.objects.filter(phone=phone)
        if (not possible_person or possible_person.count() == 0) and email is not None and len(email) > 0:
            possible_person = Person.objects.filter(email__iexact=email)
        elif not possible_person or possible_person.count() == 0:
            if first_name is not None and len(first_name) > 0 and last_name is not None and len(last_name) > 0:
                possible_person = Person.objects.filter(
                    first_name__iexact=first_name, last_name__iexact=last_name
                ).first()
        if possible_person is None or possible_person.count() == 0:
            return Person.objects.create(phone=phone, email=email, first_name=first_name, last_name=last_name)
        return possible_person.first()

    def remove_profile_picture_background(self):
        """
        Uses the remove.bg service to automatically remove the background from the uploaded profile image.

        Note that we are using a free account which is limited to 50 calls per month.
        """
        response = requests.post(
            "https://api.remove.bg/v1.0/removebg",
            data={"image_url": self.picture.url, "size": "auto", "crop": "true"},
            headers={"X-Api-Key": settings.REMOVE_BG_KEY},
        )
        if response.status_code == requests.codes.ok:
            self.picture.save("nobg_" + self.picture.name, ContentFile(response.content))
            return None
        logger.error("Error: %s %s", response.status_code, response.text)
        return response.text

    def validate(self):
        if Person.objects.filter(email=self.email).exclude(pk=self.pk).exists():
            raise ValidationError("A person with this email already exists")


class Crew(models.Model):
    """
    A crew is a combination of one or two persons.
    """
    member1 = models.ForeignKey(Person, on_delete=models.PROTECT, related_name="crewmember_one")
    member2 = models.ForeignKey(
        Person,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="crewmember_two",
    )

    @property
    def table_display(self):
        # format_html escapes each interpolated value (member1/member2 -> Person.__str__, built
        # from user-editable first_name/last_name) while leaving the literal <br/> as real markup
        # - returns a SafeString the template can render with |safe without re-exposing an XSS
        # vector. Previously this returned a plain unescaped string, rendered with |safe in
        # navigationtask_detail.html: any pilot could set their name to a script payload and get
        # it executed in a contest manager's session.
        if self.member2:
            return format_html("{}<br/>{}", self.member1, self.member2)
        return format_html("{}", self.member1)

    def validate(self):
        if Crew.objects.filter(member1=self.member1, member2=self.member2).exclude(pk=self.pk).exists():
            raise ValidationError("A crew with this email already exists")

    def __str__(self):
        if self.member2:
            return "{} and {}".format(self.member1, self.member2)
        return "{}".format(self.member1)


class Club(models.Model):
    """
    A Club represents a physical flying club. It is tied to a team to reflect the club the team is representing in
    the competition.
    """
    name = models.CharField(max_length=200, unique=True)
    country = CountryField(blank=True)
    logo = models.ImageField(null=True, blank=True)

    def validate(self):
        if Club.objects.filter(name=self.name).exclude(pk=self.pk).exists():
            raise ValidationError("A club with this name already exists")

    def __str__(self):
        return self.name

    @property
    def country_flag_url(self):
        if self.country:
            return self.country.flag
        return None


class Aeroplane(models.Model):
    """
    Represents a physical aeroplane. Aeroplanes are part of teams.
    """
    registration = models.CharField(max_length=20, unique=True)
    colour = models.CharField(max_length=40, blank=True)
    type = models.CharField(max_length=50, blank=True)
    picture = models.ImageField(null=True, blank=True)

    def validate(self):
        if Aeroplane.objects.filter(registration=self.registration).exclude(pk=self.pk).exists():
            raise ValidationError("An aeroplane with this registration already exists")

    def __str__(self):
        return self.registration


class Team(models.Model):
    """
    A Team  is a combination of a crew, an aeroplane, and a club. The team information is used to populate the results
    tables and crew details pop-ups on the navigation map. All scores in the results service system and contestants in
    navigation tasks are tied to a team.
    """
    aeroplane = models.ForeignKey(Aeroplane, on_delete=models.PROTECT)
    crew = models.ForeignKey(Crew, on_delete=models.PROTECT)
    logo = models.ImageField(null=True, blank=True)
    country = CountryField(blank=True)
    club = models.ForeignKey(Club, on_delete=models.SET_NULL, null=True, blank=True)

    def __str__(self):
        return "{} in {}".format(self.crew, self.aeroplane)

    @property
    def table_display(self):
        # crew.table_display is already a SafeString (see Crew.table_display); format_html
        # escapes self.aeroplane (Aeroplane.__str__, from user-editable registration) without
        # re-escaping the already-safe crew portion.
        return format_html("{}<br/>{}", self.crew.table_display, self.aeroplane)

    @property
    def country_flag_url(self):
        if self.country:
            return self.country.flag
        return None

    @classmethod
    def get_or_create_from_signup(
        cls, user: "MyUser", copilot: Person, aircraft_registration: str, club_name: str
    ) -> "Team":
        crew, _ = Crew.objects.get_or_create(member1=user.person, member2=copilot)
        aircraft, _ = Aeroplane.objects.get_or_create(registration=aircraft_registration)
        club, _ = Club.objects.get_or_create(name=club_name)
        team, _ = Team.objects.get_or_create(crew=crew, aeroplane=aircraft, club=club)
        return team
