"""GST state / union territory codes (first two digits of a GSTIN)."""

STATES = {
    "01": "Jammu and Kashmir", "02": "Himachal Pradesh", "03": "Punjab", "04": "Chandigarh",
    "05": "Uttarakhand", "06": "Haryana", "07": "Delhi", "08": "Rajasthan", "09": "Uttar Pradesh",
    "10": "Bihar", "11": "Sikkim", "12": "Arunachal Pradesh", "13": "Nagaland", "14": "Manipur",
    "15": "Mizoram", "16": "Tripura", "17": "Meghalaya", "18": "Assam", "19": "West Bengal",
    "20": "Jharkhand", "21": "Odisha", "22": "Chhattisgarh", "23": "Madhya Pradesh", "24": "Gujarat",
    "26": "Dadra and Nagar Haveli and Daman and Diu", "27": "Maharashtra", "29": "Karnataka", "30": "Goa",
    "31": "Lakshadweep", "32": "Kerala", "33": "Tamil Nadu", "34": "Puducherry",
    "35": "Andaman and Nicobar Islands", "36": "Telangana", "37": "Andhra Pradesh", "38": "Ladakh",
    "97": "Other Territory",
}
CHOICES = [("", "Select state…")] + [(code, f"{code} - {name}") for code, name in STATES.items()]
HOME_STATE = "33"  # Tamil Nadu: SparkVy, Coimbatore

_ALIASES = {"tn": "33", "tamilnadu": "33", "pondicherry": "34", "orissa": "21", "new delhi": "07", "nct of delhi": "07",
            "j&k": "01", "jammu & kashmir": "01", "andaman & nicobar islands": "35", "daman and diu": "26",
            "dadra and nagar haveli": "26", "telengana": "36"}


def name_of(code: str) -> str:
    return STATES.get(code or "", "")


def code_for(text: str) -> str:
    """State code from a state name or code as typed in an address ("Tamil Nadu", "TN", "33"); "" if unknown."""
    value = (text or "").strip().lower()
    if not value:
        return ""
    if value[:2].isdigit() and value[:2] in STATES:
        return value[:2]
    if value in _ALIASES:
        return _ALIASES[value]
    squashed = value.replace(" ", "").replace("&", "and")
    for code, name in STATES.items():
        if name.lower() == value or name.lower().replace(" ", "") == squashed:
            return code
    return ""
