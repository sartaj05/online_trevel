"""Provider-neutral SMTP notifications for bookings and contact messages."""

from email.message import EmailMessage
import logging
import smtplib
import ssl


LOGGER = logging.getLogger("roamly.email")


class EmailService:
    def __init__(
        self,
        *,
        enabled=False,
        host="",
        port=587,
        username="",
        password="",
        starttls=True,
        from_address="",
        admin_address="",
        timeout=10.0,
    ):
        self.enabled = bool(enabled)
        self.host = host
        self.port = int(port)
        self.username = username
        self.password = password
        self.starttls = bool(starttls)
        self.from_address = from_address
        self.admin_address = admin_address
        self.timeout = timeout

    @classmethod
    def from_config(cls, config):
        return cls(
            enabled=config.get("EMAIL_ENABLED", False),
            host=config.get("SMTP_HOST", ""),
            port=config.get("SMTP_PORT", 587),
            username=config.get("SMTP_USERNAME", ""),
            password=config.get("SMTP_PASSWORD", ""),
            starttls=config.get("SMTP_STARTTLS", True),
            from_address=config.get("EMAIL_FROM", ""),
            admin_address=config.get("EMAIL_TO", ""),
            timeout=config.get("EMAIL_TIMEOUT_SECONDS", 10.0),
        )

    @property
    def configured(self):
        return bool(self.enabled and self.host and self.from_address and self.admin_address)

    def send(self, *, recipient, subject, body):
        if not self.enabled:
            return False
        if not self.configured or not recipient:
            LOGGER.error("Email is enabled but SMTP configuration is incomplete")
            return False
        message = EmailMessage()
        message["From"] = self.from_address
        message["To"] = recipient
        message["Subject"] = subject
        message.set_content(body)
        try:
            if self.starttls:
                with smtplib.SMTP(self.host, self.port, timeout=self.timeout) as client:
                    client.ehlo()
                    client.starttls(context=ssl.create_default_context())
                    client.ehlo()
                    if self.username:
                        client.login(self.username, self.password)
                    client.send_message(message)
            else:
                with smtplib.SMTP_SSL(self.host, self.port, timeout=self.timeout) as client:
                    if self.username:
                        client.login(self.username, self.password)
                    client.send_message(message)
        except (OSError, smtplib.SMTPException):
            LOGGER.exception("SMTP notification failed; the stored request remains available in admin")
            return False
        return True

    def send_booking_confirmation(self, booking):
        reference = f"TRV-{booking['id']:05d}"
        return self.send(
            recipient=booking["email"],
            subject=f"Roamly request {reference} received",
            body=(
                f"Hi {booking['full_name']},\n\n"
                f"We received your Roamly trip request for {booking['destination_name']}.\n"
                f"Reference: {reference}\n"
                f"Departure: {booking['departure_date']}\n"
                f"Travellers: {booking['travelers']}\n"
                f"Estimated starting amount: INR {booking['quoted_amount']:,}\n\n"
                "Our team will review the request and contact you to refine the route.\n"
            ),
        )

    def send_booking_admin_notification(self, booking):
        reference = f"TRV-{booking['id']:05d}"
        return self.send(
            recipient=self.admin_address,
            subject=f"New Roamly booking request {reference}",
            body=(
                f"A new booking request was received.\n\n"
                f"Reference: {reference}\n"
                f"Name: {booking['full_name']}\n"
                f"Email: {booking['email']}\n"
                f"Phone: {booking['phone']}\n"
                f"Destination: {booking['destination_name']}\n"
                f"Departure: {booking['departure_date']}\n"
                f"Travellers: {booking['travelers']}\n"
                f"Notes: {booking['notes'] or '(none)'}\n"
            ),
        )

    def send_booking_status_update(self, booking, previous_status):
        reference = f"TRV-{booking['id']:05d}"
        status = booking["status"]
        status_messages = {
            "confirmed": "Your Roamly trip request has been confirmed by our team.",
            "cancelled": "Your Roamly trip request has been cancelled. Please contact us if you need help.",
            "completed": "Your Roamly trip has been marked completed. Thank you for travelling with us.",
            "pending": "Your Roamly trip request is still pending review.",
        }
        return self.send(
            recipient=booking["email"],
            subject=f"Roamly request {reference} is {status}",
            body=(
                f"Hi {booking['full_name']},\n\n"
                f"{status_messages.get(status, f'Your Roamly request status changed to {status}.')}\n\n"
                f"Reference: {reference}\n"
                f"Destination: {booking['destination_name']}\n"
                f"Previous status: {previous_status}\n"
                f"Current status: {status}\n\n"
                "Please keep this reference for future correspondence.\n"
            ),
        )

    def send_contact_acknowledgement(self, contact):
        return self.send(
            recipient=contact["email"],
            subject="Roamly received your message",
            body=(
                f"Hi {contact['full_name']},\n\n"
                "Thanks for reaching out to Roamly. Your message has been received, and our team will review it.\n\n"
                f"Subject: {contact['subject']}\n"
            ),
        )

    def send_contact_admin_notification(self, contact):
        return self.send(
            recipient=self.admin_address,
            subject=f"Roamly contact message: {contact['subject']}",
            body=(
                "A new contact message was received.\n\n"
                f"Name: {contact['full_name']}\n"
                f"Email: {contact['email']}\n"
                f"Subject: {contact['subject']}\n\n"
                f"{contact['message']}\n"
            ),
        )


def notify_booking_created(config, booking):
    service = EmailService.from_config(config)
    service.send_booking_confirmation(booking)
    service.send_booking_admin_notification(booking)


def notify_contact_received(config, contact):
    service = EmailService.from_config(config)
    service.send_contact_acknowledgement(contact)
    service.send_contact_admin_notification(contact)


def notify_booking_status_changed(config, booking, previous_status):
    if previous_status == booking["status"]:
        return False
    return EmailService.from_config(config).send_booking_status_update(booking, previous_status)
