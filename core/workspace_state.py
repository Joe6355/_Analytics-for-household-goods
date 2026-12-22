import csv
import json
from dataclasses import asdict, dataclass, field
from datetime import datetime
from decimal import Decimal, InvalidOperation
from fractions import Fraction
from pathlib import Path
from uuid import uuid4

from PyQt6.QtCore import QIODevice, QLockFile, QSaveFile

from core.calculations import calculate_usage, read_measurements, read_package
from core.product_rating import CustomerRating, decode_customer_rating


UNITS = {"мл", "г", "шт."}
DEFAULT_COMPARISON_NAME = "Новое сравнение"
DEFAULT_NAMES = {DEFAULT_COMPARISON_NAME, "Основное сравнение"}


@dataclass(frozen=True)
class Offer:
    store: str
    amount: Decimal
    price: Decimal
    product: str = ""
    price_note: str = ""
    composition: str = ""
    card_url: str = ""
    loaded_at: str = ""
    offer_id: str = field(default_factory=lambda: uuid4().hex)
    rating: CustomerRating | None = None

    @property
    def price_per_unit(self):
        return Fraction(self.price) / Fraction(self.amount)


@dataclass(frozen=True)
class UsageSamples:
    measurements: str = ""
    tests: int = 0
    successes: int = 0
    product: str = ""
    # Черновик замеров может отличаться от последнего успешного расчёта.
    calculated_measurements: str = ""
    # Для чтения старых черновиков. Фасовка и цена теперь всегда берутся из предложения.
    amount_override: str = ""
    price_override: str = ""

    def cost_per_use(self, offer, unit):
        if not self.calculated_measurements:
            return None
        try:
            amount, price = read_package(format(offer.amount, "f"), format(offer.price, "f"), unit)
            samples = read_measurements(self.calculated_measurements, unit, amount)
        except ValueError:
            # Старые замеры могли относиться к вручную увеличенной упаковке.
            return None
        return calculate_usage(amount, price, samples)[1]


@dataclass
class Comparison:
    name: str
    unit: str = "мл"
    offers: list[Offer] = field(default_factory=list)
    usage_samples: dict[str, UsageSamples] = field(default_factory=dict)


@dataclass
class WorkspaceState:
    comparisons: list[Comparison] = field(default_factory=lambda: [Comparison(DEFAULT_COMPARISON_NAME)])
    active: int = 0
    draft: dict[str, str | int | None] = field(default_factory=dict)


def initial_workspace():
    path = Path(__file__).resolve().parents[1] / "assets" / "demo_offers.csv"
    demo = Comparison("Демонстрационный список")
    with path.open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream, delimiter=";"):
            amount, price = read_package(row["amount"], row["price"], demo.unit)
            rating = None
            if row["score"]:
                rating = CustomerRating(
                    score=Decimal(row["score"]),
                    rating_count=int(row["rating_count"]) if row["rating_count"] else None,
                    review_count=int(row["review_count"]) if row["review_count"] else None,
                )
            demo.offers.append(Offer(
                store=row["store"], amount=amount, price=price, product=row["product"],
                price_note=row["price_note"], composition=row["composition"],
                card_url=row["card_url"], rating=rating,
            ))
    demo.offers.sort(key=lambda offer: offer.price_per_unit)
    state = WorkspaceState()
    state.comparisons.append(demo)
    return state


def decode_state(data):
    try:
        payload = json.loads(data)
        if payload["version"] != 1:
            raise ValueError("Формат сохранённых данных не поддерживается.")
        comparisons = []
        offer_ids = set()
        for value in payload["comparisons"]:
            comparison = Comparison(value["name"], value["unit"])
            if not comparison.name.strip() or comparison.unit not in UNITS:
                raise ValueError("Неверное название или единица в списке сравнения.")
            for entry in value["offers"]:
                offer = Offer(**{
                    **entry, "amount": Decimal(entry["amount"]), "price": Decimal(entry["price"]),
                    "rating": decode_customer_rating(entry.get("rating")),
                })
                if not offer.amount.is_finite() or offer.amount <= 0 or not offer.price.is_finite() or offer.price < 0:
                    raise ValueError("Неверная цена или фасовка в списке сравнения.")
                if not all(isinstance(text, str) for text in (
                    offer.store, offer.product, offer.price_note, offer.composition, offer.card_url, offer.loaded_at,
                    offer.offer_id,
                )):
                    raise ValueError("Неверные данные предложения.")
                if not offer.offer_id or offer.offer_id in offer_ids:
                    raise ValueError("Неверный идентификатор предложения.")
                offer_ids.add(offer.offer_id)
                if offer.loaded_at:
                    datetime.fromisoformat(offer.loaded_at)
                comparison.offers.append(offer)
            comparison.offers.sort(key=lambda offer: offer.price_per_unit)
            by_id = {offer.offer_id: offer for offer in comparison.offers}
            for key, fields in value.get("usage_samples", {}).items():
                samples = UsageSamples(**fields)
                if ((key not in by_id and key not in UNITS) or not all(isinstance(text, str) for text in (
                        samples.measurements, samples.product, samples.calculated_measurements,
                        samples.price_override, samples.amount_override))
                        or type(samples.tests) is not int or type(samples.successes) is not int
                        or samples.tests < 0 or samples.successes < 0):
                    raise ValueError("Неверные замеры или данные испытаний в списке сравнения.")
                # Раньше замеры были общими для единицы. Не размножаем их по товарам.
                if "calculated_measurements" not in fields and key == comparison.unit and len(by_id) == 1:
                    key = comparison.offers[0].offer_id
                comparison.usage_samples[key] = samples
            comparisons.append(comparison)

        active = payload["active"]
        draft = payload["draft"]
        if type(active) is not int or not 0 <= active < len(comparisons) or not isinstance(draft, dict):
            raise ValueError("Неверные данные рабочего состояния.")
        return WorkspaceState(comparisons, active, draft)
    except (AttributeError, InvalidOperation, KeyError, RecursionError, TypeError, ValueError) as error:
        raise ValueError("Не удалось прочитать сохранённые сравнения и замеры.") from error


class LocalWorkspace:
    def __init__(self, path):
        self.path = path
        self.original = None
        self.recovery_backup = None

    def read(self):
        try:
            return self.path.read_bytes()
        except FileNotFoundError:
            return None

    def load(self):
        self.original = self.read()
        self.recovery_backup = None
        if self.original is None:
            return initial_workspace()
        try:
            return decode_state(self.original)
        except ValueError:
            self.recovery_backup = self.path.with_name(f"{self.path.stem}.backup-{uuid4().hex}.json")
            raise

    @staticmethod
    def write(path, data):
        file = QSaveFile(str(path))
        if not file.open(QIODevice.OpenModeFlag.WriteOnly):
            raise OSError(file.errorString())
        if file.write(data) != len(data):
            error = file.errorString()
            file.cancelWriting()
            raise OSError(error)
        if not file.commit():
            raise OSError(file.errorString())

    def save(self, state):
        data = json.dumps({"version": 1, **asdict(state)}, ensure_ascii=False, default=str, indent=2).encode("utf-8")
        if data == self.original:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        lock = QLockFile(str(self.path) + ".lock")
        if not lock.tryLock(0):
            raise OSError("Другое окно сейчас сохраняет данные.")
        try:
            if self.read() != self.original:
                raise OSError("Другое окно уже сохранило изменения.")
            if self.recovery_backup is not None:
                self.write(self.recovery_backup, self.original)
            self.write(self.path, data)
            self.original = data
            backup = self.recovery_backup
            self.recovery_backup = None
            return backup
        finally:
            lock.unlock()
