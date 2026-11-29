from app import calculate_discount

def test_calculate_discount():
    assert calculate_discount(200, 10) == 20
