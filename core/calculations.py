import re
from decimal import Decimal
from fractions import Fraction


NUMBER_PATTERN = re.compile(r"[+-]?(?:[0-9]+(?:[.,][0-9]+)?|[.,][0-9]+)")


def read_number(text, error_message):
    text = text.strip()
    if not NUMBER_PATTERN.fullmatch(text):
        raise ValueError(error_message)
    return Decimal(text.replace(",", "."))


VALUE_ERROR = "Введите значение от 0,01 до 100 000"
PIECES_ERROR = "Введите целое число от 1 до 10 000"


def read_quantity(text, unit=""):
    pieces = unit == "шт."
    message = PIECES_ERROR if pieces else VALUE_ERROR
    value = read_number(text, message)
    if pieces:
        if not 1 <= value <= 10_000 or value != value.to_integral_value():
            raise ValueError(message)
    elif not Decimal("0.01") <= value <= 100_000:
        raise ValueError(message)
    return value


def read_package_amount(text):
    return read_quantity(text)


def read_package(amount, price, unit=""):
    return read_quantity(amount, unit), read_quantity(price)


def read_measurements(measurements, unit="", package_amount=None):
    samples = []
    for line in measurements.splitlines():
        if line.strip():
            sample = read_quantity(line, unit)
            if package_amount is not None and sample > package_amount:
                raise ValueError("Расход за одно применение не должен превышать количество в упаковке.")
            samples.append(sample)
    if not samples:
        raise ValueError("Добавьте хотя бы один замер расхода.")
    return samples


def validate_usage(product, amount, price, measurements, unit=""):
    if not product.strip():
        raise ValueError("Введите название товара.")

    package_amount, package_price = read_package(amount, price, unit)
    return package_amount, package_price, read_measurements(measurements, unit, package_amount)


def average_usage(samples):
    return sum(Fraction(sample) for sample in samples) / len(samples)


def calculate_usage(package_amount, package_price, samples):
    # Точные дроби сохраняют границу полного применения до округления результата.
    amount = Fraction(package_amount)
    average = average_usage(samples)
    cost_per_use = Fraction(package_price) * average / amount
    full_uses = amount // average
    return average, cost_per_use, full_uses


def format_number(value, places, *, trim=False):
    scale = 10 ** places
    rounded = int(value * scale + Fraction(1, 2))
    whole, remainder = divmod(rounded, scale)
    integer_text = f"{Decimal(whole):f}"
    if places == 0:
        return integer_text
    fraction = f"{remainder:0{places}d}"
    if trim:
        fraction = fraction.rstrip("0")
    return f"{integer_text},{fraction}" if fraction else integer_text


def format_quantity(value):
    text = format_number(value, 3, trim=True)
    return "< 0,001" if text == "0" and value > 0 else text
