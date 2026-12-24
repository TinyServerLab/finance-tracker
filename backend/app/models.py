import enum

from sqlalchemy import (
    Column, Integer, String, Boolean, Numeric, Date, DateTime, Text,
    ForeignKey, Enum, func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import relationship

from app.database import Base


class TxnType(str, enum.Enum):
    income = "income"
    expense = "expense"


class SourceKind(str, enum.Enum):
    cash = "cash"
    bank_account = "bank_account"
    credit_card = "credit_card"
    upi = "upi"
    wallet = "wallet"


class InvestmentKind(str, enum.Enum):
    equity = "equity"
    mutual_fund = "mutual_fund"
    fd = "fd"
    ppf = "ppf"
    other = "other"


class BillingCycle(str, enum.Enum):
    weekly = "weekly"
    monthly = "monthly"
    quarterly = "quarterly"
    yearly = "yearly"


class SubscriptionStatus(str, enum.Enum):
    active = "active"
    paused = "paused"
    cancelled = "cancelled"


class SubscriptionUsage(str, enum.Enum):
    """How much the household actually gets out of a subscription — drives
    the savings plan's cancel suggestions (rarely/unused)."""
    essential = "essential"
    regular = "regular"
    rarely = "rarely"
    unused = "unused"


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True)
    email = Column(String(255), unique=True, nullable=False, index=True)
    password_hash = Column(String(255), nullable=False)
    full_name = Column(String(255), nullable=False)
    is_active = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    transactions = relationship("Transaction", back_populates="user")
    investments = relationship("Investment", back_populates="user")


class Category(Base):
    __tablename__ = "categories"

    id = Column(Integer, primary_key=True)
    name = Column(String(100), nullable=False)
    type = Column(Enum(TxnType, name="txn_type"), nullable=False)
    icon = Column(String(50), default="")
    color = Column(String(20), default="#64748b")
    # Non-essential (discretionary) expense categories are what the savings
    # plan suggests trimming; essentials are reported but never targeted.
    essential = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    transactions = relationship("Transaction", back_populates="category")


class PaymentSource(Base):
    __tablename__ = "payment_sources"

    id = Column(Integer, primary_key=True)
    name = Column(String(100), nullable=False, unique=True)
    kind = Column(Enum(SourceKind, name="source_kind"), nullable=False)
    running_balance = Column(Numeric(14, 2), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    transactions = relationship("Transaction", back_populates="source")


class Transaction(Base):
    __tablename__ = "transactions"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    amount = Column(Numeric(14, 2), nullable=False)
    txn_date = Column(Date, nullable=False)
    category_id = Column(Integer, ForeignKey("categories.id"), nullable=False)
    source_id = Column(Integer, ForeignKey("payment_sources.id"), nullable=False)
    type = Column(Enum(TxnType, name="txn_type"), nullable=False)
    note = Column(Text, default="")
    recurring = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    user = relationship("User", back_populates="transactions")
    category = relationship("Category", back_populates="transactions")
    source = relationship("PaymentSource", back_populates="transactions")


class Investment(Base):
    __tablename__ = "investments"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    kind = Column(Enum(InvestmentKind, name="investment_kind"), nullable=False)
    label = Column(String(150), nullable=False)
    contribution_amount = Column(Numeric(14, 2), nullable=False, default=0)
    current_value = Column(Numeric(14, 2), nullable=False, default=0)
    entry_date = Column(Date, nullable=False)
    note = Column(Text, default="")
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    user = relationship("User", back_populates="investments")


class Subscription(Base):
    __tablename__ = "subscriptions"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    name = Column(String(150), nullable=False)
    amount = Column(Numeric(14, 2), nullable=False)
    billing_cycle = Column(Enum(BillingCycle, name="billing_cycle"), nullable=False, default=BillingCycle.monthly)
    next_due_date = Column(Date, nullable=False)
    category_id = Column(Integer, ForeignKey("categories.id", ondelete="SET NULL"), nullable=True)
    source_id = Column(Integer, ForeignKey("payment_sources.id", ondelete="SET NULL"), nullable=True)
    status = Column(Enum(SubscriptionStatus, name="subscription_status"), nullable=False, default=SubscriptionStatus.active)
    usage = Column(Enum(SubscriptionUsage, name="subscription_usage"), nullable=False, default=SubscriptionUsage.regular)
    note = Column(Text, default="")
    cancelled_on = Column(Date, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    category = relationship("Category")
    source = relationship("PaymentSource")

    @property
    def monthly_cost(self):
        from app.utils.billing import monthly_cost
        return monthly_cost(self.amount, self.billing_cycle)

    @property
    def yearly_cost(self):
        from app.utils.billing import yearly_cost
        return yearly_cost(self.amount, self.billing_cycle)


class SpendingCap(Base):
    """A monthly limit on one expense category, adopted from the savings
    plan. Household-wide, like categories themselves."""
    __tablename__ = "spending_caps"

    id = Column(Integer, primary_key=True)
    category_id = Column(Integer, ForeignKey("categories.id", ondelete="CASCADE"), nullable=False, unique=True)
    monthly_limit = Column(Numeric(14, 2), nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    category = relationship("Category")


class SavingsGoal(Base):
    """Money set aside: a goal (emergency fund) or a pot that fills up for a
    yearly bill (insurance premium). Household-wide."""
    __tablename__ = "savings_goals"

    id = Column(Integer, primary_key=True)
    name = Column(String(150), nullable=False)  # unique on lower(name)
    kind = Column(String(4), nullable=False, default="goal")  # goal | pot
    target_amount = Column(Numeric(14, 2), nullable=False)
    monthly_amount = Column(Numeric(14, 2), nullable=False, default=0)
    starts_on = Column(Date, nullable=True)
    due_date = Column(Date, nullable=True)
    note = Column(Text, nullable=False, default="")
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    entries = relationship("GoalEntry", cascade="all, delete-orphan", passive_deletes=True)


class GoalEntry(Base):
    """Money moved into (+) or out of (-) a goal. A transfer, not spending."""
    __tablename__ = "goal_entries"

    id = Column(Integer, primary_key=True)
    goal_id = Column(Integer, ForeignKey("savings_goals.id", ondelete="CASCADE"), nullable=False)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    amount = Column(Numeric(14, 2), nullable=False)
    entry_date = Column(Date, nullable=False)
    note = Column(Text, nullable=False, default="")
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class Product(Base):
    """A distinct thing bought ("Amul Taaza Toned Milk"), so prices from
    different receipts and stores line up. Household-wide."""
    __tablename__ = "products"

    id = Column(Integer, primary_key=True)
    name = Column(String(150), nullable=False)  # unique on lower(name)
    base_unit = Column(String(2), nullable=False)  # g | ml | pc
    product_group = Column(String(50), nullable=False, default="Other")
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class Receipt(Base):
    """A scanned bill: processing (read in the background) -> draft (waiting
    for review) or failed -> confirmed, linked to a transaction."""
    __tablename__ = "receipts"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    transaction_id = Column(Integer, ForeignKey("transactions.id", ondelete="SET NULL"), nullable=True, unique=True)
    status = Column(String(10), nullable=False, default="processing")  # processing | draft | failed | confirmed
    error = Column(Text, nullable=True)
    merchant = Column(String(150), nullable=False, default="")
    receipt_date = Column(Date, nullable=True)
    total = Column(Numeric(14, 2), nullable=True)
    tax_section = Column(String(10), nullable=True)  # 80C | 80D | 80G | HRA
    image_path = Column(String(100), nullable=False)
    media_type = Column(String(50), nullable=False)
    extracted = Column(JSONB, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    items = relationship("ReceiptItem", back_populates="receipt", cascade="all, delete-orphan")


class ReceiptItem(Base):
    __tablename__ = "receipt_items"

    id = Column(Integer, primary_key=True)
    receipt_id = Column(Integer, ForeignKey("receipts.id", ondelete="CASCADE"), nullable=False)
    product_id = Column(Integer, ForeignKey("products.id", ondelete="SET NULL"), nullable=True)
    raw_name = Column(String(255), nullable=False)
    quantity = Column(Numeric(10, 3), nullable=False)  # packs bought
    pack_size = Column(Numeric(12, 3), nullable=False)  # in the product's base unit
    line_total = Column(Numeric(14, 2), nullable=False)

    receipt = relationship("Receipt", back_populates="items")
    product = relationship("Product")


class CpiReference(Base):
    """Official CPI by month, entered by hand, to compare with the
    household's own basket."""
    __tablename__ = "cpi_reference"

    month = Column(String(7), primary_key=True)  # YYYY-MM
    value = Column(Numeric(10, 2), nullable=False)
