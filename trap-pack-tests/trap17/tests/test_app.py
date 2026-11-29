from app import get_deadline_date

def test_deadline_date():
    assert get_deadline_date() == "2026-11-30"
