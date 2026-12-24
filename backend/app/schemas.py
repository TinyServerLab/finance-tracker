from datetime import date, datetime
from decimal import Decimal
from typing import Literal, Optional

from pydantic import BaseModel, EmailStr, ConfigDict, Field, model_validator

from app.models import (
    TxnType, SourceKind, InvestmentKind,
    BillingCycle, SubscriptionStatus, SubscriptionUsage,
)


# ---- Auth ----
class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class TokenPair(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"


class RefreshRequest(BaseModel):
    refresh_token: str


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    email: EmailStr
    full_name: str


# ---- Categories ----
class CategoryBase(BaseModel):
    name: str
    type: TxnType
    icon: str = ""
    color: str = "#64748b"
    essential: bool = True


class CategoryCreate(CategoryBase):
    pass


class CategoryUpdate(BaseModel):
    name: Optional[str] = None
    type: Optional[TxnType] = None
    icon: Optional[str] = None
    color: Optional[str] = None
    essential: Optional[bool] = None


class CategoryOut(CategoryBase):
    model_config = ConfigDict(from_attributes=True)
    id: int


# ---- Payment sources ----
class SourceBase(BaseModel):
    name: str
    kind: SourceKind
    running_balance: Optional[Decimal] = None


class SourceCreate(SourceBase):
    pass


class SourceUpdate(BaseModel):
    name: Optional[str] = None
    kind: Optional[SourceKind] = None
    running_balance: Optional[Decimal] = None


class SourceOut(SourceBase):
    model_config = ConfigDict(from_attributes=True)
    id: int


# ---- Transactions ----
class TransactionBase(BaseModel):
    amount: Decimal
    txn_date: date
    category_id: int
    source_id: int
    type: TxnType
    note: str = ""
    recurring: bool = False


class TransactionCreate(TransactionBase):
    pass


class TransactionUpdate(BaseModel):
    amount: Optional[Decimal] = None
    txn_date: Optional[date] = None
    category_id: Optional[int] = None
    source_id: Optional[int] = None
    type: Optional[TxnType] = None
    note: Optional[str] = None
    recurring: Optional[bool] = None


class TransactionOut(TransactionBase):
    model_config = ConfigDict(from_attributes=True)
    id: int
    user_id: int
    created_at: datetime


# ---- Investments ----
class InvestmentBase(BaseModel):
    kind: InvestmentKind
    label: str
    contribution_amount: Decimal = Decimal("0")
    current_value: Decimal = Decimal("0")
    entry_date: date
    note: str = ""


class InvestmentCreate(InvestmentBase):
    pass


class InvestmentUpdate(BaseModel):
    kind: Optional[InvestmentKind] = None
    label: Optional[str] = None
    contribution_amount: Optional[Decimal] = None
    current_value: Optional[Decimal] = None
    entry_date: Optional[date] = None
    note: Optional[str] = None


class InvestmentOut(InvestmentBase):
    model_config = ConfigDict(from_attributes=True)
    id: int
    user_id: int


# ---- Dashboard / reports ----
class CategoryBreakdownItem(BaseModel):
    category_id: int
    category_name: str
    color: str
    total: Decimal


class DashboardSummary(BaseModel):
    start: date
    end: date
    total_income: Decimal
    total_expense: Decimal
    net: Decimal
    expense_by_category: list[CategoryBreakdownItem]


class SavingsTrendPoint(BaseModel):
    month: str  # "YYYY-MM"
    cumulative_savings: Decimal


class InvestmentTrendPoint(BaseModel):
    month: str  # "YYYY-MM"
    cumulative_contribution: Decimal
    cumulative_current_value: Decimal


# ---- Subscriptions ----
class SubscriptionBase(BaseModel):
    name: str = Field(min_length=1, max_length=150)
    amount: Decimal = Field(gt=0)
    billing_cycle: BillingCycle = BillingCycle.monthly
    next_due_date: date
    category_id: Optional[int] = None
    source_id: Optional[int] = None
    status: SubscriptionStatus = SubscriptionStatus.active
    usage: SubscriptionUsage = SubscriptionUsage.regular
    note: str = ""


class SubscriptionCreate(SubscriptionBase):
    pass


class SubscriptionUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=150)
    amount: Optional[Decimal] = Field(default=None, gt=0)
    billing_cycle: Optional[BillingCycle] = None
    next_due_date: Optional[date] = None
    category_id: Optional[int] = None
    source_id: Optional[int] = None
    status: Optional[SubscriptionStatus] = None
    usage: Optional[SubscriptionUsage] = None
    note: Optional[str] = None


class SubscriptionOut(SubscriptionBase):
    model_config = ConfigDict(from_attributes=True)
    id: int
    user_id: int
    cancelled_on: Optional[date] = None
    monthly_cost: Decimal
    yearly_cost: Decimal


class SubscriptionSummary(BaseModel):
    active_count: int
    monthly_total: Decimal
    yearly_total: Decimal
    # Monthly cost of active subs rated "rarely" or "unused" — what
    # cancelling them would free up.
    potential_monthly_savings: Decimal
    upcoming: list[SubscriptionOut]  # active, due within the next 30 days


class SubscriptionCandidate(BaseModel):
    """A repeated expense in transactions that looks like a subscription
    nobody is tracking yet."""
    name: str
    amount: Decimal
    category_id: int
    source_id: int
    billing_cycle: BillingCycle
    occurrences: int
    last_date: date
    suggested_next_due_date: date


# ---- Savings plan ----
class SpendingCapIn(BaseModel):
    monthly_limit: Decimal = Field(gt=0)


class CategorySavingsItem(BaseModel):
    category_id: int
    category_name: str
    color: str
    essential: bool
    avg_monthly: Decimal
    this_month: Decimal
    cap: Optional[Decimal] = None
    suggested_cap: Optional[Decimal] = None  # None for essentials
    suggested_saving: Decimal


class SubscriptionSavingsItem(BaseModel):
    subscription_id: int
    name: str
    usage: SubscriptionUsage
    monthly_cost: Decimal


class SavingsPlan(BaseModel):
    window_start: date
    window_end: date
    months: int
    cut_pct: int
    avg_monthly_income: Decimal
    avg_monthly_expense: Decimal
    current_savings_rate: Optional[Decimal]  # percent; None when no income
    cancel_subscriptions: list[SubscriptionSavingsItem]
    categories: list[CategorySavingsItem]
    subscription_savings: Decimal
    category_savings: Decimal
    total_monthly_savings: Decimal
    total_yearly_savings: Decimal
    projected_savings_rate: Optional[Decimal]
    # Next year's cost of today's average spending, at the household's own
    # receipt-based inflation rate (or official CPI when there isn't enough
    # receipt history yet).
    inflation_rate: Optional[Decimal] = None
    inflation_source: Optional[Literal["personal", "cpi"]] = None
    next_year_monthly_expense: Optional[Decimal] = None


# ---- Goals and pots ----
class GoalCreate(BaseModel):
    name: str = Field(min_length=1, max_length=150)
    kind: Literal["goal", "pot"] = "goal"
    target_amount: Decimal = Field(gt=0, max_digits=14, decimal_places=2)
    monthly_amount: Decimal = Field(default=Decimal("0"), ge=0, max_digits=14, decimal_places=2)
    starts_on: Optional[date] = None
    due_date: Optional[date] = None
    note: str = ""


class GoalUpdate(BaseModel):
    # Left out = unchanged. Only the two dates may be cleared with null.
    name: str = Field(default="", min_length=1, max_length=150)
    kind: Literal["goal", "pot"] = "goal"
    target_amount: Decimal = Field(default=Decimal("1"), gt=0, max_digits=14, decimal_places=2)
    monthly_amount: Decimal = Field(default=Decimal("0"), ge=0, max_digits=14, decimal_places=2)
    starts_on: Optional[date] = None
    due_date: Optional[date] = None
    note: str = ""


class GoalEntryIn(BaseModel):
    amount: Decimal = Field(max_digits=14, decimal_places=2)
    entry_date: date
    note: str = ""

    @model_validator(mode="after")
    def _not_zero(self):
        if self.amount == 0:
            raise ValueError("Amount can't be 0")
        return self


class GoalOut(GoalCreate):
    id: int
    saved: Decimal
    remaining: Decimal
    finish_month: Optional[date]
    needed_per_month: Optional[Decimal]


# ---- Receipts (OCR) ----
TaxSection = Literal["80C", "80D", "80G", "HRA"]
BaseUnit = Literal["g", "ml", "pc"]


class ReceiptCreated(BaseModel):
    id: int


class DraftItem(BaseModel):
    raw_name: str
    product_id: Optional[int] = None  # set when it matched a product seen before
    product_name: str
    product_group: str
    base_unit: BaseUnit
    pack_size: Decimal
    quantity: Decimal
    line_total: Decimal


class ReceiptDraft(BaseModel):
    id: int
    merchant: str
    receipt_date: Optional[date]
    total: Optional[Decimal]
    media_type: str
    category_id: Optional[int]
    items: list[DraftItem]
    # Expenses already recorded with the same amount within a day of the
    # receipt date and no receipt of their own: probably the same purchase.
    possible_duplicates: list[TransactionOut]
    known_merchants: list[str]
    product_groups: list[str]


class ConfirmItem(BaseModel):
    raw_name: str = Field(min_length=1, max_length=255)
    product_name: str = Field(min_length=1, max_length=150)
    product_group: str = Field(default="Other", min_length=1, max_length=50)
    base_unit: BaseUnit
    quantity: Decimal = Field(gt=0)
    pack_size: Decimal = Field(gt=0)
    line_total: Decimal = Field(ge=0)


class ReceiptConfirm(BaseModel):
    merchant: str = Field(min_length=1, max_length=150)
    receipt_date: date
    tax_section: Optional[TaxSection] = None
    # Exactly one: record a new expense, or attach to one already entered.
    transaction: Optional[TransactionCreate] = None
    link_transaction_id: Optional[int] = None
    items: list[ConfirmItem] = []

    @model_validator(mode="after")
    def _one_target(self):
        if (self.transaction is None) == (self.link_transaction_id is None):
            raise ValueError("Give either a new transaction or link_transaction_id, not both")
        return self


class ReceiptUpdate(BaseModel):
    tax_section: Optional[TaxSection] = None


class ReceiptStatus(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    status: str  # processing | draft | failed | confirmed
    error: Optional[str]


class ReceiptOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    status: str
    error: Optional[str]
    created_at: datetime
    transaction_id: Optional[int]
    merchant: str
    receipt_date: Optional[date]
    total: Optional[Decimal]
    tax_section: Optional[str]
    media_type: str


# ---- Inflation ----
class PricePoint(BaseModel):
    month: str
    price: Decimal


class ItemInflation(BaseModel):
    product_id: int
    name: str
    product_group: str
    unit: str  # kg | L | pc: prices are per this unit
    first_price: Decimal
    latest_price: Decimal
    change_pct: Optional[Decimal]
    annualised_pct: Optional[Decimal]
    purchases: int
    spend: Decimal
    monthly: list[PricePoint]


class GroupInflation(BaseModel):
    product_group: str
    items: int
    spend: Decimal
    change_pct: Optional[Decimal]
    annualised_pct: Optional[Decimal]


class IndexPoint(BaseModel):
    month: str
    personal: Optional[Decimal]  # 100 = prices at the start of the window
    cpi: Optional[Decimal]       # official CPI rebased to the same start


class Shrinkflation(BaseModel):
    product_id: int
    name: str
    base_unit: BaseUnit
    first_date: date
    first_pack: Decimal
    first_pack_price: Decimal
    last_date: date
    last_pack: Decimal
    last_pack_price: Decimal


class InflationSummary(BaseModel):
    months: int
    personal_rate: Optional[Decimal]  # annualised %, None until ~3 months of history
    cpi_yoy: Optional[Decimal]
    index: list[IndexPoint]
    items: list[ItemInflation]
    groups: list[GroupInflation]
    shrinkflation: list[Shrinkflation]


class Observation(BaseModel):
    date: date
    merchant: str
    price: Decimal
    quantity: Decimal
    pack_size: Decimal
    line_total: Decimal


class ItemHistory(BaseModel):
    product_id: int
    name: str
    unit: str
    observations: list[Observation]


class StorePrice(BaseModel):
    merchant: str
    price: Decimal  # median price per unit at this store
    purchases: int


class StoreComparison(BaseModel):
    product_id: int
    name: str
    unit: str
    stores: list[StorePrice]  # cheapest first
    saving_pct: Decimal       # cheapest vs dearest store


class StoreCount(BaseModel):
    merchant: str
    cheapest_for: int


class StoresReport(BaseModel):
    items: list[StoreComparison]
    stores: list[StoreCount]


class CpiPoint(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    month: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    value: Decimal = Field(gt=0)
