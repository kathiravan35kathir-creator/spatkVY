"""Public (no-login) sample form: one or more materials, each with one or more tests."""
from dataclasses import dataclass, field

from django import forms
from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator

from apps.files.services import validate_upload

from apps.forms_builder import dynamic
from apps.forms_builder.models import TestType, TestTypeVersion

MAX_MATERIALS = 20
MAX_TESTS_PER_MATERIAL = 20


class MaterialForm(forms.Form):
    material = forms.CharField(label="Sample name / code", max_length=150,
                               widget=forms.TextInput(attrs={"placeholder": "e.g. ZnO-NP-01, MoS2 film"}))
    nature = forms.ChoiceField(label="Nature of the sample", choices=[("", "Select…"), ("powder", "Powder"), ("film", "Film"),
                                                                     ("liquid", "Liquid"), ("pellet", "Pellet"), ("other", "Other")])
    quantity = forms.CharField(label="Quantity", max_length=60, required=False, widget=forms.TextInput(attrs={"placeholder": "e.g. 50 mg, 2 films"}))
    elements_present = forms.CharField(label="Elements present", max_length=200, required=False,
                                       widget=forms.TextInput(attrs={"placeholder": "e.g. Mg, Ti, S"}))
    safety_info = forms.CharField(label="Safety information", max_length=1000, required=False, widget=forms.Textarea(attrs={"rows": 2}),
                                  help_text="Toxic, flammable, air or moisture sensitive, special storage. Write \"None\" if not hazardous.")
    description = forms.CharField(label="Description", max_length=2000, required=False, widget=forms.Textarea(attrs={"rows": 2}))


class InwardMaterialForm(MaterialForm):
    """Reception: the same sample fields, but only the name is required (the parcel may arrive without details)."""
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["material"].label = "Sample name / mark on the parcel"
        self.fields["nature"].required = False
        self.fields["safety_info"].help_text = "Toxic, flammable, air or moisture sensitive, special storage."


mobile_validator = RegexValidator(r"^[6-9]\d{9}$", "Enter a 10-digit Indian mobile number.")


class RequestDetailsForm(forms.Form):
    """Applicant and payment details, as on SparkVy's registration form."""
    APPLICANT_FIELDS = ["applicant_category", "designation", "department", "institute", "whatsapp", "billing_address"]
    PAYMENT_FIELDS = ["payment_amount", "payment_reference", "payment_slip"]

    applicant_category = forms.ChoiceField(label="Category of the applicant", choices=[("", "Select…"), ("academy", "Academy"), ("industry", "Industry")])
    designation = forms.CharField(label="Designation", max_length=120, required=False, widget=forms.TextInput(attrs={"placeholder": "e.g. Research scholar, Assistant professor"}))
    department = forms.CharField(label="Department / school", max_length=150, required=False)
    institute = forms.CharField(label="Institute / industry", max_length=180)
    whatsapp = forms.CharField(label="WhatsApp no.", max_length=10, required=False, validators=[mobile_validator])
    billing_address = forms.CharField(label="Billing address", max_length=1000, widget=forms.Textarea(attrs={"rows": 3}))
    customer_reference = forms.CharField(label="Your reference (PO / project)", max_length=120, required=False)
    notes = forms.CharField(label="Remarks", max_length=2000, required=False, widget=forms.Textarea(attrs={"rows": 2}))
    payment_amount = forms.DecimalField(label="Amount paid (Rs)", required=False, min_value=0, max_digits=12, decimal_places=2)
    payment_reference = forms.CharField(label="Transaction no. (UPI / net banking)", max_length=60, required=False)
    payment_slip = forms.FileField(label="Transaction slip", required=False, help_text="PDF, JPG or PNG, up to 5 MB")

    def clean_payment_slip(self):
        upload = self.cleaned_data.get("payment_slip")
        if upload:
            try:
                validate_upload(upload, ["pdf", "jpg", "jpeg", "png"], 5)
            except ValidationError as error:
                raise forms.ValidationError(error.messages)
        return upload

    def clean(self):
        data = super().clean()
        if data.get("payment_slip") and not data.get("payment_reference"):
            self.add_error("payment_reference", "Enter the transaction number for the slip you attached.")
        return data

    def applicant(self):
        return {k: self.cleaned_data[k] for k in self.APPLICANT_FIELDS}

    def section(self, names):
        return [self[name] for name in names]

    def applicant_fields(self):
        return self.section(self.APPLICANT_FIELDS)

    def other_fields(self):
        return self.section(["customer_reference", "notes"])

    def payment_fields(self):
        return self.section(self.PAYMENT_FIELDS)


def initial_details(link):
    """Prefill from the link's own snapshot only: the portal's database role cannot read the customer master."""
    return {"institute": link.customer_name, "whatsapp": link.mobile}


@dataclass
class TestBlock:
    index: int
    prefix: str
    test_type: TestType
    version: TestTypeVersion
    form: forms.Form
    specs: list


@dataclass
class MaterialBlock:
    index: int
    form: MaterialForm
    tests: list[TestBlock] = field(default_factory=list)
    error: str = ""


def published_versions(test_types):
    """{test_type_id: (test_type, latest TestTypeVersion)} for published, active test types."""
    result = {}
    for test_type in test_types:
        if not test_type.is_active or test_type.is_deleted or not test_type.current_version:
            continue
        version = TestTypeVersion.objects.filter(test_type=test_type, version=test_type.current_version).first()
        if version:
            result[str(test_type.pk)] = (test_type, version)
    return result


def make_test_block(material_index, test_index, test_type, version, data=None, files=None, optional=False):
    prefix = f"m{material_index}t{test_index}"
    specs = version.fields_for("intake")
    form = dynamic.form_class_for(specs)(data=data, files=files, prefix=prefix)
    if optional:  # reception: details can be filled later by the tester
        for f in form.fields.values():
            f.required = False
    return TestBlock(test_index, prefix, test_type, version, form, specs)


def initial_blocks(link, allowed):
    preselected = [str(t.pk) for t in link.test_types.all() if str(t.pk) in allowed]
    block = MaterialBlock(0, MaterialForm(prefix="m0"))
    for j, type_id in enumerate(preselected):
        test_type, version = allowed[type_id]
        block.tests.append(make_test_block(0, j, test_type, version))
    return [block]


def _indexes(values, limit):
    seen = []
    for value in values:
        if value.isdigit() and int(value) < 1000 and int(value) not in seen:
            seen.append(int(value))
    return seen[:limit]


def bound_blocks(post, files, allowed, material_form=MaterialForm, optional_tests=False):
    """Rebuild the submitted structure from POST. Unknown test types are rejected."""
    blocks, errors = [], []
    for i in _indexes(post.getlist("material_index"), MAX_MATERIALS):
        block = MaterialBlock(i, material_form(data=post, prefix=f"m{i}"))
        for j in _indexes(post.getlist(f"m{i}-test_index"), MAX_TESTS_PER_MATERIAL):
            type_id = post.get(f"m{i}t{j}-test_type", "")
            if type_id not in allowed:
                errors.append("One of the selected tests is not available on this form.")
                continue
            test_type, version = allowed[type_id]
            block.tests.append(make_test_block(i, j, test_type, version, data=post, files=files, optional=optional_tests))
        if not block.tests:
            block.error = "Add at least one analysis for this sample."
        blocks.append(block)
    if not blocks:
        errors.append("Add at least one material.")
    return blocks, errors


def blocks_valid(blocks):
    ok = True
    for block in blocks:
        ok &= block.form.is_valid() and not block.error
        for test in block.tests:
            ok &= test.form.is_valid()
    return ok
