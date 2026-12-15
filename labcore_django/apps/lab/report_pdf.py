"""Test report printed from a job's entered results, laid out by the chosen "Test report" template.
It is a draft for signing: staff print it, sign it and upload the signed PDF as before."""
from django.template.loader import render_to_string
from django.utils import timezone

from apps.billing.pdf import _file_data_uri, company_logo_uri, html_to_pdf
from apps.core.models import CompanyProfile, DocumentTemplate
from apps.forms_builder import dynamic


def report_html(job, template=None) -> str:
    template = template if template is not None else DocumentTemplate.for_kind("test_report")
    t = template.values()
    company = CompanyProfile.get()
    sample, request = job.sample, job.sample.request
    return render_to_string("lab/pdf/report.html", {
        "job": job, "sample": sample, "req": request, "company": company, "t": t, "theme": template.design,
        "intake_rows": [r for r in dynamic.display_rows(job.specs("intake"), job.intake_data) if r[3] != "file"],
        "result_rows": [r for r in dynamic.display_rows(job.specs("result"), job.result_data) if r[3] != "file"],
        "analyst": (job.assigned_to.get_full_name() or job.assigned_to.username) if job.assigned_to else "",
        "logo": company_logo_uri(company) if t["show_logo"] else "",
        "signature": _file_data_uri(company.signature) if t["show_signature"] else "",
        "issued": timezone.localdate(), "page_size": t["page_size"],
    })


def report_pdf(job, template=None) -> bytes:
    template = template if template is not None else DocumentTemplate.for_kind("test_report")
    return html_to_pdf(report_html(job, template), template.values()["page_size"])
