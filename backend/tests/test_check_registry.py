"""A4-10 check-skill registry: lookup, duplicate names, unknown names, decide() dispatch."""
import pytest

from app.rules.checks import CheckInput, UnknownCheck, get_check, register, registered, run_check
from app.rules.submittal_rules import OPERATOR_CHECK, decide
from app.rules.verdict import COMPLIES, MISSING, NEEDS_REVIEW


def test_every_module_registers_its_checks():
    assert set(registered()) >= {"numeric_min", "numeric_max", "numeric_equals", "range", "ip_rating", "standard",
                                 "equivalent", "basis"}


def test_every_operator_maps_to_a_registered_check():
    assert set(OPERATOR_CHECK.values()) <= set(registered())


def test_unknown_check_raises():
    with pytest.raises(UnknownCheck):
        get_check("no_such_check")


def test_duplicate_name_is_refused():
    with pytest.raises(ValueError):
        register("ip_rating")(lambda inp: None)


def test_registering_the_same_function_twice_is_harmless():
    fn = get_check("ip_rating")
    assert register("ip_rating")(fn) is fn


def test_run_check_and_decide_dispatch():
    assert run_check("numeric_min", CheckInput("15", "kV", "17.5", "kV")).verdict == COMPLIES
    assert decide("min", "15", "kV", None, None).verdict == MISSING
    assert decide("boolean", None, None, "included", None).verdict == COMPLIES
    assert decide("no_such_operator", "1", None, "1", None).verdict == NEEDS_REVIEW
