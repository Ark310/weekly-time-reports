"""Send the weekly report through the user's own Outlook profile.

Chosen over SMTP after measuring what this machine actually offers: Outlook
desktop 16.0 is installed with `user@contoso.example` already the default
account, `win32com` is available, and `smtp.office365.com` advertises only
`LOGIN XOAUTH2` — basic `LOGIN` is normally disabled on M365 tenants and
`XOAUTH2` needs an app registration with IT approval.

Driving Outlook means the mail is sent **as the user, by the client they are
already signed into**: no password is stored anywhere, nothing needs approving,
and the sent item lands in their own Sent Items where they can see it.

The cost, stated plainly because it shapes the scheduler: Outlook COM needs an
interactive session. A scheduled task set to run while logged out cannot send.

`dispatcher` is the seam. Tests inject a fake; **no test constructs a real Outlook
object or sends anything.** The default dispatcher is the only code that touches
COM, and it is never reached from the suite.
"""
from __future__ import annotations

import shutil
import tempfile
from collections.abc import Callable, Iterable, Mapping, Sequence
from pathlib import Path

# Outlook's numeric mail item type. 0 == olMailItem.
_OL_MAIL_ITEM = 0

# Outlook's Attachments.Add refuses a path beyond roughly 256 characters, and
# reports it as **"Path does not exist. Verify the path is correct."** -- about the
# most misleading message available, because the file is right there. Measured on
# this machine with one file reachable by two paths: 272 characters failed, 52
# succeeded.
#
# A real weekly output path is ~165 characters
# ("…/Documents/Weekly Time Reports/August 2026/August 3 - 8/Contoso Time Ledger
# 08-03 to 08-08.xlsx"), so this is not hypothetical headroom -- one more nested
# folder in `output_root`, or a longer month-and-week name, eats into 90 characters.
# The weekly send is unattended, so the failure would surface as a cryptic COM
# error once a week with nobody watching.
ATTACHMENT_PATH_LIMIT = 240


class OutlookUnavailable(Exception):
    """Outlook could not be driven — not installed, or COM refused."""


def _com_dispatcher(message: Mapping[str, object]) -> None:
    """Create a real Outlook mail item and send it. The only COM code here.

    Kept deliberately small: everything worth testing lives in `send_report`,
    which validates and assembles, so this function has no logic to get wrong.
    """
    try:
        import win32com.client                       # noqa: PLC0415 - optional dep
    except ImportError as exc:                        # pragma: no cover - env-specific
        raise OutlookUnavailable(
            "pywin32 is not available, so Outlook cannot be driven. Install "
            "pywin32 or send the report manually.") from exc

    try:
        outlook = win32com.client.Dispatch("Outlook.Application")
        item = outlook.CreateItem(_OL_MAIL_ITEM)
    except Exception as exc:                          # pragma: no cover - env-specific
        raise OutlookUnavailable(
            f"Outlook could not be started ({type(exc).__name__}). It must be "
            f"installed and this Windows session must be logged on — a scheduled "
            f"task running while logged out cannot drive Outlook.") from exc

    item.To = message["To"]
    item.Subject = message["Subject"]
    item.Body = message["Body"]
    sender = message.get("SentOnBehalfOfName")
    if sender:
        item.SentOnBehalfOfName = sender
    for attachment in message["attachments"]:
        item.Attachments.Add(str(attachment))
    item.Send()


def send_report(
    *,
    to: Sequence[str],
    subject: str,
    body: str,
    attachments: Iterable[str | Path] = (),
    sender: str | None = None,
    dispatcher: Callable[[Mapping[str, object]], None] | None = None,
) -> Mapping[str, object]:
    """Send one report email. Returns the message that was dispatched.

    Validates before dispatching, because every failure mode here is worse after
    the fact than before:

    * No recipients — refuses. Silently sending to nobody would look like success
      and the report would simply never arrive.
    * A missing attachment — refuses. Mailing a manager an email that says the
      report is attached, with nothing attached, is worse than not mailing.
    * An empty subject — refuses. A blank-subject mail from an automated sender is
      the shape of spam and gets filtered.
    """
    recipients = [str(address).strip() for address in to if str(address).strip()]
    if not recipients:
        raise ValueError(
            "no recipient addresses: refusing to send. Add at least one "
            "recipient in the email settings.")
    if not subject.strip():
        raise ValueError("refusing to send with an empty subject line.")

    resolved: list[str] = []
    staging: str | None = None
    for attachment in attachments:
        path = Path(attachment)
        if not path.is_file():
            raise FileNotFoundError(
                f"{path} is missing, so it cannot be attached. Refusing to send "
                f"an email that claims to carry a report it does not.")
        full = path.resolve()
        if len(str(full)) > ATTACHMENT_PATH_LIMIT:
            # Copied rather than renamed: the original is the user's report and
            # stays where they expect it. The basename is preserved because that
            # is the filename the recipient sees.
            if staging is None:
                staging = tempfile.mkdtemp(prefix="wtrmail")
            short = Path(staging) / full.name
            shutil.copy2(full, short)
            full = short
        resolved.append(str(full))

    message: dict[str, object] = {
        "To": "; ".join(recipients),
        "Subject": subject,
        "Body": body,
        "attachments": tuple(resolved),
    }
    if sender:
        message["SentOnBehalfOfName"] = sender

    try:
        (dispatcher or _com_dispatcher)(message)
    finally:
        if staging is not None:
            # Outlook copies an attachment into the message when it is added, so
            # the staged file is no longer needed once dispatch returns -- and it
            # must not be left behind either way, including when the send fails.
            shutil.rmtree(staging, ignore_errors=True)
    return message


def default_subject(week: str, version: str) -> str:
    return f"Contoso Weekly Time Ledger — {week}"


def default_body(*, week: str, members: int, billable: float, nonbillable: float,
                 deviations: int) -> str:
    """A plain-text summary so the mail is readable without opening attachments.

    The deviation count is included deliberately: a reader who sees "22 items
    flagged" knows to open the workbook rather than assuming the numbers are
    clean. Never include a credential — this text is stored in Sent Items.
    """
    total = billable + nonbillable
    share = (100.0 * billable / total) if total else 0.0
    return (
        f"Weekly time ledger for {week}.\n\n"
        f"  Members reported : {members}\n"
        f"  Total hours      : {total:,.2f}\n"
        f"  Billable         : {billable:,.2f} ({share:.1f}%)\n"
        f"  Non-billable     : {nonbillable:,.2f} ({100 - share:.1f}%)\n"
        f"  Items flagged    : {deviations}\n\n"
        f"The Excel workbook and a PDF of the same week are attached. Flagged "
        f"items are listed on the workbook's Validation sheet and on the last "
        f"page of the PDF.\n"
    )
