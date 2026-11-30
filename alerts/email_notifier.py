"""Real SMTP email notifications (I/O Management OS concept).

Uses smtplib over SSL. Gmail requires an *App Password* (not the normal
account password) - see README section 6 for the exact setup steps.
Credentials are read from environment variables so they never have to be
hard-coded into the source code.
"""

import logging
import smtplib
from email.message import EmailMessage


class EmailNotifier:
    """Sends alert emails through a real SMTP server."""

    def __init__(self, config):
        self.config = config
        self.logger = logging.getLogger("EmailNotifier")

    @property
    def active(self) -> bool:
        """True when email alerts are enabled AND all credentials are set."""
        return self.config.email_enabled and self.config.email_configured

    def send_alert(self, subject: str, body: str):
        return self._send(subject, body)

    def send_test(self):
        """Used by the 'Test Email' button on the dashboard."""
        return self._send(
            "Test notification",
            "This is a test email from the Multithreaded System Health "
            "Monitoring and Process Management System.\n\nIf you can read "
            "this, email alerts are working correctly.")

    # ------------------------------------------------------------------ #
    def _send(self, subject: str, body: str):
        cfg = self.config
        if not self.active:
            return False, "Email is disabled or SMTP credentials are missing"
        try:
            msg = EmailMessage()
            msg["Subject"] = f"{cfg.email_subject_prefix} {subject}"
            msg["From"] = cfg.smtp_email
            msg["To"] = cfg.alert_recipient
            msg.set_content(body)

            with smtplib.SMTP_SSL(cfg.smtp_host, cfg.smtp_port,
                                  timeout=20) as server:
                server.login(cfg.smtp_email, cfg.smtp_app_password)
                server.send_message(msg)

            self.logger.info("email sent to %s", cfg.alert_recipient)
            return True, "sent"
        except Exception as exc:  # network errors, auth errors, ...
            self.logger.error("email failed: %s", exc)
            return False, str(exc)
