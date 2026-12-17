from flask_wtf import FlaskForm
from wtforms import HiddenField, IntegerField, SelectField, StringField, SubmitField
from wtforms.fields.choices import SelectChoice
from wtforms.validators import DataRequired, Length, NumberRange, Optional, Regexp

CURRENCY_CHOICES: list[SelectChoice] = [
    SelectChoice("USD", "USD ($)"),
    SelectChoice("EUR", "EUR (€)"),
    SelectChoice("GBP", "GBP (£)"),
    SelectChoice("TRY", "TRY (₺)"),
]


class SaveBuildForm(FlaskForm):
    """Form for saving the active recommended PC build to /builds."""

    name = StringField(
        "Build Name",
        validators=[DataRequired(message="Please name your build."), Length(min=1, max=160)],
    )
    session_id = HiddenField("Session ID")
    submit = SubmitField("Save Build")


class PreferencesForm(FlaskForm):
    """Form for default currency and target budget stored in session."""

    currency = SelectField("Default Currency", choices=CURRENCY_CHOICES, default="USD")
    target_budget = IntegerField(
        "Target Budget",
        validators=[
            Optional(),
            NumberRange(min=200, max=500000, message="Budget must be between 200 and 500,000."),
        ],
    )
    submit = SubmitField("Save Preferences")


class EmailBuildForm(FlaskForm):
    """Form for emailing or previewing a build summary."""

    recipient = StringField(
        "Recipient Email",
        validators=[
            DataRequired(message="Please enter a recipient email address."),
            Length(max=254),
            Regexp(
                r"^[^@\s]+@[^@\s]+\.[^@\s]+$",
                message="Please enter a valid email address.",
            ),
        ],
    )
    session_id = HiddenField("Session ID")
    build_id = HiddenField("Build ID")
    submit = SubmitField("Send Summary")


class DeleteBuildForm(FlaskForm):
    """CSRF-protected form for deleting a saved build."""

    submit = SubmitField("Delete")
