"""Contact exports for one recruitment cycle, grouped by subdomain."""

import csv
import io
import re
from typing import Literal

from app.admin.applications import matching_applications, unique_applications
from app.admin.errors import AdminConflict, AdminInvalidInput
from app.admin.rounds import get_round
from app.config import Settings
from app.db.models import ApplicationStatus, ResultStatus, RoundStatus, User
from app.db.repository import (
    ApplicationsRepository, DomainsRepository, ResultsRepository,
    RoundsRepository, UsersRepository,
)

Selection = Literal["accepted", "qualified"]
# One contact per student per track. A student can have multiple selected tracks.
Track = tuple[str, str, str]  # domain, subdomain, user ID


def selected_contacts(
    settings: Settings,
    selection: Selection,
    round_number: int | None,
    domain: str | None,
    subdomain: str | None,
    applications: ApplicationsRepository,
    results: ResultsRepository,
    rounds: RoundsRepository,
    users: UsersRepository,
) -> tuple[set[Track], dict[str, User]]:
    cycle = settings.current_cycle
    if selection == "accepted":
        if round_number is not None:
            raise AdminInvalidInput("Final acceptance does not take a round.")
        records = matching_applications(cycle, applications, domain, subdomain, ApplicationStatus.ACCEPTED)
    else:
        if round_number is None:
            raise AdminInvalidInput("Choose a round to export qualified students.")
        record = get_round(cycle, round_number, rounds)
        if record.status is not RoundStatus.CLOSED or round_number not in settings.published_round_list:
            raise AdminConflict("round_not_published")
        if record.grading_in_progress or record.cutoff_in_progress:
            raise AdminInvalidInput("Wait for grading and cutoff updates to finish before exporting.")
        qualified = {
            result.application_id
            for result in results.get_latest_results_for_round(cycle, round_number)
            if result.status == ResultStatus.QUALIFIED
        }
        # Verify ownership across the entire cycle before narrowing to a track.
        by_id = unique_applications(applications.get_applications_by_cycle(cycle), qualified)
        records = [app for app in by_id.values()
                   if (not domain or app.domain_code == domain)
                   and (not subdomain or app.subdomain_code == subdomain)]

    tracks = {(a.domain_code, a.subdomain_code, a.user_id) for a in records}
    profiles = users.get_users_by_ids({uid for _, _, uid in tracks})
    return tracks, profiles


def _cell(value: str) -> str:
    # Ordinary CSV quoting alone does not prevent spreadsheet formulas.
    if value.lstrip().startswith(("=", "+", "-", "@")) or value.startswith(("\t", "\r", "\n")):
        return "'" + value
    return value


def contacts_csv(tracks: set[Track], profiles: dict[str, User], domains: DomainsRepository) -> bytes:
    catalog, subdomains = domains.get_catalog()
    parents = {d.code: d.name for d in catalog}
    children = {(s.domain_code, s.code): s.name for s in subdomains}
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(["Name", "Registration No.", "Email", "Mobile", "Domain", "Subdomain"])

    def order(key: Track):
        domain, sub, uid = key
        return (children.get((domain, sub), sub).casefold(), sub, domain, profiles[uid].name.casefold(), uid)

    for domain, sub, uid in sorted((t for t in tracks if t[2] in profiles), key=order):
        user = profiles[uid]
        mobile = user.mobile_no or ""
        writer.writerow([
            _cell(user.name), _cell(user.reg_no), _cell(user.email),
            mobile if re.fullmatch(r"\+91[0-9]{10}", mobile) else _cell(mobile),
            _cell(parents.get(domain, domain)), _cell(children.get((domain, sub), sub)),
        ])
    return output.getvalue().encode("utf-8-sig")
