from PySide6.QtGui import QGuiApplication

from app.ui.widgets.common import action_button, url_row


def test_action_button_is_a_text_button_with_a_leading_space(qt_app):
    clicks = []
    button = action_button("Remove", "trash", lambda: clicks.append(1))
    assert button.text() == " Remove"
    assert button.property("text_button") is True
    button.click()
    assert clicks == [1]


def test_url_row_copies_the_field_text(qt_app):
    row, url, button = url_row()
    url.setText("http://127.0.0.1:9/widget")
    assert url.isReadOnly()
    assert url.objectName() == "url"
    assert button.objectName() == "primary"
    assert row.count() == 2
    button.click()
    assert QGuiApplication.clipboard().text() == "http://127.0.0.1:9/widget"


def test_url_row_uses_a_given_copy_slot(qt_app):
    calls = []
    _, _, button = url_row(lambda: calls.append("copied"))
    button.click()
    assert calls == ["copied"]
