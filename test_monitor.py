from monitor import Availability, classify_availability


def test_open_booking_text():
    assert classify_availability("Bengaluru Jatre Book Now") is Availability.OPEN


def test_sold_out_wins_over_generic_page_text():
    assert classify_availability("Event details. Sold Out") is Availability.SOLD_OUT


def test_unavailable_is_conservative_for_unknown_page():
    assert classify_availability("Please wait while we load this event") is Availability.UNAVAILABLE


def test_access_restriction_is_not_open():
    assert classify_availability("Access denied - CAPTCHA required", booking_control_seen=True) is Availability.UNAVAILABLE
