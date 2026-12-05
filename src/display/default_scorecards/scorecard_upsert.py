import logging

from django.db import IntegrityError, transaction

from display.models import Scorecard

logger = logging.getLogger(__name__)

# What a scorecard has as its key when none was ever set (the model default, or empty).
UNSET_SHORTCUT_NAMES = ("", Scorecard._meta.get_field("shortcut_name").default)
NAME_MAX_LENGTH = Scorecard._meta.get_field("name").max_length


def upsert_default_scorecard(name: str, defaults: dict, old_names: tuple[str, ...] = ()):
    """
    Create or update a default scorecard, found by its key (defaults["shortcut_name"]) and not by its display name, so
    that a renamed default is updated instead of duplicated. It never raises over a name: the display name is only set
    when it is free; when another scorecard has it, the default keeps the name it has (or gets a distinct one when new)
    and a warning names both rows, so a refresh at deployment always completes. Returns (scorecard, created).

    old_names are display names the default had earlier. Only when no scorecard has the key yet, an original with one of
    them and no key of its own is adopted (it gets the key and, when free, the new name) instead of a second default
    being created beside it, as the earlier rename-by-name steps of the builders did. If adopting fails, a warning is
    logged and the default is created as usual.
    """
    shortcut_name = defaults["shortcut_name"]
    card = _find_by_key(shortcut_name)
    if card is None and old_names:
        candidate = _find_adoption_candidate(old_names)
        if candidate is not None:
            try:
                with transaction.atomic():
                    # Locked and checked again, so a change made since the lookup is not overwritten by a stale copy
                    locked = (
                        Scorecard.objects.select_for_update()
                        .filter(pk=candidate.pk, original=True, shortcut_name__in=UNSET_SHORTCUT_NAMES)
                        .first()
                    )
                    if locked is not None:
                        return _update(locked, name, defaults), False
            except IntegrityError:
                logger.warning(
                    "Scorecard %s (%r) could not be adopted as the default %r (key %r)",
                    candidate.pk,
                    candidate.name,
                    name,
                    shortcut_name,
                )
    if card is not None:
        return _update(card, name, defaults), False
    chosen = name
    suffix = 0
    while True:
        while Scorecard.objects.filter(name=chosen).exists():
            suffix += 1
            chosen = f"{name} (default{'' if suffix == 1 else f' {suffix}'})"
        try:
            # Its own savepoint: a conflict must not break an enclosing transaction
            with transaction.atomic():
                created = Scorecard.objects.create(name=chosen, **defaults)
        except IntegrityError:
            # Either a refresh running at the same time created the default (the key is taken now), or the name was
            # taken since it was checked: update the one that exists, or try the next name.
            card = _find_by_key(shortcut_name)
            if card is not None:
                return _update(card, name, defaults), False
            suffix += 1
            chosen = f"{name} (default{'' if suffix == 1 else f' {suffix}'})"
            if suffix > 50:
                raise
            continue
        if chosen != name:
            logger.warning(
                "Default scorecard %r (key %r) is created as %r because another scorecard already has the name",
                name,
                shortcut_name,
                chosen,
            )
        return created, True


def _find_by_key(shortcut_name: str):
    return Scorecard.objects.filter(shortcut_name=shortcut_name).first()


def _find_adoption_candidate(old_names: tuple[str, ...]):
    return (
        Scorecard.objects.filter(original=True, name__in=old_names, shortcut_name__in=UNSET_SHORTCUT_NAMES)
        .order_by("pk")
        .first()
    )


def _update(card: Scorecard, name: str, defaults: dict) -> Scorecard:
    shortcut_name = defaults["shortcut_name"]
    for key, value in defaults.items():
        setattr(card, key, value)
    if card.name != name:
        other = Scorecard.objects.filter(name=name).exclude(pk=card.pk).first()
        if other is None:
            card.name = name
        else:
            logger.warning(
                "Default scorecard %r (key %r) keeps the name %r: scorecard %s already has the name %r",
                name,
                shortcut_name,
                card.name,
                other.pk,
                name,
            )
    card.save()
    return card


def rename_copies(old_name: str, new_name: str) -> None:
    """
    The per-task copies ("<name>_<postfix>") that still carry exactly the old default name get the new one; customised
    names are left alone. A rename whose result is taken already, or would not fit the name column, is skipped with a
    warning.
    """
    for card in Scorecard.objects.filter(original=False, name__startswith=old_name + "_"):
        renamed = new_name + card.name[len(old_name) :]
        if len(renamed) > NAME_MAX_LENGTH:
            logger.warning("Scorecard %s keeps its name: %r would be longer than %s characters", card.pk, renamed, NAME_MAX_LENGTH)
        elif Scorecard.objects.filter(name=renamed).exists():
            logger.warning("Scorecard %s keeps its name: %r is taken", card.pk, renamed)
        else:
            Scorecard.objects.filter(pk=card.pk).update(name=renamed)
