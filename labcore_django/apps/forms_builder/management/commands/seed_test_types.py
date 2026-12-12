"""Seed SparkVy's analyses and synthesis services (safe to run more than once).

  python manage.py seed_test_types
  python manage.py seed_test_types --retire-old-examples   # also hide the old civil-lab examples

The list follows sparkvyresearchhub.com (Electrochemical, Optical, Photocatalytic, Energy conversion,
Nanomaterial synthesis). Prices are placeholders (Rs 0): set the Industry price (sale price) and the
Academy price under Items & Services. Add more analyses in the form builder.
"""
from decimal import Decimal

from django.core.management.base import BaseCommand
from django.db import transaction

from apps.forms_builder.models import TestField, TestType
from apps.items.models import Item

DATA_EXT = "csv,txt,xlsx,xls,zip,pdf"
REFERENCE = ["Ag/AgCl", "SCE", "Hg/HgO", "Customer to specify"]
ELECTRODE = ["Lab prepares the electrode", "Customer sends a coated electrode"]


def electrochem(code, name, extra_intake, extra_result=()):
    return {
        "code": code, "name": name, "group": "Electrochemical studies", "days": 5,
        "description": f"{name} on the electrochemical workstation. Mention the electrolyte and any safety information.",
        "intake": [
            ("electrolyte", "Electrolyte (with concentration)", "text", True, {"help": "e.g. 1 M KOH, 0.5 M H2SO4"}),
            ("reference_electrode", "Reference electrode", "select", True, {"options": REFERENCE}),
            ("electrode_preparation", "Working electrode", "select", True, {"options": ELECTRODE}),
            *extra_intake,
        ],
        "result": [
            *extra_result,
            ("raw_data", "Raw data file", "file", True, {"ext": DATA_EXT}),
            ("plots", "Plots", "file", False, {"ext": "pdf,png,jpg,jpeg,zip"}),
            ("remarks", "Remarks", "textarea", False, {}),
        ],
    }


def synthesis(code, name, description):
    return {
        "code": code, "name": name, "group": "Nanomaterial synthesis", "days": 10, "description": description,
        "intake": [
            ("target_material", "Target material", "text", True, {"help": "e.g. ZnO nanoparticles, MoS2 nanosheets"}),
            ("precursors_supplied", "Precursors", "select", True, {"options": ["Customer supplies precursors", "Lab to source precursors"]}),
            ("quantity_required", "Quantity required", "number", True, {"unit": "g", "min": 0}),
            ("conditions", "Preferred conditions (temperature, time, solvent)", "textarea", False, {}),
            ("reference_paper", "Reference procedure / paper", "file", False, {"ext": "pdf"}),
        ],
        "result": [
            ("yield_obtained", "Yield obtained", "number", True, {"unit": "g", "min": 0}),
            ("product_description", "Product description", "textarea", True, {}),
            ("process_sheet", "Process sheet", "file", False, {"ext": "pdf,xlsx,docx"}),
            ("remarks", "Remarks", "textarea", False, {}),
        ],
    }


SCAN_RATES = ("scan_rates", "Scan rates", "text", True, {"help": "e.g. 5, 10, 20, 50, 100 mV/s"})
WINDOW = ("potential_window", "Potential window", "text", True, {"help": "e.g. -0.2 to 0.8 V"})

ANALYSES = [
    electrochem("CV", "Cyclic Voltammetry (CV)", [WINDOW, SCAN_RATES, ("cycles", "Number of cycles", "number", False, {"min": 1, "max": 1000})]),
    electrochem("LSV", "Linear Sweep Voltammetry (LSV)", [WINDOW, ("scan_rate", "Scan rate", "text", True, {"help": "e.g. 5 mV/s"}),
                                                          ("purpose", "Purpose", "select", False, {"options": ["HER", "OER", "ORR", "Other"]})]),
    electrochem("OCP", "Open Circuit Potential (OCP)", [("duration", "Duration", "number", True, {"unit": "min", "min": 1})],
                [("ocp_value", "Stable OCP", "number", False, {"unit": "V"})]),
    electrochem("DPV", "Differential Pulse Voltammetry (DPV)", [WINDOW, ("analyte", "Analyte / target species", "text", False, {})]),
    electrochem("CA", "Chronoamperometry", [("applied_potential", "Applied potential", "text", True, {"help": "e.g. 0.6 V vs Ag/AgCl"}),
                                            ("duration", "Duration", "number", True, {"unit": "s", "min": 1})]),
    electrochem("TAFEL", "Tafel Slope", [WINDOW], [("tafel_slope", "Tafel slope", "number", False, {"unit": "mV/dec"})]),
    electrochem("EIS", "Electrochemical Impedance Spectroscopy (EIS)", [
        ("frequency_range", "Frequency range", "text", True, {"help": "e.g. 100 kHz to 0.01 Hz"}),
        ("amplitude", "AC amplitude", "number", False, {"unit": "mV", "min": 1}),
        ("dc_bias", "DC bias / potential", "text", False, {}),
    ], [("rct", "Charge transfer resistance (Rct)", "number", False, {"unit": "ohm"}),
        ("rs", "Solution resistance (Rs)", "number", False, {"unit": "ohm"})]),
    electrochem("GCD", "Galvanostatic Charge-Discharge (GCD)", [
        WINDOW, ("current_densities", "Current densities", "text", True, {"help": "e.g. 1, 2, 5, 10 A/g"}),
        ("active_mass", "Active material mass", "number", False, {"unit": "mg", "min": 0}),
        ("cycles", "Number of cycles", "number", False, {"min": 1, "max": 10000}),
    ], [("specific_capacitance", "Specific capacitance", "number", False, {"unit": "F/g"}),
        ("capacity_retention", "Capacity retention", "number", False, {"unit": "%", "min": 0, "max": 100})]),
    {
        "code": "COIN", "name": "Coin Cell Fabrication", "group": "Electrochemical studies", "days": 10,
        "description": "Coin cell (CR2032) assembly with the customer's electrode material.",
        "intake": [
            ("cell_type", "Cell type", "select", True, {"options": ["Supercapacitor (symmetric)", "Supercapacitor (asymmetric)", "Li-ion half cell", "Na-ion half cell", "Other"]}),
            ("number_of_cells", "Number of cells", "number", True, {"min": 1, "max": 50}),
            ("electrolyte", "Electrolyte", "text", True, {}),
            ("separator", "Separator", "text", False, {}),
        ],
        "result": [
            ("cells_fabricated", "Cells fabricated", "number", True, {"min": 0}),
            ("fabrication_notes", "Fabrication notes", "textarea", False, {}),
            ("remarks", "Remarks", "textarea", False, {}),
        ],
    },
    {
        "code": "UVVIS", "name": "UV-Visible Spectroscopy", "group": "Optical studies", "days": 3,
        "description": "Absorbance, transmittance or diffuse reflectance on the UV-Visible spectrophotometer.",
        "intake": [
            ("mode", "Measurement mode", "select", True, {"options": ["Absorbance", "Transmittance", "Diffuse reflectance (DRS)"]}),
            ("wavelength_range", "Wavelength range", "text", True, {"help": "e.g. 200 to 800 nm"}),
            ("solvent", "Solvent / dispersant (liquid samples)", "text", False, {}),
            ("band_gap", "Band gap (Tauc plot) required", "select", False, {"options": ["Yes", "No"]}),
        ],
        "result": [
            ("lambda_max", "Absorption maximum (lambda max)", "number", False, {"unit": "nm"}),
            ("band_gap_value", "Band gap", "number", False, {"unit": "eV"}),
            ("raw_data", "Raw data file", "file", True, {"ext": DATA_EXT}),
            ("plots", "Plots", "file", False, {"ext": "pdf,png,jpg,jpeg,zip"}),
            ("remarks", "Remarks", "textarea", False, {}),
        ],
    },
    {
        "code": "PCAT", "name": "Photocatalytic Dye Degradation", "group": "Photocatalytic studies", "days": 7,
        "description": "Degradation of a dye under light using the customer's catalyst, tracked by UV-Vis.",
        "intake": [
            ("dye", "Dye / pollutant", "text", True, {"help": "e.g. Methylene blue, Rhodamine B"}),
            ("dye_concentration", "Dye concentration", "text", True, {"help": "e.g. 10 ppm"}),
            ("catalyst_amount", "Catalyst amount", "number", True, {"unit": "mg", "min": 0}),
            ("light_source", "Light source", "select", True, {"options": ["Visible light", "UV light", "Sunlight", "Dark (control)"]}),
            ("time_intervals", "Time intervals", "text", False, {"help": "e.g. every 15 min for 120 min"}),
        ],
        "result": [
            ("degradation_efficiency", "Degradation efficiency", "number", True, {"unit": "%", "min": 0, "max": 100}),
            ("rate_constant", "Rate constant (k)", "number", False, {"unit": "1/min"}),
            ("raw_data", "Raw data file", "file", True, {"ext": DATA_EXT}),
            ("remarks", "Remarks", "textarea", False, {}),
        ],
    },
    {
        "code": "SOLAR", "name": "Solar Cell I-V Characteristics", "group": "Energy conversion application", "days": 5,
        "description": "Current-voltage curve of a solar cell under illumination: Isc, Voc, Pmax, fill factor and efficiency.",
        "intake": [
            ("cell_type", "Cell type", "select", True, {"options": ["DSSC", "Perovskite", "Silicon", "Thin film", "Other"]}),
            ("active_area", "Active area", "number", True, {"unit": "cm²", "min": 0}),
            ("number_of_cells", "Number of cells", "number", True, {"min": 1, "max": 50}),
            ("light_intensity", "Light intensity", "text", False, {"help": "e.g. 100 mW/cm² (1 sun)"}),
        ],
        "result": [
            ("isc", "Short-circuit current (Isc)", "number", True, {"unit": "mA"}),
            ("voc", "Open-circuit voltage (Voc)", "number", True, {"unit": "V"}),
            ("pmax", "Maximum power (Pmax)", "number", False, {"unit": "mW"}),
            ("fill_factor", "Fill factor", "number", True, {"min": 0, "max": 1}),
            ("efficiency", "Efficiency", "number", True, {"unit": "%", "min": 0, "max": 100}),
            ("raw_data", "Raw data file", "file", False, {"ext": DATA_EXT}),
            ("remarks", "Remarks", "textarea", False, {}),
        ],
    },
    synthesis("HYDRO", "Hydrothermal Synthesis", "Crystallising materials from high-temperature aqueous solution in a sealed autoclave."),
    synthesis("SOLVO", "Solvothermal Synthesis", "Synthesis in a sealed vessel with a non-aqueous solvent, for nanoscale materials."),
    synthesis("SOLGEL", "Sol-Gel Synthesis", "Solid materials, especially metal oxides, from molecular precursors by the sol-gel route."),
    synthesis("GREEN", "Green Synthesis", "Eco-friendly nanoparticle synthesis using plant extracts or other biological resources."),
]

OLD_EXAMPLES = ["CCS", "SSA", "STT"]


class Command(BaseCommand):
    help = "Seed SparkVy's analyses and synthesis services with customer and result fields, and publish them."

    def add_arguments(self, parser):
        parser.add_argument("--retire-old-examples", action="store_true",
                            help="Mark the old civil-lab examples (CCS, SSA, STT) inactive. Nothing is deleted.")

    @transaction.atomic
    def handle(self, *args, **options):
        for order, spec in enumerate(ANALYSES, start=1):
            item, _ = Item.objects.get_or_create(sku=f"TST-{spec['code']}", defaults={
                "name": spec["name"], "item_type": Item.ItemType.LAB_TEST, "category": spec["group"], "hsn_sac": "998346",
                "unit": Item.Unit.SERVICE, "tax_rate": Decimal("18"), "sale_price": Decimal("0"),
                "track_inventory": False,
            })
            test_type, created = TestType.objects.get_or_create(code=spec["code"], defaults={
                "name": spec["name"], "material_category": spec["group"], "description": spec["description"],
                "item": item, "turnaround_days": spec["days"], "sort_order": order * 10,
            })
            if not test_type.fields.exists():
                position = 0
                for audience in ("intake", "result"):
                    for key, label, kind, required, extra in spec[audience]:
                        position += 10
                        TestField.objects.create(
                            test_type=test_type, key=key, label=label, field_type=kind, audience=audience, required=required,
                            options=extra.get("options", []), unit=extra.get("unit", ""), help_text=extra.get("help", ""),
                            min_value=extra.get("min"), max_value=extra.get("max"),
                            allowed_extensions=extra.get("ext", "pdf,jpg,jpeg,png"), sort_order=position,
                        )
            if not test_type.is_published:
                test_type.publish(None)
            if options.get("verbosity", 1):
                self.stdout.write(f"{'Created' if created else 'Kept'} {test_type.code}: {test_type.name} (v{test_type.current_version})")
        if options["retire_old_examples"]:
            retired = TestType.objects.filter(code__in=OLD_EXAMPLES, is_active=True).update(is_active=False)
            if options.get("verbosity", 1):
                self.stdout.write(f"Marked {retired} old example test type(s) inactive.")
