# Copyright 2026 Roy Woods
"""Visittray web UI: patient/provider directory, appointments, documents and the review queue.

Clean-room, server-rendered design (no JavaScript). Every data access goes through the
existing JSON API route table via :class:`ApiBridge` (roles read < write < admin, API validation and audit).
Sign in with an API bearer token from ``visittray create-token``. See docs/WEB_UI.md.
"""
from __future__ import annotations

import sqlite3
from typing import Any

from . import webui as ui
from .api import Handler
from .core import BadRequest, Forbidden, NotFound, parse_int
from .service import Visittray
from .web_bridge import ApiBridge

DEFAULT_UI_PORT = 8092
ROLE_OPTIONS = (("patient", "Patient"), ("provider", "Provider"), ("both", "Patient and provider"))


def _name(p: dict[str, Any]) -> str:
    return " ".join(x for x in (p.get("first_name"), p.get("middle_name"), p.get("last_name"), p.get("suffix")) if x)


class WebUI(ApiBridge):
    def __init__(self, service: Visittray) -> None:
        super().__init__(service, Handler)

    @staticmethod
    def _id(request: ui.Request, key: str) -> int:
        return parse_int(request.params[key], key, 1)

    @staticmethod
    def _opt_id(query: dict[str, str], key: str) -> str:
        value = query.get(key, "")
        return str(parse_int(value, key, 1)) if value else ""

    def _people(self, user: ui.UIUser, role: str) -> list[tuple[str, str]]:
        return [(str(p["person_id"]), f"{_name(p)} (#{p['person_id']})")
                for p in self.call(user, "GET", "/people", {"role": role, "limit": "200"})]

    # -- overview -------------------------------------------------------------------------------------------
    def home(self, request: ui.Request) -> tuple[str, ui.Markup]:
        user = request.user
        open_reviews = len(self.call(user, "GET", "/reviews", {"status": "open", "limit": "500"}))
        docs = self.call(user, "GET", "/documents", {"limit": "500"})
        pending = sum(1 for d in docs if d["request"] and d["request"]["status"] == "pending")
        appts = len(self.call(user, "GET", "/appointments", {"limit": "1000"}))
        stat = "<div class=\"stat\"><span class=\"value\">{n}</span><span class=\"label\">{label}</span> {go}</div>"
        stats = ui.join([ui.render(stat, n=open_reviews, label="Open review items", go=ui.link("/reviews", "View")),
                         ui.render(stat, n=pending, label="Pending provider requests",
                                   go=ui.link("/documents", "View", pending="1")),
                         ui.render(stat, n=appts, label="Appointments", go=ui.link("/appointments", "View")),
                         ui.render(stat, n="", label="Directory", go=ui.link("/people", "Search"))])
        return "Visittray", ui.render(
            "<p>Find patients and providers, see appointments and documents, decide provider document requests and "
            "work the review queue of documents that could not be filed automatically.</p>"
            "<div class=\"stats\">{s}</div>", s=stats)

    # -- directory ------------------------------------------------------------------------------------------
    def people(self, request: ui.Request) -> tuple[str, ui.Markup]:
        q = request.query
        role = q.get("role", "")
        if role not in ("", "patient", "provider"):
            raise ui.UIError(400, "Unknown role filter.")
        fields = {k: q.get(k, "")[:100] for k in ("first_name", "last_name", "mrn")}
        rows = self.call(request.user, "GET", "/people", {"role": role, **fields, "limit": "100"})
        filt = ui.get_form("/people", ui.join([
            ui.select("role", "Role", [("", "Any"), ("patient", "Patients"), ("provider", "Providers")], role),
            ui.text_input("first_name", "First name", fields["first_name"], "search", maxlength=100),
            ui.text_input("last_name", "Last name", fields["last_name"], "search", maxlength=100),
            ui.text_input("mrn", "Medical record number", fields["mrn"], "search", maxlength=100)]), "Search")
        add = ui.link("/people/new", "Add person") if request.user.has("write") else ui.Markup("")
        return "Directory", ui.render("<div class=\"toolbar\">{f}</div><p>{add}</p>{t}", f=filt, add=add, t=ui.table(
            ["Name", "Role", "MRN", "Birth date", "City", "Language"],
            [[ui.link(f"/people/{p['person_id']}", _name(p)), p["role"], p["medical_record_number"] or "",
              p["birth_date"] or "", p["city"], p["language"]] for p in rows], caption=f"People ({len(rows)})"))

    def person(self, request: ui.Request) -> tuple[str, ui.Markup]:
        pid = self._id(request, "person_id")
        user = request.user
        p = self.call(user, "GET", f"/people/{pid}")
        key = "provider_id" if p["role"] == "provider" else "patient_id"
        appts = self.call(user, "GET", "/appointments", {key: str(pid), "limit": "200"})
        docs = self.call(user, "GET", "/documents", {key: str(pid), "limit": "100"})
        summary = ui.definition_list([("Role", p["role"]), ("MRN", p["medical_record_number"] or ""),
                                      ("Birth date", p["birth_date"] or ""), ("Sex", p["sex"]),
                                      ("Language", p["language"]), ("Phone", p["phone"]),
                                      ("Address", ", ".join(x for x in (p["street"], p["city"], p["state"],
                                                                        p["postal_code"]) if x))])
        return _name(p), ui.join([summary, self._appt_table(appts, "Appointments"),
                                  self._doc_table(docs, "Documents")])

    def person_form(self, request: ui.Request) -> tuple[str, ui.Markup]:
        names = ("first_name", "middle_name", "last_name", "suffix", "medical_record_number", "phone", "street",
                 "city", "state", "postal_code", "sex", "language")
        labels = {"medical_record_number": "Medical record number (synthetic)", "postal_code": "Postal code"}
        grid = ui.join(ui.render("<div>{f}</div>", f=ui.text_input(n, labels.get(n, n.replace("_", " ").capitalize()),
                                                                     required=n in ("first_name", "last_name"),
                                                                     maxlength=120)) for n in names)
        inner = ui.join([ui.select("role", "Role", ROLE_OPTIONS),
                         ui.text_input("birth_date", "Birth date", kind="date", maxlength=10),
                         ui.render("<div class=\"grid2\">{g}</div>", g=grid)])
        return "Add person", ui.render("<div class=\"card\">{f}</div>",
                                       f=ui.post_form(request, "/people/new", inner, "Save person"))

    def person_create(self, request: ui.Request) -> ui.Response:
        allowed = ("role", "birth_date", "first_name", "middle_name", "last_name", "suffix", "medical_record_number",
                   "phone", "street", "city", "state", "postal_code", "sex", "language")
        body = {k: request.form[k] for k in allowed if request.form.get(k)}
        created = self.call(request.user, "POST", "/people", body=body)
        request.flash(f"Saved {_name(created)}.")
        return ui.redirect(f"/people/{created['person_id']}")

    # -- appointments ---------------------------------------------------------------------------------------
    @staticmethod
    def _appt_table(rows: list[dict[str, Any]], caption: str) -> ui.Markup:
        return ui.table(["Appointment", "Starts", "Patient", "Provider", "Remarks"],
                        [[a["appointment_id"], a["starts_at"], ui.link(f"/people/{a['patient_id']}",
                                                                       f"#{a['patient_id']}"),
                          ui.link(f"/people/{a['provider_id']}", f"#{a['provider_id']}"), a["remarks"]] for a in rows],
                        caption=f"{caption} ({len(rows)})")

    def appointments(self, request: ui.Request) -> tuple[str, ui.Markup]:
        q = {"patient_id": self._opt_id(request.query, "patient_id"),
             "provider_id": self._opt_id(request.query, "provider_id")}
        rows = self.call(request.user, "GET", "/appointments", {**q, "limit": "500"})
        filt = ui.get_form("/appointments", ui.join([
            ui.text_input("patient_id", "Patient id", q["patient_id"], "number", maxlength=12),
            ui.text_input("provider_id", "Provider id", q["provider_id"], "number", maxlength=12)]), "Filter")
        add = ui.link("/appointments/new", "New appointment") if request.user.has("write") else ui.Markup("")
        return "Appointments", ui.render("<div class=\"toolbar\">{f}</div><p>{add}</p>{t}", f=filt, add=add,
                                         t=self._appt_table(rows, "Appointments"))

    def appointment_form(self, request: ui.Request) -> tuple[str, ui.Markup]:
        user = request.user
        inner = ui.join([
            ui.text_input("appointment_id", "Appointment reference", required=True, maxlength=64),
            ui.select("patient_id", "Patient", self._people(user, "patient")),
            ui.select("provider_id", "Provider", self._people(user, "provider")),
            ui.text_input("starts_at", "Starts at", kind="datetime-local", required=True, maxlength=25),
            ui.textarea("remarks", "Remarks", maxlength=2000)])
        return "New appointment", ui.render("<div class=\"card\">{f}</div>",
                                            f=ui.post_form(request, "/appointments/new", inner, "Book appointment"))

    def appointment_create(self, request: ui.Request) -> ui.Response:
        body = {k: request.form.get(k, "") for k in ("appointment_id", "patient_id", "provider_id", "starts_at",
                                                     "remarks")}
        self.call(request.user, "POST", "/appointments", body=body)
        request.flash(f"Appointment {body['appointment_id']} booked.")
        return ui.redirect("/appointments")

    # -- documents ------------------------------------------------------------------------------------------
    @staticmethod
    def _doc_table(rows: list[dict[str, Any]], caption: str) -> ui.Markup:
        def req(d: dict[str, Any]) -> Any:
            if not d["request"]:
                return ""
            status = d["request"]["status"]
            css = {"pending": "warn", "approved": "ok", "rejected": "bad"}[status]
            return ui.render("<span class=\"pill {c}\">{s}</span>", c=css, s=status)

        return ui.table(["Document", "Date", "Type", "Summary", "Patient", "Provider", "Provider request"],
                        [[ui.link(f"/documents/{d['document_id']}", f"#{d['document_id']}"), ui.when(d["created_at"]),
                          d["document_type"], d["summary"], f"#{d['patient_id']}", f"#{d['provider_id']}", req(d)]
                         for d in rows], caption=f"{caption} ({len(rows)})")

    def documents(self, request: ui.Request) -> tuple[str, ui.Markup]:
        q = {"patient_id": self._opt_id(request.query, "patient_id"),
             "provider_id": self._opt_id(request.query, "provider_id")}
        rows = self.call(request.user, "GET", "/documents", {**q, "limit": "200"})
        pending = request.query.get("pending") == "1"
        if pending:
            rows = [d for d in rows if d["request"] and d["request"]["status"] == "pending"]
        filt = ui.get_form("/documents", ui.join([
            ui.text_input("patient_id", "Patient id", q["patient_id"], "number", maxlength=12),
            ui.text_input("provider_id", "Provider id", q["provider_id"], "number", maxlength=12),
            ui.select("pending", "Show", [("", "All documents"), ("1", "Pending provider requests")],
                      "1" if pending else "")]), "Filter")
        add = ui.link("/documents/new", "New document") if request.user.has("write") else ui.Markup("")
        return "Documents", ui.render("<div class=\"toolbar\">{f}</div><p>{add}</p>{t}", f=filt, add=add,
                                      t=self._doc_table(rows, "Documents"))

    def document(self, request: ui.Request) -> tuple[str, ui.Markup]:
        did = self._id(request, "document_id")
        user = request.user
        d = self.call(user, "GET", f"/documents/{did}")
        summary = ui.definition_list([
            ("Type", d["document_type"]), ("Date", ui.when(d["created_at"])), ("Summary", d["summary"]),
            ("Patient", ui.link(f"/people/{d['patient_id']}", f"#{d['patient_id']}")),
            ("Provider", ui.link(f"/people/{d['provider_id']}", f"#{d['provider_id']}")),
            ("Referring provider", d["referring_provider"]), ("Other provider", d["other_provider"]),
            ("Provider request", d["request"]["status"] if d["request"] else "none")])
        parts = [summary, ui.render("<h2>Document text</h2><div class=\"card prose\">{t}</div>", t=d["text"] or "-")]
        if d["request"] and d["request"]["status"] == "pending" and user.has("write"):
            parts.append(ui.render("<fieldset><legend>Decide provider request</legend><p>Requested by provider "
                                   "#{r}. Approving shares this document with the requesting provider.</p>{f}"
                                   "</fieldset>", r=d["request"]["requested_by"], f=ui.post_form(
                                       request, f"/documents/{did}/decision", ui.join([
                                           ui.select("decision", "Decision", [("approved", "Approve"),
                                                                              ("rejected", "Reject")]),
                                           ui.select("decided_by", "Deciding provider",
                                                     self._people(user, "provider"))]),
                                       "Record decision", confirm_only=True)))
        if user.has("write") and d.get("visibility") != "patient":
            parts.append(ui.render(
                "<fieldset><legend>Release to patient</legend>"
                "<p>Patients see this document only after release. "
                "Synthetic demonstration, not clinical decision support.</p>{f}</fieldset>",
                f=ui.post_form(request, f"/documents/{did}/release", ui.Markup(""),
                               "Release to patient", confirm_only=True)))
        if d["request"] and d["request"]["status"] != "pending":
            parts.append(ui.render("<p class=\"muted\">Decided {s} by provider #{p} ({a}) at {t}.</p>",
                                   s=d["request"]["status"], p=d["request"]["decided_by"],
                                   a=d["request"]["decided_actor"], t=ui.when(d["request"]["decided_at"])))
        return f"Document #{did}", ui.join(parts)

    def document_form(self, request: ui.Request) -> tuple[str, ui.Markup]:
        user = request.user
        providers = self._people(user, "provider")
        inner = ui.join([
            ui.select("patient_id", "Patient", self._people(user, "patient")),
            ui.select("provider_id", "Provider", providers),
            ui.text_input("document_type", "Document type", required=True, maxlength=64),
            ui.text_input("summary", "Summary", maxlength=2000),
            ui.text_input("referring_provider", "Referring provider", maxlength=200),
            ui.select("requested_by", "Provider request (optional)", [("", "No request"), *providers]),
            ui.textarea("text", "Document text (synthetic)", maxlength=200000)])
        return "New document", ui.render("<div class=\"card\">{f}</div>",
                                         f=ui.post_form(request, "/documents/new", inner, "File document"))

    def document_create(self, request: ui.Request) -> ui.Response:
        body = {k: request.form.get(k, "") for k in ("patient_id", "provider_id", "document_type", "summary",
                                                     "referring_provider", "text")}
        if request.form.get("requested_by"):
            body["requested_by"] = request.form["requested_by"]
        created = self.call(request.user, "POST", "/documents", body=body)
        request.flash("Document filed.")
        return ui.redirect(f"/documents/{created['document_id']}")

    def document_decide(self, request: ui.Request) -> ui.Response:
        did = self._id(request, "document_id")
        ui.require_confirmation(request.form, reason_required=False)
        decision = request.form.get("decision")
        if decision not in ("approved", "rejected"):
            raise ui.UIError(400, "Choose approve or reject.")
        self.call(request.user, "POST", f"/documents/{did}/request-decision",
                  body={"decision": decision, "decided_by": request.form.get("decided_by")})
        request.flash(f"Provider request {decision}.")
        return ui.redirect(f"/documents/{did}")

    # -- review queue ---------------------------------------------------------------------------------------
    def reviews(self, request: ui.Request) -> tuple[str, ui.Markup]:
        status = request.query.get("status", "open")
        if status not in ("open", "resolved"):
            raise ui.UIError(400, "Unknown review status.")
        rows = self.call(request.user, "GET", "/reviews", {"status": status, "limit": "200"})
        filt = ui.get_form("/reviews", ui.select("status", "Status", [("open", "Open"), ("resolved", "Resolved")],
                                                 status), "Show")
        add = ui.link("/reviews/new", "Add review item") if request.user.has("write") else ui.Markup("")
        return "Review queue", ui.render("<div class=\"toolbar\">{f}</div><p>{add}</p>{t}", f=filt, add=add,
                                         t=ui.table(["Item", "Document date", "Type", "Patient", "Provider",
                                                     "Why it needs review"],
                                                    [[ui.link(f"/reviews/{r['review_id']}", f"#{r['review_id']}"),
                                                      r["document_date"] or "", r["document_type"], r["patient_name"],
                                                      r["provider_name"], r["failure_reason"]] for r in rows],
                                                    caption=f"{status.title()} items ({len(rows)})"))

    def review(self, request: ui.Request) -> tuple[str, ui.Markup]:
        rid = self._id(request, "review_id")
        r = self.call(request.user, "GET", f"/reviews/{rid}")
        summary = ui.definition_list([
            ("Status", r["status"]), ("Why it needs review", r["failure_reason"]),
            ("Document type", r["document_type"]),
            ("Document date", r["document_date"] or ""), ("Patient name", r["patient_name"]),
            ("Patient MRN", r["patient_mrn"]), ("Provider", r["provider_name"]),
            ("Referred provider", r["referred_provider"]), ("Summary", r["summary"])])
        parts = [summary, ui.render("<h2>Document text</h2><div class=\"card prose\">{t}</div>", t=r["text"] or "-"),
                 ui.render("<p>{a} {b}</p>", a=ui.link("/people", "Find the patient", last_name=r["patient_name"]
                                                       .split(" ")[-1] if r["patient_name"] else ""),
                           b=ui.link("/documents/new", "File as a document") if request.user.has("write") else "")]
        if r["status"] == "open" and request.user.has("write"):
            parts.append(ui.render("<fieldset><legend>Resolve</legend><p>Mark this item resolved once the document "
                                   "has been filed or discarded.</p>{f}</fieldset>", f=ui.post_form(
                                       request, f"/reviews/{rid}/resolve", ui.Markup(""), "Mark resolved",
                                       confirm_only=True)))
        return f"Review item #{rid}", ui.join(parts)

    def review_form(self, request: ui.Request) -> tuple[str, ui.Markup]:
        names = ("failure_reason", "document_type", "document_date", "patient_name", "patient_mrn", "provider_name",
                 "referred_provider", "summary")
        inner = ui.join([ui.text_input(n, n.replace("_", " ").capitalize(),
                                       kind="datetime-local" if n == "document_date" else "text", maxlength=2000)
                         for n in names] + [ui.textarea("text", "Document text (synthetic)", maxlength=200000)])
        return "Add review item", ui.render("<div class=\"card\">{f}</div>",
                                            f=ui.post_form(request, "/reviews/new", inner, "Add to queue"))

    def review_create(self, request: ui.Request) -> ui.Response:
        names = ("failure_reason", "document_type", "document_date", "patient_name", "patient_mrn", "provider_name",
                 "referred_provider", "summary", "text")
        created = self.call(request.user, "POST", "/reviews",
                            body={k: request.form[k] for k in names if request.form.get(k)})
        request.flash("Review item added.")
        return ui.redirect(f"/reviews/{created['review_id']}")

    def review_resolve(self, request: ui.Request) -> ui.Response:
        rid = self._id(request, "review_id")
        ui.require_confirmation(request.form, reason_required=False)
        self.call(request.user, "POST", f"/reviews/{rid}/resolve")
        request.flash(f"Review item #{rid} resolved.")
        return ui.redirect("/reviews")

    def document_release(self, request: ui.Request) -> ui.Response:
        did = self._id(request, "document_id")
        ui.require_confirmation(request.form, reason_required=False)
        self.call(request.user, "POST", f"/documents/{did}/release")
        request.flash(f"Document #{did} released to the patient.")
        return ui.redirect(f"/documents/{did}")

    def learning(self, request: ui.Request) -> tuple[str, ui.Markup]:
        rows = self.call(request.user, "GET", "/learning", {"limit": "200"})
        table = ui.table(
            ["Item", "Patient", "Title", "Status"],
            [[ui.link(f"/learning/{r['item_id']}", f"#{r['item_id']}"), f"#{r['patient_id']}",
              r["title"], r["status"]] for r in rows],
            caption="Released learning items")
        return "Learning", ui.render(
            "<p>Clinician-approved education. Synthetic demonstration, not clinical decision support.</p>{t}",
            t=table)

    def learning_item(self, request: ui.Request) -> tuple[str, ui.Markup]:
        item = self.call(request.user, "GET", f"/learning/{self._id(request, 'item_id')}")
        return item["title"], ui.render(
            "<p class=\"muted\">{n}</p><div class=\"card prose\">{b}</div>",
            n=item.get("notice", ""), b=item.get("body", ""))

    def audit(self, request: ui.Request) -> tuple[str, ui.Markup]:
        events = self.call(request.user, "GET", "/audit", {"limit": "200"})
        return "Audit trail", ui.table(["When (UTC)", "Actor", "Action", "Entity", "Details"],
                                       self.audit_rows(events), caption="Most recent 200 events")


def create_ui(service: Visittray) -> ui.UIApp:
    web = WebUI(service)
    num = "[0-9]{1,12}"
    return ui.UIApp(
        title="Visittray",
        authenticate=web.authenticate,
        revalidate=web.revalidate,
        pages=(
            ui.page("GET", r"/", "read", web.home, "home"),
            ui.page("GET", r"/people", "read", web.people, "people"),
            ui.page("GET", r"/people/new", "write", web.person_form, "people.new"),
            ui.page("POST", r"/people/new", "write", web.person_create, "people.create"),
            ui.page("GET", rf"/people/(?P<person_id>{num})", "read", web.person, "people.view"),
            ui.page("GET", r"/appointments", "read", web.appointments, "appointments"),
            ui.page("GET", r"/appointments/new", "write", web.appointment_form, "appointments.new"),
            ui.page("POST", r"/appointments/new", "write", web.appointment_create, "appointments.create"),
            ui.page("GET", r"/documents", "read", web.documents, "documents"),
            ui.page("GET", r"/documents/new", "write", web.document_form, "documents.new"),
            ui.page("POST", r"/documents/new", "write", web.document_create, "documents.create"),
            ui.page("GET", rf"/documents/(?P<document_id>{num})", "read", web.document, "documents.view"),
            ui.page("POST", rf"/documents/(?P<document_id>{num})/decision", "write", web.document_decide,
                    "documents.decide"),
            ui.page("POST", rf"/documents/(?P<document_id>{num})/release", "write", web.document_release,
                    "documents.release"),
            ui.page("GET", r"/learning", "read", web.learning, "learning"),
            ui.page("GET", rf"/learning/(?P<item_id>{num})", "read", web.learning_item, "learning.view"),
            ui.page("GET", r"/reviews", "read", web.reviews, "reviews"),
            ui.page("GET", r"/reviews/new", "write", web.review_form, "reviews.new"),
            ui.page("POST", r"/reviews/new", "write", web.review_create, "reviews.create"),
            ui.page("GET", rf"/reviews/(?P<review_id>{num})", "read", web.review, "reviews.view"),
            ui.page("POST", rf"/reviews/(?P<review_id>{num})/resolve", "write", web.review_resolve,
                    "reviews.resolve"),
            ui.page("GET", r"/audit", "admin", web.audit, "audit"),
        ),
        nav=(("/", "Overview", "read"), ("/people", "Directory", "read"), ("/appointments", "Appointments", "read"),
             ("/documents", "Documents", "read"), ("/learning", "Learning", "read"),
             ("/reviews", "Review queue", "read"),
             ("/audit", "Audit trail", "admin")),
        login_help="Sign in with the API access token your operator created with "
                   "'visittray create-token'.",
        error_map=((Forbidden, 403), (NotFound, 404), (BadRequest, 400), (sqlite3.IntegrityError, 409),
                   (ValueError, 400), (KeyError, 400)),
    )
