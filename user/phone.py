def normalize_phone(raw: str) -> str:
    phone = "".join(raw.split()).replace("-", "")
    return "+91" + phone if phone and not phone.startswith("+") else phone
