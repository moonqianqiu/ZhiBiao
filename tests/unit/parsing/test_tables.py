from app.parsing.tables import _keep

def test_keep_drops_gray_watermark_char():
    assert _keep({"text": "a", "non_stroking_color": (0.5, 0.5, 0.5)}) is False
    assert _keep({"text": "a", "non_stroking_color": (0.0, 0.0, 0.0)}) is True
    assert _keep({"text": "a", "non_stroking_color": None}) is True
    assert _keep({"x0": 1}) is True
