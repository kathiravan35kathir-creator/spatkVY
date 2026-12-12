from decimal import Decimal
from django.core.validators import MinValueValidator, RegexValidator
from django.db import models, transaction
from django.urls import reverse
from apps.core.models import BusinessModel
from apps.gst.gstin import state_of as gstin_state, validate_gstin
from apps.gst.states import CHOICES as STATE_CHOICES, code_for as state_code_for

gst_validator = RegexValidator(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$", "Enter a valid 15-character Indian GST number.")
pan_validator = RegexValidator(r"^[A-Z]{5}[0-9]{4}[A-Z]$", "Enter a valid 10-character PAN number.")
phone_validator = RegexValidator(r"^[6-9][0-9]{9}$", "Enter a valid 10-digit Indian mobile number.")
pincode_validator = RegexValidator(r"^[1-9][0-9]{5}$", "Enter a valid six-digit Indian pincode.")

class PartyCodeSequence(models.Model):
    prefix = models.CharField(max_length=3, unique=True)
    next_number = models.PositiveIntegerField(default=1)

    @classmethod
    def next_code(cls, prefix):
        with transaction.atomic():
            sequence, _ = cls.objects.select_for_update().get_or_create(prefix=prefix, defaults={"next_number": 1})
            number = sequence.next_number
            sequence.next_number = number + 1
            sequence.save(update_fields=["next_number"])
            return f"{prefix}-{number:04d}"

class Party(BusinessModel):
    class PartyType(models.TextChoices):
        CUSTOMER = "customer", "Customer"
        SUPPLIER = "supplier", "Supplier"
        BOTH = "both", "Customer & Supplier"
    class BusinessType(models.TextChoices):
        INDIVIDUAL = "individual", "Individual"
        PROPRIETORSHIP = "proprietorship", "Proprietorship"
        PARTNERSHIP = "partnership", "Partnership"
        PRIVATE_LIMITED = "private_limited", "Private Limited"
        PUBLIC_LIMITED = "public_limited", "Public Limited"
        TRUST = "trust", "Trust"
        EDUCATIONAL = "educational", "Educational Institution"
        RESEARCH = "research", "Research Institution"
        GOVERNMENT = "government", "Government Organisation"
        OTHER = "other", "Other"
    class BalanceType(models.TextChoices):
        RECEIVE = "receive", "To Receive"
        PAY = "pay", "To Pay"

    class CustomerCategory(models.TextChoices):
        ACADEMY = "academy", "Academy"
        INDUSTRY = "industry", "Industry"

    party_name = models.CharField(max_length=180)
    customer_category = models.CharField(max_length=10, choices=CustomerCategory.choices, default=CustomerCategory.INDUSTRY,
                                         help_text="Decides Academy or Industry pricing")
    party_type = models.CharField(max_length=12, choices=PartyType.choices, default=PartyType.CUSTOMER)
    phone_number = models.CharField(max_length=10, validators=[phone_validator])
    alternate_phone = models.CharField(max_length=10, blank=True, validators=[phone_validator])
    email = models.EmailField(blank=True)
    contact_person = models.CharField(max_length=120, blank=True)
    company_name = models.CharField(max_length=180, blank=True)
    display_name = models.CharField(max_length=180, blank=True)
    party_code = models.CharField(max_length=24, unique=True, blank=True)

    gst_registered = models.BooleanField(default=False)
    gst_number = models.CharField(max_length=15, blank=True, validators=[gst_validator, validate_gstin])
    pan_number = models.CharField(max_length=10, blank=True, validators=[pan_validator])
    business_type = models.CharField(max_length=24, choices=BusinessType.choices, default=BusinessType.OTHER)

    opening_balance = models.DecimalField(max_digits=14, decimal_places=2, default=0, validators=[MinValueValidator(Decimal("0"))])
    balance_type = models.CharField(max_length=10, choices=BalanceType.choices, default=BalanceType.RECEIVE)
    credit_limit = models.DecimalField(max_digits=14, decimal_places=2, default=0, validators=[MinValueValidator(Decimal("0"))])

    billing_address_line_1 = models.CharField(max_length=220, blank=True)
    billing_address_line_2 = models.CharField(max_length=220, blank=True)
    billing_city = models.CharField(max_length=100, blank=True)
    billing_state = models.CharField(max_length=100, blank=True)
    billing_pincode = models.CharField(max_length=6, blank=True)
    billing_country = models.CharField(max_length=80, default="India")
    shipping_same_as_billing = models.BooleanField(default=True)
    shipping_address_line_1 = models.CharField(max_length=220, blank=True)
    shipping_address_line_2 = models.CharField(max_length=220, blank=True)
    shipping_city = models.CharField(max_length=100, blank=True)
    shipping_state = models.CharField(max_length=100, blank=True)
    shipping_pincode = models.CharField(max_length=6, blank=True)
    shipping_country = models.CharField(max_length=80, default="India")
    notes = models.TextField(blank=True)
    state_code = models.CharField("State (GST)", max_length=2, blank=True, choices=STATE_CHOICES,
                                  help_text="Place of supply. Taken from the GSTIN, or from the billing state")
    credit_days = models.PositiveSmallIntegerField(null=True, blank=True, help_text="Blank = company default")

    class Meta:
        ordering = ["-created_at"]
        verbose_name_plural = "Parties"
        indexes = [models.Index(fields=["party_name"]), models.Index(fields=["party_type", "is_active"]), models.Index(fields=["balance_type", "is_active"])]

    @property
    def code_prefix(self): return {self.PartyType.CUSTOMER: "CUS", self.PartyType.SUPPLIER: "SUP", self.PartyType.BOTH: "CSP"}[self.party_type]
    def save(self, *args, **kwargs):
        if not self.party_code:
            self.party_code = PartyCodeSequence.next_code(self.code_prefix)
        if not self.display_name: self.display_name = self.party_name
        self.state_code = gstin_state(self.gst_number) or self.state_code or state_code_for(self.billing_state)
        if self.shipping_same_as_billing:
            self.shipping_address_line_1 = self.billing_address_line_1; self.shipping_address_line_2 = self.billing_address_line_2
            self.shipping_city = self.billing_city; self.shipping_state = self.billing_state; self.shipping_pincode = self.billing_pincode; self.shipping_country = self.billing_country
        return super().save(*args, **kwargs)
    def __str__(self): return f"{self.party_code} - {self.party_name}"
    def get_absolute_url(self): return reverse("parties:detail", kwargs={"pk": self.pk})
    @property
    def readable_balance(self):
        if self.opening_balance == 0: return "No opening balance"
        return f"₹{self.opening_balance:,.2f} {self.get_balance_type_display()}"
    @property
    def full_billing_address(self): return ", ".join(filter(None, [self.billing_address_line_1, self.billing_address_line_2, self.billing_city, self.billing_state, self.billing_pincode, self.billing_country]))
    @property
    def full_shipping_address(self): return self.full_billing_address if self.shipping_same_as_billing else ", ".join(filter(None, [self.shipping_address_line_1, self.shipping_address_line_2, self.shipping_city, self.shipping_state, self.shipping_pincode, self.shipping_country]))


class Contact(BusinessModel):
    """A person at a customer. Form links are sent to a contact; portal OTP login uses the mobile."""
    customer = models.ForeignKey(Party, on_delete=models.CASCADE, related_name="contacts")
    name = models.CharField(max_length=120)
    designation = models.CharField(max_length=120, blank=True)
    department = models.CharField("Department / school", max_length=150, blank=True)
    whatsapp = models.CharField("WhatsApp no.", max_length=10, blank=True, validators=[phone_validator])
    mobile = models.CharField(max_length=10, validators=[phone_validator])
    email = models.EmailField(blank=True)
    is_primary = models.BooleanField(default=False)
    can_login_portal = models.BooleanField(default=True)

    class Meta:
        ordering = ["-is_primary", "name"]
        constraints = [models.UniqueConstraint(fields=["customer", "mobile"], name="uniq_contact_customer_mobile")]
        indexes = [models.Index(fields=["mobile"])]

    def __str__(self):
        return f"{self.name} ({self.mobile})"
